"""Generate a short two-speaker English 'all-hands' sample video for demos and tests.

    backend/.venv/Scripts/python scripts/make_sample.py  ->  samples/allhands_sample.mp4

Uses edge-tts for the voices and FFmpeg for a test-pattern video with soft background music.
"""
import asyncio
import subprocess
import sys
from pathlib import Path

import edge_tts

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "samples"

SCRIPT = [
    ("en-US-JennyNeural", "Good morning everyone, and welcome to our quarterly all-hands."),
    ("en-US-JennyNeural", "This quarter we moved our main platform to AWS, and the migration finished two weeks early."),
    ("en-US-GuyNeural", "Thanks Jenny. Let's talk about our OKRs for next quarter."),
    ("en-US-GuyNeural", "Our first objective is to cut customer onboarding time in half."),
    ("en-US-GuyNeural", "We'll do that by shipping the new setup wizard and better documentation."),
    ("en-US-JennyNeural", "If you have questions, post them in the all-hands channel. See you next time!"),
]


async def tts(text: str, voice: str, path: Path):
    await edge_tts.Communicate(text, voice).save(str(path))


def run(cmd):
    subprocess.run(cmd, check=True, capture_output=True)


def main():
    OUT.mkdir(exist_ok=True)
    parts = []
    for i, (voice, text) in enumerate(SCRIPT):
        p = OUT / f"_line{i}.mp3"
        asyncio.run(tts(text, voice, p))
        parts.append(p)
    # concat lines with 0.7 s pauses
    concat = OUT / "_list.txt"
    silence = OUT / "_sil.mp3"
    run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "0.7", "-q:a", "9", str(silence)])
    with open(concat, "w") as f:
        for p in parts:
            f.write(f"file '{p.as_posix()}'\nfile '{silence.as_posix()}'\n")
    speech = OUT / "_speech.wav"
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(concat), "-ar", "44100", "-ac", "2", str(speech)])
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(speech)],
                               capture_output=True, text=True).stdout)
    out = OUT / "allhands_sample.mp4"
    music = "sine=frequency=196:sample_rate=44100,volume=0.04"
    run(["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=25:duration={dur:.2f}",
         "-i", str(speech),
         "-f", "lavfi", "-t", f"{dur:.2f}", "-i", music,
         "-filter_complex", "[1:a][2:a]amix=inputs=2:normalize=0[a];[0:v]null[v]",
         "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-shortest", str(out)])
    for p in OUT.glob("_*"):
        p.unlink()
    print(out, f"{dur:.1f}s")


if __name__ == "__main__":
    sys.exit(main())
