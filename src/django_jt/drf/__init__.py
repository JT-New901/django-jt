"""DRF helpers. drf-spectacular is optional here: its decorators import as no-ops when absent."""

__all__ = [
    "OpenApiAuthenticationExtension",
    "OpenApiParameter",
    "OpenApiTypes",
    "extend_schema",
]

try:
    from drf_spectacular.extensions import OpenApiAuthenticationExtension
    from drf_spectacular.types import OpenApiTypes
    from drf_spectacular.utils import OpenApiParameter, extend_schema
except ImportError:  # pragma: no cover - exercised only without the extra
    OpenApiAuthenticationExtension = None
    OpenApiTypes = None
    OpenApiParameter = None

    def extend_schema(*args, **kwargs):
        def decorator(cls):
            return cls

        return decorator
