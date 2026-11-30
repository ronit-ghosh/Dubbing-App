"""Length-targeted, glossary-aware translation.

claude      : Claude API (MVP choice). Structured JSON output, glossary + context in the prompt.
selfhosted  : any OpenAI-style chat endpoint you host (vLLM, TGI...) for confidential videos.
free        : no-key machine translation (MyMemory online, Argos offline) — see free_mt.py.
              Can't reword lines to fit timing, so timing relies on the 1.15x speed-up.
argos       : offline only (also used for confidential videos when no self-hosted LLM is set).
passthrough : copies the source text (tests only).
"""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

import httpx

from ..config import get_settings
from ..languages import lang_name

settings = get_settings()


@dataclass
class GlossaryEntry:
    term: str
    rule: str              # keep | translate
    value: str = ""        # target-language value when rule == translate
    pronunciation: str = ""


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0

    def add(self, other: "Usage"):
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cost_usd += other.cost_usd


def _claude_available() -> bool:
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    # `ant auth login` profile on disk
    return (Path.home() / ".config" / "anthropic").exists()


def choose_backend(confidential: bool) -> str:
    b = settings.translation_backend
    if confidential:
        if settings.selfhosted_llm_url:
            return "selfhosted"
        return "argos"  # offline models: nothing leaves the machine
    if b != "auto":
        return b
    if _claude_available():
        return "claude"
    if settings.selfhosted_llm_url:
        return "selfhosted"
    return "free"


SYSTEM_PROMPT = """You translate internal company videos (training, all-hands, product demos) for dubbing.
Each line you write will be spoken by a text-to-speech voice inside a fixed time slot, so:
- Keep the meaning, tone and register of the speaker; natural spoken language, not written prose.
- Aim for about the requested number of syllables (target_syllables) so the dub fits its slot.
  Shorter is better than longer; drop filler words rather than run long.
- Follow the glossary exactly: terms marked KEEP stay verbatim (same spelling and casing);
  terms with a fixed translation use exactly that translation.
- Use the surrounding lines only as context; translate only the lines you are asked for.
- Write numbers the way a speaker would say them in the target language.
- Return every requested id exactly once."""


def glossary_block(glossary: list[GlossaryEntry]) -> str:
    if not glossary:
        return "Glossary: (empty)"
    lines = []
    for g in glossary:
        if g.rule == "keep" or not g.value:
            lines.append(f'- KEEP "{g.term}" untranslated')
        else:
            lines.append(f'- "{g.term}" -> "{g.value}"')
    return "Glossary:\n" + "\n".join(lines)


SCHEMA = {
    "type": "object",
    "properties": {
        "translations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["translations"],
    "additionalProperties": False,
}


class Translator:
    def __init__(self, backend: str, src_lang: str, tgt_lang: str, glossary: list[GlossaryEntry]):
        self.backend = backend
        self.src, self.tgt = src_lang, tgt_lang
        self.glossary = glossary
        self.usage = Usage()
        self._client = None
        self._free = None
        if backend == "claude":
            import anthropic
            self._client = anthropic.Anthropic()
        elif backend in ("free", "mymemory", "argos"):
            from .free_mt import FreeTranslator
            self._free = FreeTranslator(backend, src_lang, tgt_lang, glossary)

    @property
    def can_reword(self) -> bool:
        """LLM backends can shorten a line to fit timing or repair a glossary miss."""
        return self.backend in ("claude", "selfhosted")

    @property
    def name(self) -> str:
        if self._free:
            return self._free.name
        return {"claude": f"claude:{settings.anthropic_model}", "selfhosted": f"selfhosted:{settings.selfhosted_llm_model}",
                "passthrough": "passthrough (no translation)"}[self.backend]

    # ---------------------------------------------------------------- public
    def translate_batch(self, items: list[dict], before: list[str], after: list[str]) -> dict[int, str]:
        """items: [{id, speaker, text, target_syllables}] -> {id: translation}"""
        if self.backend == "passthrough":
            return {it["id"]: it["text"] for it in items}
        if self._free:
            return dict(zip([it["id"] for it in items], self._free.translate([it["text"] for it in items])))
        user = (
            f"Translate from {lang_name(self.src)} to {lang_name(self.tgt)}.\n\n"
            f"Context before (do not translate):\n{json.dumps(before, ensure_ascii=False)}\n\n"
            f"Lines to translate:\n{json.dumps(items, ensure_ascii=False, indent=1)}\n\n"
            f"Context after (do not translate):\n{json.dumps(after, ensure_ascii=False)}"
        )
        data = self._ask(user)
        out = {int(t["id"]): t["text"].strip() for t in data.get("translations", [])}
        missing = [it["id"] for it in items if it["id"] not in out]
        if missing:
            raise RuntimeError(f"translator skipped ids {missing}")
        return out

    def revise(self, source: str, current: str, instruction: str, target_syllables: int) -> str:
        """Re-word one line (shorter to fit timing, or to fix a glossary miss)."""
        if not self.can_reword:
            return current
        user = (
            f"Source ({lang_name(self.src)}): {source}\n"
            f"Current {lang_name(self.tgt)} translation: {current}\n\n"
            f"Task: {instruction} Target about {target_syllables} syllables.\n"
            "Return it as the only item with id 0."
        )
        data = self._ask(user)
        items = data.get("translations", [])
        return items[0]["text"].strip() if items else current

    # --------------------------------------------------------------- backends
    def _ask(self, user: str) -> dict:
        if self.backend == "claude":
            return self._ask_claude(user)
        return self._ask_selfhosted(user)

    def _ask_claude(self, user: str) -> dict:
        # Opus 5.5 runs adaptive thinking by default; effort is the depth control.
        # Server-side fallbacks re-run the request on another model if this one declines.
        resp = self._client.beta.messages.create(
            model=settings.anthropic_model,
            max_tokens=16000,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            system=[{"type": "text", "text": SYSTEM_PROMPT + "\n\n" + glossary_block(self.glossary),
                     "cache_control": {"type": "ephemeral"}}],
            messages=[{"role": "user", "content": user}],
            output_config={"effort": settings.translation_effort,
                           "format": {"type": "json_schema", "schema": SCHEMA}},
        )
        u = resp.usage
        self.usage.add(Usage(u.input_tokens, u.output_tokens,
                             (u.input_tokens * settings.price_claude_input_per_mtok
                              + u.output_tokens * settings.price_claude_output_per_mtok) / 1e6))
        if resp.stop_reason == "refusal":
            raise RuntimeError("translation request was declined by the model")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("translation output hit max_tokens; reduce batch size")
        text = "".join(b.text for b in resp.content if b.type == "text")
        return json.loads(text)

    def _ask_selfhosted(self, user: str) -> dict:
        body = {
            "model": settings.selfhosted_llm_model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT + "\n\n" + glossary_block(self.glossary)
                 + '\n\nReply with JSON only: {"translations": [{"id": <int>, "text": "<string>"}]}'},
                {"role": "user", "content": user},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        r = httpx.post(settings.selfhosted_llm_url, json=body, timeout=300)
        r.raise_for_status()
        j = r.json()
        usage = j.get("usage", {})
        self.usage.add(Usage(usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0), 0.0))
        content = j["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", content, re.S)
        return json.loads(m.group(0) if m else content)


# ------------------------------------------------------------------- glossary
def _contains(haystack: str, needle: str) -> bool:
    if not needle:
        return True
    if re.match(r"^[\w\s.-]+$", needle, re.ASCII):  # whole word, plural allowed ("OKRs")
        return re.search(rf"(?<![A-Za-z0-9_]){re.escape(needle)}(?:s|es)?(?![A-Za-z0-9_])", haystack, re.IGNORECASE) is not None
    return needle.lower() in haystack.lower()


def glossary_check(source: str, translation: str, glossary: list[GlossaryEntry]) -> tuple[int, list[str]]:
    """Returns (number of glossary terms that apply to this line, list of problems)."""
    applicable, issues = 0, []
    for g in glossary:
        if not _contains(source, g.term):
            continue
        applicable += 1
        expected = g.term if (g.rule == "keep" or not g.value) else g.value
        if not _contains(translation, expected):
            issues.append(f'"{g.term}" should appear as "{expected}"')
    return applicable, issues


def apply_pronunciations(text: str, glossary: list[GlossaryEntry]) -> str:
    """TTS sees the pronunciation hint instead of the spelling (fixes mispronounced names)."""
    for g in glossary:
        if g.pronunciation:
            target = g.term if (g.rule == "keep" or not g.value) else g.value
            pat = re.escape(target)
            if re.match(r"^[\w\s.-]+$", target, re.ASCII):
                pat = rf"(?<![A-Za-z0-9_]){pat}(?![A-Za-z0-9_])"
            text = re.sub(pat, g.pronunciation, text, flags=re.IGNORECASE)
    return text
