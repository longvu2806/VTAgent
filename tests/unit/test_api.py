"""The HTTP API end to end: sign-in, tenant walls, upload, asking, Google (PostgreSQL, fakes for models and Google)."""

import io
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

import docx
import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from api.app import create_app
from core.models import Answer, Chunk, Citation, RetrievedChunk
from core.storage.vector_store import VectorStore
from services.container import Services
from services.auth.google import GoogleIdentity, GoogleSignInError
from services.auth.service import AuthService
from services.auth.throttle import SignInThrottle
from services.chat.limits import QuestionLimits
from services.chat.service import ChatService
from services.documents.service import DocumentService
from services.storage.blobs import LocalBlobStore
from services.tenancy.service import create_tenant

PASSWORD = "mot-mat-khau-dai"
NOW = [0.0]  # the sign-in throttle's clock, in seconds


class FakeGraph:
    """Answers every question of one tenant from a passage of that tenant."""

    def __init__(self, tenant_id):
        self.tenant_id = tenant_id

    def ask(self, question):
        chunk = Chunk("c1", "v1", f"{self.tenant_id}.docx", 2, 0, "Phạt 8%.", document_id="d1", tenant_id=self.tenant_id,
                      title=f"Hợp đồng {self.tenant_id}")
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
def vectors():
    """The shared collection, holding one passage of tenant vinh-tam."""
    store = VectorStore(QdrantClient(":memory:"), "api")
    chunk = Chunk("00000000-0000-0000-0000-000000000001", "v1", "hd.pdf", 3, 0, "Phạt 8%.", section="Điều 5",
                  parent_text="Điều 5. Phạt 8%. Bồi thường thiệt hại.", document_id="d1", tenant_id="vinh-tam", title="Hợp đồng")
    store.upsert([chunk], [[1.0] + [0.0] * 15])
    return store


@pytest.fixture
def app(db, tmp_path, vectors):
    create_tenant(db, "vinh-tam", "Vĩnh Tâm", "admin@vinhtam.vn", PASSWORD)
    create_tenant(db, "hoa-minh", "Hòa Minh", "boss@hoaminh.vn", PASSWORD)
    svc = Services(db=db, auth=AuthService(db, timedelta(hours=1), allow_signup=True),
                   documents=DocumentService(db, LocalBlobStore(tmp_path / "blobs"), vectors, max_bytes=2**20,
                                             quota_bytes=10 * 2**20, total_bytes=100 * 2**20),
                   chat=ChatService(db, FakeGraph, vectors, QuestionLimits(per_user=2, total=16), timedelta(days=30),
                                    timedelta(days=30)),
                   google=FakeGoogle(GoogleIdentity("g-1", "lan@vinhtam.vn", True, "Lan")),
                   signin=SignInThrottle(lock_s=7 * 60, clock=lambda: NOW[0]), signin_limits=(5, 20), secure_cookies=False)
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
    [turn] = a.get(f"/api/v1/conversations/{answer['conversation_id']}").json()["turns"]
    assert turn["question"] == "Mức phạt?" and turn["citations"][0]["label"] == "S1"
    assert (turn["status"], turn["outcome"], turn["citations"][0]["document_title"]) == ("answered", "pass", "Hợp đồng vinh-tam")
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


def test_the_sign_in_page_learns_whether_google_is_set_up(app):
    assert TestClient(app).get("/api/v1/auth/providers").json() == {"password": True, "google": True, "signup": True}


def test_google_sign_in_of_someone_not_added_is_refused_when_signing_up_is_closed(app):
    app.state.services.auth.allow_signup = False
    client = TestClient(app, follow_redirects=False)
    state = parse_qs(urlparse(client.get("/api/v1/auth/google/start").headers["location"]).query)["state"][0]

    assert client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": state}).status_code == 403


def _events(response) -> list[dict]:
    import json

    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: {")]


def test_each_answer_of_a_conversation_is_a_new_message(app):
    """The UI updates a message whose id it already shows: a repeated id made the second answer overwrite the first."""
    a = _client(app)
    conversation = a.post("/api/v1/conversations", json={"title": "Phạt"}).json()
    ids = [_events(a.post(f"/api/v1/conversations/{conversation['id']}/turns", json={"question": q}))[0]["messageId"]
           for q in ("Mức phạt?", "Thời hạn?")]
    assert len(set(ids)) == 2 and conversation["id"] not in ids


def test_a_streamed_answer_sends_the_answer_its_citations_and_the_turn(app):
    a = _client(app)
    conversation = a.post("/api/v1/conversations", json={"title": "Phạt"}).json()

    response = a.post(f"/api/v1/conversations/{conversation['id']}/turns", json={"question": "Mức phạt?"})
    events = _events(response)

    assert response.headers["x-vercel-ai-ui-message-stream"] == "v1" and response.text.endswith("data: [DONE]\n\n")
    assert [e["type"] for e in events] == ["start", "text-start", "text-delta", "text-end", "data-citations",
                                           "data-turn", "finish"]
    assert events[2]["delta"] == "Phạt 8% [S1] (vinh-tam)." and events[5]["data"]["status"] == "answered"
    assert len(a.get(f"/api/v1/conversations/{conversation['id']}").json()["turns"]) == 1


def test_a_stream_into_someone_elses_conversation_reports_an_error(app):
    conversation = _client(app).post("/api/v1/conversations", json={"title": "Phạt"}).json()
    response = _client(app, "boss@hoaminh.vn").post(f"/api/v1/conversations/{conversation['id']}/turns",
                                                    json={"question": "Mức phạt?"})

    assert [e["type"] for e in _events(response)] == ["start", "error"]


def test_a_passage_is_shown_only_to_its_tenant(app):
    path = "/api/v1/passages/00000000-0000-0000-0000-000000000001"
    passage = _client(app).get(path).json()

    assert (passage["text"], passage["context"], passage["page"]) == ("Phạt 8%.", "Điều 5. Phạt 8%. Bồi thường thiệt hại.", 3)
    assert _client(app, "boss@hoaminh.vn").get(path).status_code == 404


def test_the_built_ui_is_served_and_its_routes_fall_back_to_the_index(db, tmp_path, vectors):
    web = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<div id=root></div>")
    (web / "assets" / "app.js").write_text("console.log(1)")
    (web / "assets" / "pdf.worker.mjs").write_text("postMessage(1)")
    svc = Services(db=db, auth=AuthService(db, timedelta(hours=1)), documents=None, chat=None, google=None,
                   signin=SignInThrottle(lock_s=60), signin_limits=(5, 20), secure_cookies=False)
    client = TestClient(create_app(svc, web))

    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/assets/pdf.worker.mjs").headers["content-type"].startswith("text/javascript")
    assert client.get("/c/123").text == "<div id=root></div>"  # a page of the UI's router
    assert client.get("/../../etc/passwd").text == "<div id=root></div>"
    assert client.get("/api/v1/nothing").status_code == 404


def test_signing_up_opens_a_session_in_a_new_organisation(app):
    client = TestClient(app)
    response = client.post("/api/v1/auth/signup", json={"email": "chi@donga.vn", "password": PASSWORD, "name": "Mai",
                                                        "organisation": "Công ty Đông Á"})

    assert response.status_code == 201 and response.json()["role"] == "admin"
    assert client.get("/api/v1/documents").json() == []  # nothing of anyone else's
    assert client.patch("/api/v1/admin/organisation", json={"name": "Đông Á Group"}).json()["tenants"][0]["name"] == "Đông Á Group"
    assert client.post("/api/v1/auth/signup", json={"email": "chi@donga.vn", "password": PASSWORD,
                                                    "organisation": "Khác"}).status_code == 400


def test_a_new_google_account_names_its_organisation_at_the_start(app):
    client = TestClient(app, follow_redirects=False)
    start = client.get("/api/v1/auth/google/start", params={"organisation": "Văn phòng Lan"})
    state = parse_qs(urlparse(start.headers["location"]).query)["state"][0]  # lan@vinhtam.vn is not a member yet

    assert client.get("/api/v1/auth/google/callback", params={"code": "good-code", "state": state}).status_code == 302
    me = client.get("/api/v1/auth/me").json()
    assert (me["email"], me["role"], me["tenants"][0]["name"]) == ("lan@vinhtam.vn", "admin", "Văn phòng Lan")


def test_five_wrong_passwords_lock_the_email_for_seven_minutes(app):
    NOW[0] = 0.0
    client = TestClient(app)
    wrong = {"email": "admin@vinhtam.vn", "password": "sai"}
    assert [client.post("/api/v1/auth/login", json=wrong).status_code for _ in range(5)] == [401] * 5
    locked = client.post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": PASSWORD})
    assert locked.status_code == 429 and locked.headers["retry-after"] == str(7 * 60)
    assert "7 phút" in locked.json()["detail"]
    assert client.post("/api/v1/auth/login", json={"email": "boss@hoaminh.vn", "password": PASSWORD}).status_code == 200
    NOW[0] = 7 * 60
    assert client.post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": PASSWORD}).status_code == 200


def test_a_signed_in_user_starts_counting_again(app):
    NOW[0] = 1000.0
    client = TestClient(app)
    for _ in range(4):
        client.post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": "sai"})
    assert client.post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": PASSWORD}).status_code == 200
    assert client.post("/api/v1/auth/login", json={"email": "admin@vinhtam.vn", "password": "sai"}).status_code == 401


def test_a_user_with_too_many_questions_running_gets_429(app):
    a = _client(app)
    app.state.services.chat.limits.per_user = 0  # as if two of theirs were still running
    refused = a.post("/api/v1/ask", json={"question": "Mức phạt?"})
    assert refused.status_code == 429 and "chưa trả lời xong" in refused.json()["detail"]


@pytest.mark.parametrize("name, data", [("hd.pdf", b"<html>not a pdf</html>"), ("hd.docx", b"PK\x03\x04 not a zip")],
                         ids=["pdf", "docx"])
def test_a_file_whose_bytes_are_not_its_format_gets_400(app, name, data):
    assert _client(app).post("/api/v1/documents", files={"file": (name, data)}).status_code == 400


def test_every_response_carries_the_security_headers(app):
    headers = TestClient(app).get("/api/v1/auth/providers").headers
    assert "frame-ancestors 'none'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff" and headers["x-frame-options"] == "DENY"


def _conversations(client, n) -> list[str]:
    return [client.post("/api/v1/conversations", json={"title": f"Hội thoại {i}"}).json()["id"] for i in range(n)]


def test_conversations_come_ten_a_page_with_pinned_ones_first(app):
    a = _client(app)
    ids = _conversations(a, 12)  # the last created is the most recent
    first = a.get("/api/v1/conversations").json()
    assert (len(first["items"]), first["page"], first["pages"], first["total"]) == (10, 1, 2, 12)
    assert [c["id"] for c in a.get("/api/v1/conversations?page=2").json()["items"]] == [ids[1], ids[0]]

    assert a.patch(f"/api/v1/conversations/{ids[0]}", json={"pinned": True}).json()["pinned"] is True
    assert a.get("/api/v1/conversations").json()["items"][0]["id"] == ids[0]  # from page 2 to the top
    a.patch(f"/api/v1/conversations/{ids[0]}", json={"pinned": False})
    assert a.get("/api/v1/conversations?page=2").json()["items"][-1]["id"] == ids[0]


def test_a_conversation_is_renamed_only_by_its_owner(app):
    a, b = _client(app), _client(app, "boss@hoaminh.vn")
    [c] = _conversations(a, 1)
    assert a.patch(f"/api/v1/conversations/{c}", json={"title": "  Phạt   chậm giao hàng "}).json()["title"] == "Phạt chậm giao hàng"
    assert a.patch(f"/api/v1/conversations/{c}", json={"title": "  "}).status_code == 400
    assert b.patch(f"/api/v1/conversations/{c}", json={"title": "Của tôi"}).status_code == 404


def test_a_deleted_conversation_waits_in_the_trash_until_restored_or_purged(app):
    a, b = _client(app), _client(app, "boss@hoaminh.vn")
    first, second, third = _conversations(a, 3)
    for c in (first, second, third):
        assert a.delete(f"/api/v1/conversations/{c}").status_code == 204

    trash = a.get("/api/v1/trash/conversations").json()
    assert [t["id"] for t in trash] == [third, second, first] and a.get("/api/v1/conversations").json()["total"] == 0
    deleted, purged = (datetime.fromisoformat(trash[0][k]) for k in ("deleted_at", "purge_at"))
    assert purged - deleted == timedelta(days=30)
    assert a.get(f"/api/v1/conversations/{first}").status_code == 404  # not opened from the trash
    assert a.post(f"/api/v1/conversations/{first}/turns", json={"question": "Tiếp?"}).text.count("no such conversation") == 1
    assert b.get("/api/v1/trash/conversations").json() == []  # nor seen by anyone else
    assert b.post(f"/api/v1/trash/conversations/{first}/restore").status_code == 404

    assert a.post(f"/api/v1/trash/conversations/{first}/restore").json()["id"] == first
    assert a.get(f"/api/v1/conversations/{first}").status_code == 200
    assert a.delete(f"/api/v1/trash/conversations/{second}").status_code == 204
    assert [t["id"] for t in a.get("/api/v1/trash/conversations").json()] == [third]
    assert a.delete("/api/v1/trash/conversations").status_code == 204
    assert a.get("/api/v1/trash/conversations").json() == []


def test_unused_conversations_go_to_the_trash_and_leave_it_after_thirty_days(app):
    a = _client(app)
    idle, pinned, recent, old_trash = _conversations(a, 4)
    a.patch(f"/api/v1/conversations/{pinned}", json={"pinned": True})
    a.delete(f"/api/v1/conversations/{old_trash}")
    svc = app.state.services
    with svc.db.transaction() as conn:
        conn.execute("UPDATE conversations SET updated_at = now() - interval '31 days' WHERE id = ANY(%s)",
                     ([idle, pinned],))
        conn.execute("UPDATE conversations SET deleted_at = now() - interval '31 days' WHERE id = %s", (old_trash,))

    assert svc.chat.tidy() == (1, 1)
    assert {c["id"] for c in a.get("/api/v1/conversations").json()["items"]} == {pinned, recent}
    assert [t["id"] for t in a.get("/api/v1/trash/conversations").json()] == [idle]


def test_one_account_has_a_history_of_its_own_in_each_organisation(app):
    """The same person in two organisations: each shows only what was asked there, the trash included."""
    boss = _client(app, "boss@hoaminh.vn")
    assert boss.post("/api/v1/admin/members", json={"email": "admin@vinhtam.vn", "role": "member"}).status_code == 204
    me = _client(app)
    me.post("/api/v1/auth/tenant", json={"tenant_id": "vinh-tam"})
    at_vinh_tam = me.post("/api/v1/conversations", json={"title": "Ở Vĩnh Tâm"}).json()["id"]
    trashed_at_vinh_tam = me.post("/api/v1/conversations", json={"title": "Đã xóa ở Vĩnh Tâm"}).json()["id"]
    me.delete(f"/api/v1/conversations/{trashed_at_vinh_tam}")

    assert me.post("/api/v1/auth/tenant", json={"tenant_id": "hoa-minh"}).json()["tenant_id"] == "hoa-minh"
    assert me.get("/api/v1/conversations").json()["total"] == 0
    assert me.get("/api/v1/trash/conversations").json() == []
    assert me.get(f"/api/v1/conversations/{at_vinh_tam}").status_code == 404
    assert me.patch(f"/api/v1/conversations/{at_vinh_tam}", json={"pinned": True}).status_code == 404
    at_hoa_minh = me.post("/api/v1/conversations", json={"title": "Ở Hòa Minh"}).json()["id"]
    assert [c["id"] for c in me.get("/api/v1/conversations").json()["items"]] == [at_hoa_minh]

    me.post("/api/v1/auth/tenant", json={"tenant_id": "vinh-tam"})
    assert [c["id"] for c in me.get("/api/v1/conversations").json()["items"]] == [at_vinh_tam]
    assert [c["id"] for c in me.get("/api/v1/trash/conversations").json()] == [trashed_at_vinh_tam]
