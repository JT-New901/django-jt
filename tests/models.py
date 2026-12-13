from django.contrib.auth.models import UserManager
from django.db import models

from django_jt.auth import Auth901UserMixin, SessionVersionMixin
from django_jt.mixins.models import NameModelMixin


class User(SessionVersionMixin, Auth901UserMixin):
    pass


class NamedlessUser(models.Model):
    """A host user without ``first_name``/``last_name`` columns (e.g. new901-admin)."""

    username = models.CharField(max_length=150, unique=True)
    email = models.EmailField(blank=True)
    auth901_sub = models.CharField(max_length=255, null=True, blank=True, unique=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    first_name = None
    last_name = None

    objects = UserManager()

    class Meta:
        app_label = "tests"


class Item(NameModelMixin):
    class Meta:
        app_label = "tests"


class TimedItem(models.Model):
    name = models.CharField(max_length=64)
    due_at = models.DateTimeField()

    class Meta:
        app_label = "tests"
