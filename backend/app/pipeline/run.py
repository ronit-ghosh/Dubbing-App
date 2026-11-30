"""The dubbing pipeline.

run_video : prepare the video once (extract audio, separate, transcribe, segment), then dub every
            queued language in parallel: translate -> generate voice -> fit timing -> mix + subtitles.
"""
import hashlib
import logging
import shutil
import threading
import uuid
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from sqlalchemy import select, update

from ..config import get_settings
from ..db import session_scope
from ..languages import count_syllables, target_syllables
from ..models import Job, Segment, Speaker, Translation, Video, now
from ..providers import diarize as diarize_p
from ..providers import separate as separate_p
from ..providers import transcribe as transcribe_p
from ..providers import translate as translate_p
from ..providers import tts as tts_p
from ..storage import storage
from . import media, subtitles
from .segmenter import build_segments

settings = get_settings()
log = logging.getLogger("dubber.pipeline")

BATCH = 20
CONTEXT_LINES = 3
MIX_WINDOW_S = 30
_video_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)


def workdir(*parts) -> Path:
    p = settings.data_dir / "work" / Path(*map(str, parts))
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------- status
def _update_video(video_id: int, **kw):
    with session_scope() as db:
        v = db.get(Video, video_id)
        if v is None:  # deleted while running
            return
        for k, val in kw.items():
            setattr(v, k, val)


def _update_job(job_id: int, **kw):
    with session_scope() as db:
        j = db.get(Job, job_id)
        if j is None:  # deleted while running
            return
        for k, val in kw.items():
            setattr(j, k, val)


def _prep_stage(video_id: int, stage: str, pct: float):
    with session_scope() as db:
        v = db.get(Video, video_id)
        v.stage = stage
        for j in v.jobs:
            if j.status in ("queued", "running") and j.stage in PREP_STAGES:
                j.status, j.stage, j.progress_pct = "running", stage, pct
                j.started_at = j.started_at or now()


# ------------------------------------------------------------------ orchestration
def run_video(video_id: int):
    try:
        prepare_video(video_id)
    except Exception as e:  # noqa: BLE001
        log.exception("prepare failed")
        with session_scope() as db:
            v = db.get(Video, video_id)
            v.status, v.error = "failed", str(e)
            for j in v.jobs:
                if j.status in ("queued", "running"):
                    j.status, j.stage, j.error, j.finished_at = "failed", "failed", str(e), now()
        return
    with session_scope() as db:
        job_ids = [j.id for j in db.scalars(select(Job).where(Job.video_id == video_id,
                                                              Job.status.in_(["queued", "running"])))]
    if not job_ids:
        return
    with ThreadPoolExecutor(max_workers=max(1, min(settings.parallel_languages, len(job_ids)))) as pool:
        list(pool.map(_safe_dub, job_ids))


PREP_STAGES = ("queued", "ingest", "separate", "transcribe", "diarize")


def _claim(job_id: int) -> bool:
    """Atomically take a job out of the waiting state. Adding a language starts another
    run_video for the same video; without this, both runs would dub the same job at once."""
    with session_scope() as db:
        res = db.execute(update(Job)
                         .where(Job.id == job_id, Job.status.in_(["queued", "running"]), Job.stage.in_(PREP_STAGES))
                         .values(status="running", stage="translate", progress_pct=30))
        return res.rowcount == 1


def _safe_dub(job_id: int):
    if not _claim(job_id):
        return  # another worker already has it
    try:
        dub_job(job_id)
    except Exception as e:  # noqa: BLE001
        log.exception("dub job %s failed", job_id)
        _update_job(job_id, status="failed", stage="failed", error=str(e), finished_at=now())


# ------------------------------------------------------------------ prepare
def prepare_video(video_id: int):
    with _video_locks[video_id]:
        with session_scope() as db:
            v = db.get(Video, video_id)
            if v.status == "ready":
                return
            v.status, v.error = "preparing", ""
            src_key, src_lang = v.s3_key, v.source_lang
        wd = workdir(f"video_{video_id}")

        # 1. Extract audio
        _prep_stage(video_id, "ingest", 3)
        src = storage.local_path(src_key)
        if not media.has_audio(src):
            raise RuntimeError("This video has no audio track.")
        duration = media.duration_s(src)
        if settings.max_duration_s and duration > settings.max_duration_s:
            raise RuntimeError(f"This server accepts videos up to {settings.max_duration_s / 60:g} minutes "
                               f"(this one is {duration / 60:.1f}).")
        a16, a44 = wd / "audio16.wav", wd / "audio44.wav"
        media.extract_audio(src, a16, 16000, 1)
        media.extract_audio(src, a44, media.MIX_SR, 2)
        audio_key = storage.put_file(f"videos/{video_id}/audio16.wav", a16)
        mix_key = storage.put_file(f"videos/{video_id}/audio44.wav", a44)
        _update_video(video_id, duration_s=duration, audio_key=audio_key, mix_audio_key=mix_key)

        # 2. Separate voice from background music (optional; needs Demucs)
        _prep_stage(video_id, "separate", 8)
        sep = separate_p.separate(a44, wd / "stems")
        asr_input = a16
        if sep:
            vocals, bg = sep
            vocals_key = storage.put_file(f"videos/{video_id}/vocals.wav", vocals)
            bg_key = storage.put_file(f"videos/{video_id}/background.wav", bg)
            asr_input = wd / "vocals16.wav"
            media.extract_audio(vocals, asr_input, 16000, 1)
            _update_video(video_id, vocals_key=vocals_key, background_key=bg_key)

        # 3. Transcribe (+ optional speaker labels), then cut into dubbing segments
        _prep_stage(video_id, "transcribe", 12)
        tr = transcribe_p.transcribe(asr_input, None if src_lang in ("", "auto") else src_lang, False)
        _prep_stage(video_id, "diarize", 25)
        turns = diarize_p.diarize(a16)
        dub_segs = build_segments(tr.segments, turns, settings.max_segment_s)
        if not dub_segs:
            raise RuntimeError("No speech was found in this video.")

        with session_scope() as db:
            v = db.get(Video, video_id)
            for old in list(v.segments) + list(v.speakers):
                db.delete(old)
            db.flush()
            for i, s in enumerate(dub_segs):
                db.add(Segment(video_id=video_id, idx=i, speaker=s.speaker, start_ms=int(s.start * 1000),
                               end_ms=int(s.end * 1000), source_text=s.text))
            for label in sorted({s.speaker for s in dub_segs}):
                db.add(Speaker(video_id=video_id, label=label))
            if src_lang in ("", "auto"):
                v.source_lang = tr.language or "en"
            v.transcriber = tr.provider
            v.status, v.stage, v.prepared_at = "ready", "ready", now()
        shutil.rmtree(wd, ignore_errors=True)  # everything needed later is in storage now


# ------------------------------------------------------------------ context
class JobContext:
    """Everything a job needs that doesn't change line to line."""

    def __init__(self, job_id: int):
        with session_scope() as db:
            job = db.get(Job, job_id)
            v = job.video
            self.job_id, self.video_id, self.lang = job.id, v.id, job.target_lang
            self.src_lang = v.source_lang
            self.duration_ms = int(v.duration_s * 1000)
            self.segments = [(s.id, s.idx, s.speaker, s.start_ms, s.end_ms, s.source_text) for s in v.segments]
            self.tts_backend = tts_p.choose_backend(False)
            self.voices = {sp.label: tts_p.pick_voice(self.tts_backend, self.lang, i, sp.gender, "", None)
                           for i, sp in enumerate(sorted(v.speakers, key=lambda s: s.label))}
        self.translator = translate_p.Translator(translate_p.choose_backend(False), self.src_lang, self.lang, [])
        segs = sorted(self.segments, key=lambda s: s[3])
        self.next_start = {a[0]: (b[3] if b else self.duration_ms) for a, b in zip(segs, segs[1:] + [None])}

    def voice_for(self, speaker: str) -> str:
        return self.voices.get(speaker) or tts_p.pick_voice(self.tts_backend, self.lang, 0, "", "", None)


# ------------------------------------------------------------------ steps
def _translate_all(ctx: JobContext, job_id: int) -> dict[int, str]:
    segs, out = ctx.segments, {}
    for b in range(0, len(segs), BATCH):
        chunk = segs[b:b + BATCH]
        items = [{"id": s[0], "speaker": s[2], "text": s[5],
                  "target_syllables": target_syllables(s[4] - s[3], ctx.lang)} for s in chunk]
        before = [s[5] for s in segs[max(0, b - CONTEXT_LINES):b]]
        after = [s[5] for s in segs[b + BATCH:b + BATCH + CONTEXT_LINES]]
        out.update(ctx.translator.translate_batch(items, before, after))
        _update_job(job_id, progress_pct=round(32 + 18 * min(1, (b + BATCH) / len(segs)), 1))
    return out


_clip_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)


def _tmp(suffix: str) -> Path:
    """Unique scratch file, so parallel workers never share (or delete) each other's temp files."""
    return workdir("tts_tmp") / f"{uuid.uuid4().hex}{suffix}"


def _tts_clip(ctx: JobContext, text: str, voice: str) -> tuple[Path, str]:
    """TTS with a cache keyed by hash(provider + voice + text). Returns trimmed wav + hash.
    A per-clip lock makes identical lines (or two jobs) wait for one synthesis instead of racing."""
    h = hashlib.sha256(f"{ctx.tts_backend}|{voice}|{text}".encode()).hexdigest()
    key = f"tts/{h[:2]}/{h}.wav"
    with _clip_locks[key]:
        if storage.exists(key):
            return storage.local_path(key), h
        raw, trimmed = _tmp(".mp3"), _tmp(".wav")
        try:
            tts_p.synthesize(ctx.tts_backend, text, voice, ctx.lang, raw)
            media.trim_silence(raw, trimmed)
            if media.audio_ms(trimmed) < 50:  # trimming ate everything (very quiet TTS) -> keep raw
                media.extract_audio(raw, trimmed, media.MIX_SR, 1)
            storage.put_file(key, trimmed)
        finally:
            raw.unlink(missing_ok=True)
            trimmed.unlink(missing_ok=True)
    return storage.local_path(key), h


def render_line(ctx: JobContext, seg_id: int, start_ms: int, end_ms: int, src_text: str, speaker: str,
                text: str) -> dict:
    """Voice one line, then fit it to its time slot: reword (LLM only) -> speed up -> overflow."""
    voice = ctx.voice_for(speaker)
    slot = max(300, end_ms - start_ms)
    limit = slot * (1 + settings.fit_tolerance)
    available = max(slot, ctx.next_start[seg_id] - start_ms - 80)
    clip, h = _tts_clip(ctx, text, voice)
    dur = media.audio_ms(clip)
    status = "fit"

    if dur > limit and ctx.translator.can_reword:
        goal = max(2, int(count_syllables(text, ctx.lang) * slot / dur * 0.92))
        shorter = ctx.translator.revise(src_text, text, "Say the same thing more briefly so it fits the time slot.", goal)
        if shorter and shorter != text:
            clip2, h2 = _tts_clip(ctx, shorter, voice)
            d2 = media.audio_ms(clip2)
            if d2 < dur:
                text, clip, h, dur, status = shorter, clip2, h2, d2, "reworded"

    speed, audio_key, raw_dur = 1.0, f"tts/{h[:2]}/{h}.wav", dur
    if dur > limit:
        speed = round(min(raw_dur / slot, settings.max_speedup), 3)
        # Without an LLM to shorten the line, prefer a faster voice over talking across the next line.
        if raw_dur / speed > available and not ctx.translator.can_reword:
            speed = round(max(speed, min(raw_dur / available, settings.max_speedup_no_llm)), 3)
        audio_key = f"tts/{h[:2]}/{h}_x{speed:.3f}.wav"
        with _clip_locks[audio_key]:
            if not storage.exists(audio_key):
                tmp = _tmp(".wav")
                try:
                    media.speed_up(clip, tmp, speed)
                    storage.put_file(audio_key, tmp)
                finally:
                    tmp.unlink(missing_ok=True)
        dur = media.audio_ms(storage.local_path(audio_key))
        status = "sped_up" if status == "fit" else status
    if dur > limit:
        status = "overflow" if dur <= available else "over_slot"

    return {"text": text, "audio_s3_key": audio_key, "audio_hash": h, "audio_ms": dur, "speed": speed,
            "place_ms": start_ms, "fit_status": status, "voice": voice}


def _stream_mix(out_wav: Path, n: int, bg_path: Path | None, clips: list[tuple[int, Path]]):
    """Mix dub clips over the background in 30 s windows, so memory stays flat for any video length.
    Speech gets one global gain (~-20 dBFS RMS); the background is ducked under speech with 150 ms ramps."""
    sr = media.MIX_SR
    spans, sq, cnt = [], 0.0, 0
    for place_ms, path in clips:
        a = media.read_wav_mono(path)
        i = int(place_ms * sr / 1000)
        spans.append((i, i + len(a), path))
        sq += float(np.dot(a, a))
        cnt += len(a)
    speech_gain = min(8.0, 0.1 / (np.sqrt(sq / cnt) or 1e-6)) if cnt else 1.0
    spans.sort()

    ramp, win = int(0.15 * sr), MIX_WINDOW_S * sr
    bg_proc = media.popen_decode(bg_path, sr, 2) if bg_path else None
    try:
        with media.WavWriter(out_wav, sr, 2) as w:
            first = 0
            for w0 in range(0, n, win):
                w1 = min(n, w0 + win)
                size = w1 - w0
                bg = np.zeros((size, 2), np.float32)
                if bg_proc:
                    got = np.frombuffer(bg_proc.stdout.read(size * 8), np.float32).reshape(-1, 2)
                    bg[: len(got)] = got
                dub = np.zeros(size, np.float32)
                active = np.zeros(size + 2 * ramp, np.float32)
                while first < len(spans) and spans[first][1] < w0 - ramp:
                    first += 1
                for s, e, path in spans[first:]:
                    if s >= w1 + ramp:
                        break
                    a0, a1 = max(s, w0 - ramp), min(e, w1 + ramp)
                    if a1 > a0:
                        active[a0 - (w0 - ramp):a1 - (w0 - ramp)] = 1.0
                    d0, d1 = max(s, w0), min(e, w1)
                    if d1 > d0:
                        dub[d0 - w0:d1 - w0] += media.read_wav_mono(path)[d0 - s:d1 - s] * speech_gain
                c = np.concatenate(([0.0], np.cumsum(active, dtype=np.float64)))
                idx = np.arange(ramp, ramp + size)
                lo, hi = np.maximum(idx - ramp // 2, 0), np.minimum(idx + ramp // 2, len(active))
                env = np.clip(((c[hi] - c[lo]) / ramp).astype(np.float32) * 1.5, 0, 1)
                w.write(np.clip(bg * (0.85 * (1.0 - 0.45 * env))[:, None] + dub[:, None], -0.99, 0.99))
    finally:
        if bg_proc:
            bg_proc.stdout.close()
            bg_proc.wait()


def mix_job(job_id: int):
    with session_scope() as db:
        job = db.get(Job, job_id)
        v = job.video
        lang, video_key, bg_key, dur_s = job.target_lang, v.s3_key, v.background_key, v.duration_s
        lines = sorted(((t.place_ms, t.audio_s3_key, s.start_ms, s.end_ms, t.text)
                        for t in job.translations for s in [t.segment] if t.audio_s3_key), key=lambda x: x[2])
    wd = workdir(f"job_{job_id}")
    wav = wd / "mix.wav"
    bg_path = storage.local_path(bg_key) if bg_key and storage.exists(bg_key) else None
    _stream_mix(wav, int(dur_s * media.MIX_SR) + media.MIX_SR, bg_path,
                [(p, storage.local_path(k)) for p, k, _, _, _ in lines])
    src = storage.local_path(video_key)
    updates = {}
    m4a = wd / f"dub_{lang}.m4a"
    media.to_m4a(wav, m4a)
    updates["output_audio_key"] = storage.put_file(f"jobs/{job_id}/dub_{lang}.m4a", m4a)
    m4a.unlink(missing_ok=True)
    if media.has_video(src):
        mp4 = wd / f"dub_{lang}.mp4"
        media.mux(src, wav, mp4)
        updates["output_video_key"] = storage.put_file(f"jobs/{job_id}/dub_{lang}.mp4", mp4)
        mp4.unlink(missing_ok=True)
    cues = [(s, e, t) for _, _, s, e, t in lines]
    updates["srt_key"] = storage.put_bytes(f"jobs/{job_id}/subs_{lang}.srt", subtitles.to_srt(cues).encode("utf-8"))
    updates["vtt_key"] = storage.put_bytes(f"jobs/{job_id}/subs_{lang}.vtt", subtitles.to_vtt(cues).encode("utf-8"))
    _update_job(job_id, **updates)
    wav.unlink(missing_ok=True)


def dub_job(job_id: int):
    _update_job(job_id, status="running", stage="translate", progress_pct=30, error="")
    ctx = JobContext(job_id)
    _update_job(job_id, tts_provider=ctx.tts_backend)

    translated = _translate_all(ctx, job_id)
    with session_scope() as db:
        job = db.get(Job, job_id)
        for t in list(job.translations):
            db.delete(t)
        db.flush()
        for sid, text in translated.items():
            db.add(Translation(segment_id=sid, job_id=job_id, lang=ctx.lang, text=text))
        job.translator = ctx.translator.name
        job.stage, job.progress_pct = "voice", 52

    with session_scope() as db:
        work = [(t.id, t.segment_id, t.segment.start_ms, t.segment.end_ms, t.segment.source_text,
                 t.segment.speaker, t.text) for t in db.get(Job, job_id).translations]
    results, done = {}, 0
    with ThreadPoolExecutor(max_workers=settings.parallel_segments) as pool:
        for tid, res in pool.map(lambda w: (w[0], render_line(ctx, *w[1:])), work):
            results[tid] = res
            done += 1
            if done % 3 == 0 or done == len(work):
                _update_job(job_id, progress_pct=round(52 + 33 * done / len(work), 1))
    with session_scope() as db:
        for tid, res in results.items():
            t = db.get(Translation, tid)
            for k, val in res.items():
                setattr(t, k, val)

    _update_job(job_id, stage="mix", progress_pct=88)
    mix_job(job_id)
    with session_scope() as db:
        job = db.get(Job, job_id)
        trs = job.translations
        ok = [t for t in trs if t.audio_ms <= (t.segment.end_ms - t.segment.start_ms) * (1 + settings.fit_tolerance)]
        job.timing_fit_pct = round(100 * len(ok) / max(1, len(trs)), 1)
        job.status, job.stage, job.progress_pct, job.finished_at, job.error = "done", "done", 100, now(), ""
