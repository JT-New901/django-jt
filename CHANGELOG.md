# Changelog

## 0.4.1

- **Auth901 fix:** `OIDCBackend.update_user` writes a profile claim only when the host's user model has a matching concrete field. It persists changes with `queryset.update()`, so a model that disables `first_name`/`last_name` (`= None`, as new901-admin does) previously failed sign-in with `FieldDoesNotExist`. `auth901_sub`, `email`, `email_verified_at` and—when the columns exist—the name claims are still synced.

## 0.4.0

- **Auth901:** `auth.tokens` verifies Auth901 access tokens locally (JWKS, issuer pin, accepted client ids) with `OIDCAuthentication` / `OIDCScheme`, `account_problem` (settings `OIDC_ACCOUNT_ON_HOLD_FIELD`, `OIDC_ACCOUNT_INACTIVE_FIELD`), `with_profile` (one cached userinfo per token) and `OIDC_EXTRA_CLIENT_IDS` for extra accepted audiences.
- **Auth901:** `OIDCBackend` matches `auth901_sub` then email (never taking over an account bound to another sub), never creates users, syncs profile claims without `save()` (`PROFILE_CLAIMS`, with a unique-email guard), and raises `AuthenticationFailed` with the overridable `no_account_message`. It reuses already-verified claims in `get_userinfo` and exposes a `validate_claims(user, claims)` hook. **Behavior change:** `update_user` no longer copies `preferred_username` onto `user.username`; the host names accounts, the IdP does not rename them.
- **Auth901:** `auth.sign_in` is the one place that knows Auth901's sign-out URLs: `oidc_logout_url` (`/api/logout`, post-logout URI from `LOGOUT_REDIRECT_URL`), `end_web_session` (clear Django's session, return that URL), and `safe_next_path` (same-site `?next=` only). `auth.defaults.provider_logout` (`OIDC_OP_LOGOUT_URL_METHOD`) delegates to it, replacing the `/oidc/v1/end_session` URL Auth901 never served.
- **Filters:** `ExtendedSearchFilter` ORs `extra_search_fields` into the queryset it was given instead of the view's unscoped `queryset` (fixes a cross-tenant leak on audience-scoped lists).
- **Filters:** `SearchFilter` also searches `id` and (for `NameModelMixin` models) `name`, and still accepts `?search_fields=`; its docstring now warns that the query-string form is an oracle over any column.
- **Removed:** `exceptions.ScrappingException` (unused here; hosts keep their own copy). `auth.defaults.session_settings` (no host used it; set the `SESSION_*` / `CSRF_*` values directly).
- **Auth901:** the service scope shared by invite and sync is `auth.base.service_scopes()`; both endpoints now default to `openid` (invite previously asked for a Zitadel-specific scope). `auth.auth901_sync.DEFAULT_SERVICE_SCOPE` and `auth.oidc.DEFAULT_SERVICE_SCOPES` are gone; import `DEFAULT_SERVICE_SCOPES` from `auth.base` if you need the constant.
- **Models:** `SessionVersionMixin` bumps `token_version` when a configured field changes and folds it into `_get_session_auth_hash`, so a host's user invalidation is one base class. List it before `Auth901UserMixin`.
- **OpenAPI UI:** `SpectacularElementsView` and `SpectacularRapiDocView` share a `SchemaDocView` base (no duplicated schema-URL logic), and the optional drf-spectacular imports (including a no-op `extend_schema`) live in `django_jt.drf` next to the views that use them.

## 0.3.4

- **Auth901:** `sync_auth901_users` ensures `AUTH901_APPLICATION` membership on every synced user (idempotent `add-user-application` grant, existing users included). New users still get `signupApplication`; existing users keep theirs. Grant failures log a warning without breaking the `auth901_sub` link. Dry-run reports `would grant <app> membership` with zero grant POSTs.

## 0.3.3

- **BREAKING:** `BaseModelViewSet` uses **`action_serializers`** only for per-action serializer maps; the `serializers` class attribute is no longer read. Migrate viewsets that set `serializers = {...}` to `action_serializers`.

## 0.3.2

- **Auth901:** When `auth901_oidc_enabled()`, prepend `django_jt/templates` so `/admin/login/` shows OIDC-only login (Backstage UI when `backstage` is installed, minimal stock fallback otherwise). System check `django_jt.E002` when OIDC is on but `mozilla_django_oidc` is missing from `INSTALLED_APPS`.

## 0.3.1

- **Ordering:** `ProximityOrderingFilter` — `?ordering==date_field` for closest date/datetime (PostgreSQL `Extract` epoch); nulls-last on other terms.
- **Pagination:** `StandardLimitOffsetPagination`, `StandardCursorPagination`.
- **Serializers:** `ContentTypeByNameSerializer` (`app_label.model` ↔ `ContentType`).
- **Helpers:** `format_duration_hhmmss`, `format_duration_hhmmday` on package root.
- **Auth901:** `auth901_service_credentials()` falls back to `AUTH901_CLIENT_ID` / `AUTH901_CLIENT_SECRET` when `AUTH901_SERVICE_*` is unset (local shared Casdoor app; prod can still set a dedicated M2M client).
- **Auth901:** Optional `AUTH901_APPLICATION` sets Casdoor `signupApplication` on users created by sync.
- **Auth901:** Sync options are CLI-only (`--initial-password`, `--dry-run`, `--repair`, `--require-password-change`); removed `AUTH901_SYNC_INITIAL_PASSWORD` and `auth901_sync_initial_password()`.

## 0.3.0

- **OIDC:** `auth901_oidc_enabled()` in `auth.defaults` — browser OIDC when `AUTH901_CLIENT_ID` is set and `mozilla_django_oidc` is installed; `apply_oidc_defaults` and `/oidc/` routes gated the same way. JWT hosts leave the client id unset.
- **Email:** Gmail and Microsoft Graph backends, recipient override helper, built-in Celery queue when eager or worker ping succeeds (else sync send), shared tasks, `gmail_oauth_token` / `graph_auth` commands.
- **DRF:** Serializer image URL helpers, `OptimizedImageField` / `images.py`, `validate_app_env` check, `OverrideContentTypeMiddleware`.
- **Analytics** (`analytics` extra, included in `[all]`): `DataType`, pydantic `AnalyticsData` / `AnalyticsDataItem`, `AnalyticsDataViewMixin`, `AnalyticsGraphViewMixin`.
- **Export:** `ExportMixin` (`export/xlsx` via Polars + StyleFrame).
- **Permissions:** `AdminOnly` with `DJANGO_JT_ADMIN_ROLES` (default `admin`).
- **Filters:** `AudienceFilter` for `view.audience_lookups`; `AudienceFilterFn` protocol on `BaseListView`.
- **`[all]` extra:** Pillow, Google client libraries, MSAL, plus analytics deps (pydantic, polars, styleframe).
- **Consumers:** django-template reference host uses this package; product backends can migrate vendored `app.utils` to `django_jt.*` incrementally.
- **Celery email:** `send_gmail_emails` / `send_graph_emails` register in `DjangoJTConfig.ready()`; hosts need not duplicate tasks in `app.tasks`.
- **Health:** `django_jt.health.liveness` and `readiness` (DB + optional Redis broker).
- **OpenAPI UI:** `django_jt.drf.spectacular.SpectacularElementsView` and `SpectacularRapiDocView`.
- **Docs:** Removed unused `unported/` archive (tenancy/L1 snapshots); no API change.

## 0.2.0

- Auth901 sync, invite, Postmaster backend, request id, core DRF mixins.
