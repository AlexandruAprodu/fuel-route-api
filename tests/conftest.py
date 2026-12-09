"""Fixtures shared by all tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from django.core.cache import caches

from integrations.geocoding.base import get_geocoder
from integrations.routing.base import get_routing_provider
from planner.config import get_planner_config

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def isolated_cache() -> Iterator[None]:
    """Start and end every test with empty caches.

    The test settings keep the caches in memory, so no Redis is needed;
    clearing them keeps a cached value from leaking into the next test.

    Yields:
        Nothing; the caches are cleared again after the test.
    """
    for cache in caches.all():
        cache.clear()
    yield
    for cache in caches.all():
        cache.clear()


@pytest.fixture(autouse=True)
def fresh_settings_objects() -> Iterator[None]:
    """Rebuild the objects built once per process from settings.

    Without this, a test that overrides a setting (e.g. GEOCODER) would
    still get the object built from the old value.

    Yields:
        Nothing; the cached objects are dropped before and after the test.
    """
    factories = [get_geocoder, get_routing_provider, get_planner_config]
    for factory in factories:
        factory.cache_clear()
    yield
    for factory in factories:
        factory.cache_clear()


@pytest.fixture
def opis_sample_csv() -> Path:
    """Give the small OPIS CSV used by the import tests.

    It holds one row of each kind: valid, duplicate with a lower price,
    Canadian, invalid price, zero price and unknown city.

    Returns:
        The path of tests/fixtures/opis_sample.csv.
    """
    return FIXTURES / "opis_sample.csv"
