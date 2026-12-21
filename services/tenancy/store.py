"""Tenants and who belongs to them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from uuid import UUID

if TYPE_CHECKING:
    from psycopg import Connection

Role = Literal["admin", "member"]


@dataclass(frozen=True)
class Tenant:
    id: str
    name: str


@dataclass(frozen=True)
class Member:
    user_id: UUID
    email: str
    name: str
    role: Role
    active: bool
    google: bool  # has signed in with Google at least once
    password: bool  # can sign in with a password


class TenantStore:
    def __init__(self, conn: Connection):
        self.conn = conn

    def create(self, tenant_id: str, name: str) -> Tenant:
        self.conn.execute("INSERT INTO tenants (id, name) VALUES (%s, %s)", (tenant_id, name))
        return Tenant(tenant_id, name)

    def rename(self, tenant_id: str, name: str) -> None:
        self.conn.execute("UPDATE tenants SET name = %s WHERE id = %s", (name, tenant_id))

    def get(self, tenant_id: str) -> Tenant | None:
        row = self.conn.execute("SELECT id, name FROM tenants WHERE id = %s", (tenant_id,)).fetchone()
        return Tenant(**row) if row else None

    def add_member(self, tenant_id: str, user_id: UUID, role: Role) -> None:
        """Adds the user, or changes the role of one already there."""
        self.conn.execute("INSERT INTO memberships (tenant_id, user_id, role) VALUES (%s, %s, %s)"
                          " ON CONFLICT (tenant_id, user_id) DO UPDATE SET role = EXCLUDED.role",
                          (tenant_id, user_id, role))

    def remove_member(self, tenant_id: str, user_id: UUID) -> bool:
        removed = self.conn.execute("DELETE FROM memberships WHERE tenant_id = %s AND user_id = %s",
                                    (tenant_id, user_id)).rowcount
        self.conn.execute("DELETE FROM sessions WHERE tenant_id = %s AND user_id = %s", (tenant_id, user_id))
        return removed > 0

    def members(self, tenant_id: str) -> list[Member]:
        rows = self.conn.execute(
            "SELECT u.id AS user_id, u.email, u.name, m.role, u.active, u.google_subject IS NOT NULL AS google,"
            " u.password_hash IS NOT NULL AS password FROM memberships m JOIN users u ON u.id = m.user_id"
            " WHERE m.tenant_id = %s ORDER BY u.email", (tenant_id,)).fetchall()
        return [Member(**r) for r in rows]

    def admins(self, tenant_id: str) -> int:
        return self.conn.execute("SELECT count(*) AS n FROM memberships m JOIN users u ON u.id = m.user_id"
                                 " WHERE m.tenant_id = %s AND m.role = 'admin' AND u.active",
                                 (tenant_id,)).fetchone()["n"]

    def tenants_of(self, user_id: UUID) -> list[tuple[Tenant, Role]]:
        rows = self.conn.execute("SELECT t.id, t.name, m.role FROM memberships m JOIN tenants t ON t.id = m.tenant_id"
                                 " WHERE m.user_id = %s ORDER BY t.name", (user_id,)).fetchall()
        return [(Tenant(r["id"], r["name"]), r["role"]) for r in rows]
