"""Signing up, signing in and out, and the accounts of a tenant.

Signing up (when the deployment allows it) creates an account together with an organisation of its own, whose
administrator it is; nobody joins someone else's organisation on their own. An administrator adds people to theirs
by email, with a password or for Google sign-in. A Google account is matched by its verified email."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from services.auth.passwords import hash_password, verify_password
from services.auth.store import Identity, SessionStore, UserStore
from services.tenancy.service import new_tenant_id
from services.tenancy.store import Role, TenantStore

if TYPE_CHECKING:
    from services.auth.google import GoogleIdentity
    from services.db import Database


class AuthError(Exception):
    """The sign-in or the change was refused. The message is safe to show: it never tells which emails exist."""


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class AuthService:
    def __init__(self, db: Database, session_ttl: timedelta, allow_signup: bool = False):
        self.db = db
        self.session_ttl = session_ttl
        self.allow_signup = allow_signup

    def sign_up_password(self, email: str, password: str, name: str, organisation: str) -> tuple[str, Identity]:
        """A new account with a password, and a new organisation it administers."""
        if not self.allow_signup:
            raise AuthError("signing up is closed here; ask an administrator to add you")
        email, organisation = email.strip().lower(), " ".join(organisation.split())
        if "@" not in email or not organisation:
            raise AuthError("an email and the organisation's name are needed")
        with self.db.transaction() as conn:
            users = UserStore(conn)
            if users.by_email(email) is not None:
                raise AuthError("this email already has an account; sign in instead")
            user = users.create(email, name.strip(), hash_password(password))
            tenant = self._new_organisation(conn, organisation, user.id)
            return self._open(conn, user.id, tenant)

    def sign_in_password(self, email: str, password: str, tenant_id: str | None = None) -> tuple[str, Identity]:
        with self.db.transaction() as conn:
            user = UserStore(conn).by_email(email)
            if not verify_password(user.password_hash if user else None, password) or not user.active:
                raise AuthError("wrong email or password")
            return self._open(conn, user.id, tenant_id)

    def sign_in_google(self, google: GoogleIdentity, organisation: str | None = None) -> tuple[str, Identity]:
        """Signs in the account with this Google identity or email. An unknown one signs up, when that is allowed,
        with a new organisation named organisation, or after the person when none was given."""
        if not google.email_verified:
            raise AuthError("Google has not verified this account's email")
        with self.db.transaction() as conn:
            users = UserStore(conn)
            user = users.by_google_subject(google.subject) or users.by_email(google.email)
            if user is None and self.allow_signup:
                user = users.create(google.email, google.name)
                users.link_google(user.id, google.subject)
                name = " ".join((organisation or "").split()) or f"Tổ chức của {google.name or google.email}"
                return self._open(conn, user.id, self._new_organisation(conn, name, user.id))
            if user is None or not user.active:
                raise AuthError("this Google account has not been given access; ask an administrator")
            if user.google_subject is None:
                users.link_google(user.id, google.subject)
            elif user.google_subject != google.subject:
                raise AuthError("this email is linked to another Google account")
            return self._open(conn, user.id, None)

    def identity(self, token: str) -> Identity | None:
        with self.db.transaction() as conn:
            return SessionStore(conn).identity(token_hash(token))

    def switch_tenant(self, token: str, tenant_id: str) -> Identity:
        with self.db.transaction() as conn:
            sessions = SessionStore(conn)
            current = sessions.identity(token_hash(token))
            if current is None:
                raise AuthError("signed out")
            if tenant_id not in {t.id for t, _ in TenantStore(conn).tenants_of(current.user_id)}:
                raise AuthError("not a member of that organisation")
            sessions.switch_tenant(token_hash(token), tenant_id)
            _remember(conn, current.user_id, tenant_id)
            return sessions.identity(token_hash(token))

    def sign_out(self, token: str) -> None:
        with self.db.transaction() as conn:
            SessionStore(conn).delete(token_hash(token))

    def add_member(self, admin: Identity, email: str, role: Role, name: str = "", password: str | None = None) -> None:
        """Adds a person to the admin's tenant: a new account, or an existing one joining. ``password``: None for
        Google sign-in only. An existing account's password is never changed here."""
        self._require_admin(admin)
        with self.db.transaction() as conn:
            users = UserStore(conn)
            user = users.by_email(email) or users.create(email, name, hash_password(password) if password else None)
            TenantStore(conn).add_member(admin.tenant_id, user.id, role)

    def remove_member(self, admin: Identity, email: str) -> None:
        self._require_admin(admin)
        with self.db.transaction() as conn:
            user = UserStore(conn).by_email(email)
            tenants = TenantStore(conn)
            if user is None or not tenants.remove_member(admin.tenant_id, user.id):
                raise AuthError("no such member")
            if tenants.admins(admin.tenant_id) == 0:
                raise AuthError("the organisation would be left without an administrator")  # rolled back

    def rename_organisation(self, admin: Identity, name: str) -> None:
        self._require_admin(admin)
        name = " ".join(name.split())
        if not name:
            raise AuthError("the organisation needs a name")
        with self.db.transaction() as conn:
            TenantStore(conn).rename(admin.tenant_id, name)

    def change_password(self, identity: Identity, current: str, new: str) -> None:
        with self.db.transaction() as conn:
            users = UserStore(conn)
            user = users.by_email(identity.email)
            if user.password_hash is not None and not verify_password(user.password_hash, current):
                raise AuthError("wrong password")
            users.set_password(user.id, hash_password(new))

    def _open(self, conn, user_id, tenant_id: str | None) -> tuple[str, Identity]:
        """A new session in ``tenant_id``, or else in the tenant the user worked in last, or else their first."""
        tenants = [t.id for t, _ in TenantStore(conn).tenants_of(user_id)]
        if not tenants or (tenant_id is not None and tenant_id not in tenants):
            raise AuthError("this account does not belong to any organisation here")
        if tenant_id is None:
            last = conn.execute("SELECT last_tenant_id FROM users WHERE id = %s", (user_id,)).fetchone()["last_tenant_id"]
            tenant_id = last if last in tenants else tenants[0]
        _remember(conn, user_id, tenant_id)
        token = secrets.token_urlsafe(32)
        sessions = SessionStore(conn)
        sessions.delete_expired()
        sessions.create(token_hash(token), user_id, tenant_id, datetime.now(timezone.utc) + self.session_ttl)
        return token, sessions.identity(token_hash(token))

    @staticmethod
    def _new_organisation(conn, name: str, admin_id) -> str:
        tenants = TenantStore(conn)
        tenant_id = new_tenant_id(conn, name)
        tenants.create(tenant_id, name)
        tenants.add_member(tenant_id, admin_id, "admin")
        return tenant_id

    @staticmethod
    def _require_admin(identity: Identity) -> None:
        if not identity.admin:
            raise AuthError("only an administrator can do this")


def _remember(conn, user_id, tenant_id: str) -> None:
    """The tenant the next sign-in opens."""
    conn.execute("UPDATE users SET last_tenant_id = %s WHERE id = %s", (tenant_id, user_id))
