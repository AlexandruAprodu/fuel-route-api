"""Checks on the real files: the Spotter CSV and data/us_places.csv.

The expected values are computed here from the raw CSV, independently of
the import code.
"""

import csv
from decimal import Decimal

import pytest
from django.conf import settings

from integrations.geocoding.local import LocalGeocoder
from integrations.geocoding.us_states import US_STATES
from planner.models import Station
from planner.services.station_import import ImportReport, import_stations

SPOTTER_CSV = settings.BASE_DIR / "data" / "fuel-prices-for-be-assessment.csv"


@pytest.fixture(scope="module")
def geocoder() -> LocalGeocoder:
    """Give the real local geocoder, loaded once for this module.

    Returns:
        The geocoder, reading data/us_places.csv.
    """
    return LocalGeocoder()


@pytest.fixture(scope="module")
def raw_rows() -> list[dict[str, str]]:
    """Read the Spotter CSV as it is, without the import code.

    Returns:
        Every row, as a dict keyed by column name.
    """
    with SPOTTER_CSV.open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


@pytest.fixture(scope="module")
def expected_us_prices(raw_rows) -> dict[str, Decimal]:
    """Compute the lowest price of every US station, from the raw rows.

    Args:
        raw_rows: The rows of the Spotter CSV.

    Returns:
        Station id -> lowest price, rounded to 3 decimals.
    """
    prices: dict[str, Decimal] = {}
    for row in raw_rows:
        if row["State"] in US_STATES:
            price = Decimal(row["Retail Price"]).quantize(Decimal("0.001"))
            station_id = row["OPIS Truckstop ID"]
            prices[station_id] = min(price, prices.get(station_id, price))
    return prices


@pytest.fixture
def imported(geocoder) -> ImportReport:
    """Import the real Spotter CSV with the real geocoder.

    Args:
        geocoder: The real local geocoder.

    Returns:
        The import report.
    """
    return import_stations(
        SPOTTER_CSV, geocoder, source="opis", country="US", currency="USD"
    )


@pytest.mark.parametrize(
    ("query", "lat", "lng"),
    [
        ("Chicago, IL", 41.88, -87.63),
        ("Los Angeles, CA", 34.05, -118.24),
        ("New York, NY", 40.71, -74.01),
        ("Nashville, TN", 36.16, -86.78),  # consolidated city-county
        ("Lexington, KY", 38.04, -84.50),  # consolidated city-county
        ("Breezewood, PA", 40.00, -78.24),  # unincorporated: Nominatim
    ],
)
def test_real_places_are_where_they_should_be(geocoder, query, lat, lng):
    """Well-known places are found within ~20 km of where they are."""
    found = geocoder.geocode(query)

    assert found.lat == pytest.approx(lat, abs=0.2)
    assert found.lng == pytest.approx(lng, abs=0.2)


@pytest.mark.django_db
def test_real_import_keeps_every_us_station_once_with_its_lowest_price(
    imported, raw_rows, expected_us_prices
):
    """Every US station is stored once, with its lowest price."""
    stored = dict(Station.objects.values_list("external_id", "fuel_price"))
    regions = set(Station.objects.values_list("region", flat=True))

    assert imported.rows_read == len(raw_rows) == 8151
    assert imported.skipped_other_country == 620
    assert imported.skipped_invalid == 0
    assert imported.created == len(stored)
    total = len(stored) + imported.skipped_not_geocoded
    assert total == len(expected_us_prices)
    assert len(stored) / len(expected_us_prices) >= 0.95  # acceptance
    for station_id, price in stored.items():
        assert price == expected_us_prices[station_id], station_id
    assert regions <= set(US_STATES)


@pytest.mark.django_db
def test_real_import_places_every_station_inside_the_us(imported):
    """Every station is placed inside the US, at its city."""
    outside = Station.objects.exclude(
        lat__range=(18, 72), lng__range=(-180, -65)
    )
    big_cabin = Station.objects.get(external_id="7")  # Big Cabin, OK

    assert not outside.exists()
    assert big_cabin.lat == pytest.approx(36.54, abs=0.05)
    assert big_cabin.lng == pytest.approx(-95.23, abs=0.05)


@pytest.mark.django_db
def test_real_import_twice_changes_nothing(imported, geocoder):
    """Importing the real file twice keeps the same stations."""
    count = Station.objects.count()

    again = import_stations(
        SPOTTER_CSV, geocoder, source="opis", country="US", currency="USD"
    )

    assert Station.objects.count() == count
    assert (again.created, again.updated) == (0, count)
