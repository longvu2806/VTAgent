"""VTAgent ingest worker: indexes uploaded files into Qdrant, a few at once, and makes each the version searched.

    python main_worker.py

Run one worker process beside main_api.py (VTAGENT_WORKER_THREADS files at once); it takes the files the API queued in PostgreSQL."""

from config import settings
from observability import log, setup_logging


def main() -> None:
    setup_logging()
    log.info("settings: %s", settings.model_dump_json())  # secrets print masked
    from service_factory import build_worker

    build_worker().run_forever(settings.worker_poll_s, settings.worker_threads)


if __name__ == "__main__":
    main()
