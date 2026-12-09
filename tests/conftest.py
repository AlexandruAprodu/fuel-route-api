"""Fixtures shared by all tests."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from django.core.cache import caches

from integrations.geocoding.base import get_geocoder
from planner.config import get_planner_config

FIXTURES = Path(__file__).parent / "fixtures"
LOCMEM = "django.core.cache.backends.locmem.LocMemCache"


@pytest.fixture(autouse=True)
def isolated_cache(settings) -> Iterator[None]:
    """Give every test fresh in-memory caches instead of Redis.

    No Redis is needed to run the tests, and no cached value leaks from
    one test to the next.

    Args:
        settings: pytest-django's settings override.

    Yields:
        Nothing; the caches are cleared again after the test.
    """
    settings.CACHES = {
        "default": {"BACKEND": LOCMEM, "LOCATION": "default"},
        "trips": {"BACKEND": LOCMEM, "LOCATION": "trips"},
    }
    for alias in settings.CACHES:
        caches[alias].clear()
    yield
    for alias in settings.CACHES:
        caches[alias].clear()


@pytest.fixture(autouse=True)
def fresh_settings_objects() -> Iterator[None]:
    """Rebuild the objects built once per process from settings.

    Without this, a test that overrides a setting (e.g. GEOCODER) would
    still get the object built from the old value.

    Yields:
        Nothing; the cached objects are dropped before and after the test.
    """
    get_geocoder.cache_clear()
    get_planner_config.cache_clear()
    yield
    get_geocoder.cache_clear()
    get_planner_config.cache_clear()


@pytest.fixture
def opis_sample_csv() -> Path:
    """Give the small OPIS CSV used by the import tests.

    It holds one row of each kind: valid, duplicate with a lower price,
    Canadian, invalid price, zero price and unknown city.

    Returns:
        The path of tests/fixtures/opis_sample.csv.
    """
    return FIXTURES / "opis_sample.csv"
