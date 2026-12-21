"""Builds the services from settings — the only config-aware module of services/, as core/agent_factory.py is for
core/. Used by the entry points main_api.py and main_worker.py."""

from __future__ import annotations

from datetime import timedelta
from functools import partial

from config import Settings
from config import settings as default_settings
from core.agent_factory import build_agent, build_ingestor, vector_store
from services.auth.google import GoogleOAuth
from services.auth.service import AuthService
from services.auth.throttle import SignInThrottle
from services.chat.limits import QuestionLimits
from services.chat.service import ChatService
from services.container import Services
from services.db import Database
from services.documents.service import DocumentService
from services.jobs.worker import IngestWorker
from services.storage.blobs import LocalBlobStore

CALLBACK_PATH = "/api/v1/auth/google/callback"


def database(s: Settings = default_settings) -> Database:
    if s.database_url is None:
        raise SystemExit("set VTAGENT_DATABASE_URL to the PostgreSQL database of the service (see .env.example)")
    return Database(s.database_url.get_secret_value())


def build_services(s: Settings = default_settings) -> Services:
    db = database(s)
    db.migrate()
    google = None
    if s.google_client_id and s.google_client_secret:
        google = GoogleOAuth(s.google_client_id, s.google_client_secret.get_secret_value(),
                             s.public_base_url.rstrip("/") + CALLBACK_PATH)
    vectors = vector_store(s)
    return Services(
        db=db,
        auth=AuthService(db, timedelta(hours=s.session_ttl_hours), s.allow_signup),
        documents=DocumentService(db, LocalBlobStore(s.blob_root), vectors, s.max_upload_mb * 2**20,
                                  s.max_storage_mb_per_organisation * 2**20, s.max_storage_mb_total * 2**20),
        chat=ChatService(db, partial(build_agent, s), vectors,
                         QuestionLimits(s.max_questions_per_user, s.max_questions_running),
                         timedelta(days=s.conversation_trash_after_days), timedelta(days=s.conversation_purge_after_days)),
        google=google,
        signin=SignInThrottle(s.signin_lock_minutes * 60),
        signin_limits=(s.signin_max_failures, s.signin_max_failures_per_address),
        secure_cookies=s.public_base_url.startswith("https://"),
    )


def build_worker(s: Settings = default_settings) -> IngestWorker:
    db = database(s)
    db.migrate()
    return IngestWorker(db, LocalBlobStore(s.blob_root), build_ingestor(s), vector_store(s))
