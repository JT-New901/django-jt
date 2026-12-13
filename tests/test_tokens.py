from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import RequestFactory
from rest_framework.exceptions import AuthenticationFailed

from django_jt.auth import tokens

User = get_user_model()

_private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_public = _private.public_key()


@pytest.fixture(autouse=True)
def _verify_with_local_key(monkeypatch):
    """Verify with an in-process key instead of fetching Auth901's JWKS."""
    monkeypatch.setattr(tokens, "DECODE_KEY", _public)
    cache.clear()
    yield
    cache.clear()


def _token(**claims) -> str:
    now = datetime.now(UTC)
    payload = {
        "iss": "https://auth.example.test",
        "azp": "client-1",
        "sub": "sub-1",
        "email": "ada@example.com",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=1)).timestamp()),
        **claims,
    }
    return jwt.encode(payload, _private, algorithm="RS256")


@pytest.mark.usefixtures("_single_client")
class VerifyAccessTokenTests:
    def test_valid_token_returns_claims(self):
        claims = tokens.verify_access_token(_token())
        assert claims["sub"] == "sub-1"

    def test_wrong_issuer_is_refused(self):
        with pytest.raises(tokens.TokenError):
            tokens.verify_access_token(_token(iss="https://evil.example.test"))

    def test_expired_token_is_refused(self):
        past = datetime.now(UTC) - timedelta(hours=2)
        with pytest.raises(tokens.TokenError):
            tokens.verify_access_token(
                _token(iat=int(past.timestamp()), exp=int((past + timedelta(minutes=5)).timestamp()))
            )

    def test_empty_and_malformed_tokens_are_refused(self):
        for bad in ("", "   ", "not-a-token", "two words"):
            with pytest.raises(tokens.TokenError):
                tokens.verify_access_token(bad)

    def test_foreign_audience_is_refused(self):
        with pytest.raises(tokens.TokenError):
            tokens.verify_access_token(_token(azp="someone-elses-client"))


@pytest.fixture
def _single_client(settings):
    settings.OIDC_ISSUER = "https://auth.example.test"
    settings.OIDC_RP_CLIENT_ID = "client-1"
    settings.OIDC_SPA_CLIENT_ID = ""
    settings.OIDC_EXTRA_CLIENT_IDS = ()
    settings.OIDC_OP_USER_ENDPOINT = "https://auth.example.test/api/userinfo"


def test_accepted_client_ids_includes_configured_clients(settings):
    settings.OIDC_RP_CLIENT_ID = "client-1"
    settings.OIDC_SPA_CLIENT_ID = "spa-client"
    settings.OIDC_EXTRA_CLIENT_IDS = ("chart-client",)
    assert tokens.accepted_client_ids() == {"client-1", "spa-client", "chart-client"}
    assert tokens.audience_ok({"azp": "chart-client"})
    assert tokens.audience_ok({"aud": ["project", "spa-client"]})
    assert not tokens.audience_ok({"azp": "other"})


@pytest.mark.usefixtures("_single_client")
def test_with_profile_fills_missing_claims_from_userinfo(monkeypatch):
    calls = []

    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"sub": "sub-1", "email": "Ada@Example.com", "email_verified": True}

    def fake_get(url, headers=None, timeout=None):
        calls.append(url)
        return Reply()

    monkeypatch.setattr(tokens.requests, "get", fake_get)
    token = _token(email="")
    claims = tokens.with_profile(token, tokens.verify_access_token(token))
    assert claims["email"] == "Ada@Example.com"
    tokens.with_profile(token, {"sub": "sub-1", "exp": claims["exp"]})
    assert len(calls) == 1, "the profile is cached per token"


@pytest.mark.usefixtures("_single_client")
def test_with_profile_ignores_userinfo_for_another_sub(monkeypatch):
    class Reply:
        def raise_for_status(self):
            pass

        def json(self):
            return {"sub": "someone-else", "email": "evil@example.com"}

    monkeypatch.setattr(tokens.requests, "get", lambda *a, **k: Reply())
    claims = tokens.with_profile(_token(email=""), {"sub": "sub-1", "exp": 10**12})
    assert "email" not in claims


@pytest.mark.django_db
@pytest.mark.usefixtures("_single_client")
def test_account_problem_reports_inactive_and_on_hold(settings):
    settings.OIDC_ACCOUNT_ON_HOLD_FIELD = ""
    active = User.objects.create_user(username="ada", email="ada@example.com", password="x")
    assert tokens.account_problem(active) is None

    settings.OIDC_ACCOUNT_ON_HOLD_FIELD = "email"
    assert tokens.account_problem(active)[1] == "account_on_hold"

    settings.OIDC_ACCOUNT_ON_HOLD_FIELD = ""
    active.is_active = False
    assert tokens.account_problem(active)[1] == "user_inactive"


@pytest.mark.django_db
@pytest.mark.usefixtures("_single_client")
def test_bearer_authentication_maps_the_token_to_the_user():
    user = User.objects.create_user(
        username="ada", email="ada@example.com", password="x", auth901_sub="sub-1"
    )
    auth = tokens.OIDCAuthentication()
    request = RequestFactory().get("/", HTTP_AUTHORIZATION=f"Bearer {_token()}")
    assert auth.authenticate(request)[0] == user


@pytest.mark.django_db
@pytest.mark.usefixtures("_single_client")
def test_bearer_authentication_refuses_an_invalid_token():
    auth = tokens.OIDCAuthentication()
    request = RequestFactory().get("/", HTTP_AUTHORIZATION="Bearer not-a-token")
    with pytest.raises(AuthenticationFailed):
        auth.authenticate(request)


@pytest.mark.django_db
@pytest.mark.usefixtures("_single_client")
def test_bearer_authentication_refuses_a_stranger_with_the_backend_message():
    from django_jt.auth.oidc import OIDCBackend

    class InvitationBackend(OIDCBackend):
        no_account_message = "Ask for an invitation."

    auth = tokens.OIDCAuthentication()
    auth.backend_class = InvitationBackend
    request = RequestFactory().get("/", HTTP_AUTHORIZATION=f"Bearer {_token(sub='nobody', email='ghost@example.com')}")
    with pytest.raises(AuthenticationFailed) as raised:
        auth.authenticate(request)
    assert raised.value.detail.code == "no_account"


def test_bearer_authentication_ignores_requests_without_a_header():
    assert tokens.OIDCAuthentication().authenticate(RequestFactory().get("/")) is None
