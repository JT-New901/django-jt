"""Auth901 access tokens as the API credential (DRF Bearer), verified locally.

The page sends ``Authorization: Bearer <Auth901 access token>``. The token is checked against Auth901's
JWKS (no userinfo round-trip per request), its audience must be one of this deployment's clients, and the
identity is mapped to an invited user by ``django_jt.auth.oidc.OIDCBackend``.

A host customizes it with settings, not by rewriting the class:

``OIDC_ISSUER`` (required for issuer pinning), ``OIDC_SPA_CLIENT_ID`` / ``OIDC_EXTRA_CLIENT_IDS`` for
accepted audiences, ``OIDC_ACCOUNT_ON_HOLD_FIELD`` / ``OIDC_ACCOUNT_INACTIVE_FIELD`` for accounts that
mustn't sign in, and ``OIDC_DRF_AUTH_BACKEND`` for a different mapping backend.
"""

from __future__ import annotations

import hashlib
import logging
import time
from functools import lru_cache

import jwt
import requests
from django.conf import settings
from django.core.cache import cache
from django.utils.module_loading import import_string
from django.utils.translation import gettext_lazy as _
from rest_framework.authentication import BaseAuthentication, get_authorization_header
from rest_framework.exceptions import AuthenticationFailed

from django_jt.auth.oidc import PROFILE_CLAIMS
from django_jt.drf import OpenApiAuthenticationExtension

logger = logging.getLogger(__name__)

#: RSA public key used to verify tokens in tests. ``None`` = fetch the IdP's JWKS.
DECODE_KEY = None

#: Wording for a refused account; a host can override them (settings account_problem() reads them from here).
ON_HOLD_MESSAGE = _("This account is on hold. Contact your administrator.")
INACTIVE_MESSAGE = _("This account is switched off. Contact your administrator.")


def on_hold_message() -> str:
    return getattr(settings, "OIDC_ACCOUNT_ON_HOLD_MESSAGE", None) or str(ON_HOLD_MESSAGE)


def inactive_message() -> str:
    return getattr(settings, "OIDC_ACCOUNT_INACTIVE_MESSAGE", None) or str(INACTIVE_MESSAGE)


class TokenError(Exception):
    """The bearer token is missing, malformed, expired, or not for this client."""


@lru_cache(maxsize=1)
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(settings.OIDC_OP_JWKS_ENDPOINT, cache_jwk_set=True, lifespan=3600)


def reset_jwks_client() -> None:
    _jwks_client.cache_clear()


def accepted_client_ids() -> set[str]:
    """This backend's client, the SPA's public PKCE client, and any the host adds."""
    extra = getattr(settings, "OIDC_EXTRA_CLIENT_IDS", ()) or ()
    configured = (getattr(settings, "OIDC_RP_CLIENT_ID", ""), getattr(settings, "OIDC_SPA_CLIENT_ID", ""))
    return {c for c in (*configured, *extra) if c}


def audience_ok(claims: dict) -> bool:
    """The client id is in ``azp``, or in ``aud`` (a string or a list; Auth901 also lists the project id)."""
    ids = accepted_client_ids()
    if not ids:
        return False
    if claims.get("azp") in ids:
        return True
    aud = claims.get("aud")
    if isinstance(aud, str):
        return aud in ids
    return isinstance(aud, list) and any(a in ids for a in aud)


def verify_access_token(token: str) -> dict:
    """Return the verified claims, or raise :class:`TokenError`."""
    if not token or not isinstance(token, str) or " " in token.strip():
        raise TokenError("empty")
    token = token.strip()
    try:
        key = DECODE_KEY if DECODE_KEY is not None else _jwks_client().get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=["RS256"],
            issuer=getattr(settings, "OIDC_ISSUER", None),
            options={"verify_aud": False, "require": ["exp", "iat", "sub"]},
            leeway=30,
        )
    except (jwt.InvalidTokenError, jwt.PyJWKClientError, ValueError, KeyError, UnicodeError) as exc:
        raise TokenError(str(exc) or "invalid") from exc
    if not audience_ok(claims):
        raise TokenError("audience")
    return claims


def with_profile(token: str, claims: dict) -> dict:
    """Auth901's access tokens carry no email by default; the user is matched by ``sub`` and, on first
    sign-in, by email. When the token has no email, ask the IdP's userinfo once per token (cached until
    the token expires, at most 10 minutes). The answer is used only when its ``sub`` matches the token's."""
    if claims.get("email"):
        return claims
    key = "oidc:userinfo:" + hashlib.sha256(token.encode()).hexdigest()
    profile = cache.get(key)
    if profile is None:
        try:
            reply = requests.get(
                settings.OIDC_OP_USER_ENDPOINT, headers={"Authorization": f"Bearer {token}"}, timeout=5
            )
            reply.raise_for_status()
            body = reply.json()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("oidc.userinfo_failed error=%s", type(exc).__name__)
            return claims
        if not isinstance(body, dict) or body.get("sub") != claims.get("sub"):
            return claims
        profile = {k: body[k] for k in PROFILE_CLAIMS if k in body}
        ttl = max(1, min(600, int(claims.get("exp", 0)) - int(time.time())))
        cache.set(key, profile, ttl)
    return {**claims, **profile}


def account_problem(user) -> tuple[str, str] | None:
    """Why this account can't sign in right now, as ``(message, code)``, or None when it can."""
    if user is None:
        return None
    inactive_field = getattr(settings, "OIDC_ACCOUNT_INACTIVE_FIELD", "is_active")
    if inactive_field and not getattr(user, inactive_field, False):
        return inactive_message(), "user_inactive"
    hold_field = getattr(settings, "OIDC_ACCOUNT_ON_HOLD_FIELD", "")
    if hold_field and getattr(user, hold_field, None):
        return on_hold_message(), "account_on_hold"
    return None


class OIDCAuthentication(BaseAuthentication):
    """DRF: a verified Auth901 access token, mapped to the invited User."""

    www_authenticate_realm = "api"
    #: The mapping backend. A host subclasses this to use its own OIDCBackend override.
    backend_class = None

    def authenticate_header(self, request):
        return f'Bearer realm="{self.www_authenticate_realm}"'

    def authenticate(self, request):
        header = get_authorization_header(request)
        if not header:
            return None
        try:
            scheme, raw = header.split()
        except ValueError as exc:
            raise AuthenticationFailed(_("Invalid Authorization header."), code="bad_authorization_header") from exc
        if scheme.lower() != b"bearer":
            return None
        try:
            token = raw.decode("utf-8")
        except UnicodeError as exc:
            raise AuthenticationFailed(_("Invalid Authorization header."), code="bad_authorization_header") from exc
        try:
            claims = verify_access_token(token)
        except TokenError as exc:
            raise AuthenticationFailed(_("Invalid token."), code="token_not_valid") from exc
        claims = with_profile(token, claims)
        from django_jt.auth.oidc import OIDCBackend

        backend_class = self.backend_class
        if backend_class is None:
            backend_path = getattr(settings, "OIDC_DRF_AUTH_BACKEND", "")
            backend_class = import_string(backend_path) if backend_path else OIDCBackend
        if not issubclass(backend_class, OIDCBackend):
            backend_class = OIDCBackend
        backend = backend_class()
        try:
            user = backend.get_or_create_user(token, None, claims)
        except AuthenticationFailed:
            raise
        except Exception as exc:  # an IdP claim mismatch is a failed sign-in, not a 500
            raise AuthenticationFailed(_("Invalid token."), code="authentication_failed") from exc
        if user is None:
            raise AuthenticationFailed(str(backend.no_account_message), code="no_account")
        problem = account_problem(user)
        if problem is not None:
            raise AuthenticationFailed(problem[0], code=problem[1])
        return user, claims


if OpenApiAuthenticationExtension is not None:

    class OIDCScheme(OpenApiAuthenticationExtension):
        """OpenAPI: Bearer Auth901 access token."""

        target_class = "django_jt.auth.tokens.OIDCAuthentication"
        name = "oidcAuth"

        def get_security_definition(self, auto_schema):
            return {
                "type": "http",
                "scheme": "bearer",
                "bearerFormat": "JWT",
                "description": "Auth901 access token (Authorization: Bearer).",
            }
else:
    OIDCScheme = None
