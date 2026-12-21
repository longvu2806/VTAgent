"""The HTTP API end to end: sign-in, tenant walls, upload, asking, Google (PostgreSQL, fakes for models and Google)."""

import io
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import docx
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from api.app import create_app
from core.models import Answer, Chunk, Citation, RetrievedChunk
from core.stores import VectorStore
from services.container import Services
from services.auth.google import GoogleIdentity, GoogleSignInError
from services.auth.service import AuthService
from services.chat.service import ChatService
from services.documents.service import DocumentService
from services.storage.blobs import LocalBlobStore
from services.tenancy.service import create_tenant

PASSWORD = "mot-mat-khau-dai"


class FakeGraph:
    """Answers every question of one tenant from a passage of that tenant."""

    def __init__(self, tenant_id):
        self.tenant_id = tenant_id

    def ask(self, question):
        chunk = Chunk("c1", "v1", f"{self.tenant_id}.docx", 2, 0, "Phạt 8%.", document_id="d1", tenant_id=self.tenant_id)
        return Answer(f"Phạt 8% [S1] ({self.tenant_id}).", [Citation("S1", chunk)], [RetrievedChunk(chunk, 1.0)],
                      timings={"generate": 1.0}, trace={"outcome": "pass"})


class FakeGoogle:
    def __init__(self, identity):
        self.identity_returned = identity

    def authorize_url(self, state):
        return f"https://accounts.google.com/o/oauth2/v2/auth?state={state}"

    def identity(self, code):
        if code != "good-code":
            raise GoogleSignInError("Google refused the sign-in code")
        return self.identity_returned


@pytest.fixture
def app(db, tmp_path):
    create_tenant(db, "vinh-tam", "Vĩnh Tâm", "admin@vinhtam.vn", PASSWORD)
    create_tenant(db, "hoa-minh", "Hòa Minh", "boss@hoaminh.vn", PASSWORD)
    svc = Services(db=db, auth=AuthService(db, timedelta(hours=1)),
                   documents=DocumentService(db, LocalBlobStore(tmp_path / "blobs"),
                                             VectorStore(QdrantClient(":memory:"), "api"), max_bytes=2**20),
                   chat=ChatService(db, FakeGraph), google=FakeGoogle(GoogleIdentity("g-1", "lan@vinhtam.vn", True, "Lan")),
                   secure_cookies=False)
    return create_app(svc)


def _client(app, email="admin@vinhtam.vn", password=PASSWORD) -> TestClient:
    client = TestClient(app)
    assert client.post("/api/v1/auth/login", json={"email": email, "password": password}).status_code == 200
    return client


def _docx(text) -> bytes:
    document, out = docx.Document(), io.BytesIO()
    document.add_paragraph(text)
    document.save(out)
    return out.getvalue()


def test_signing_in_sets_an_http_only_session_cookie(app):
    client = TestClient(app)
    response = client.post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": PASSWORD})

    assert "httponly" in response.headers["set-cookie"].lower()
    assert client.get("/api/v1/auth/me").json()["tenant_id"] == "vinh-tam"


@pytest.mark.parametrize("path", ["/api/v1/auth/me", "/api/v1/documents", "/api/v1/conversations"])
def test_everything_but_signing_in_needs_a_session(app, path):
    assert TestClient(app).get(path).status_code == 401


def test_a_wrong_password_gets_401(app):
    assert TestClient(app).post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": "sai"}).status_code == 401


def test_a_bearer_token_works_like_the_cookie(app):
    token = TestClient(app).post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": PASSWORD}
                                 ).cookies["vtagent_session"]

    assert TestClient(app).get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_an_upload_is_queued_and_another_tenant_cannot_reach_it(app):
    a, b = _client(app), _client(app, "boss@hoaminh.vn")
    uploaded = a.post("/api/v1/documents", files={"file": ("hd.docx", _docx("Phạt 8%."))})
    assert uploaded.status_code == 202
    body = uploaded.json()

    assert a.get(f"/api/v1/jobs/{body['job_id']}").json()["status"] == "queued"
    assert [d["name"] for d in a.get("/api/v1/documents").json()] == ["hd.docx"]
    assert b.get("/api/v1/documents").json() == []
    assert b.get(f"/api/v1/documents/{body['document_id']}").status_code == 404
    assert b.get(f"/api/v1/versions/{body['version_id']}/file").status_code == 404
    assert b.get(f"/api/v1/jobs/{body['job_id']}").status_code == 404


def test_the_original_file_comes_back_as_uploaded(app):
    a, data = _client(app), _docx("Phạt 8%.")
    body = a.post("/api/v1/documents", files={"file": ("hd.docx", data)}).json()

    assert a.get(f"/api/v1/versions/{body['version_id']}/file").content == data


def test_an_unreadable_upload_gets_400(app):
    assert _client(app).post("/api/v1/documents", files={"file": ("hd.txt", b"abc")}).status_code == 400


def test_a_question_is_answered_from_the_askers_tenant_and_kept(app):
    a, b = _client(app), _client(app, "boss@hoaminh.vn")
    answer = a.post("/api/v1/ask", json={"question": "Mức phạt?"}).json()

    assert answer["answer"] == "Phạt 8% [S1] (vinh-tam)." and answer["citations"][0]["source"] == "vinh-tam.docx"
    assert answer["outcome"] == "pass"
    [turn] = a.get(f"/api/v1/conversations/{answer['conversation_id']}").json()
    assert turn["question"] == "Mức phạt?" and turn["citations"][0]["label"] == "S1"
    assert b.get(f"/api/v1/conversations/{answer['conversation_id']}").status_code == 404
    assert b.post("/api/v1/ask", json={"question": "Tiếp?", "conversation_id": answer["conversation_id"]}).status_code == 400


def test_only_an_admin_manages_members(app):
    admin = _client(app)
    assert admin.post("/api/v1/admin/members", json={"email": "nv@vinhtam.vn", "password": "mat-khau-nhan-vien"}
                      ).status_code == 204
    member = _client(app, "nv@vinhtam.vn", "mat-khau-nhan-vien")

    assert member.get("/api/v1/admin/members").status_code == 403
    assert {m["email"] for m in admin.get("/api/v1/admin/members").json()} == {"admin@vinhtam.vn", "nv@vinhtam.vn"}


def test_google_sign_in_checks_the_state_and_opens_a_session(app):
    _client(app).post("/api/v1/admin/members", json={"email": "lan@vinhtam.vn"})  # added for Google sign-in
    client = TestClient(app, follow_redirects=False)
    start = client.get("/api/v1/auth/google/start")
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]

    assert client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": "forged"}).status_code == 400
    done = client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": state})
    assert done.status_code == 302 and client.get("/api/v1/auth/me").json()["email"] == "lan@vinhtam.vn"


def test_google_sign_in_of_someone_not_added_is_refused(app):
    client = TestClient(app, follow_redirects=False)
    state = parse_qs(urlparse(client.get("/api/v1/auth/google/start").headers["location"]).query)["state"][0]

    assert client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": state}).status_code == 403
