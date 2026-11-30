"""Merge ASR words + diarization turns into dubbing segments of 1-2 sentences (<= ~8 s)."""
from dataclasses import dataclass

from ..providers.transcribe import AsrSegment, Word

SENTENCE_END = (".", "?", "!", "。", "？", "！", "।")
LONG_PAUSE_S = 0.9


@dataclass
class DubSegment:
    speaker: str
    start: float
    end: float
    text: str
    confidence: float


def _speaker_for(w: Word, turns: list[tuple[float, float, str]]) -> str:
    best, best_ov = None, 0.0
    mid = (w.start + w.end) / 2
    nearest, nearest_d = "SPEAKER_00", 1e9
    for s, e, label in turns:
        ov = min(e, w.end) - max(s, w.start)
        if ov > best_ov:
            best, best_ov = label, ov
        d = 0 if s <= mid <= e else min(abs(mid - s), abs(mid - e))
        if d < nearest_d:
            nearest, nearest_d = label, d
    return best or nearest


def build_segments(asr: list[AsrSegment], turns: list[tuple[float, float, str]] | None,
                   max_s: float = 8.0) -> list[DubSegment]:
    words: list[tuple[Word, float]] = []
    for seg in asr:
        if seg.words:
            words += [(w, seg.confidence) for w in seg.words if w.text.strip()]
        elif seg.text.strip():
            words.append((Word(seg.start, seg.end, " " + seg.text.strip()), seg.confidence))
    if not words:
        return []

    out: list[DubSegment] = []
    cur: list[tuple[Word, float]] = []
    cur_spk = None
    sentences = 0

    def flush():
        nonlocal cur, sentences
        if cur:
            text = "".join(w.text for w, _ in cur).strip()
            conf = sum(c for _, c in cur) / len(cur)
            out.append(DubSegment(cur_spk or "SPEAKER_00", cur[0][0].start, cur[-1][0].end, text, conf))
        cur, sentences = [], 0

    for w, conf in words:
        spk = _speaker_for(w, turns) if turns else "SPEAKER_00"
        if cur:
            gap = w.start - cur[-1][0].end
            too_long = w.end - cur[0][0].start > max_s
            if spk != cur_spk or gap > LONG_PAUSE_S or too_long:
                flush()
        if not cur:
            cur_spk = spk
        cur.append((w, conf))
        if w.text.strip().endswith(SENTENCE_END):
            sentences += 1
            dur = cur[-1][0].end - cur[0][0].start
            if sentences >= 2 or dur >= max_s * 0.6:
                flush()
    flush()

    # fold very short fragments into their neighbour when it stays within limits
    merged: list[DubSegment] = []
    for s in out:
        if merged:
            p = merged[-1]
            short = (s.end - s.start) < 1.0 or (p.end - p.start) < 1.0
            if short and p.speaker == s.speaker and s.start - p.end < 0.5 and s.end - p.start <= max_s:
                merged[-1] = DubSegment(p.speaker, p.start, s.end, f"{p.text} {s.text}",
                                        (p.confidence + s.confidence) / 2)
                continue
        merged.append(s)
    return merged
