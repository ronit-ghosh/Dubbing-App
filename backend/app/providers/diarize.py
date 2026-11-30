"""Speaker diarization with pyannote.audio (needs HF_TOKEN and the model licence accepted).
Without it every line is attributed to a single speaker."""
import importlib.util
from pathlib import Path

from ..config import get_settings

settings = get_settings()
_pipeline = None


def available() -> bool:
    return bool(settings.hf_token) and importlib.util.find_spec("pyannote.audio") is not None


def diarize(audio_16k: Path) -> list[tuple[float, float, str]] | None:
    """Returns [(start_s, end_s, speaker_label)] or None if diarization isn't available."""
    global _pipeline
    if not available():
        return None
    from pyannote.audio import Pipeline
    if _pipeline is None:
        _pipeline = Pipeline.from_pretrained("pyannote/speaker-diarization-3.1", use_auth_token=settings.hf_token)
        try:
            import torch
            if torch.cuda.is_available():
                _pipeline.to(torch.device("cuda"))
        except Exception:  # noqa: BLE001
            pass
    kwargs = {}
    if settings.min_speakers:
        kwargs["min_speakers"] = settings.min_speakers
    if settings.max_speakers:
        kwargs["max_speakers"] = settings.max_speakers
    result = _pipeline(str(audio_16k), **kwargs)
    return [(turn.start, turn.end, label) for turn, _, label in result.itertracks(yield_label=True)]
