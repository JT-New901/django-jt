import requests
from django.core.exceptions import SuspiciousOperation
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from mozilla_django_oidc.auth import OIDCAuthenticationBackend
from mozilla_django_oidc.contrib.drf import (
    OIDCAuthentication as MozillaOIDCAuthentication,
)
from mozilla_django_oidc.middleware import SessionRefresh as MozillaSessionRefresh
from rest_framework import status
from rest_framework.exceptions import APIException

from django_jt.auth.base import (
    AUTH901_HTTP_TIMEOUT,
    auth901_base_url,
    auth901_organization,
    auth901_service_credentials,
    service_scopes,
)

__all__ = [
    "Auth901Unavailable",
    "OIDCAuthentication",
    "OIDCBackend",
    "PROFILE_CLAIMS",
    "SessionRefresh",
    "invite_user",
]

#: Claim names copied onto the user on sign-in. Each is written only when the host's user model has a
#: matching concrete field, so a model that drops a name column (e.g. ``first_name = None``) is skipped
#: instead of failing the whole sign-in.
PROFILE_CLAIMS = ("email", "email_verified", "given_name", "family_name", "name", "locale")


class Auth901Unavailable(APIException):
    status_code = status.HTTP_502_BAD_GATEWAY
    default_detail = "Auth901 didn't complete that invite."
    default_code = "auth901_unavailable"


def _access_token() -> str:
    try:
        client_id, client_secret = auth901_service_credentials()
    except ValueError:
        raise Auth901Unavailable() from None
    token_url = f"{auth901_base_url()}/oauth/v2/token"
    try:
        reply = requests.post(
            token_url,
            data={
                "grant_type": "client_credentials",
                "client_id": client_id,
                "client_secret": client_secret,
                "scope": service_scopes(),
            },
            timeout=AUTH901_HTTP_TIMEOUT,
        )
        reply.raise_for_status()
        access = (reply.json() or {}).get("access_token")
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise Auth901Unavailable() from exc
    if not access:
        raise Auth901Unavailable()
    return access


def invite_user(email: str, given_name: str, family_name: str) -> str:
    """Create a human user in Auth901 and email them an invite. Returns their subject."""
    payload = {
        "username": email,
        "human": {
            "profile": {"givenName": given_name, "familyName": family_name},
            "email": {"email": email, "sendCode": {}},
        },
    }
    organization_id = auth901_organization(required=False)
    if organization_id:
        payload["organizationId"] = organization_id
    token = _access_token()
    try:
        reply = requests.post(
            f"{auth901_base_url()}/v2/users/new",
            json=payload,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
            },
            timeout=AUTH901_HTTP_TIMEOUT,
        )
        reply.raise_for_status()
        data = reply.json() or {}
    except (requests.RequestException, ValueError, TypeError) as exc:
        raise Auth901Unavailable() from exc
    user_id = data.get("id") or data.get("userId")
    if not user_id:
        raise Auth901Unavailable()
    return str(user_id)


class OIDCBackend(OIDCAuthenticationBackend):
    """Map an Auth901 identity to the project's user: match on ``auth901_sub``, then email.

    Signing in never creates an account (the project invites people first), and the Auth901 claims are
    written onto the matched user. A host overrides ``validate_claims`` for its own policy and may point
    ``OIDC_ACCOUNT_ON_HOLD_FIELD`` / ``OIDC_ACCOUNT_INACTIVE_FIELD`` at fields it checks on sign-in. An
    unmatched identity gets ``AuthenticationFailed(no_account_message)`` from the DRF bearer class
    (``django_jt.auth.tokens``); the browser callback simply refuses to log anyone in.
    """

    #: Wording a host can override for an identity that matches no account.
    no_account_message = _("No account matches this sign-in. Ask your administrator for an invitation.")

    def verify_claims(self, claims):
        """A claims set without a subject or email can't identify anyone (mozilla would still
        accept it and fall through to email matching)."""
        return bool((claims.get("sub") or "").strip() and self._email(claims))

    def filter_users_by_claims(self, claims):
        sub = (claims.get("sub") or "").strip()
        if sub and hasattr(self.UserModel, "auth901_sub"):
            users = self.UserModel.objects.filter(auth901_sub=sub)
            if users.exists():
                return users
        email = self._email(claims)
        if email:
            candidates = self.UserModel.objects.filter(email__iexact=email)
            if sub and hasattr(self.UserModel, "auth901_sub"):
                # An account already bound to another subject is never taken over by email.
                candidates = candidates.filter(Q(auth901_sub__isnull=True) | Q(auth901_sub=sub))
            return candidates
        return self.UserModel.objects.none()

    def get_userinfo(self, access_token, id_token, payload):
        """Use already-verified claims when they identify the user; else ask Auth901.

        The DRF bearer path verified the access token and passes its claims as ``payload``; the
        browser callback verified the id_token the same way. Auth901 may still hand back an opaque
        access token that cannot be decoded, so fall back to the userinfo endpoint.
        """
        if payload and (payload.get("sub") or "").strip() and self._email(payload):
            return payload
        return super().get_userinfo(access_token, id_token, payload)

    def create_user(self, claims):
        return None  # nobody is created by signing in

    def validate_claims(self, user, claims):
        """Extra check after the user is matched; return False to refuse. A host overrides this."""
        return True

    def update_user(self, user, claims):
        """Bind ``sub`` on first sign-in; Auth901's claims win for email, names and verified.

        Saved with ``update()``, not ``user.save()``: an email change from the IdP must not end the
        session running this request. A claim is only written when the user model actually has that
        concrete field, so hosts that omit ``first_name``/``last_name`` still sign in.
        """
        if not self.validate_claims(user, claims):
            raise SuspiciousOperation("Sign-in refused by validate_claims")
        fields = {f.name for f in self.UserModel._meta.concrete_fields}
        email = self._email(claims)
        changes = {}
        if "auth901_sub" in fields and not user.auth901_sub and claims.get("sub"):
            changes["auth901_sub"] = claims["sub"].strip()
        if email and email != user.email:
            changes["email"] = email
        if "first_name" in fields and claims.get("given_name") and claims["given_name"] != user.first_name:
            changes["first_name"] = claims["given_name"]
        if "last_name" in fields and claims.get("family_name") and claims["family_name"] != user.last_name:
            changes["last_name"] = claims["family_name"]
        if claims.get("email_verified") and "email_verified_at" in fields and user.email_verified_at is None:
            changes["email_verified_at"] = timezone.now()
        if not changes:
            return user
        if "email" in changes:
            taken = self.UserModel.objects.filter(email__iexact=changes["email"]).exclude(pk=user.pk).exists()
            if taken:
                raise SuspiciousOperation("Auth901 email already belongs to another account")
        self.UserModel.objects.filter(pk=user.pk).update(**changes)
        for name, value in changes.items():
            setattr(user, name, value)
        return user

    def _email(self, claims) -> str:
        return self.UserModel.objects.normalize_email(claims.get("email") or "").lower()


class OIDCAuthentication(MozillaOIDCAuthentication):
    """DRF Bearer auth that resolves the user through ``OIDCBackend``."""

    def __init__(self, backend=None):
        super().__init__(backend=backend or OIDCBackend())


class SessionRefresh(MozillaSessionRefresh):
    """Renew an expired Auth901 browser session. Place after AuthenticationMiddleware.

    Keep ``/api/`` in ``OIDC_EXEMPT_URLS``: a fetch can't follow a redirect to Auth901.
    """
