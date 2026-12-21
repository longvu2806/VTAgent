"""Documents and their versions, of one tenant: every query is limited to it."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

if TYPE_CHECKING:
    from psycopg import Connection


@dataclass(frozen=True)
class Document:
    id: UUID
    name: str
    current_version_id: UUID | None
    created_at: datetime
    updated_at: datetime
    versions: int = 0


@dataclass(frozen=True)
class Version:
    id: UUID
    document_id: UUID
    seq: int
    sha256: str
    file_name: str
    size_bytes: int
    status: str  # queued | indexing | ready | failed | superseded
    n_chunks: int | None
    error: str | None
    created_at: datetime
    indexed_at: datetime | None

    @property
    def suffix(self) -> str:
        return "." + self.file_name.rsplit(".", 1)[-1].lower()


DOCUMENT = ("d.id, d.name, d.current_version_id, d.created_at, d.updated_at,"
            " (SELECT count(*) FROM document_versions v WHERE v.document_id = d.id) AS versions")
VERSION = "id, document_id, seq, sha256, file_name, size_bytes, status, n_chunks, error, created_at, indexed_at"


class DocumentStore:
    def __init__(self, conn: Connection, tenant_id: str):
        self.conn = conn
        self.tenant_id = tenant_id

    def create(self, name: str, user_id: UUID) -> UUID:
        document_id = uuid.uuid4()
        self.conn.execute("INSERT INTO documents (id, tenant_id, name, created_by) VALUES (%s, %s, %s, %s)",
                          (document_id, self.tenant_id, name, user_id))
        return document_id

    def add_version(self, document_id: UUID, sha256: str, file_name: str, size_bytes: int, user_id: UUID) -> Version:
        """The document's next version, queued for indexing. The document row is locked, so two uploads at once
        get different numbers."""
        self.conn.execute("SELECT id FROM documents WHERE id = %s AND tenant_id = %s FOR UPDATE",
                          (document_id, self.tenant_id))
        seq = self.conn.execute("SELECT coalesce(max(seq), 0) + 1 AS n FROM document_versions WHERE document_id = %s",
                                (document_id,)).fetchone()["n"]
        row = self.conn.execute(
            f"INSERT INTO document_versions (id, document_id, tenant_id, seq, sha256, file_name, size_bytes, status,"
            f" uploaded_by) VALUES (%s, %s, %s, %s, %s, %s, %s, 'queued', %s) RETURNING {VERSION}",
            (uuid.uuid4(), document_id, self.tenant_id, seq, sha256, file_name, size_bytes, user_id)).fetchone()
        self.conn.execute("UPDATE documents SET updated_at = now() WHERE id = %s", (document_id,))
        return Version(**row)

    def documents(self) -> list[Document]:
        rows = self.conn.execute(f"SELECT {DOCUMENT} FROM documents d WHERE d.tenant_id = %s ORDER BY d.updated_at DESC",
                                 (self.tenant_id,)).fetchall()
        return [Document(**r) for r in rows]

    def document(self, document_id: UUID) -> Document | None:
        row = self.conn.execute(f"SELECT {DOCUMENT} FROM documents d WHERE d.id = %s AND d.tenant_id = %s",
                                (document_id, self.tenant_id)).fetchone()
        return Document(**row) if row else None

    def versions(self, document_id: UUID) -> list[Version]:
        rows = self.conn.execute(f"SELECT {VERSION} FROM document_versions WHERE document_id = %s AND tenant_id = %s"
                                 " ORDER BY seq", (document_id, self.tenant_id)).fetchall()
        return [Version(**r) for r in rows]

    def version(self, version_id: UUID) -> Version | None:
        row = self.conn.execute(f"SELECT {VERSION} FROM document_versions WHERE id = %s AND tenant_id = %s",
                                (version_id, self.tenant_id)).fetchone()
        return Version(**row) if row else None

    def find_by_sha(self, sha256: str) -> Version | None:
        """A version of any document of this tenant with exactly this content."""
        row = self.conn.execute(f"SELECT {VERSION} FROM document_versions WHERE tenant_id = %s AND sha256 = %s"
                                " AND status <> 'failed' ORDER BY created_at LIMIT 1", (self.tenant_id, sha256)).fetchone()
        return Version(**row) if row else None

    def set_status(self, version_id: UUID, status: str, error: str | None = None) -> None:
        self.conn.execute("UPDATE document_versions SET status = %s, error = %s WHERE id = %s AND tenant_id = %s",
                          (status, error, version_id, self.tenant_id))

    def make_current(self, version: Version, n_chunks: int) -> UUID | None:
        """``version`` is ready and becomes the one searched. Returns the version it replaces, if any."""
        previous = self.conn.execute("SELECT current_version_id FROM documents WHERE id = %s AND tenant_id = %s"
                                     " FOR UPDATE", (version.document_id, self.tenant_id)).fetchone()["current_version_id"]
        self.conn.execute("UPDATE document_versions SET status = 'ready', n_chunks = %s, error = NULL, indexed_at = now()"
                          " WHERE id = %s", (n_chunks, version.id))
        self.conn.execute("UPDATE documents SET current_version_id = %s, updated_at = now() WHERE id = %s",
                          (version.id, version.document_id))
        if previous is not None and previous != version.id:
            self.conn.execute("UPDATE document_versions SET status = 'superseded' WHERE id = %s", (previous,))
            return previous
        return None

    def delete(self, document_id: UUID) -> list[Version]:
        """Deletes the document and its versions; returns the versions, whose chunks and files the caller removes."""
        versions = self.versions(document_id)
        self.conn.execute("DELETE FROM documents WHERE id = %s AND tenant_id = %s", (document_id, self.tenant_id))
        return versions

    def stored_bytes(self) -> int:
        """The tenant's files on disk: each distinct file once, every kept version included."""
        return stored_bytes(self.conn, self.tenant_id)

    def sha_in_use(self, sha256: str) -> bool:
        return self.conn.execute("SELECT 1 FROM document_versions WHERE tenant_id = %s AND sha256 = %s LIMIT 1",
                                 (self.tenant_id, sha256)).fetchone() is not None


def stored_bytes(conn: Connection, tenant_id: str | None = None) -> int:
    """Bytes of original files on disk, of one tenant or of all. A file is stored once per tenant however many
    versions hold it."""
    where, params = ("WHERE tenant_id = %s", (tenant_id,)) if tenant_id else ("", ())
    row = conn.execute("SELECT COALESCE(SUM(size_bytes), 0) AS n FROM"
                       f" (SELECT DISTINCT tenant_id, sha256, size_bytes FROM document_versions {where}) f", params).fetchone()
    return int(row["n"])
