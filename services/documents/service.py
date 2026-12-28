"""Uploading, listing, downloading and deleting a tenant's documents.

An upload keeps the original file, records a new version and queues it for the worker, all at once; the version is
searched only after the worker has indexed it. A new version replaces the old one in search, while the old file
and its row stay, so the history is kept."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from services.documents.store import Document, DocumentStore, Version, stored_bytes
from services.jobs.store import Job, JobStore

if TYPE_CHECKING:
    from core.storage.vector_store import VectorStore
    from services.auth.store import Identity
    from services.db import Database
    from services.storage.blobs import LocalBlobStore

SUFFIXES = {".pdf", ".docx"}  # what the parser reads
QUOTA = ("Tổ chức đã dùng {used} trên {quota} dung lượng lưu tài liệu. Hãy xóa bớt tài liệu cũ hoặc liên hệ quản trị máy chủ.")
SERVER_FULL = "Máy chủ đã hết dung lượng lưu tài liệu. Hãy liên hệ quản trị máy chủ."
UNPACKED_RATIO = 10  # a DOCX may unpack to at most this many times the upload limit: no zip bombs for the worker


class DocumentError(Exception):
    """The request was refused; the message is safe to show."""


class NotFound(DocumentError):
    pass


class DocumentService:
    def __init__(self, db: Database, blobs: LocalBlobStore, vectors: VectorStore, max_bytes: int,
                 quota_bytes: int, total_bytes: int):
        self.db = db
        self.blobs = blobs
        self.vectors = vectors  # the shared collection; reads and deletes go through a view of one tenant
        self.max_bytes = max_bytes  # one file
        self.quota_bytes = quota_bytes  # all files of one tenant
        self.total_bytes = total_bytes  # all files of all tenants

    def upload(self, who: Identity, file_name: str, data: bytes, document_id: UUID | None = None) -> tuple[Version, Job]:
        """A new document, or a new version of ``document_id``."""
        file_name = Path(file_name).name.strip() or "document"
        suffix = Path(file_name).suffix.lower()
        if suffix not in SUFFIXES:
            raise DocumentError(f"{file_name}: only PDF and DOCX files can be read")
        if not data:
            raise DocumentError(f"{file_name}: the file is empty")
        if len(data) > self.max_bytes:
            raise DocumentError(f"{file_name}: larger than {self.max_bytes // 2**20} MB")
        _check_content(file_name, suffix, data, self.max_bytes * UNPACKED_RATIO)
        self._check_room(who.tenant_id, len(data))
        sha = self.blobs.put(who.tenant_id, data, suffix)  # before the rows: a row never points at a missing file
        with self.db.transaction() as conn:
            documents = DocumentStore(conn, who.tenant_id)
            same = documents.find_by_sha(sha)
            if same is not None and (document_id is None or same.document_id == document_id):
                raise DocumentError(f"{file_name}: this exact file is already uploaded (version {same.seq} of a"
                                    f" document)")
            if document_id is None:
                document_id = documents.create(file_name, who.user_id)
            elif documents.document(document_id) is None:
                raise NotFound("no such document")
            version = documents.add_version(document_id, sha, file_name, len(data), who.user_id)
            return version, JobStore(conn).enqueue(who.tenant_id, version.id)

    def _check_room(self, tenant_id: str, size: int) -> None:
        """Two uploads at the same moment may both pass and go over by one file: the limits keep the disk from
        filling, they are not exact accounting."""
        with self.db.transaction() as conn:
            used, total = DocumentStore(conn, tenant_id).stored_bytes(), stored_bytes(conn)
        if used + size > self.quota_bytes:
            raise DocumentError(QUOTA.format(used=_mb(used), quota=_mb(self.quota_bytes)))
        if total + size > self.total_bytes:
            raise DocumentError(SERVER_FULL)

    def documents(self, who: Identity) -> list[Document]:
        with self.db.transaction() as conn:
            return DocumentStore(conn, who.tenant_id).documents()

    def document(self, who: Identity, document_id: UUID) -> tuple[Document, list[Version]]:
        with self.db.transaction() as conn:
            documents = DocumentStore(conn, who.tenant_id)
            document = documents.document(document_id)
            if document is None:
                raise NotFound("no such document")
            return document, documents.versions(document_id)

    def original(self, who: Identity, version_id: UUID) -> tuple[Path, str]:
        """The stored file of a version, and the name it was uploaded with."""
        with self.db.transaction() as conn:
            version = DocumentStore(conn, who.tenant_id).version(version_id)
        if version is None:
            raise NotFound("no such version")
        return self.blobs.path(who.tenant_id, version.sha256, version.suffix), version.file_name

    def job(self, who: Identity, job_id: UUID) -> Job:
        with self.db.transaction() as conn:
            job = JobStore(conn).get(who.tenant_id, job_id)
        if job is None:
            raise NotFound("no such job")
        return job

    def jobs(self, who: Identity) -> list[Job]:
        with self.db.transaction() as conn:
            return JobStore(conn).recent(who.tenant_id)

    def delete(self, who: Identity, document_id: UUID) -> None:
        """Removes the document from search, from the catalogue and, when no other version holds the same file,
        from disk. Administrators only."""
        if not who.admin:
            raise DocumentError("only an administrator can delete documents")
        with self.db.transaction() as conn:
            documents = DocumentStore(conn, who.tenant_id)
            versions = documents.delete(document_id)
            if not versions:
                raise NotFound("no such document")
            unused = {(v.sha256, v.suffix) for v in versions if not documents.sha_in_use(v.sha256)}
        scoped = self.vectors.for_tenant(who.tenant_id)
        for version in versions:
            scoped.delete_version(version.id.hex)
        for sha, suffix in unused:
            self.blobs.delete(who.tenant_id, sha, suffix)


def _check_content(file_name: str, suffix: str, data: bytes, max_unpacked: int) -> None:
    """The bytes must be what the name says, so the worker's parsers only ever read real PDF and DOCX files."""
    if suffix == ".pdf":
        if b"%PDF-" not in data[:1024]:  # the header may follow a little junk, as readers allow
            raise DocumentError(f"{file_name}: not a PDF file")
        return
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as docx:
            entries = docx.infolist()
    except zipfile.BadZipFile:
        raise DocumentError(f"{file_name}: not a Word (DOCX) file") from None
    if not any(e.filename == "word/document.xml" for e in entries):
        raise DocumentError(f"{file_name}: not a Word (DOCX) file")
    if sum(e.file_size for e in entries) > max_unpacked:
        raise DocumentError(f"{file_name}: unpacks to more than {max_unpacked // 2**20} MB")


def _mb(n: int) -> str:
    return f"{n / 2**20:.0f} MB"
