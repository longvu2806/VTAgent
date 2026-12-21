"""What every route depends on: the services, and who is asking."""

from __future__ import annotations

from fastapi import Depends, HTTPException, Request

from services.auth.store import Identity
from services.container import Services

SESSION_COOKIE = "vtagent_session"


def services(request: Request) -> Services:
    return request.app.state.services


def session_token(request: Request) -> str | None:
    """From the session cookie (the browser) or an ``Authorization: Bearer`` header (scripts)."""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return request.cookies.get(SESSION_COOKIE)


def identity(request: Request, svc: Services = Depends(services)) -> Identity:
    token = session_token(request)
    who = svc.auth.identity(token) if token else None
    if who is None:
        raise HTTPException(401, "sign in first")
    return who


def admin(who: Identity = Depends(identity)) -> Identity:
    if not who.admin:
        raise HTTPException(403, "only an administrator can do this")
    return who
