from django.contrib.auth.models import AbstractUser
from django.db import models


class Auth901UserMixin(AbstractUser):
    """Username-login user with an Auth901 subject (``auth901_sub``).

    Host projects subclass this and set ``AUTH_USER_MODEL``.
    """

    auth901_sub = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        unique=True,
        editable=False,
        db_index=True,
        help_text="The unique identifier for the user in the Auth901 system",
    )

    class Meta(AbstractUser.Meta):
        abstract = True


class SessionVersionMixin(models.Model):
    """End a user's existing sessions when what they may do changes.

    ``token_version`` is part of the invitation HMAC and the Django admin session hash (override
    ``_get_session_auth_hash`` to include it), so a bump invalidates both. Auth901 bearer tokens are
    not part of this: they are refused per request by ``django_jt.auth.tokens.account_problem``.
    A host sets ``session_fields`` to the fields that matter to it, and lists this mixin before
    ``Auth901UserMixin`` in the bases (it must win over ``AbstractBaseUser``'s session hash).
    """

    token_version = models.PositiveIntegerField(default=0)
    #: Changing any of these fields adds one to ``token_version``.
    session_fields: tuple[str, ...] = ("is_active", "email")

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        self.bump_token_version_on_access_change(kwargs)
        return super().save(*args, **kwargs)

    def bump_token_version_on_access_change(self, kwargs) -> None:
        fields = tuple(self.session_fields)
        update_fields = kwargs.get("update_fields")
        if self.pk is None or (update_fields is not None and not set(update_fields) & set(fields)):
            return
        before = type(self).objects.filter(pk=self.pk).values(*fields, "token_version").first()
        if before is None or all(before[name] == getattr(self, name) for name in fields):
            return
        self.token_version = before["token_version"] + 1
        if update_fields is not None:
            kwargs["update_fields"] = [*update_fields, "token_version"]

    def _get_session_auth_hash(self, secret=None):
        """Django's session check (the admin site): its usual HMAC of the password, plus the token
        version once it moved, so ending sessions also ends admin sessions (and nobody's session ends
        just because this release shipped)."""
        from django.utils.crypto import salted_hmac

        material = self.password if not self.token_version else f"{self.password}:tv{self.token_version}"
        return salted_hmac(
            "django.contrib.auth.models.AbstractBaseUser.get_session_auth_hash",
            material,
            secret=secret,
            algorithm="sha256",
        ).hexdigest()
