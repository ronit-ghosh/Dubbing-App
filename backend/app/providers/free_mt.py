"""Free machine translation, no API keys.

mymemory : MyMemory public API (online). Anonymous quota is ~5,000 chars/day per IP; set
           MYMEMORY_EMAIL to your own address to raise it to ~50,000/day.
argos    : Argos Translate models (OpenNMT, ~100 MB per language) run offline with ctranslate2
           on CPU — unlimited, private, low memory. Downloaded on first use to DATA_DIR/argos.
free     : MyMemory first; any line it can't do (quota, error, long text) goes to Argos.

Glossary terms are swapped for opaque placeholders before translation and restored after,
so "AWS" can't come back transliterated as "एडब्ल्यूएस".
"""
import io
import json
import logging
import re
import threading
import time
import zipfile
from collections import OrderedDict
from pathlib import Path

import httpx

from ..config import get_settings

settings = get_settings()
log = logging.getLogger("dubber.free_mt")

ARGOS_INDEX = "https://raw.githubusercontent.com/argosopentech/argospm-index/main/index.json"
ARGOS_CODE = {"pt": "pb", "zh": "zh"}            # our code -> Argos package code
MYMEMORY_CODE = {"zh": "zh-CN", "pt": "pt-BR"}

_lock = threading.Lock()
_dl_locks: dict[str, threading.Lock] = {}
_models: "OrderedDict[str, tuple]" = OrderedDict()
_index: list | None = None
_mymemory_blocked_until = 0.0


# ------------------------------------------------------------------ placeholders
def protect(text: str, glossary) -> tuple[str, dict[str, str]]:
    """Replace glossary terms with tokens like ZXQ0QXZ. Returns (text, {token: final_text})."""
    mapping = {}
    for i, g in enumerate(glossary):
        final = g.term if (g.rule == "keep" or not g.value) else g.value
        pat = re.escape(g.term)
        if re.match(r"^[\w\s.-]+$", g.term, re.ASCII):
            pat = rf"(?<![A-Za-z0-9_]){pat}(?:s|es)?(?![A-Za-z0-9_])"  # "OKRs" counts as "OKR"
        token = f"ZXQ{i}QXZ"
        new = re.sub(pat, token, text, flags=re.IGNORECASE)
        if new != text:
            mapping[token] = final
            text = new
    return text, mapping


def restore(text: str, mapping: dict[str, str]) -> str:
    for token, final in mapping.items():
        text = re.sub(re.escape(token), final, text, flags=re.IGNORECASE)
    return text


# ------------------------------------------------------------------ MyMemory
class QuotaExceeded(RuntimeError):
    pass


def mymemory(text: str, src: str, tgt: str) -> str:
    global _mymemory_blocked_until
    if time.time() < _mymemory_blocked_until:
        raise QuotaExceeded("MyMemory quota used up for now")
    if len(text.encode("utf-8")) > 480:
        raise ValueError("too long for MyMemory")
    params = {"q": text, "langpair": f"{MYMEMORY_CODE.get(src, src)}|{MYMEMORY_CODE.get(tgt, tgt)}"}
    if settings.mymemory_email:
        params["de"] = settings.mymemory_email
    r = httpx.get("https://api.mymemory.translated.net/get", params=params, timeout=20)
    if r.status_code == 429:
        _mymemory_blocked_until = time.time() + 3600
        raise QuotaExceeded("MyMemory rate limit")
    r.raise_for_status()
    j = r.json()
    out = (j.get("responseData") or {}).get("translatedText") or ""
    if j.get("quotaFinished") or "MYMEMORY WARNING" in out.upper():
        _mymemory_blocked_until = time.time() + 3600
        raise QuotaExceeded("MyMemory daily quota finished")
    if j.get("responseStatus") not in (200, "200") or not out.strip():
        raise RuntimeError(f"MyMemory: {j.get('responseDetails') or 'empty result'}")
    return out.strip()


# ------------------------------------------------------------------ Argos (offline)
def _argos_dir() -> Path:
    d = settings.data_dir / "argos"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _package_url(src: str, tgt: str) -> str | None:
    global _index
    if _index is None:
        cache = _argos_dir() / "index.json"
        if cache.exists() and time.time() - cache.stat().st_mtime < 7 * 86400:
            _index = json.loads(cache.read_text(encoding="utf-8"))
        else:
            _index = httpx.get(ARGOS_INDEX, timeout=30, follow_redirects=True).json()
            cache.write_text(json.dumps(_index), encoding="utf-8")
    for p in _index:
        if p["from_code"] == src and p["to_code"] == tgt:
            return p["links"][0]
    return None


def argos_available(src: str, tgt: str) -> bool:
    s, t = ARGOS_CODE.get(src, src), ARGOS_CODE.get(tgt, tgt)
    try:
        if s == "en" or t == "en":
            return _package_url(s, t) is not None
        return _package_url(s, "en") is not None and _package_url("en", t) is not None
    except Exception:  # noqa: BLE001
        return False


def _model_path(src: str, tgt: str) -> Path:
    """Download + unpack an Argos package once; returns the folder holding model/ + sentencepiece.model."""
    key = f"{src}_{tgt}"
    dest = _argos_dir() / key
    with _lock:
        dl = _dl_locks.setdefault(key, threading.Lock())
    with dl:
        found = list(dest.glob("**/sentencepiece.model")) if dest.exists() else []
        if found:
            return found[0].parent
        url = _package_url(src, tgt)
        if not url:
            raise RuntimeError(f"No offline translation model for {src}->{tgt}")
        log.info("downloading Argos model %s (~100 MB, once)", key)
        data = httpx.get(url, timeout=600, follow_redirects=True).content
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            members = [m for m in z.namelist() if "/stanza/" not in m]  # sentence splitter not needed
            z.extractall(dest, members=members)
        return next(dest.glob("**/sentencepiece.model")).parent


def _translator(src: str, tgt: str):
    import ctranslate2
    import sentencepiece as spm
    key = f"{src}_{tgt}"
    with _lock:
        if key in _models:
            _models.move_to_end(key)
            return _models[key]
    path = _model_path(src, tgt)
    tr = ctranslate2.Translator(str(path / "model"), device="cpu", compute_type="int8",
                                inter_threads=1, intra_threads=settings.mt_threads)
    sp = spm.SentencePieceProcessor(model_file=str(path / "sentencepiece.model"))
    with _lock:
        _models[key] = (tr, sp, threading.Lock())
        while len(_models) > settings.max_loaded_mt_models:
            _models.popitem(last=False)
        return _models[key]


def _argos_pair(texts: list[str], src: str, tgt: str) -> list[str]:
    tr, sp, lock = _translator(src, tgt)
    toks = [sp.encode(t, out_type=str) for t in texts]
    with lock:
        res = tr.translate_batch(toks, beam_size=2, max_decoding_length=256, max_batch_size=16)
    return [sp.decode_pieces(r.hypotheses[0]).strip() for r in res]


def argos(texts: list[str], src: str, tgt: str) -> list[str]:
    s, t = ARGOS_CODE.get(src, src), ARGOS_CODE.get(tgt, tgt)
    if s == "en" or t == "en":
        return _argos_pair(texts, s, t)
    return _argos_pair(_argos_pair(texts, s, "en"), "en", t)  # pivot through English


# ------------------------------------------------------------------ NLLB-200 (offline, ~200 languages)
# Meta's NLLB-200 distilled 600M, converted to CTranslate2 int8 (scripts/setup_nllb.ps1).
# Licence CC-BY-NC-4.0: non-commercial use only. Used for languages Argos has no model for.
NLLB_CODE = {
    "en": "eng_Latn", "hi": "hin_Deva", "es": "spa_Latn", "fr": "fra_Latn", "de": "deu_Latn",
    "pt": "por_Latn", "ja": "jpn_Jpan", "zh": "zho_Hans", "ko": "kor_Hang", "it": "ita_Latn",
    "ar": "arb_Arab", "ta": "tam_Taml", "bn": "ben_Beng",
}


def nllb_dir() -> Path:
    return settings.data_dir / "nllb"


def nllb_available(src: str, tgt: str) -> bool:
    return src in NLLB_CODE and tgt in NLLB_CODE and (nllb_dir() / "model.bin").exists()


def nllb(texts: list[str], src: str, tgt: str) -> list[str]:
    import ctranslate2
    import sentencepiece as spm
    with _lock:
        entry = _models.get("nllb")
        if entry:
            _models.move_to_end("nllb")
    if not entry:
        d = nllb_dir()
        tr = ctranslate2.Translator(str(d), device="cpu", compute_type="int8",
                                    inter_threads=1, intra_threads=settings.mt_threads)
        sp = spm.SentencePieceProcessor(model_file=str(d / "sentencepiece.bpe.model"))
        entry = (tr, sp, threading.Lock())
        with _lock:
            _models["nllb"] = entry
            while len(_models) > settings.max_loaded_mt_models:
                _models.popitem(last=False)
    tr, sp, lock = entry
    s, t = NLLB_CODE[src], NLLB_CODE[tgt]
    toks = [[s] + sp.encode(x, out_type=str) + ["</s>"] for x in texts]
    with lock:
        res = tr.translate_batch(toks, target_prefix=[[t]] * len(toks), beam_size=2,
                                 max_decoding_length=256, max_batch_size=8)
    out = []
    for r in res:
        hyp = [p for p in r.hypotheses[0] if p != t]  # drop the forced language token
        out.append(sp.decode_pieces(hyp).strip())
    return out


def offline_engine(src: str, tgt: str) -> str | None:
    """Small Argos models where they exist (less RAM), NLLB for everything else."""
    if argos_available(src, tgt):
        return "argos"
    if nllb_available(src, tgt):
        return "nllb"
    return None


# ------------------------------------------------------------------ front door
class FreeTranslator:
    def __init__(self, mode: str, src: str, tgt: str, glossary):
        self.mode, self.src, self.tgt, self.glossary = mode, src, tgt, glossary
        self.engines_used: set[str] = set()
        self.chars = 0

    @property
    def name(self) -> str:
        used = "+".join(sorted(self.engines_used)) or self.mode
        return f"free:{used}"

    def translate(self, texts: list[str]) -> list[str]:
        """Offline-first by default: Argos handles every language it has a model for (unlimited),
        so MyMemory's small free daily quota is kept for languages with no offline model (e.g. Tamil).
        FREE_MT_PREFER=online flips the order (MyMemory reads a bit better while the quota lasts)."""
        protected = [protect(t, self.glossary) for t in texts]
        out: list[str | None] = [None] * len(texts)
        self.chars += sum(len(t) for t in texts)
        self._engine = offline_engine(self.src, self.tgt) if self.mode in ("free", "argos") else None
        offline_ok = self._engine is not None
        online_first = self.mode == "mymemory" or (self.mode == "free" and settings.free_mt_prefer == "online")

        if offline_ok and not online_first:
            self._argos_fill(protected, out, list(range(len(texts))))
        if self.mode in ("free", "mymemory"):
            self._mymemory_fill(protected, out, must_finish=not offline_ok)
        todo = [i for i, o in enumerate(out) if o is None]
        if todo:
            if not offline_ok:
                raise RuntimeError(self._no_route_message())
            self._argos_fill(protected, out, todo)
        return [restore(o or "", m) for o, (_, m) in zip(out, protected)]

    def _argos_fill(self, protected, out, idx):
        fn = nllb if self._engine == "nllb" else argos
        res = fn([protected[i][0] for i in idx], self.src, self.tgt)
        self.engines_used.add(self._engine)
        for i, r in zip(idx, res):
            out[i] = r

    def _mymemory_fill(self, protected, out, must_finish: bool):
        for i, (pt, _) in enumerate(protected):
            if out[i] is not None:
                continue
            try:
                out[i] = mymemory(pt, self.src, self.tgt)
                self.engines_used.add("mymemory")
            except QuotaExceeded:
                if must_finish:
                    raise RuntimeError(self._no_route_message()) from None
                log.info("MyMemory quota reached; using offline Argos for the rest")
                return
            except ValueError:  # line too long for MyMemory: leave it for Argos
                continue
            except Exception as e:  # noqa: BLE001
                if must_finish:
                    raise RuntimeError(f"Online translation failed: {e}") from e
                return

    def _no_route_message(self) -> str:
        from ..languages import lang_name
        name = lang_name(self.tgt)
        return (f"{name} has no offline translation model (run scripts/setup_nllb.ps1 to add one), and the free online translator (MyMemory) has used "
                f"its daily limit. It resets within 24 hours, so press Retry then. To raise the limit about 10x, "
                f"set MYMEMORY_EMAIL=<your email> in backend/.env and restart the backend.")
