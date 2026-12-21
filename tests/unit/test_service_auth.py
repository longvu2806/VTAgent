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


def test_signing_up_creates_an_organisation_the_new_user_administers(db):
    auth = AuthService(db, timedelta(hours=1), allow_signup=True)
    token, who = auth.sign_up_password("Chi@DongA.vn", PASSWORD, "Chị Mai", "Công ty Đông Á")

    assert (who.email, who.tenant_id, who.role) == ("chi@donga.vn", "cong-ty-dong-a", "admin")
    assert auth.identity(token) == who
    _, again = AuthService(db, timedelta(hours=1), allow_signup=True).sign_up_password(
        "khac@donga.vn", PASSWORD, "", "Công ty Đông Á")
    assert again.tenant_id.startswith("cong-ty-dong-a-")  # the name is taken: a suffix keeps them apart


def test_an_email_that_has_an_account_cannot_sign_up_again(db):
    auth = AuthService(db, timedelta(hours=1), allow_signup=True)
    auth.sign_up_password("chi@donga.vn", PASSWORD, "", "Đông Á")

    with pytest.raises(AuthError, match="already has an account"):
        auth.sign_up_password("chi@donga.vn", PASSWORD, "", "Đông Á 2")


def test_signing_up_can_be_closed(auth):
    with pytest.raises(AuthError, match="closed"):
        auth.sign_up_password("moi@donga.vn", PASSWORD, "", "Đông Á")


def test_a_new_google_account_signs_up_with_an_organisation_when_allowed(db):
    auth = AuthService(db, timedelta(hours=1), allow_signup=True)
    _, named = auth.sign_in_google(GoogleIdentity("g-1", "lan@gmail.com", True, "Lan"), "Văn phòng Lan")
    _, unnamed = auth.sign_in_google(GoogleIdentity("g-2", "hoa@gmail.com", True, "Hoa"))

    assert (named.role, named.tenant_id) == ("admin", "van-phong-lan")
    assert unnamed.tenant_id == "to-chuc-cua-hoa"
    assert auth.sign_in_google(GoogleIdentity("g-1", "lan@gmail.com", True, "Lan"))[1].tenant_id == "van-phong-lan"


def test_only_an_admin_renames_the_organisation(auth, db):
    auth.rename_organisation(_admin(auth), "Vĩnh Tâm Group")
    auth.add_member(_admin(auth), "nv@vinhtam.vn", "member", password="mat-khau-nhan-vien")

    with pytest.raises(AuthError, match="administrator"):
        auth.rename_organisation(auth.sign_in_password("nv@vinhtam.vn", "mat-khau-nhan-vien")[1], "Khác")
    with db.transaction() as conn:
        from services.tenancy.store import TenantStore

        assert TenantStore(conn).get("vinh-tam").name == "Vĩnh Tâm Group"


def test_signing_in_opens_the_organisation_used_last(auth):
    boss = _admin(auth, "boss@hoaminh.vn")
    auth.add_member(boss, "admin@vinhtam.vn", "member")  # now in Hòa Minh and Vĩnh Tâm
    sign_in = lambda tenant=None: auth.sign_in_password("admin@vinhtam.vn", PASSWORD, tenant)  # noqa: E731

    token, _ = sign_in("hoa-minh")
    auth.switch_tenant(token, "vinh-tam")
    auth.sign_out(token)
    assert sign_in()[1].tenant_id == "vinh-tam"
    auth.sign_out(sign_in("hoa-minh")[0])
    assert sign_in()[1].tenant_id == "hoa-minh"

    auth.remove_member(boss, "admin@vinhtam.vn")  # gone from the one used last
    assert sign_in()[1].tenant_id == "vinh-tam"
