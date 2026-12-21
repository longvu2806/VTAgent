"""Uploading, indexing by the worker, versions and deleting, kept apart by tenant (PostgreSQL, in-memory Qdrant)."""

import io
import zipfile
from datetime import timedelta
from functools import partial

import docx
import pytest
from langchain_core.embeddings import DeterministicFakeEmbedding
from qdrant_client import QdrantClient

from core.ingestion.chunkers.fixed import split_pages_fixed
from core.ingestion.ingestor import Ingestor
from core.storage.registry import DocumentRegistry
from core.storage.vector_store import VectorStore
from services.auth.service import AuthService
from services.documents.service import DocumentError, DocumentService, NotFound
from services.jobs.store import JobStore
from services.jobs.worker import IngestWorker
from services.storage.blobs import LocalBlobStore
from services.tenancy.service import create_tenant

PASSWORD = "mot-mat-khau-dai"
EMBEDDER = DeterministicFakeEmbedding(size=16)


def _docx(*paragraphs: str) -> bytes:
    document = docx.Document()
    for p in paragraphs:
        document.add_paragraph(p)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


class World:
    def __init__(self, db, tmp_path, word_tokenizer):
        for tenant, admin in (("vinh-tam", "admin@vinhtam.vn"), ("hoa-minh", "boss@hoaminh.vn")):
            create_tenant(db, tenant, tenant, admin, PASSWORD)
        self.auth = AuthService(db, timedelta(hours=1))
        self.a = self.auth.sign_in_password("admin@vinhtam.vn", PASSWORD)[1]
        self.b = self.auth.sign_in_password("boss@hoaminh.vn", PASSWORD)[1]
        self.auth.add_member(self.a, "nv@vinhtam.vn", "member", password="mat-khau-nhan-vien")
        self.member = self.auth.sign_in_password("nv@vinhtam.vn", "mat-khau-nhan-vien")[1]
        self.vectors = VectorStore(QdrantClient(":memory:"), "service")
        self.blobs = LocalBlobStore(tmp_path / "blobs")
        self.documents = DocumentService(db, self.blobs, self.vectors, max_bytes=2**20, quota_bytes=10 * 2**20,
                                         total_bytes=100 * 2**20)
        ingestor = Ingestor(tmp_path / "files", partial(split_pages_fixed, tokenizer=word_tokenizer, chunk_size=400,
                                                        overlap=50), EMBEDDER, self.vectors,
                            DocumentRegistry(tmp_path / "unused.sqlite", "service"))
        self.worker = IngestWorker(db, self.blobs, ingestor, self.vectors)
        self.db = db

    def texts(self, who) -> set[str]:
        """What a search of ``who``'s tenant can find."""
        hits = self.vectors.for_tenant(who.tenant_id).search(EMBEDDER.embed_query("phạt"), 100)
        return {h.chunk.text for h in hits}


@pytest.fixture
def world(db, tmp_path, word_tokenizer):
    return World(db, tmp_path, word_tokenizer)


def test_an_uploaded_file_is_searched_once_the_worker_indexed_it(world):
    version, job = world.documents.upload(world.a, "hd.docx", _docx("Điều 5. Phạt 8% giá trị."))
    assert version.status == "queued" and world.texts(world.a) == set()

    assert world.worker.run_once() and not world.worker.run_once()

    document, [ready] = world.documents.document(world.a, version.document_id)
    assert (ready.status, ready.n_chunks, document.current_version_id) == ("ready", 1, version.id)
    assert world.texts(world.a) == {"Điều 5. Phạt 8% giá trị."}
    assert world.documents.job(world.a, job.id).status == "done"


def test_a_tenant_never_sees_another_tenants_documents(world):
    version, _ = world.documents.upload(world.a, "hd.docx", _docx("Điều 5. Phạt 8% giá trị."))
    world.worker.run_once()

    assert world.texts(world.b) == set() and world.documents.documents(world.b) == []
    with pytest.raises(NotFound):
        world.documents.document(world.b, version.document_id)
    with pytest.raises(NotFound):
        world.documents.original(world.b, version.id)
    with pytest.raises(NotFound):  # nor add a version to it
        world.documents.upload(world.b, "hd.docx", _docx("Khác."), version.document_id)


def test_a_new_version_replaces_the_old_in_search_and_both_files_are_kept(world):
    first, _ = world.documents.upload(world.a, "hd.docx", _docx("Phạt 8%."))
    world.worker.run_once()
    second, _ = world.documents.upload(world.a, "hd-sua.docx", _docx("Phạt 5%."), first.document_id)
    world.worker.run_once()

    _, [old, new] = world.documents.document(world.a, first.document_id)
    assert (old.status, new.status, new.seq) == ("superseded", "ready", 2)
    assert world.texts(world.a) == {"Phạt 5%."}
    path, name = world.documents.original(world.a, old.id)
    assert path.exists() and name == "hd.docx"


def test_the_same_file_twice_is_refused_but_two_tenants_may_upload_it(world):
    data = _docx("Phạt 8%.")
    world.documents.upload(world.a, "hd.docx", data)

    with pytest.raises(DocumentError, match="already uploaded"):
        world.documents.upload(world.a, "ban-sao.docx", data)
    world.documents.upload(world.b, "hd.docx", data)


@pytest.mark.parametrize("name, data, message", [("hd.txt", b"x", "PDF and DOCX"), ("hd.docx", b"", "empty"),
                                                 ("hd.docx", b"x" * (2**20 + 1), "larger than")],
                         ids=["format", "empty", "too-large"])
def test_files_that_cannot_be_read_are_refused(world, name, data, message):
    with pytest.raises(DocumentError, match=message):
        world.documents.upload(world.a, name, data)


def test_a_file_without_text_fails_its_version_and_leaves_no_chunks(world):
    version, job = world.documents.upload(world.a, "trang.docx", _docx())
    world.worker.run_once()

    _, [failed] = world.documents.document(world.a, version.document_id)
    assert failed.status == "failed" and failed.error.startswith("trang.docx: no text")  # the name it was uploaded as
    assert world.documents.job(world.a, job.id).status == "failed" and world.texts(world.a) == set()


def test_only_an_admin_deletes_and_deleting_removes_chunks_and_file(world):
    version, _ = world.documents.upload(world.a, "hd.docx", _docx("Phạt 8%."))
    world.worker.run_once()
    path, _ = world.documents.original(world.a, version.id)

    with pytest.raises(DocumentError, match="administrator"):
        world.documents.delete(world.member, version.document_id)
    world.documents.delete(world.a, version.document_id)

    assert world.texts(world.a) == set() and not path.exists() and world.documents.documents(world.a) == []


def test_a_job_left_running_by_a_stopped_worker_is_queued_again(world):
    world.documents.upload(world.a, "hd.docx", _docx("Phạt 8%."))
    with world.db.transaction() as conn:
        JobStore(conn).claim()  # the worker stopped here
    with world.db.transaction() as conn:
        [job] = JobStore(conn).requeue_abandoned()

    assert job.status == "queued" and world.worker.run_once() and world.texts(world.a) == {"Phạt 8%."}


def _zip(entries: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize("name, data, message", [
    ("hd.pdf", b"<html>khong phai pdf</html>", "not a PDF"),
    ("hd.docx", b"not a zip at all", "not a Word"),
    ("hd.docx", _zip({"readme.txt": b"a zip, but no Word document"}), "not a Word"),
    ("hd.docx", _zip({"word/document.xml": b"0" * (10 * 2**20 + 1)}), "unpacks to more than 10 MB"),
], ids=["pdf-in-name-only", "docx-not-zip", "zip-not-docx", "zip-bomb"])
def test_files_whose_bytes_are_not_what_their_name_says_are_refused(world, name, data, message):
    with pytest.raises(DocumentError, match=message):
        world.documents.upload(world.a, name, data)
    assert world.documents.documents(world.a) == []


def test_a_pdf_header_after_a_little_junk_is_accepted(world):
    version, _ = world.documents.upload(world.a, "hd.pdf", b"\n\n%PDF-1.7\n...")
    assert version.file_name == "hd.pdf"


def _limited(world, quota_bytes, total_bytes) -> DocumentService:
    return DocumentService(world.db, world.blobs, world.vectors, max_bytes=2**20, quota_bytes=quota_bytes,
                           total_bytes=total_bytes)


def test_an_organisation_over_its_quota_is_refused_and_deleting_frees_room(world):
    first = _docx("Điều 1. Phạt 8%.")
    documents = _limited(world, quota_bytes=len(first) + 100, total_bytes=100 * 2**20)
    version, _ = documents.upload(world.a, "hd1.docx", first)
    with pytest.raises(DocumentError, match="dung lượng lưu tài liệu"):
        documents.upload(world.a, "hd2.docx", _docx("Điều 2. Phạt 5%."))
    documents.upload(world.b, "khac.docx", _docx("Điều 2. Phạt 5%."))  # another organisation has its own quota
    documents.delete(world.a, version.document_id)
    documents.upload(world.a, "hd2.docx", _docx("Điều 2. Phạt 5%."))


def test_a_full_server_refuses_every_organisation(world):
    first = _docx("Điều 1. Phạt 8%.")
    documents = _limited(world, quota_bytes=10 * 2**20, total_bytes=len(first) + 100)
    documents.upload(world.a, "hd1.docx", first)
    with pytest.raises(DocumentError, match="Máy chủ đã hết dung lượng"):
        documents.upload(world.b, "khac.docx", _docx("Điều 2. Phạt 5%."))


def test_a_free_worker_takes_the_tenant_with_the_fewest_files_running(world):
    first, _ = world.documents.upload(world.a, "a1.docx", _docx("Một."))
    second, _ = world.documents.upload(world.a, "a2.docx", _docx("Hai."))
    other, _ = world.documents.upload(world.b, "b1.docx", _docx("Ba."))
    with world.db.transaction() as conn:
        claimed = [JobStore(conn).claim().version_id for _ in range(3)]

    assert claimed == [first.id, other.id, second.id]  # b's later file before a's second
