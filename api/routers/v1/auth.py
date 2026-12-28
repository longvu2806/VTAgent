"""Signing in with a password or with Google, signing out, switching organisation, managing members."""

from __future__ import annotations

import secrets
from urllib.parse import quote, unquote

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse

from api.deps import SESSION_COOKIE, admin, identity, services, session_token
from api.schemas import ChangePassword, Me, MemberOut, NewMember, Organisation, SignIn, SignUp, SwitchTenant, TenantOut
from services.auth.google import GoogleSignInError
from services.auth.service import AuthError
from services.auth.store import Identity
from services.container import Services
from services.tenancy.store import TenantStore

router = APIRouter()
STATE_COOKIE = "vtagent_oauth_state"
SIGNUP_COOKIE = "vtagent_signup_organisation"  # the organisation someone signing up with Google named
STATE_TTL_S = 600
AFTER_SIGN_IN = "/"  # the web UI
LOCKED = "Đăng nhập sai quá nhiều lần. Hãy thử lại sau {minutes} phút."


def _me(svc: Services, who: Identity) -> Me:
    with svc.db.transaction() as conn:
        tenants = TenantStore(conn).tenants_of(who.user_id)
    return Me(email=who.email, name=who.name, tenant_id=who.tenant_id, role=who.role,
              tenants=[TenantOut(id=t.id, name=t.name, role=role) for t, role in tenants])


def _set_session(response: Response, svc: Services, token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=int(svc.auth.session_ttl.total_seconds()), httponly=True,
                        samesite="lax", secure=svc.secure_cookies, path="/")


@router.post("/auth/login", response_model=Me)
def login(body: SignIn, request: Request, response: Response, svc: Services = Depends(services)) -> Me:
    """Too many failures for an email, or from one client address, refuse it for a while (429)."""
    email, address = f"email:{body.email.strip().lower()}", f"address:{request.client.host if request.client else ''}"
    if wait_s := svc.signin.wait_s(email, address):
        raise HTTPException(429, LOCKED.format(minutes=-(-wait_s // 60)), headers={"Retry-After": str(wait_s)})
    try:
        token, who = svc.auth.sign_in_password(body.email, body.password, body.tenant_id)
    except AuthError as e:
        per_email, per_address = svc.signin_limits
        svc.signin.failed({email: per_email, address: per_address})
        raise HTTPException(401, str(e)) from e
    svc.signin.succeeded(email)
    _set_session(response, svc, token)
    return _me(svc, who)


@router.get("/auth/providers")
def providers(svc: Services = Depends(services)) -> dict:
    """How one can sign in here, for the sign-in page."""
    return {"password": True, "google": svc.google is not None, "signup": svc.auth.allow_signup}


@router.post("/auth/signup", response_model=Me, status_code=201)
def signup(body: SignUp, response: Response, svc: Services = Depends(services)) -> Me:
    """A new account with an organisation of its own; signed in at once."""
    try:
        token, who = svc.auth.sign_up_password(body.email, body.password, body.name, body.organisation)
    except (AuthError, ValueError) as e:
        raise HTTPException(400, str(e)) from e
    _set_session(response, svc, token)
    return _me(svc, who)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, svc: Services = Depends(services)) -> None:
    if token := session_token(request):
        svc.auth.sign_out(token)
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/auth/me", response_model=Me)
def me(who: Identity = Depends(identity), svc: Services = Depends(services)) -> Me:
    return _me(svc, who)


@router.post("/auth/tenant", response_model=Me)
def switch_tenant(body: SwitchTenant, request: Request, _: Identity = Depends(identity),
                  svc: Services = Depends(services)) -> Me:
    try:
        who = svc.auth.switch_tenant(session_token(request), body.tenant_id)
    except AuthError as e:
        raise HTTPException(403, str(e)) from e
    return _me(svc, who)


@router.post("/auth/password", status_code=204)
def change_password(body: ChangePassword, who: Identity = Depends(identity), svc: Services = Depends(services)) -> None:
    try:
        svc.auth.change_password(who, body.current, body.new)
    except (AuthError, ValueError) as e:
        raise HTTPException(400, str(e)) from e


@router.get("/auth/google/start")
def google_start(organisation: str = "", svc: Services = Depends(services)) -> RedirectResponse:
    """``organisation``: the name of the organisation to create if this Google account is new here."""
    if svc.google is None:
        raise HTTPException(404, "sign-in with Google is not set up here")
    state = secrets.token_urlsafe(24)  # ties Google's answer to this browser
    response = RedirectResponse(svc.google.authorize_url(state), status_code=302)
    response.set_cookie(STATE_COOKIE, state, max_age=STATE_TTL_S, httponly=True, samesite="lax",
                        secure=svc.secure_cookies, path="/api/v1/auth/google")
    if organisation.strip():
        response.set_cookie(SIGNUP_COOKIE, quote(organisation.strip()[:200]), max_age=STATE_TTL_S, httponly=True,
                            samesite="lax", secure=svc.secure_cookies, path="/api/v1/auth/google")
    return response


@router.get("/auth/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", svc: Services = Depends(services)) -> Response:
    if svc.google is None:
        raise HTTPException(404, "sign-in with Google is not set up here")
    expected = request.cookies.get(STATE_COOKIE, "")
    if not code or not expected or not secrets.compare_digest(state, expected):
        raise HTTPException(400, "the sign-in expired or did not start here; try again")
    try:
        token, _ = svc.auth.sign_in_google(svc.google.identity(code), unquote(request.cookies.get(SIGNUP_COOKIE, "")))
    except (AuthError, GoogleSignInError) as e:
        raise HTTPException(403, str(e)) from e
    response = RedirectResponse(AFTER_SIGN_IN, status_code=302)
    response.delete_cookie(STATE_COOKIE, path="/api/v1/auth/google")
    response.delete_cookie(SIGNUP_COOKIE, path="/api/v1/auth/google")
    _set_session(response, svc, token)
    return response


@router.patch("/admin/organisation", response_model=Me)
def rename_organisation(body: Organisation, who: Identity = Depends(admin), svc: Services = Depends(services)) -> Me:
    try:
        svc.auth.rename_organisation(who, body.name)
    except AuthError as e:
        raise HTTPException(400, str(e)) from e
    return _me(svc, who)


@router.get("/admin/members", response_model=list[MemberOut])
def members(who: Identity = Depends(admin), svc: Services = Depends(services)) -> list[MemberOut]:
    with svc.db.transaction() as conn:
        return [MemberOut(**{k: getattr(m, k) for k in MemberOut.model_fields}) for m in TenantStore(conn).members(who.tenant_id)]


@router.post("/admin/members", status_code=204)
def add_member(body: NewMember, who: Identity = Depends(admin), svc: Services = Depends(services)) -> None:
    try:
        svc.auth.add_member(who, body.email, body.role, body.name, body.password)
    except (AuthError, ValueError) as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/admin/members/{email}", status_code=204)
def remove_member(email: str, who: Identity = Depends(admin), svc: Services = Depends(services)) -> None:
    try:
        svc.auth.remove_member(who, email)
    except AuthError as e:
        raise HTTPException(400, str(e)) from e
