"""SRT / WebVTT writers. Long lines are wrapped to two lines of ~42 characters."""
import textwrap


def _ts(ms: int, sep: str) -> str:
    h, rem = divmod(max(0, ms), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _wrap(text: str, width: int = 42) -> str:
    if len(text) <= width or " " not in text:
        return text
    lines = textwrap.wrap(text, width=max(width, (len(text) + 1) // 2 + 4))
    return "\n".join(lines)


def to_srt(cues: list[tuple[int, int, str]]) -> str:
    parts = []
    for i, (start, end, text) in enumerate(cues, 1):
        parts.append(f"{i}\n{_ts(start, ',')} --> {_ts(end, ',')}\n{_wrap(text)}\n")
    return "\n".join(parts)


def to_vtt(cues: list[tuple[int, int, str]]) -> str:
    parts = ["WEBVTT\n"]
    for start, end, text in cues:
        parts.append(f"{_ts(start, '.')} --> {_ts(end, '.')}\n{_wrap(text)}\n")
    return "\n".join(parts)
