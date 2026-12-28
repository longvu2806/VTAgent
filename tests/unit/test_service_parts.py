"""Parts of the services that need no database: the file store, passwords, and the calls to Google (faked)."""

import httpx
import pytest

from services.auth.google import GoogleOAuth, GoogleSignInError
from services.auth.passwords import hash_password, verify_password
from services.storage.blobs import LocalBlobStore


def test_a_file_is_stored_once_under_its_content(tmp_path):
    blobs = LocalBlobStore(tmp_path)
    sha = blobs.put("vinh-tam", b"hop dong", ".pdf")

    assert blobs.put("vinh-tam", b"hop dong", ".pdf") == sha
    assert blobs.path("vinh-tam", sha, ".pdf").read_bytes() == b"hop dong"
    assert list(tmp_path.rglob("*")) == [tmp_path / "vinh-tam", tmp_path / "vinh-tam" / "source",
                                         blobs.path("vinh-tam", sha, ".pdf")]


@pytest.mark.parametrize("tenant, sha, suffix", [("../etc", "a" * 64, ".pdf"), ("vinh-tam", "../../x", ".pdf"),
                                                 ("vinh-tam", "a" * 64, "/../x")])
def test_no_path_outside_the_store_can_be_named(tmp_path, tenant, sha, suffix):
    with pytest.raises(ValueError):
        LocalBlobStore(tmp_path).path(tenant, sha, suffix)


def test_a_password_matches_only_itself():
    stored = hash_password("mot-mat-khau-dai")

    assert verify_password(stored, "mot-mat-khau-dai") and not verify_password(stored, "mot-mat-khau-khac")
    assert not verify_password(None, "mot-mat-khau-dai")


def _google(handler) -> GoogleOAuth:
    return GoogleOAuth("id", "secret", "http://127.0.0.1:8080/cb", http=httpx.Client(transport=httpx.MockTransport(handler)))


def test_google_returns_the_profile_for_a_good_code():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/token":
            assert b"code=c1" in request.content and b"client_secret=secret" in request.content
            return httpx.Response(200, json={"access_token": "at"})
        assert request.headers["authorization"] == "Bearer at"
        return httpx.Response(200, json={"sub": "42", "email": "Lan@VinhTam.vn", "email_verified": True, "name": "Lan"})

    identity = _google(handler).identity("c1")

    assert (identity.subject, identity.email, identity.email_verified) == ("42", "lan@vinhtam.vn", True)


def test_google_refusing_the_code_is_an_error():
    with pytest.raises(GoogleSignInError, match="refused"):
        _google(lambda request: httpx.Response(400, json={"error": "invalid_grant"})).identity("old")


def test_the_sign_in_link_asks_only_for_sign_in_scopes():
    url = _google(lambda request: httpx.Response(500)).authorize_url("s1")

    assert "scope=openid+email+profile" in url and "state=s1" in url and "redirect_uri=http%3A%2F%2F127.0.0.1" in url
