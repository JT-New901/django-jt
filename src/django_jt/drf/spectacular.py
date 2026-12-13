from drf_spectacular.plumbing import get_relative_url, set_query_parameters
from drf_spectacular.settings import spectacular_settings
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import AUTHENTICATION_CLASSES
from rest_framework.renderers import TemplateHTMLRenderer
from rest_framework.response import Response
from rest_framework.reverse import reverse
from rest_framework.views import APIView


class SchemaDocView(APIView):
    """Base for the CDN-hosted API doc pages: resolve the schema URL, render a template."""

    renderer_classes = [TemplateHTMLRenderer]
    permission_classes = spectacular_settings.SERVE_PERMISSIONS
    authentication_classes = AUTHENTICATION_CLASSES
    url_name = "schema"
    url = None
    title = spectacular_settings.TITLE

    def schema_context(self, request) -> dict:
        """Template context; subclasses add their CDN assets."""
        raise NotImplementedError

    @extend_schema(exclude=True)
    def get(self, request, *args, **kwargs):
        return Response(
            data={
                "title": self.title,
                **self.schema_context(request),
                "schema_url": self._get_schema_url(request),
            },
            template_name=self.template_name,
        )

    def _get_schema_url(self, request):
        schema_url = self.url or get_relative_url(reverse(self.url_name, request=request))
        return set_query_parameters(
            url=schema_url,
            lang=request.GET.get("lang"),
            version=request.GET.get("version"),
        )


class SpectacularElementsView(SchemaDocView):
    template_name = "elements.html"

    def schema_context(self, request) -> dict:
        return {
            "js_dist": "https://unpkg.com/@stoplight/elements/web-components.min.js",
            "css_dist": "https://unpkg.com/@stoplight/elements/styles.min.css",
        }


class SpectacularRapiDocView(SchemaDocView):
    template_name = "rapidoc.html"

    def schema_context(self, request) -> dict:
        return {"dist": "https://cdn.jsdelivr.net/npm/rapidoc@latest"}
