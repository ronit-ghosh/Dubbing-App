# Dubbing backend for Render's free web service (512 MB RAM, 0.1 CPU). Build context: repo root.
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY deploy/render/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONUNBUFFERED=1 DATA_DIR=/app/data HF_HOME=/app/.hf \
    LOCAL_WHISPER_MODEL=tiny UNLOAD_WHISPER=true WHISPER_CPU_THREADS=1 \
    WORKER_THREADS=1 PARALLEL_LANGUAGES=1 PARALLEL_SEGMENTS=2 MT_THREADS=1 MAX_LOADED_MT_MODELS=1 \
    FRONTEND_ORIGINS=* MAX_UPLOAD_BYTES=104857600 MAX_DURATION_S=180
COPY backend/app ./app
# bake models into the image (the free tier's disk is wiped on every restart)
RUN python -c "from faster_whisper import WhisperModel; WhisperModel('tiny', device='cpu', compute_type='int8')" \
 && python -c "from app.providers import free_mt as m; [m._model_path('en', t) for t in ('hi', 'es')]"
EXPOSE 10000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-10000}"]
