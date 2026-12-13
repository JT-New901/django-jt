from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse
from django.test import RequestFactory
from mozilla_django_oidc.middleware import SessionRefresh as MozillaSessionRefresh

from django_jt.auth.defaults import oidc_defaults, provider_logout
from django_jt.auth.oidc import OIDCAuthentication, OIDCBackend, SessionRefresh

User = get_user_model()


def test_appconfig_applies_oidc_settings(settings):
    assert settings.OIDC_RP_CLIENT_ID == "test-client-id"
    assert settings.OIDC_OP_BASE_URL == "https://auth.new901.io"
    assert settings.OIDC_USE_PKCE is True
    assert settings.OIDC_DRF_AUTH_BACKEND == "django_jt.auth.oidc.OIDCBackend"


def test_oidc_defaults_auth901():
    values = oidc_defaults()
    assert values["OIDC_OP_BASE_URL"] == "https://auth.new901.io"
    assert values["OIDC_USE_PKCE"] is True
    assert values["OIDC_PKCE_CODE_CHALLENGE_METHOD"] == "S256"
    assert values["OIDC_RP_SIGN_ALGO"] == "RS256"
    assert values["OIDC_OP_AUTHORIZATION_ENDPOINT"] == "https://auth.new901.io/login/oauth/authorize"
    assert values["OIDC_OP_TOKEN_ENDPOINT"] == "https://auth.new901.io/api/login/oauth/access_token"
    assert values["OIDC_OP_USER_ENDPOINT"] == "https://auth.new901.io/api/userinfo"
    assert values["OIDC_OP_JWKS_ENDPOINT"] == "https://auth.new901.io/.well-known/jwks"
    assert values["OIDC_RP_CLIENT_ID"] != "395373995647565826"
    assert values["OIDC_DRF_AUTH_BACKEND"] == "django_jt.auth.oidc.OIDCBackend"


def test_oidc_defaults_override_base():
    values = oidc_defaults(AUTH901_BASE_URL="https://auth.example.com")
    assert values["OIDC_OP_TOKEN_ENDPOINT"] == "https://auth.example.com/api/login/oauth/access_token"
    assert values["OIDC_OP_JWKS_ENDPOINT"] == "https://auth.example.com/.well-known/jwks"


def test_oidc_defaults_prefer_env(monkeypatch):
    monkeypatch.setenv("AUTH901_BASE_URL", "https://auth.env.example")
    monkeypatch.setenv("AUTH901_CLIENT_ID", "env-client-id")
    monkeypatch.setenv("AUTH901_CLIENT_SECRET", "env-client-secret")
    values = oidc_defaults()
    assert values["OIDC_OP_BASE_URL"] == "https://auth.env.example"
    assert values["OIDC_RP_CLIENT_ID"] == "env-client-id"
    assert values["OIDC_RP_CLIENT_SECRET"] == "env-client-secret"


def test_oidc_defaults_read_loading_settings_module(monkeypatch):
    """environs sets settings attrs without putting them in os.environ."""
    import sys
    import types

    monkeypatch.delenv("AUTH901_CLIENT_ID", raising=False)
    monkeypatch.delenv("AUTH901_BASE_URL", raising=False)
    # Settings still loading: LazySettings is not usable yet.
    monkeypatch.setattr(
        "django.conf.settings",
        SimpleNamespace(configured=False),
    )
    module_name = "tests.fake_auth901_settings"
    fake = types.ModuleType(module_name)
    fake.AUTH901_CLIENT_ID = "settings-module-client"
    fake.AUTH901_BASE_URL = "https://auth.settings.example"
    monkeypatch.setenv("DJANGO_SETTINGS_MODULE", module_name)
    monkeypatch.setitem(sys.modules, module_name, fake)
    values = oidc_defaults()
    assert values["OIDC_RP_CLIENT_ID"] == "settings-module-client"
    assert values["OIDC_OP_BASE_URL"] == "https://auth.settings.example"


def test_provider_logout_uses_auth901s_api_logout(settings):
    settings.LOGOUT_REDIRECT_URL = "/"
    request = SimpleNamespace(build_absolute_uri=lambda path: f"https://app.example.com{path}")
    url = provider_logout(request)
    parsed = urlparse(url)
    assert parsed.scheme == "https"
    assert parsed.netloc == "auth.new901.io"
    assert parsed.path == "/api/logout"
    query = parse_qs(parsed.query)
    assert query["post_logout_redirect_uri"] == ["https://app.example.com/"]


@pytest.mark.django_db
def test_filter_users_by_auth901_sub():
    user = User.objects.create_user(username="ada", email="ada@example.com", password="x", auth901_sub="sub-123")
    backend = OIDCBackend()
    matches = backend.filter_users_by_claims({"sub": "sub-123", "email": "other@example.com"})
    assert list(matches) == [user]


@pytest.mark.django_db
def test_a_changed_session_field_bumps_the_token_version():
    user = User.objects.create_user(username="ada", email="ada@example.com", password="x")
    assert user.token_version == 0
    user.first_name = "Ada"  # not a session field
    user.save()
    assert user.token_version == 0
    user.is_active = False
    user.save()
    user.refresh_from_db()
    assert user.token_version == 1


@pytest.mark.django_db
def test_update_fields_that_skip_the_session_fields_leave_the_version_alone():
    user = User.objects.create_user(username="ada", email="ada@example.com", password="x")
    User.objects.filter(pk=user.pk).update(email="other@example.com")
    user.refresh_from_db()
    user.first_name = "Ada"
    user.save(update_fields=["first_name"])
    user.refresh_from_db()
    assert user.token_version == 0


@pytest.mark.django_db
def test_filter_users_by_email_fallback():
    user = User.objects.create_user(username="ada", email="ada@example.com", password="x")
    backend = OIDCBackend()
    matches = backend.filter_users_by_claims({"sub": "new-sub", "email": "ada@example.com"})
    assert list(matches) == [user]


@pytest.mark.django_db
def test_filter_users_never_matches_an_account_bound_to_another_sub():
    User.objects.create_user(username="ada", email="ada@example.com", password="x", auth901_sub="sub-1")
    backend = OIDCBackend()
    assert not backend.filter_users_by_claims({"sub": "other-sub", "email": "ada@example.com"}).exists()


@pytest.mark.django_db
def test_update_user_sets_sub_and_names():
    user = User.objects.create_user(username="old", email="old@example.com", password="x")
    backend = OIDCBackend()
    backend.update_user(
        user,
        {
            "sub": "sub-9",
            "email": "new@example.com",
            "given_name": "Ada",
            "family_name": "Lovelace",
        },
    )
    user.refresh_from_db()
    assert user.auth901_sub == "sub-9"
    assert user.email == "new@example.com"
    assert user.first_name == "Ada"
    assert user.last_name == "Lovelace"
    assert user.username == "old"


@pytest.mark.django_db
def test_update_user_skips_name_claims_when_the_model_has_no_columns():
    """A host model without ``first_name``/``last_name`` must still sign in."""
    from tests.models import NamedlessUser

    user = NamedlessUser.objects.create(username="old", email="old@example.com")
    backend = OIDCBackend()
    backend.UserModel = NamedlessUser
    changed = backend.update_user(
        user,
        {
            "sub": "sub-name-less",
            "email": "new@example.com",
            "email_verified": True,
            "given_name": "Ada",
            "family_name": "Lovelace",
        },
    )
    changed.refresh_from_db()
    assert changed.auth901_sub == "sub-name-less"
    assert changed.email == "new@example.com"
    assert changed.email_verified_at is not None


def test_session_refresh_passes_anonymous_get():
    assert issubclass(SessionRefresh, MozillaSessionRefresh)

    def get_response(request):
        return HttpResponse("ok")

    middleware = SessionRefresh(get_response)
    request = RequestFactory().get("/")
    request.session = {}
    request.user = AnonymousUser()
    response = middleware(request)
    assert response.status_code == 200
    assert response.content == b"ok"


def test_bearer_authentication_uses_oidc_backend():
    user = User(username="ada", email="ada@example.com")
    auth = OIDCAuthentication()
    assert isinstance(auth.backend, OIDCBackend)
    auth.backend.get_or_create_user = lambda token, id_token, payload: user
    request = RequestFactory().get("/", HTTP_AUTHORIZATION="Bearer access-token")
    assert auth.authenticate(request) == (user, "access-token")
