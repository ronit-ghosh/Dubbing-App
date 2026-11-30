"""Supported target languages, stock voices and speaking rates.

Stock voice names are Microsoft neural voices; the same names work for the Azure AI Speech
backend and the free `edge` backend. `rate` is typical syllables (morae for ja, characters for zh)
per second of natural speech and is used to ask the LLM for length-targeted translations.
"""
import re

LANGUAGES: dict[str, dict] = {
    "en": {"name": "English", "voices": ["en-US-JennyNeural", "en-US-GuyNeural", "en-US-AriaNeural", "en-US-DavisNeural"], "rate": 6.2},
    "hi": {"name": "Hindi", "voices": ["hi-IN-SwaraNeural", "hi-IN-MadhurNeural"], "rate": 6.6},
    "es": {"name": "Spanish", "voices": ["es-ES-ElviraNeural", "es-ES-AlvaroNeural", "es-ES-XimenaNeural"], "rate": 7.8},
    "fr": {"name": "French", "voices": ["fr-FR-DeniseNeural", "fr-FR-HenriNeural", "fr-FR-EloiseNeural"], "rate": 7.2},
    "de": {"name": "German", "voices": ["de-DE-KatjaNeural", "de-DE-ConradNeural", "de-DE-TanjaNeural"], "rate": 6.0},
    "pt": {"name": "Portuguese (BR)", "voices": ["pt-BR-FranciscaNeural", "pt-BR-AntonioNeural"], "rate": 6.9},
    "ja": {"name": "Japanese", "voices": ["ja-JP-NanamiNeural", "ja-JP-KeitaNeural"], "rate": 7.8},
    "zh": {"name": "Chinese (Mandarin)", "voices": ["zh-CN-XiaoxiaoNeural", "zh-CN-YunxiNeural"], "rate": 5.2},
    "ko": {"name": "Korean", "voices": ["ko-KR-SunHiNeural", "ko-KR-InJoonNeural"], "rate": 7.0},
    "it": {"name": "Italian", "voices": ["it-IT-ElsaNeural", "it-IT-DiegoNeural"], "rate": 7.0},
    "ar": {"name": "Arabic", "voices": ["ar-SA-ZariyahNeural", "ar-SA-HamedNeural"], "rate": 6.0},
    "ta": {"name": "Tamil", "voices": ["ta-IN-PallaviNeural", "ta-IN-ValluvarNeural"], "rate": 6.5},
    "bn": {"name": "Bengali", "voices": ["bn-IN-TanishaaNeural", "bn-IN-BashkarNeural"], "rate": 6.5},
}

# ElevenLabs premade voices (used when TTS_BACKEND=elevenlabs and no consented clone exists).
ELEVENLABS_STOCK = ["21m00Tcm4TlvDq8ikWAM", "pNInz6obpgDQGcFmaJgB", "EXAVITQu4vr4xnSDxMaL", "ErXwobaYiR6Kc79LeU4p"]


def lang_name(code: str) -> str:
    return LANGUAGES.get(code, {"name": code})["name"]


def stock_voice(lang: str, speaker_index: int, gender: str = "") -> str:
    voices = LANGUAGES.get(lang, LANGUAGES["en"])["voices"]
    if gender == "female":
        return voices[0]
    if gender == "male" and len(voices) > 1:
        return voices[1]
    return voices[speaker_index % len(voices)]


def count_syllables(text: str, lang: str = "en") -> int:
    """Rough syllable count; good enough for length targeting."""
    if lang in ("zh", "ja"):
        return max(1, len(re.sub(r"[\s.,!?;:、。，！？「」]", "", text)))
    words = re.findall(r"[^\W\d_]+", text, flags=re.UNICODE)
    total = 0
    for w in words:
        groups = re.findall(r"[aeiouyáéíóúàèìòùäëïöüâêîôûãõ]+", w.lower())
        n = len(groups)
        if w.lower().endswith("e") and n > 1 and lang == "en":
            n -= 1
        total += max(1, n)
    return max(1, total)


def target_syllables(slot_ms: int, lang: str) -> int:
    rate = LANGUAGES.get(lang, {"rate": 6.5})["rate"]
    return max(2, round(slot_ms / 1000 * rate * 0.95))
