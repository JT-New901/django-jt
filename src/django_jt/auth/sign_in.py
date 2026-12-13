"""Where a web app's sign-in and sign-out point, in one place.

Auth901 (Casdoor) is the identity provider. The server runs Auth901's code flow and keeps the result in
an httpOnly session cookie (the page never holds a token); a page that signs in itself with PKCE keeps
the token and only verifies it on the backend. Everything that knows Auth901's URL layout lives here.
"""

from urllib.parse import urlencode

from django.conf import settings

from django_jt.auth.defaults import _setting, auth901_base_url


def logout_landing(request) -> str:
    """Where the browser lands after sign-out, as an absolute URL (``LOGOUT_REDIRECT_URL``, else the app root)."""
    landing = getattr(settings, "LOGOUT_REDIRECT_URL", "") or "/"
    return request.build_absolute_uri(landing) if landing.startswith("/") else landing


def safe_next_path(request, name: str = "next") -> str:
    """The path to return to after signing in (``?next=``), or "".

    Only a same-site path is kept: a full URL or a protocol-relative ``//host`` would turn the
    sign-in link into an open redirect.
    """
    candidate = (request.GET.get(name) or "").strip()
    if not candidate.startswith("/") or candidate.startswith("//"):
        return ""
    return candidate


def oidc_logout_url(request) -> str:
    """Auth901's RP-initiated logout URL (``OIDC_OP_LOGOUT_URL_METHOD``).

    Auth901 serves /api/logout and redirects back to the registered post_logout_redirect_uri (its Casdoor
    front end has no /oidc/v1/end_session route).

    No id_token_hint: Auth901 looks the hint up in its token table and answers a stale one (expired, or
    already signed out) with a JSON error instead of the redirect. The browser still carries Auth901's own
    session cookie, so it ends that session; client_id alone is enough to resolve the application.
    """
    params = {
        "client_id": _setting("AUTH901_CLIENT_ID", "") or "",
        "post_logout_redirect_uri": logout_landing(request),
    }
    return f"{auth901_base_url()}/api/logout?{urlencode(params)}"


def end_web_session(request) -> str:
    """Clear the Django session and return where the browser goes next.

    Auth901's logout URL: it ends the IdP session too, then returns to the post-logout URI
    (``logout_landing``). The host audits the sign-out itself.
    """
    from django.contrib.auth import logout

    url = oidc_logout_url(request)
    logout(request)
    return url
