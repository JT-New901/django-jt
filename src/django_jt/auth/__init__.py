__all__ = ["Auth901UserMixin", "SessionVersionMixin"]


def __getattr__(name):
    if name in __all__:
        from django_jt.auth import models

        return getattr(models, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
