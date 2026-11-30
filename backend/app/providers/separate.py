"""Voice / background separation with Demucs (two-stem: vocals vs everything else)."""
import importlib.util
import subprocess
import sys
import tempfile
from pathlib import Path

from ..config import get_settings

settings = get_settings()


def available() -> bool:
    return settings.separation_backend != "none" and importlib.util.find_spec("demucs") is not None


def separate(audio_44k: Path, out_dir: Path) -> tuple[Path, Path] | None:
    """Returns (vocals, background) wav paths or None when Demucs isn't installed."""
    if not available():
        return None
    with tempfile.TemporaryDirectory() as td:
        cmd = [sys.executable, "-m", "demucs", "--two-stems=vocals", "-n", "htdemucs", "-o", td, str(audio_44k)]
        p = subprocess.run(cmd, capture_output=True)
        if p.returncode != 0:
            raise RuntimeError("demucs failed: " + p.stderr.decode(errors="replace")[-800:])
        stem_dir = next(Path(td).glob(f"htdemucs/{audio_44k.stem}"))
        out_dir.mkdir(parents=True, exist_ok=True)
        vocals, bg = out_dir / "vocals.wav", out_dir / "background.wav"
        (stem_dir / "vocals.wav").replace(vocals)
        (stem_dir / "no_vocals.wav").replace(bg)
        return vocals, bg
