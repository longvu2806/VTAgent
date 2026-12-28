"""The ingest queue, in PostgreSQL: several workers may take jobs at once, each job goes to one of them."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from psycopg import Connection

MAX_ATTEMPTS = 3  # a job a worker died on is taken again this many times in all

JOB = "id, tenant_id, version_id, status, attempts, error, created_at, started_at, finished_at"


@dataclass(frozen=True)
class Job:
    id: UUID
    tenant_id: str
    version_id: UUID
    status: str  # queued | running | done | failed
    attempts: int
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class JobStore:
    def __init__(self, conn: Connection):
        self.conn = conn

    def enqueue(self, tenant_id: str, version_id: UUID) -> Job:
        row = self.conn.execute(f"INSERT INTO ingest_jobs (id, tenant_id, version_id, status) VALUES (%s, %s, %s,"
                                f" 'queued') RETURNING {JOB}", (uuid.uuid4(), tenant_id, version_id)).fetchone()
        return Job(**row)

    def claim(self) -> Job | None:
        """The next queued job, now running: of the tenant with the fewest jobs running, then the oldest, so one
        tenant's many or long files do not hold up the others. SKIP LOCKED: a job another thread is claiming is
        passed over."""
        row = self.conn.execute(
            f"UPDATE ingest_jobs SET status = 'running', attempts = attempts + 1, started_at = now()"
            f" WHERE id = (SELECT id FROM ingest_jobs q WHERE status = 'queued' ORDER BY"
            f" (SELECT count(*) FROM ingest_jobs r WHERE r.tenant_id = q.tenant_id AND r.status = 'running'), created_at"
            f" FOR UPDATE SKIP LOCKED LIMIT 1) RETURNING {JOB}").fetchone()
        return Job(**row) if row else None

    def finish(self, job_id: UUID, error: str | None = None) -> None:
        self.conn.execute("UPDATE ingest_jobs SET status = %s, error = %s, finished_at = now() WHERE id = %s",
                          ("failed" if error else "done", error, job_id))

    def requeue_abandoned(self) -> list[Job]:
        """Jobs left running by a worker that stopped: queued again, or failed after MAX_ATTEMPTS. Called when
        the worker process starts: there is only one, so nothing else is running them."""
        rows = self.conn.execute(
            f"UPDATE ingest_jobs SET status = CASE WHEN attempts < %s THEN 'queued' ELSE 'failed' END,"
            f" error = CASE WHEN attempts < %s THEN NULL ELSE 'the worker stopped while indexing this file' END,"
            f" finished_at = CASE WHEN attempts < %s THEN NULL ELSE now() END"
            f" WHERE status = 'running' RETURNING {JOB}", (MAX_ATTEMPTS, MAX_ATTEMPTS, MAX_ATTEMPTS)).fetchall()
        return [Job(**r) for r in rows]

    def get(self, tenant_id: str, job_id: UUID) -> Job | None:
        row = self.conn.execute(f"SELECT {JOB} FROM ingest_jobs WHERE id = %s AND tenant_id = %s",
                                (job_id, tenant_id)).fetchone()
        return Job(**row) if row else None

    def recent(self, tenant_id: str, limit: int = 50) -> list[Job]:
        rows = self.conn.execute(f"SELECT {JOB} FROM ingest_jobs WHERE tenant_id = %s ORDER BY created_at DESC LIMIT %s",
                                 (tenant_id, limit)).fetchall()
        return [Job(**r) for r in rows]
