from django.contrib.auth.backends import ModelBackend


class StatusBackend(ModelBackend):
    """ModelBackend kept as the hook for host-specific gates (e.g. an access-halt flag).

    Subclass and deny in ``authenticate`` after ``super()``; today it just defers to Django.
    """
