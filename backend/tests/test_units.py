from app.languages import count_syllables, target_syllables
from app.pipeline.segmenter import build_segments
from app.pipeline.subtitles import to_srt, to_vtt
from app.providers.transcribe import AsrSegment, Word
from app.providers.translate import GlossaryEntry, apply_pronunciations, glossary_check


def words(text, start=0.0, step=0.4):
    out = []
    for i, w in enumerate(text.split()):
        out.append(Word(start + i * step, start + i * step + 0.3, " " + w))
    return out


def test_segments_split_on_speaker_and_length():
    ws = words("Hello there. This is a test. Another sentence here. " * 4)
    asr = [AsrSegment(ws[0].start, ws[-1].end, "", ws, 0.9)]
    segs = build_segments(asr, None, max_s=8.0)
    assert all(s.end - s.start <= 8.0 for s in segs)
    turns = [(0, 3, "A"), (3, 100, "B")]
    segs2 = build_segments(asr, turns, max_s=8.0)
    assert segs2[0].speaker == "A" and segs2[-1].speaker == "B"


def test_long_pause_splits():
    ws = words("one two three.") + words("four five six.", start=10)
    segs = build_segments([AsrSegment(0, 12, "", ws, 0.9)], None)
    assert len(segs) == 2


def test_glossary_keep_and_translate():
    g = [GlossaryEntry("AWS", "keep"), GlossaryEntry("OKR", "translate", "ओकेआर", "oh kay are")]
    n, issues = glossary_check("We moved to AWS and set OKR goals", "हम AWS पर गए और ओकेआर तय किए", g)
    assert n == 2 and not issues
    n, issues = glossary_check("We moved to AWS", "हम एडब्ल्यूएस पर गए", g)
    assert issues
    g2 = [GlossaryEntry("Kubectl", "keep", "", "cube control")]
    assert apply_pronunciations("Kubectls and kubectl", g2) == "Kubectls and cube control"
    assert apply_pronunciations("ओकेआर", g) == "oh kay are"


def test_subtitles():
    cues = [(0, 1500, "Hello"), (61000, 3723004, "A long line that should wrap onto two lines nicely ok")]
    srt = to_srt(cues)
    assert "00:00:00,000 --> 00:00:01,500" in srt and "01:02:03,004" in srt
    assert to_vtt(cues).startswith("WEBVTT")


def test_syllables():
    assert count_syllables("Good morning everyone") in range(4, 7)
    assert target_syllables(4000, "es") > target_syllables(4000, "de")


def test_free_mt_placeholders():
    from app.providers.free_mt import protect, restore
    g = [GlossaryEntry("OKR", "keep"), GlossaryEntry("onboarding", "translate", "ऑनबोर्डिंग")]
    text, m = protect("Our OKRs cut onboarding time", g)
    assert "OKR" not in text and "onboarding" not in text
    assert restore(text, m) == "Our OKR cut ऑनबोर्डिंग time"


def test_glossary_next_to_cjk_text():
    g = [GlossaryEntry("AWS", "keep")]
    n, issues = glossary_check("We moved to AWS", "当社はAWSに移行しました", g)
    assert n == 1 and not issues


def test_free_mt_offline_first_and_clear_quota_error(monkeypatch):
    import pytest
    from app.providers import free_mt

    calls = {"mm": 0}

    def fake_mm(text, src, tgt):
        calls["mm"] += 1
        raise free_mt.QuotaExceeded("quota")

    monkeypatch.setattr(free_mt, "mymemory", fake_mm)
    monkeypatch.setattr(free_mt, "argos", lambda texts, s, t: [f"[{t}] {x}" for x in texts])
    monkeypatch.setattr(free_mt, "nllb_available", lambda s, t: False)

    # language with an offline model: Argos only, online quota untouched
    monkeypatch.setattr(free_mt, "argos_available", lambda s, t: True)
    out = free_mt.FreeTranslator("free", "en", "hi", []).translate(["hello", "world"])
    assert out == ["[hi] hello", "[hi] world"] and calls["mm"] == 0

    # language without an offline model and no online quota: a clear, actionable error
    monkeypatch.setattr(free_mt, "argos_available", lambda s, t: False)
    with pytest.raises(RuntimeError, match="Tamil has no offline translation model.*MYMEMORY_EMAIL"):
        free_mt.FreeTranslator("free", "en", "ta", []).translate(["hello"])
