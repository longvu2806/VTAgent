"""The ingest worker: takes queued versions, a few at once, indexes them, and makes them the version searched.

The file is indexed outside any transaction (it can take minutes); the catalogue is updated after. A version
replaced by a new one has its chunks removed from Qdrant, so search only ever sees current versions."""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

from observability import log
from services.documents.store import DocumentStore
from services.jobs.store import JobStore

if TYPE_CHECKING:
    from core.ingestion.ingestor import Ingestor
    from core.storage.vector_store import VectorStore
    from services.db import Database
    from services.storage.blobs import LocalBlobStore


class IngestWorker:
    def __init__(self, db: Database, blobs: LocalBlobStore, ingestor: Ingestor, vectors: VectorStore):
        self.db = db
        self.blobs = blobs
        self.ingestor = ingestor  # writes the chunks; its tenant comes with each file
        self.vectors = vectors

    def run_forever(self, poll_s: float, threads: int = 1) -> None:
        """``threads`` files at once, so a long file does not hold up everyone else's. One process only: at its start
        it takes back the jobs a stopped worker left running, which another live process could still be running."""
        with self.db.transaction() as conn:
            for job in JobStore(conn).requeue_abandoned():
                log.warning("job %s was left running; now %s", job.id, job.status)

        def loop() -> None:
            while True:
                if not self.run_once():
                    time.sleep(poll_s)

        for _ in range(threads - 1):
            threading.Thread(target=loop, daemon=True).start()
        loop()

    def run_once(self) -> bool:
        """Runs the next queued job. False when there was none."""
        with self.db.transaction() as conn:
            job = JobStore(conn).claim()
            if job is None:
                return False
            documents = DocumentStore(conn, job.tenant_id)
            version = documents.version(job.version_id)
            if version is not None:
                documents.set_status(version.id, "indexing")
        if version is None:  # deleted while queued
            with self.db.transaction() as conn:
                JobStore(conn).finish(job.id, "the document was deleted")
            return True
        scoped = self.vectors.for_tenant(job.tenant_id)
        log.info("indexing %s (version %d) for %s", version.file_name, version.seq, job.tenant_id)
        try:
            path = self.blobs.path(job.tenant_id, version.sha256, version.suffix)
            n_chunks = self.ingestor.index_file(path, version.id.hex, str(version.document_id), job.tenant_id,
                                                version.file_name)
        except Exception as e:  # any failure of one file fails its job, never the worker
            log.exception("indexing %s failed", version.file_name)
            scoped.delete_version(version.id.hex)  # what was written before the failure
            error = str(e).replace(f"{version.sha256}{version.suffix}", version.file_name)[:500]  # the user's name
            with self.db.transaction() as conn:
                DocumentStore(conn, job.tenant_id).set_status(version.id, "failed", error)
                JobStore(conn).finish(job.id, error)
            return True
        with self.db.transaction() as conn:
            documents = DocumentStore(conn, job.tenant_id)
            if documents.version(version.id) is None:  # deleted while it was being indexed
                replaced, deleted = None, True
            else:
                replaced, deleted = documents.make_current(version, n_chunks), False
            JobStore(conn).finish(job.id, "the document was deleted" if deleted else None)
        if deleted:
            scoped.delete_version(version.id.hex)
        if replaced is not None:
            scoped.delete_version(replaced.hex)
        log.info("indexed %s: %d chunks", version.file_name, n_chunks)
        return True
