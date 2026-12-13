from collections.abc import Callable
from typing import ClassVar

from django.db.models import Q
from django_filters import rest_framework as dj_filters
from rest_framework.filters import BaseFilterBackend
from rest_framework.filters import SearchFilter as SearchFilter_

from django_jt.mixins.models import NameModelMixin


class BaseModelFilterSet(dj_filters.FilterSet):
    """What every list gets on top of its own filters: ``?created_at_after=`` / ``?created_at_before=``.

    Not meant to be a view's ``filterset_class`` by itself (it has no model): :class:`FilterBackend`
    builds each view's FilterSet on top of it from ``filterset_fields``.
    """

    created_at = dj_filters.DateFromToRangeFilter()

    class Meta:
        abstract = True


def _model_has_field(model, name: str) -> bool:
    from django.core.exceptions import FieldDoesNotExist

    try:
        model._meta.get_field(name)
    except FieldDoesNotExist:
        return False
    return True


class FilterBackend(dj_filters.DjangoFilterBackend):
    """django-filter's backend, made to honor ``filterset_fields`` on every view.

    * no ``filterset_class`` (or the bare ``BaseModelFilterSet``): a FilterSet for the view's model built
      on :class:`BaseModelFilterSet` with ``filterset_fields`` (plus ``created_at`` ranges when the model
      has that field);
    * an explicit ``filterset_class`` and ``filterset_fields`` too: the explicit class, extended with any
      listed field it doesn't already filter on (its own declared filters win);
    * an explicit ``filterset_class`` alone: used as is.
    """

    filterset_base = BaseModelFilterSet

    def get_filterset_class(self, view, queryset=None):
        filterset_class = getattr(view, "filterset_class", None)
        if filterset_class is BaseModelFilterSet:
            filterset_class = None
        fields = getattr(view, "filterset_fields", None) or []
        if not isinstance(fields, dict):
            fields = list(fields)

        if filterset_class is not None:
            missing = [f for f in fields if f not in filterset_class.base_filters]
            if not missing or queryset is None:
                return super().get_filterset_class(view, queryset)
            own_meta = getattr(filterset_class, "Meta", object)
            own_fields = getattr(own_meta, "fields", None) or []
            if isinstance(own_fields, str):
                return super().get_filterset_class(view, queryset)
            if isinstance(own_fields, dict) or isinstance(fields, dict):
                merged = (
                    {name: ["exact"] for name in own_fields}
                    if not isinstance(own_fields, dict)
                    else {}
                )
                merged.update(own_fields if isinstance(own_fields, dict) else {})
                merged.update(
                    {
                        name: (fields[name] if isinstance(fields, dict) else ["exact"])
                        for name in missing
                    }
                )
            else:
                merged = list(own_fields) + [f for f in missing if f not in own_fields]
            model = filterset_class._meta.model or queryset.model
            meta = type("Meta", (own_meta,), {"model": model, "fields": merged})
            return type(
                f"{filterset_class.__name__}WithFields",
                (filterset_class,),
                {"Meta": meta},
            )

        if queryset is None:
            return None
        model = queryset.model
        has_created_at = _model_has_field(model, "created_at")
        if not fields and not has_created_at:
            return None
        attrs: dict = {}
        if not has_created_at:
            attrs["created_at"] = None
        attrs["Meta"] = type(
            "Meta", (self.filterset_base.Meta,), {"model": model, "fields": fields}
        )
        return type(f"{model.__name__}AutoFilterSet", (self.filterset_base,), attrs)


class SearchFilter(SearchFilter_):
    """DRF search over the view's ``search_fields``, plus ``id``, ``name`` on
    :class:`~django_jt.mixins.models.NameModelMixin` models, and any field the client lists in
    ``?search_fields=``.

    ``?search_fields=`` names model fields, so it is an oracle: a host exposing sensitive or
    cross-tenant columns should drop the query-string branch (or set its own backend).
    """

    def get_search_fields(self, view, request):
        fields = set(super().get_search_fields(view, request) or ()) | {"id"}
        serializer = getattr(view, "serializer_class", None)
        model = getattr(getattr(serializer, "Meta", None), "model", None)
        if isinstance(model, type) and issubclass(model, NameModelMixin):
            fields.add("name")
        if requested := request.query_params.get("search_fields"):
            fields.update(name.strip() for name in requested.split(","))
        return fields


class ExtendedSearchFilter(SearchFilter):
    """DRF search over ``search_fields``, ORed with ``extra_search_fields`` (``__icontains`` per term).

    Both halves stay inside the queryset the view was given, so an audience-scoped list cannot
    surface rows the scope excluded.
    """

    extra_search_fields: ClassVar[list[str]] = []

    def filter_queryset(self, request, queryset, view):
        scoped = queryset
        queryset = super().filter_queryset(request, queryset, view)

        search_terms = self.get_search_terms(request)
        extra_fields = getattr(view, "extra_search_fields", self.extra_search_fields)

        if not search_terms or not extra_fields:
            return queryset

        or_filter = Q()
        for term in search_terms:
            for field in extra_fields:
                or_filter |= Q(**{f"{field}__icontains": term})

        return (queryset | scoped.filter(or_filter)).distinct()


class AudienceFilter(BaseFilterBackend):
    """Scope list querysets by ``view.audience_lookups`` keyed on ``request.user.user_role``."""

    def filter_queryset(self, request, queryset, view):
        user = request.user
        if not view.authentication_classes:
            return queryset
        role = getattr(user, "user_role", None)
        audience_lookups = getattr(view, "audience_lookups", None) or {}
        if role is None or role not in audience_lookups:
            return queryset
        entry = audience_lookups[role]
        if isinstance(entry, Callable):
            return queryset.filter(entry(user))
        return queryset.filter(**{entry: user})
