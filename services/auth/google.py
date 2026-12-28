"""Sign-in with Google (OpenID Connect, authorization code flow).

Two HTTPS calls, made by this server: the code is exchanged for an access token, and the token for the user's
profile at Google's userinfo endpoint. The profile comes straight from Google over TLS, so the ID token's signature
need not be checked here. Only sign-in scopes are asked for: no access to the user's mail or files."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING
from urllib.parse import urlencode

if TYPE_CHECKING:
    import httpx

AUTHORIZE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"
SCOPE = "openid email profile"
TIMEOUT_S = 10


class GoogleSignInError(Exception):
    """Google did not confirm who the user is."""


@dataclass(frozen=True)
class GoogleIdentity:
    subject: str  # Google's stable id of the account
    email: str
    email_verified: bool
    name: str


class GoogleOAuth:
    def __init__(self, client_id: str, client_secret: str, redirect_uri: str, http: httpx.Client | None = None):
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.http = http  # injected in tests; a short-lived client otherwise

    def authorize_url(self, state: str) -> str:
        """Where the browser goes to sign in; Google sends it back to ``redirect_uri`` with ``state`` and a code."""
        return f"{AUTHORIZE}?" + urlencode({"client_id": self.client_id, "redirect_uri": self.redirect_uri,
                                             "response_type": "code", "scope": SCOPE, "state": state,
                                             "prompt": "select_account"})

    def identity(self, code: str) -> GoogleIdentity:
        import httpx

        http = self.http or httpx.Client(timeout=TIMEOUT_S)
        try:
            token = http.post(TOKEN, data={"code": code, "client_id": self.client_id,
                                           "client_secret": self.client_secret, "redirect_uri": self.redirect_uri,
                                           "grant_type": "authorization_code"})
            if token.status_code != 200 or "access_token" not in token.json():
                raise GoogleSignInError("Google refused the sign-in code")
            profile = http.get(USERINFO, headers={"Authorization": f"Bearer {token.json()['access_token']}"})
            if profile.status_code != 200:
                raise GoogleSignInError("Google did not return the user's profile")
            p = profile.json()
        except httpx.HTTPError as e:
            raise GoogleSignInError(f"Google could not be reached: {e}") from e
        finally:
            if self.http is None:
                http.close()
        return GoogleIdentity(subject=str(p["sub"]), email=str(p.get("email", "")).lower(),
                              email_verified=bool(p.get("email_verified")), name=str(p.get("name", "")))
