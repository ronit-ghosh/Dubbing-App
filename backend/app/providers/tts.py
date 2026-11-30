"""Text-to-speech.

elevenlabs : managed TTS (paid)
azure      : Azure AI Speech neural voices (REST)
edge       : free Microsoft neural voices via `edge-tts` (default; needs internet)
silent     : writes silence of the estimated length (offline tests)
"""
import asyncio
from pathlib import Path
from xml.sax.saxutils import escape

import httpx

from ..config import get_settings
from ..languages import ELEVENLABS_STOCK, count_syllables, stock_voice
from ..pipeline import media

settings = get_settings()


def choose_backend(confidential: bool) -> str:
    b = settings.tts_backend
    if confidential:
        # No self-hosted TTS model wired in yet; silent keeps the pipeline testable.
        if b in ("auto", "silent"):
            return "silent"
        raise RuntimeError("Confidential video: managed TTS is disabled; use TTS_BACKEND=silent or a self-hosted TTS")
    if b != "auto":
        return b
    if settings.elevenlabs_api_key:
        return "elevenlabs"
    if settings.azure_speech_key:
        return "azure"
    return "edge"


def supports_cloning(backend: str) -> bool:
    return backend == "elevenlabs"


def pick_voice(backend: str, lang: str, speaker_index: int, gender: str, override: str,
               cloned_voice_id: str | None) -> str:
    if cloned_voice_id and supports_cloning(backend):
        return cloned_voice_id
    if backend == "elevenlabs":
        return override if override and "Neural" not in override else ELEVENLABS_STOCK[speaker_index % len(ELEVENLABS_STOCK)]
    if override and override.startswith(lang_prefix(lang)):
        return override
    return stock_voice(lang, speaker_index, gender)


def lang_prefix(lang: str) -> str:
    return stock_voice(lang, 0)[:2]


def cost(backend: str, chars: int) -> float:
    if backend == "elevenlabs":
        return chars / 1000 * settings.price_elevenlabs_per_1k_chars
    if backend == "azure":
        return chars / 1e6 * settings.price_azure_tts_per_1m_chars
    return 0.0


def synthesize(backend: str, text: str, voice: str, lang: str, out_mp3: Path):
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    if backend == "elevenlabs":
        r = httpx.post(f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
                       params={"output_format": "mp3_44100_128"},
                       headers={"xi-api-key": settings.elevenlabs_api_key},
                       json={"text": text, "model_id": settings.elevenlabs_model}, timeout=120)
        r.raise_for_status()
        out_mp3.write_bytes(r.content)
    elif backend == "azure":
        locale = voice.split("-Neural")[0][:5]
        ssml = (f'<speak version="1.0" xml:lang="{locale}"><voice name="{voice}">{escape(text)}</voice></speak>')
        r = httpx.post(f"https://{settings.azure_speech_region}.tts.speech.microsoft.com/cognitiveservices/v1",
                       headers={"Ocp-Apim-Subscription-Key": settings.azure_speech_key,
                                "Content-Type": "application/ssml+xml",
                                "X-Microsoft-OutputFormat": "audio-24khz-96kbitrate-mono-mp3"},
                       content=ssml.encode(), timeout=120)
        r.raise_for_status()
        out_mp3.write_bytes(r.content)
    elif backend == "edge":
        _edge(text, voice, out_mp3)
    elif backend == "silent":
        secs = max(0.4, count_syllables(text, lang) / 6.5)
        media.run([media.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i",
                   f"sine=frequency=220:duration={secs:.2f}", "-af", "volume=0.05", str(out_mp3)])
    else:
        raise RuntimeError(f"unknown TTS backend {backend}")


def _edge(text: str, voice: str, out: Path, attempts: int = 3):
    import edge_tts

    async def go():
        await edge_tts.Communicate(text, voice).save(str(out))

    last = None
    for _ in range(attempts):
        try:
            asyncio.run(go())
            if out.exists() and out.stat().st_size > 0:
                return
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"edge-tts failed for voice {voice}: {last}")
