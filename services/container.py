"""The services the API runs on, built from settings by service_factory.py."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.auth.google import GoogleOAuth
    from services.auth.service import AuthService
    from services.auth.throttle import SignInThrottle
    from services.chat.service import ChatService
    from services.db import Database
    from services.documents.service import DocumentService


@dataclass(frozen=True)
class Services:
    db: Database
    auth: AuthService
    documents: DocumentService
    chat: ChatService
    google: GoogleOAuth | None  # None: sign-in with a password only
    signin: SignInThrottle  # failed sign-ins lock an email, or a client address, for a while
    signin_limits: tuple[int, int]  # failures before a lock: per email, per client address
    secure_cookies: bool  # the service is reached over HTTPS
