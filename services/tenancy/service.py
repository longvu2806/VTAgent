"""Creating a tenant with its first administrator: from the command line (main_api.py create-tenant), or by
someone signing up, who gets an organisation of their own."""

from __future__ import annotations

import re
import secrets
import unicodedata
from typing import TYPE_CHECKING

from services.auth.passwords import hash_password
from services.auth.store import UserStore
from services.tenancy.store import Tenant, TenantStore

if TYPE_CHECKING:
    from psycopg import Connection

    from services.db import Database

ID_CHARS = 30  # of the readable part of a generated tenant id


def create_tenant(db: Database, tenant_id: str, name: str, admin_email: str, admin_password: str | None) -> Tenant:
    """``admin_password``: None when the administrator signs in with Google."""
    with db.transaction() as conn:
        tenant = TenantStore(conn).create(tenant_id, name)
        users = UserStore(conn)
        admin = users.by_email(admin_email) or users.create(
            admin_email, password_hash=hash_password(admin_password) if admin_password else None)
        TenantStore(conn).add_member(tenant_id, admin.id, "admin")
        return tenant


def new_tenant_id(conn: Connection, name: str) -> str:
    """A free tenant id read from the organisation's name: "Công ty Đông Á" -> "cong-ty-dong-a", then
    "cong-ty-dong-a-3f9c" if taken. Also the folder of the tenant's files, so letters, digits and '-' only."""
    plain = unicodedata.normalize("NFD", name.replace("đ", "d").replace("Đ", "D"))
    slug = re.sub(r"[^a-z0-9]+", "-", "".join(c for c in plain if not unicodedata.combining(c)).lower())
    slug = slug.strip("-")[:ID_CHARS].strip("-") or "to-chuc"
    store = TenantStore(conn)
    candidate = slug if len(slug) >= 2 else f"{slug}-0"
    while store.get(candidate) is not None:
        candidate = f"{slug}-{secrets.token_hex(2)}"
    return candidate
