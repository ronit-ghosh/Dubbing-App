"""Speech-to-text with word timestamps.

openai : OpenAI Whisper API (managed; MVP choice in the plan)
local  : faster-whisper on CPU/GPU (self-hosted option; used for confidential videos)
"""
import math
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from ..config import get_settings
from ..pipeline import media

settings = get_settings()


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class AsrSegment:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    confidence: float = 1.0


@dataclass
class Transcript:
    segments: list[AsrSegment]
    language: str
    provider: str
    cost_usd: float
    confidence: float


def _local_available() -> bool:
    try:
        import faster_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def choose_backend(confidential: bool) -> str:
    b = settings.transcription_backend
    if confidential:
        if b in ("auto", "local") and _local_available():
            return "local"
        raise RuntimeError("Confidential video: needs a self-hosted transcriber (pip install faster-whisper)")
    if b != "auto":
        return b
    if settings.openai_api_key:
        return "openai"
    if _local_available():
        return "local"
    return "none"


def transcribe(audio_16k: Path, source_lang: str | None, confidential: bool) -> Transcript:
    backend = choose_backend(confidential)
    if backend == "openai":
        return _openai(audio_16k, source_lang)
    if backend == "local":
        return _local(audio_16k, source_lang)
    raise RuntimeError("No transcription backend configured: set OPENAI_API_KEY or pip install faster-whisper")


_model_cache: dict = {}


def _load(name: str, device: str):
    from faster_whisper import WhisperModel
    key = (name, device)
    if key not in _model_cache:
        kw = dict(device=device, cpu_threads=settings.whisper_cpu_threads,
                  compute_type="float16" if device == "cuda" else "int8")
        try:  # use the cached download without a network round-trip; fetch only the first time
            _model_cache[key] = WhisperModel(name, local_files_only=True, **kw)
        except Exception:  # noqa: BLE001
            _model_cache[key] = WhisperModel(name, **kw)
    return _model_cache[key]


def _pick_device() -> str:
    if settings.whisper_device != "auto":
        return settings.whisper_device
    try:
        import ctranslate2
        return "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    except Exception:  # noqa: BLE001
        return "cpu"


def _local(path: Path, lang: str | None) -> Transcript:
    name = settings.local_whisper_model
    # decode with our ffmpeg (16 kHz mono float32) instead of faster-whisper's PyAV loader
    audio = media.decode(path, 16000, 1)[:, 0]
    device = _pick_device()

    def run(dev: str):
        segs, info = _load(name, dev).transcribe(audio, language=lang or None, word_timestamps=True,
                                                 vad_filter=True, beam_size=settings.whisper_beam_size)
        out: list[AsrSegment] = []
        for s in segs:
            words = [Word(w.start, w.end, w.word) for w in (s.words or [])]
            conf = math.exp(s.avg_logprob) * (1 - s.no_speech_prob)
            out.append(AsrSegment(s.start, s.end, s.text.strip(), words, conf))
        return out, info

    try:
        out, info = run(device)
    except RuntimeError as e:
        if device != "cuda" or not any(k in str(e).lower() for k in ("cublas", "cudnn", "cuda")):
            raise
        # GPU present but CUDA libs missing: free the GPU model/context and stay on CPU
        _model_cache.pop((name, "cuda"), None)
        import gc
        gc.collect()
        settings.whisper_device = device = "cpu"
        out, info = run("cpu")
    if settings.unload_whisper:  # small hosts: give the RAM back to translation/TTS/mixing
        _model_cache.clear()
        import gc
        gc.collect()
    return Transcript(out, info.language, f"faster-whisper:{name}:{device}", 0.0, _avg_conf(out))


def _openai(path: Path, lang: str | None) -> Transcript:
    from openai import OpenAI
    client = OpenAI(api_key=settings.openai_api_key)
    # Whisper API caps uploads at 25 MB: send 32 kbps mono mp3 (~14 MB/hour) in <=20 min chunks.
    total = media.duration_s(path)
    chunk_s = 20 * 60
    out: list[AsrSegment] = []
    language = lang or ""
    with tempfile.TemporaryDirectory() as td:
        for i in range(max(1, math.ceil(total / chunk_s))):
            offset = i * chunk_s
            mp3 = Path(td) / f"c{i}.mp3"
            media.run([media.FFMPEG, "-y", "-v", "error", "-ss", str(offset), "-t", str(chunk_s), "-i", str(path),
                       "-ac", "1", "-b:a", "32k", str(mp3)])
            with open(mp3, "rb") as f:
                kwargs = dict(model=settings.openai_transcribe_model, file=f, response_format="verbose_json",
                              timestamp_granularities=["word", "segment"])
                if lang:
                    kwargs["language"] = lang
                r = client.audio.transcriptions.create(**kwargs)
            language = language or getattr(r, "language", "") or ""
            words = [Word(w.start + offset, w.end + offset, " " + w.word) for w in (r.words or [])]
            for s in (r.segments or []):
                seg_words = [w for w in words if w.start >= s.start + offset - 0.05 and w.end <= s.end + offset + 0.05]
                conf = math.exp(s.avg_logprob) * (1 - s.no_speech_prob)
                out.append(AsrSegment(s.start + offset, s.end + offset, s.text.strip(), seg_words, conf))
    cost = total / 60 * settings.price_whisper_per_min
    return Transcript(out, _norm_lang(language), f"openai:{settings.openai_transcribe_model}", cost, _avg_conf(out))


def _avg_conf(segs: list[AsrSegment]) -> float:
    if not segs:
        return 0.0
    total = sum(max(0.01, s.end - s.start) for s in segs)
    return sum(s.confidence * max(0.01, s.end - s.start) for s in segs) / total


_LANG_NAMES = {"english": "en", "hindi": "hi", "spanish": "es", "french": "fr", "german": "de"}


def _norm_lang(lang: str) -> str:
    lang = (lang or "").lower()
    return _LANG_NAMES.get(lang, lang[:2] or "en")
