from urllib.parse import parse_qs, urlparse

from django.test import RequestFactory, TestCase, override_settings

from django_jt.auth import sign_in


class LogoutUrlTests(TestCase):
    @override_settings(
        AUTH901_BASE_URL="https://auth.example.test/",
        AUTH901_CLIENT_ID="client-1",
        LOGOUT_REDIRECT_URL="https://app.example.test/",
    )
    def test_logout_targets_auth901s_api_logout_with_the_app_root(self):
        request = RequestFactory().get("/")
        url = sign_in.oidc_logout_url(request)
        parsed = urlparse(url)
        self.assertEqual(f"{parsed.scheme}://{parsed.netloc}{parsed.path}", "https://auth.example.test/api/logout")


class SafeNextPathTests(TestCase):
    def test_a_same_site_path_is_kept(self):
        request = RequestFactory().get("/", {"next": "/chart/?view=schedule"})
        self.assertEqual(sign_in.safe_next_path(request), "/chart/?view=schedule")

    def test_a_full_url_or_host_is_dropped(self):
        for hostile in ("https://evil.example/", "//evil.example/", "evil"):
            request = RequestFactory().get("/", {"next": hostile})
            self.assertEqual(sign_in.safe_next_path(request), "", hostile)

    def test_no_next_is_empty(self):
        self.assertEqual(sign_in.safe_next_path(RequestFactory().get("/")), "")


def _signed_in_request(monkeypatch):
    from types import SimpleNamespace

    cleared = []
    monkeypatch.setattr("django.contrib.auth.logout", lambda request: cleared.append(True))
    request = RequestFactory().post("/")
    request.session = {}
    request.user = SimpleNamespace(is_authenticated=True)
    return request, cleared


@override_settings(
    AUTH901_BASE_URL="https://auth.example.test",
    AUTH901_CLIENT_ID="client-1",
    LOGOUT_REDIRECT_URL="https://app.example.test/",
)
def test_end_web_session_returns_auth901s_logout_url(monkeypatch):
    request, cleared = _signed_in_request(monkeypatch)
    assert "/api/logout" in sign_in.end_web_session(request)
    assert cleared == [True]


@override_settings(AUTH901_BASE_URL="https://auth.example.test", LOGOUT_REDIRECT_URL="")
def test_logout_url_without_a_setting_lands_on_the_request_root():
    url = sign_in.oidc_logout_url(RequestFactory().get("/"))
    assert parse_qs(urlparse(url).query)["post_logout_redirect_uri"] == ["http://testserver/"]
