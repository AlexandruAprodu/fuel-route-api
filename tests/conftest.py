"""Fixtures shared by all tests."""

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from django.core.cache import caches

from integrations.geocoding.base import get_geocoder
from integrations.routing.base import get_routing_provider
from planner.config import get_planner_config
from planner.models import Station
from planner.services.trip_cache import get_trip_cache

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
    still get the object built from the old value, and a trip cache that
    failed in one test would still be skipped in the next.

    Yields:
        Nothing; the cached objects are dropped before and after the test.
    """
    factories = [
        get_geocoder,
        get_routing_provider,
        get_planner_config,
        get_trip_cache,
    ]
    for factory in factories:
        factory.cache_clear()
    yield
    for factory in factories:
        factory.cache_clear()


@pytest.fixture
def route_stations(db) -> dict[str, Station]:
    """Save the stations of SAMPLE_ROUTE, and two that must be ignored.

    On the 100th meridian, so their distances are exact:

        A  36 N   69.093 mi  $3.500
        B  40 N  345.467 mi  $3.000
        C  43 N  552.747 mi  $3.200

    Ignored: FAR, 26 mi east of the route, and CANADA, not a US station.

    With a full 50 gal tank (500 mi, 10 mpg) the cheapest plan is one stop
    at B: 19.093 gal, $57.28; fuel used 69.093 gal.

    Args:
        db: pytest-django's database access.

    Returns:
        The stations on the route, by name.
    """
    on_route = {
        "A": add_station("A", 36.0, "3.500"),
        "B": add_station("B", 40.0, "3.000"),
        "C": add_station("C", 43.0, "3.200"),
    }
    add_station("FAR", 40.0, "1.000", lng=-99.5)
    add_station("CANADA", 41.0, "0.500", country="CA")
    return on_route


def add_station(
    external_id: str,
    lat: float,
    price: str,
    lng: float = -100.0,
    country: str = "US",
) -> Station:
    """Save a station.

    Args:
        external_id: Its id in the source, also used in its name.
        lat: Its latitude.
        price: Its price, as text.
        lng: Its longitude; on the 100th meridian by default.
        country: Its country; the US by default.

    Returns:
        The station.
    """
    return Station.objects.create(
        source="opis",
        external_id=external_id,
        name=f"STATION {external_id}",
        address=f"EXIT {external_id}",
        city="Town",
        region="XX",
        country=country,
        fuel_price=Decimal(price),
        currency="USD",
        lat=lat,
        lng=lng,
    )


@pytest.fixture
def opis_sample_csv() -> Path:
    """Give the small OPIS CSV used by the import tests.

    It holds one row of each kind: valid, duplicate with a lower price,
    Canadian, invalid price, zero price and unknown city.

    Returns:
        The path of tests/fixtures/opis_sample.csv.
    """
    return FIXTURES / "opis_sample.csv"
