"""The documents the single-user CLI and the evals have indexed, in SQLite, so re-ingesting skips them. The service
keeps its catalogue in PostgreSQL instead (services/documents/)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from core.models import DocumentRecord


class DocumentRegistry:
    """Documents already indexed into one collection, so re-ingesting skips them."""

    def __init__(self, db_path: Path, collection: str):
        self.collection = collection
        self.conn = sqlite3.connect(db_path)
        self.conn.execute(
            "CREATE TABLE IF NOT EXISTS documents ("
            " version_id TEXT NOT NULL, collection TEXT NOT NULL, source TEXT NOT NULL,"
            " stored_path TEXT NOT NULL, n_chunks INTEGER NOT NULL, ingested_at TEXT NOT NULL,"
            " PRIMARY KEY (version_id, collection))"
        )

    def get(self, version_id: str) -> DocumentRecord | None:
        row = self.conn.execute(
            "SELECT version_id, source, stored_path, n_chunks, ingested_at FROM documents"
            " WHERE version_id = ? AND collection = ?",
            (version_id, self.collection),
        ).fetchone()
        return DocumentRecord(*row) if row else None

    def documents(self) -> list[DocumentRecord]:
        rows = self.conn.execute(
            "SELECT version_id, source, stored_path, n_chunks, ingested_at FROM documents WHERE collection = ?",
            (self.collection,),
        ).fetchall()
        return [DocumentRecord(*row) for row in rows]

    def add(self, record: DocumentRecord) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO documents VALUES (?, ?, ?, ?, ?, ?)",
                (record.version_id, self.collection, record.source, record.stored_path,
                 record.n_chunks, record.ingested_at),
            )
