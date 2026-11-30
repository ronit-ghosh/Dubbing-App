"""Background job queue. QUEUE_BACKEND=thread runs jobs in-process (no Redis needed);
QUEUE_BACKEND=celery sends them to Celery workers (`celery -A app.tasks.celery_app worker`)."""
import logging
import traceback
from concurrent.futures import ThreadPoolExecutor

from .config import get_settings

settings = get_settings()
log = logging.getLogger("dubber.tasks")

_pool = ThreadPoolExecutor(max_workers=settings.worker_threads, thread_name_prefix="job")

celery_app = None
if settings.queue_backend == "celery":
    from celery import Celery
    celery_app = Celery("dubber", broker=settings.redis_url, backend=settings.redis_url)
    celery_app.conf.task_acks_late = True
    celery_app.conf.worker_prefetch_multiplier = 1
    from .db import init_db
    init_db()  # workers may start before the API has created the tables


def _run(name: str, *args):
    from .pipeline import run as pipeline
    fn = {"run_video": pipeline.run_video}[name]
    try:
        fn(*args)
    except Exception:  # noqa: BLE001
        log.error("task %s%s failed:\n%s", name, args, traceback.format_exc())


if celery_app is not None:
    @celery_app.task(name="dubber.task")
    def _celery_task(name: str, *args):
        _run(name, *args)


def enqueue(name: str, *args):
    if celery_app is not None:
        celery_app.send_task("dubber.task", args=[name, *args])
    else:
        _pool.submit(_run, name, *args)
