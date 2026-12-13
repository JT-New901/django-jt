from rest_framework.renderers import JSONRenderer


class SuccessJsonResponse(JSONRenderer):
    """The default renderer for pure API hosts: plain JSON, with DRF's browsable API off."""
