"""Runtime configuration. Every setting can be overridden with an env var or backend/.env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    # --- core infra -------------------------------------------------------
    database_url: str = f"sqlite:///{(BACKEND_DIR / 'data' / 'dubber_v2.db').as_posix()}"
    data_dir: Path = BACKEND_DIR / "data"
    public_base_url: str = "http://localhost:8000"   # how browsers reach this API
    frontend_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    secret_key: str = "dev-secret-change-me"         # signs media + upload URLs

    storage_backend: str = "local"                   # local | s3
    s3_bucket: str = ""
    s3_endpoint_url: str = ""                        # set for MinIO (as the API/worker reach it)
    s3_public_endpoint_url: str = ""                 # MinIO as the browser reaches it
    s3_region: str = "us-east-1"
    s3_kms_key_id: str = ""

    queue_backend: str = "thread"                    # thread | celery
    redis_url: str = "redis://localhost:6379/0"
    # defaults tuned for a laptop: low CPU/RAM; raise them on a bigger machine
    worker_threads: int = 2
    parallel_languages: int = 2                      # languages dubbed at the same time
    parallel_segments: int = 4                       # concurrent TTS calls per job

    max_upload_bytes: int = 2 * 1024**3
    max_duration_s: float = 0                        # 0 = unlimited; public demos cap video length

    # --- providers (free by default) --------------------------------------
    transcription_backend: str = "auto"              # auto | openai | local
    openai_api_key: str = ""
    openai_transcribe_model: str = "whisper-1"
    local_whisper_model: str = "base"                # tiny | base | small | medium | large-v3
    whisper_device: str = "cpu"                      # cpu (lightest) | cuda | auto
    whisper_cpu_threads: int = 4
    whisper_beam_size: int = 1                       # 1 = greedy (fast, light)
    hf_token: str = ""                               # optional pyannote diarization
    min_speakers: int = 0
    max_speakers: int = 0

    translation_backend: str = "auto"                # auto | free | mymemory | argos | claude | selfhosted | passthrough
    mymemory_email: str = ""                         # optional: raises MyMemory's free quota
    free_mt_prefer: str = "offline"                  # offline (save the online quota) | online (MyMemory first)
    mt_threads: int = 2                              # CPU threads for offline Argos models
    max_loaded_mt_models: int = 2                    # translation models kept in RAM at once
    unload_whisper: bool = False                     # free Whisper's RAM after each transcription (512 MB hosts)
    anthropic_model: str = "claude-opus-5-5"
    translation_effort: str = "medium"
    selfhosted_llm_url: str = ""
    selfhosted_llm_model: str = ""

    tts_backend: str = "auto"                        # auto | edge | azure | elevenlabs | silent
    elevenlabs_api_key: str = ""
    elevenlabs_model: str = "eleven_multilingual_v2"
    azure_speech_key: str = ""
    azure_speech_region: str = ""

    separation_backend: str = "auto"                 # auto | demucs | none

    # --- timing fit -------------------------------------------------------
    max_segment_s: float = 8.0
    max_speedup: float = 1.15
    max_speedup_no_llm: float = 1.3                  # free MT can't reword; avoids talking over the next line
    fit_tolerance: float = 0.10

    # unused now, kept so old .env files still load
    price_whisper_per_min: float = 0.006
    price_claude_input_per_mtok: float = 4.0
    price_claude_output_per_mtok: float = 20.0
    price_elevenlabs_per_1k_chars: float = 0.18
    price_azure_tts_per_1m_chars: float = 16.0


@lru_cache
def get_settings() -> Settings:
    import os
    s = Settings()
    # Render sets RENDER_EXTERNAL_URL; use it unless PUBLIC_BASE_URL was given explicitly
    if "PUBLIC_BASE_URL" not in os.environ and os.environ.get("RENDER_EXTERNAL_URL"):
        s.public_base_url = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
    s.data_dir.mkdir(parents=True, exist_ok=True)
    return s
