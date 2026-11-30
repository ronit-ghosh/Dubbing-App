"""Data model: a video, its transcript segments, and one dubbing job per target language."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def now() -> datetime:
    return datetime.now(timezone.utc)


class Video(Base):
    __tablename__ = "videos"
    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(300))
    original_filename: Mapped[str] = mapped_column(String(300), default="")
    s3_key: Mapped[str] = mapped_column(String(500))
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    duration_s: Mapped[float] = mapped_column(Float, default=0)
    source_lang: Mapped[str] = mapped_column(String(10), default="en")
    # uploading | uploaded | preparing | ready | failed
    status: Mapped[str] = mapped_column(String(20), default="uploading")
    stage: Mapped[str] = mapped_column(String(40), default="")
    error: Mapped[str] = mapped_column(Text, default="")
    audio_key: Mapped[str] = mapped_column(String(500), default="")       # 16 kHz mono (ASR)
    mix_audio_key: Mapped[str] = mapped_column(String(500), default="")   # 44.1 kHz stereo original
    vocals_key: Mapped[str] = mapped_column(String(500), default="")
    background_key: Mapped[str] = mapped_column(String(500), default="")
    transcriber: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    prepared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    jobs: Mapped[list["Job"]] = relationship(back_populates="video", cascade="all, delete-orphan")
    segments: Mapped[list["Segment"]] = relationship(
        back_populates="video", cascade="all, delete-orphan", order_by="Segment.idx")
    speakers: Mapped[list["Speaker"]] = relationship(cascade="all, delete-orphan")


class Speaker(Base):
    __tablename__ = "speakers"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    label: Mapped[str] = mapped_column(String(40))
    gender: Mapped[str] = mapped_column(String(10), default="")


class Job(Base):
    """One dubbing run of one video into one target language."""
    __tablename__ = "jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    target_lang: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(20), default="queued")  # queued | running | done | failed
    stage: Mapped[str] = mapped_column(String(40), default="queued")
    progress_pct: Mapped[float] = mapped_column(Float, default=0)
    error: Mapped[str] = mapped_column(Text, default="")
    translator: Mapped[str] = mapped_column(String(60), default="")
    tts_provider: Mapped[str] = mapped_column(String(40), default="")
    output_video_key: Mapped[str] = mapped_column(String(500), default="")
    output_audio_key: Mapped[str] = mapped_column(String(500), default="")
    srt_key: Mapped[str] = mapped_column(String(500), default="")
    vtt_key: Mapped[str] = mapped_column(String(500), default="")
    timing_fit_pct: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    video: Mapped[Video] = relationship(back_populates="jobs")
    translations: Mapped[list["Translation"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class Segment(Base):
    __tablename__ = "segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), index=True)
    idx: Mapped[int] = mapped_column(Integer)
    speaker: Mapped[str] = mapped_column(String(40), default="SPEAKER_00")
    start_ms: Mapped[int] = mapped_column(Integer)
    end_ms: Mapped[int] = mapped_column(Integer)
    source_text: Mapped[str] = mapped_column(Text)
    video: Mapped[Video] = relationship(back_populates="segments")


class Translation(Base):
    __tablename__ = "translations"
    id: Mapped[int] = mapped_column(primary_key=True)
    segment_id: Mapped[int] = mapped_column(ForeignKey("segments.id", ondelete="CASCADE"), index=True)
    job_id: Mapped[int] = mapped_column(ForeignKey("jobs.id", ondelete="CASCADE"), index=True)
    lang: Mapped[str] = mapped_column(String(10))
    text: Mapped[str] = mapped_column(Text, default="")
    audio_s3_key: Mapped[str] = mapped_column(String(500), default="")
    audio_hash: Mapped[str] = mapped_column(String(64), default="")
    audio_ms: Mapped[int] = mapped_column(Integer, default=0)
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    place_ms: Mapped[int] = mapped_column(Integer, default=0)
    fit_status: Mapped[str] = mapped_column(String(20), default="")  # fit | reworded | sped_up | overflow | over_slot
    voice: Mapped[str] = mapped_column(String(200), default="")

    job: Mapped[Job] = relationship(back_populates="translations")
    segment: Mapped[Segment] = relationship()
