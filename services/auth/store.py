"""Users and their sign-in sessions."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from services.tenancy.store import Role

if TYPE_CHECKING:
    from psycopg import Connection


@dataclass(frozen=True)
class User:
    id: UUID
    email: str
    name: str
    password_hash: str | None
    google_subject: str | None
    active: bool


@dataclass(frozen=True)
class Identity:
    """Who is asking, and for which tenant: every request of the API carries one."""

    user_id: UUID
    email: str
    name: str
    tenant_id: str
    role: Role

    @property
    def admin(self) -> bool:
        return self.role == "admin"


USER_COLUMNS = "id, email, name, password_hash, google_subject, active"


class UserStore:
    def __init__(self, conn: Connection):
        self.conn = conn

    def create(self, email: str, name: str = "", password_hash: str | None = None) -> User:
        row = self.conn.execute(f"INSERT INTO users (id, email, name, password_hash) VALUES (%s, %s, %s, %s)"
                                f" RETURNING {USER_COLUMNS}", (uuid.uuid4(), email.lower(), name, password_hash)).fetchone()
        return User(**row)

    def by_email(self, email: str) -> User | None:
        row = self.conn.execute(f"SELECT {USER_COLUMNS} FROM users WHERE email = %s", (email.lower(),)).fetchone()
        return User(**row) if row else None

    def by_google_subject(self, subject: str) -> User | None:
        row = self.conn.execute(f"SELECT {USER_COLUMNS} FROM users WHERE google_subject = %s", (subject,)).fetchone()
        return User(**row) if row else None

    def link_google(self, user_id: UUID, subject: str) -> None:
        self.conn.execute("UPDATE users SET google_subject = %s WHERE id = %s", (subject, user_id))

    def set_password(self, user_id: UUID, password_hash: str) -> None:
        self.conn.execute("UPDATE users SET password_hash = %s WHERE id = %s", (password_hash, user_id))
        self.conn.execute("DELETE FROM sessions WHERE user_id = %s", (user_id,))  # signed out everywhere


class SessionStore:
    def __init__(self, conn: Connection):
        self.conn = conn

    def create(self, token_hash: str, user_id: UUID, tenant_id: str, expires_at: datetime) -> None:
        self.conn.execute("INSERT INTO sessions (token_hash, user_id, tenant_id, expires_at) VALUES (%s, %s, %s, %s)",
                          (token_hash, user_id, tenant_id, expires_at))

    def identity(self, token_hash: str) -> Identity | None:
        """The session's user and tenant, if the session has not expired, the user is active and still belongs
        to the tenant."""
        row = self.conn.execute(
            "SELECT u.id AS user_id, u.email, u.name, s.tenant_id, m.role FROM sessions s"
            " JOIN users u ON u.id = s.user_id"
            " JOIN memberships m ON m.user_id = s.user_id AND m.tenant_id = s.tenant_id"
            " WHERE s.token_hash = %s AND s.expires_at > now() AND u.active", (token_hash,)).fetchone()
        return Identity(**row) if row else None

    def switch_tenant(self, token_hash: str, tenant_id: str) -> None:
        self.conn.execute("UPDATE sessions SET tenant_id = %s WHERE token_hash = %s", (tenant_id, token_hash))

    def delete(self, token_hash: str) -> None:
        self.conn.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash,))

    def delete_expired(self) -> int:
        return self.conn.execute("DELETE FROM sessions WHERE expires_at <= now()").rowcount
