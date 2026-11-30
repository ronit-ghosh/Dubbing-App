"""FFmpeg helpers. All audio math is done in numpy on 44.1 kHz float32."""
import json
import shutil
import subprocess
import wave
from pathlib import Path

import numpy as np

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
MIX_SR = 44100


class MediaError(RuntimeError):
    pass


def run(cmd: list[str]) -> subprocess.CompletedProcess:
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        err = p.stderr.decode(errors="replace")[-1500:]
        raise MediaError(f"{Path(cmd[0]).name} failed: {err}")
    return p


def probe(path: Path) -> dict:
    out = run([FFPROBE, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    return json.loads(out.stdout)


def duration_s(path: Path) -> float:
    return float(probe(path)["format"].get("duration") or 0)


def has_video(path: Path) -> bool:
    return any(s.get("codec_type") == "video" for s in probe(path)["streams"])


def has_audio(path: Path) -> bool:
    return any(s.get("codec_type") == "audio" for s in probe(path)["streams"])


def extract_audio(src: Path, dst: Path, sr: int, channels: int):
    dst.parent.mkdir(parents=True, exist_ok=True)
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-vn", "-ac", str(channels), "-ar", str(sr),
         "-c:a", "pcm_s16le", str(dst)])


def encode_mp3(src: Path, dst: Path, bitrate: str = "32k"):
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-ac", "1", "-b:a", bitrate, str(dst)])


def decode(path: Path, sr: int = MIX_SR, channels: int = 1) -> np.ndarray:
    """Decode any audio file to float32 array of shape (n, channels)."""
    p = run([FFMPEG, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", str(channels),
             "-ar", str(sr), "-"])
    data = np.frombuffer(p.stdout, dtype=np.float32)
    return data.reshape(-1, channels).copy()


def popen_decode(path: Path, sr: int, channels: int) -> subprocess.Popen:
    """Stream-decode audio as float32 frames from ffmpeg's stdout (read it in chunks)."""
    return subprocess.Popen([FFMPEG, "-v", "error", "-i", str(path), "-f", "f32le", "-ac", str(channels),
                             "-ar", str(sr), "-"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def read_wav_mono(path: Path) -> np.ndarray:
    """Fast path for our own 16-bit mono clips; falls back to ffmpeg for anything else."""
    try:
        with wave.open(str(path), "rb") as w:
            if w.getsampwidth() == 2 and w.getnchannels() == 1 and w.getframerate() == MIX_SR:
                return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
    except (wave.Error, EOFError):
        pass
    return decode(path, MIX_SR, 1)[:, 0]


class WavWriter:
    """Incremental 16-bit WAV writer."""

    def __init__(self, path: Path, sr: int, channels: int):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.w = wave.open(str(path), "wb")
        self.w.setnchannels(channels)
        self.w.setsampwidth(2)
        self.w.setframerate(sr)

    def write(self, data: np.ndarray):
        self.w.writeframes((np.clip(data, -1.0, 1.0) * 32767).astype("<i2").tobytes())

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.w.close()


def write_wav(path: Path, data: np.ndarray, sr: int = MIX_SR):
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(data, -1.0, 1.0)
    pcm = (clipped * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(pcm.shape[1] if pcm.ndim > 1 else 1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(pcm.tobytes())


def audio_ms(path: Path) -> int:
    try:  # WAV header is enough for our own clips
        with wave.open(str(path), "rb") as w:
            return int(round(w.getnframes() * 1000 / w.getframerate()))
    except (wave.Error, EOFError):
        return int(round(len(decode(path, 16000, 1)) / 16))


def speed_up(src: Path, dst: Path, factor: float):
    """Time-compress speech without changing pitch."""
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-filter:a", f"atempo={factor:.4f}",
         "-ar", str(MIX_SR), "-ac", "1", str(dst)])


def trim_silence(src: Path, dst: Path):
    """Strip leading/trailing silence that TTS engines add, so timing math is honest."""
    flt = ("silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.02,"
           "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,areverse")
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-af", flt, "-ar", str(MIX_SR), "-ac", "1", str(dst)])


def mux(video: Path, audio: Path, dst: Path):
    """Replace the audio track, keep video stream untouched, normalize loudness to -16 LUFS."""
    run([FFMPEG, "-y", "-v", "error", "-i", str(video), "-i", str(audio),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         "-af", "loudnorm=I=-16:TP=-1.5:LRA=11", "-c:a", "aac", "-b:a", "160k",
         "-movflags", "+faststart", "-shortest", str(dst)])


def to_m4a(src: Path, dst: Path):
    run([FFMPEG, "-y", "-v", "error", "-i", str(src), "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
         "-c:a", "aac", "-b:a", "160k", str(dst)])


def burn_subtitles(video: Path, srt: Path, dst: Path):
    # ffmpeg's subtitles filter needs ':' and '\' escaped inside the filename
    esc = srt.resolve().as_posix().replace(":", r"\:").replace("'", r"\'")
    style = "FontName=Arial,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=3,Outline=1,Shadow=0,MarginV=28"
    run([FFMPEG, "-y", "-v", "error", "-i", str(video), "-vf", f"subtitles='{esc}':force_style='{style}'",
         "-c:a", "copy", "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-movflags", "+faststart", str(dst)])
