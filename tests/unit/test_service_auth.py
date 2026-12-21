"""Signing in with a password or Google, sessions, and who may manage a tenant's members (PostgreSQL)."""

from datetime import timedelta

import pytest

from services.auth.google import GoogleIdentity
from services.auth.service import AuthError, AuthService
from services.tenancy.service import create_tenant

PASSWORD = "mot-mat-khau-dai"


@pytest.fixture
def auth(db):
    create_tenant(db, "vinh-tam", "Vĩnh Tâm", "admin@vinhtam.vn", PASSWORD)
    create_tenant(db, "hoa-minh", "Hòa Minh", "boss@hoaminh.vn", PASSWORD)
    return AuthService(db, timedelta(hours=1))


def _admin(auth, email="admin@vinhtam.vn"):
    return auth.sign_in_password(email, PASSWORD)[1]


def test_a_password_opens_a_session_in_the_users_tenant(auth):
    token, who = auth.sign_in_password("Admin@VinhTam.vn", PASSWORD)

    assert (who.email, who.tenant_id, who.role) == ("admin@vinhtam.vn", "vinh-tam", "admin")
    assert auth.identity(token) == who


@pytest.mark.parametrize("email, password", [("admin@vinhtam.vn", "sai-mat-khau-roi"), ("ai@dau.vn", PASSWORD)])
def test_a_wrong_password_and_an_unknown_email_are_refused_alike(auth, email, password):
    with pytest.raises(AuthError, match="wrong email or password"):
        auth.sign_in_password(email, password)


def test_a_signed_out_or_expired_session_identifies_no_one(auth, db):
    token, _ = auth.sign_in_password("admin@vinhtam.vn", PASSWORD)
    auth.sign_out(token)
    expired, _ = AuthService(db, timedelta(seconds=-1)).sign_in_password("admin@vinhtam.vn", PASSWORD)

    assert auth.identity(token) is None and auth.identity(expired) is None


def test_google_signs_in_only_someone_an_admin_added(auth):
    auth.add_member(_admin(auth), "lan@vinhtam.vn", "member")  # Google only: no password

    token, who = auth.sign_in_google(GoogleIdentity("g-1", "lan@vinhtam.vn", True, "Lan"))
    assert (who.email, who.tenant_id, who.role) == ("lan@vinhtam.vn", "vinh-tam", "member")
    with pytest.raises(AuthError, match="not been given access"):
        auth.sign_in_google(GoogleIdentity("g-2", "la@gmail.com", True, "Lạ"))


def test_google_refuses_an_unverified_email_and_a_second_account_on_one_email(auth):
    auth.add_member(_admin(auth), "lan@vinhtam.vn", "member")
    auth.sign_in_google(GoogleIdentity("g-1", "lan@vinhtam.vn", True, "Lan"))

    with pytest.raises(AuthError, match="not verified"):
        auth.sign_in_google(GoogleIdentity("g-1", "lan@vinhtam.vn", False, "Lan"))
    with pytest.raises(AuthError, match="another Google account"):
        auth.sign_in_google(GoogleIdentity("g-9", "lan@vinhtam.vn", True, "Lan"))


def test_an_account_without_a_password_cannot_sign_in_with_one(auth):
    auth.add_member(_admin(auth), "lan@vinhtam.vn", "member")

    with pytest.raises(AuthError):
        auth.sign_in_password("lan@vinhtam.vn", "")


def test_only_an_admin_adds_members(auth):
    auth.add_member(_admin(auth), "nv@vinhtam.vn", "member", password="mat-khau-nhan-vien")
    member = auth.sign_in_password("nv@vinhtam.vn", "mat-khau-nhan-vien")[1]

    with pytest.raises(AuthError, match="administrator"):
        auth.add_member(member, "ban@vinhtam.vn", "admin", password=PASSWORD)


def test_a_user_switches_only_to_a_tenant_they_belong_to(auth):
    auth.add_member(_admin(auth, "boss@hoaminh.vn"), "admin@vinhtam.vn", "member")  # also in Hòa Minh
    token, _ = auth.sign_in_password("admin@vinhtam.vn", PASSWORD, "vinh-tam")

    assert auth.switch_tenant(token, "hoa-minh").role == "member"
    token_b, _ = auth.sign_in_password("boss@hoaminh.vn", PASSWORD)
    with pytest.raises(AuthError, match="not a member"):
        auth.switch_tenant(token_b, "vinh-tam")


def test_the_last_admin_cannot_be_removed(auth):
    with pytest.raises(AuthError, match="without an administrator"):
        auth.remove_member(_admin(auth), "admin@vinhtam.vn")
    assert auth.sign_in_password("admin@vinhtam.vn", PASSWORD)[1].admin


def test_a_removed_member_is_signed_out_of_that_tenant(auth):
    admin = _admin(auth)
    auth.add_member(admin, "nv@vinhtam.vn", "member", password="mat-khau-nhan-vien")
    token, _ = auth.sign_in_password("nv@vinhtam.vn", "mat-khau-nhan-vien")
    auth.remove_member(admin, "nv@vinhtam.vn")

    assert auth.identity(token) is None


def test_a_short_password_is_refused(auth):
    with pytest.raises(ValueError, match="at least"):
        auth.add_member(_admin(auth), "nv@vinhtam.vn", "member", password="ngan")
