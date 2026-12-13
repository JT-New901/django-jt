from unittest.mock import MagicMock

import pytest

from django_jt.filters import ExtendedSearchFilter
from tests.models import Item


class _View:
    serializer_class = None
    search_fields = ["name"]
    extra_search_fields = ["name"]
    queryset = Item.objects.all()


def _request(term: str) -> MagicMock:
    request = MagicMock()
    request.query_params.get.side_effect = lambda key, default="": term if key == "search" else default
    return request


@pytest.mark.django_db
def test_extra_fields_stay_inside_the_scoped_queryset():
    Item.objects.create(name="visible")
    hidden = Item.objects.create(name="hidden")

    scoped = Item.objects.exclude(pk=hidden.pk)
    result = ExtendedSearchFilter().filter_queryset(_request("hidden"), scoped, _View())

    assert list(result) == []


@pytest.mark.django_db
def test_extra_fields_widen_the_match_within_scope():
    Item.objects.create(name="alpha")
    Item.objects.create(name="beta")

    result = ExtendedSearchFilter().filter_queryset(_request("beta"), Item.objects.all(), _View())

    assert list(result.values_list("name", flat=True)) == ["beta"]
