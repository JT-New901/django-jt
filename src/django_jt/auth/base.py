"""Shared Auth901 settings helpers for OIDC invite and Casdoor sync."""

from __future__ import annotations

from django_jt.auth.defaults import _setting, auth901_base_url

AUTH901_HTTP_TIMEOUT = 15
#: Scope requested from Auth901's token endpoints when ``AUTH901_SERVICE_SCOPES`` is unset.
DEFAULT_SERVICE_SCOPES = "openid"

__all__ = [
    "AUTH901_HTTP_TIMEOUT",
    "DEFAULT_SERVICE_SCOPES",
    "auth901_base_url",
    "auth901_organization",
    "auth901_service_credentials",
    "link_auth901_sub",
    "service_scopes",
]


def service_scopes() -> str:
    """``AUTH901_SERVICE_SCOPES`` (shared by invite and sync), else ``DEFAULT_SERVICE_SCOPES``."""
    return (_setting("AUTH901_SERVICE_SCOPES") or DEFAULT_SERVICE_SCOPES).strip() or DEFAULT_SERVICE_SCOPES


def auth901_service_credentials() -> tuple[str, str]:
    client_id = (_setting("AUTH901_SERVICE_CLIENT_ID") or "").strip()
    client_secret = (_setting("AUTH901_SERVICE_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        client_id = (_setting("AUTH901_CLIENT_ID") or "").strip()
        client_secret = (_setting("AUTH901_CLIENT_SECRET") or "").strip()
    if not client_id or not client_secret:
        raise ValueError(
            "Set AUTH901_SERVICE_CLIENT_ID/SECRET or AUTH901_CLIENT_ID/SECRET for Auth901 service APIs."
        )
    return client_id, client_secret


def auth901_organization(*, required: bool = False) -> str:
    org = (
        (_setting("AUTH901_ORGANIZATION") or _setting("AUTH901_ORGANIZATION_ID") or "")
        .strip()
    )
    if required and not org:
        raise ValueError("AUTH901_ORGANIZATION (or AUTH901_ORGANIZATION_ID) is required.")
    return org


def link_auth901_sub(user, sub: str) -> None:
    if hasattr(user, "auth901_sub"):
        user.auth901_sub = sub
        user.save(update_fields=["auth901_sub"])
