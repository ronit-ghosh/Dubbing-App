"""FastAPI app: upload a video, pick languages, get dubbed versions + subtitles."""
import logging
import mimetypes
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import unquote

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from . import tasks
from .config import get_settings
from .db import SessionLocal, get_db, init_db
from .languages import LANGUAGES, lang_name
from .models import Job, Video, now
from .storage import storage, verify_token

settings = get_settings()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx2").setLevel(logging.WARNING)
logging.getLogger("httpx").setLevel(logging.WARNING)

ALLOWED_EXT = {".mp4", ".mov", ".m4v"}


def startup():
    init_db()
    if settings.queue_backend == "thread":
        # in-process queue: anything left 'running' was interrupted by a restart
        with SessionLocal() as db:
            for j in db.scalars(select(Job).where(Job.status.in_(["queued", "running"]))):
                j.status, j.stage, j.error = "failed", "failed", "Interrupted by a server restart. Press Retry."
            for v in db.scalars(select(Video).where(Video.status == "preparing")):
                v.status = "uploaded"
            db.commit()


@asynccontextmanager
async def lifespan(_app):
    startup()
    yield


app = FastAPI(title="Video Dubber", version="0.2.0", lifespan=lifespan)
# No cookies or auth headers are used, so a public deployment can safely allow any origin ("*").
app.add_middleware(CORSMiddleware, allow_origins=[o.strip() for o in settings.frontend_origins.split(",")],
                   allow_methods=["*"], allow_headers=["*"])


# ====================================================================== helpers
def _video_or_404(db: Session, video_id: int) -> Video:
    v = db.get(Video, video_id)
    if not v:
        raise HTTPException(404, "Video not found")
    return v


def _url(key: str, name: str | None = None) -> str | None:
    return storage.url(key, download_name=name) if key else None


def job_out(j: Job) -> dict:
    slug = re.sub(r"[^\w-]+", "_", j.video.title)[:40] or "video"
    elapsed = (j.finished_at - j.created_at).total_seconds() if j.finished_at and j.created_at else None
    return {
        "id": j.id, "video_id": j.video_id, "target_lang": j.target_lang, "lang_name": lang_name(j.target_lang),
        "status": j.status, "stage": j.stage, "progress_pct": j.progress_pct, "error": j.error,
        "translator": j.translator, "tts_provider": j.tts_provider, "timing_fit_pct": j.timing_fit_pct,
        "processing_s": elapsed,
        "video_url": _url(j.output_video_key), "vtt_url": _url(j.vtt_key),
        "download_video_url": _url(j.output_video_key, f"{slug}_{j.target_lang}.mp4"),
        "download_audio_url": _url(j.output_audio_key, f"{slug}_{j.target_lang}.m4a"),
        "srt_url": _url(j.srt_key, f"{slug}_{j.target_lang}.srt"),
    }


def video_out(v: Video, detail: bool = False) -> dict:
    d = {
        "id": v.id, "title": v.title, "status": v.status, "stage": v.stage, "error": v.error,
        "duration_s": v.duration_s, "source_lang": v.source_lang, "source_lang_name": lang_name(v.source_lang),
        "created_at": v.created_at, "size_bytes": v.size_bytes,
        "jobs": [{"id": j.id, "target_lang": j.target_lang, "lang_name": lang_name(j.target_lang),
                  "status": j.status, "stage": j.stage, "progress_pct": j.progress_pct}
                 for j in sorted(v.jobs, key=lambda j: j.id)],
    }
    if detail:
        d["original_url"] = _url(v.s3_key) if v.status != "uploading" else None
        d["jobs"] = [job_out(j) for j in sorted(v.jobs, key=lambda j: j.id)]
    return d


# ====================================================================== meta
@app.get("/health")
def health():
    return {"ok": True}


@app.get("/config")
def config():
    return {"languages": [{"code": c, "name": l["name"]} for c, l in LANGUAGES.items()],
            "max_upload_bytes": settings.max_upload_bytes, "max_duration_s": settings.max_duration_s}


# ====================================================================== upload
class VideoIn(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    filename: str
    size_bytes: int
    source_lang: str = "en"


@app.post("/videos")
def create_video(body: VideoIn, db: Session = Depends(get_db)):
    ext = Path(body.filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, "Please choose an MP4 or MOV file.")
    if body.size_bytes > settings.max_upload_bytes:
        raise HTTPException(400, f"File too large (max {settings.max_upload_bytes // 1024**3} GB).")
    v = Video(title=body.title, original_filename=body.filename, s3_key="", size_bytes=body.size_bytes,
              source_lang=body.source_lang)
    db.add(v)
    db.flush()
    v.s3_key = f"videos/{v.id}/source{ext}"
    db.commit()
    return {"video": video_out(v), "upload": storage.upload_url(v.s3_key)}


@app.put("/uploads/{key:path}")
async def upload_blob(key: str, request: Request, exp: int = Query(...), sig: str = Query(...)):
    """Local stand-in for an S3 pre-signed PUT URL."""
    key = unquote(key)
    if not verify_token("put", key, exp, sig):
        raise HTTPException(403, "Upload link expired or invalid.")
    dst = storage.path(key)
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    size = 0
    with open(tmp, "wb") as f:
        async for chunk in request.stream():
            size += len(chunk)
            if size > settings.max_upload_bytes:
                f.close()
                tmp.unlink(missing_ok=True)
                raise HTTPException(413, "File too large.")
            f.write(chunk)
    tmp.replace(dst)
    return {"ok": True, "size": size}


@app.get("/media/{key:path}")
def media_blob(key: str, exp: int = Query(...), sig: str = Query(...), dl: str | None = None):
    key = unquote(key)
    if not verify_token("get", key, exp, sig):
        raise HTTPException(403, "Link expired.")
    p = storage.path(key)
    if not p.exists():
        raise HTTPException(404)
    mt = {".vtt": "text/vtt", ".srt": "application/x-subrip"}.get(p.suffix) or mimetypes.guess_type(p.name)[0] \
        or "application/octet-stream"
    return FileResponse(p, media_type=mt, filename=dl, content_disposition_type="attachment" if dl else "inline")


# ====================================================================== videos & jobs
@app.get("/videos")
def list_videos(db: Session = Depends(get_db)):
    return [video_out(v) for v in db.scalars(select(Video).order_by(desc(Video.created_at)))]


@app.get("/videos/{video_id}")
def get_video(video_id: int, db: Session = Depends(get_db)):
    return video_out(_video_or_404(db, video_id), detail=True)


@app.delete("/videos/{video_id}")
def delete_video(video_id: int, db: Session = Depends(get_db)):
    v = _video_or_404(db, video_id)
    if any(j.status in ("queued", "running") for j in v.jobs) or v.status == "preparing":
        raise HTTPException(409, "Wait for the running dubs to finish before deleting.")
    keys = [v.s3_key, v.audio_key, v.mix_audio_key, v.vocals_key, v.background_key] + \
        [k for j in v.jobs for k in (j.output_video_key, j.output_audio_key, j.srt_key, j.vtt_key)]
    for k in keys:
        try:
            storage.delete(k)
        except Exception:  # noqa: BLE001
            pass
    db.delete(v)
    db.commit()
    return {"ok": True}


class JobsIn(BaseModel):
    languages: list[str]


@app.post("/videos/{video_id}/jobs")
def start_jobs(video_id: int, body: JobsIn, db: Session = Depends(get_db)):
    v = _video_or_404(db, video_id)
    if not storage.exists(v.s3_key):
        raise HTTPException(400, "Upload the file first.")
    v.size_bytes = storage.size(v.s3_key)
    if v.status in ("uploading", "failed"):
        v.status, v.error = "uploaded", ""
    langs = [l for l in dict.fromkeys(body.languages) if l in LANGUAGES and l != v.source_lang]
    if not langs:
        raise HTTPException(400, "Pick at least one language different from the video's language.")
    existing = {j.target_lang for j in v.jobs if j.status != "failed"}
    created = [Job(video_id=v.id, target_lang=l) for l in langs if l not in existing]
    db.add_all(created)
    db.commit()
    if created:
        tasks.enqueue("run_video", v.id)
    return [job_out(j) for j in created]


@app.post("/jobs/{job_id}/retry")
def retry_job(job_id: int, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if not j:
        raise HTTPException(404)
    if j.status != "failed":
        raise HTTPException(400, "Only failed dubs can be retried.")
    j.status, j.stage, j.error, j.progress_pct, j.created_at, j.finished_at = "queued", "queued", "", 0, now(), None
    if j.video.status == "failed":
        j.video.status, j.video.error = "uploaded", ""
    db.commit()
    tasks.enqueue("run_video", j.video_id)
    return job_out(j)


@app.delete("/jobs/{job_id}")
def delete_job(job_id: int, db: Session = Depends(get_db)):
    j = db.get(Job, job_id)
    if not j:
        raise HTTPException(404)
    if j.status in ("queued", "running"):
        raise HTTPException(409, "This dub is still running.")
    for k in (j.output_video_key, j.output_audio_key, j.srt_key, j.vtt_key):
        try:
            storage.delete(k)
        except Exception:  # noqa: BLE001
            pass
    db.delete(j)
    db.commit()
    return {"ok": True}
