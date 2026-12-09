"""Integration tests of the station import, on PostgreSQL."""

from decimal import Decimal
from io import StringIO
from pathlib import Path

import pytest
from django.core.cache import caches
from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction

from integrations.types import Coordinates
from planner.models import Station
from planner.services.station_import import (
    READERS,
    ImportReport,
    StationRow,
    import_stations,
)
from tests.fakes import FakeGeocoder

pytestmark = pytest.mark.django_db

CSV_HEADER = (
    "OPIS Truckstop ID,Truckstop Name,Address,City,State,Rack ID,"
    "Retail Price\n"
)


def run_import(path: Path) -> ImportReport:
    """Import a file with the fake geocoder, as US stations priced in USD.

    Args:
        path: The OPIS CSV file.

    Returns:
        The import report.
    """
    return import_stations(
        path, FakeGeocoder(), source="opis", country="US", currency="USD"
    )


def test_first_import_creates_the_valid_stations(opis_sample_csv):
    """Only valid US stations are created, each with its lowest price."""
    report = run_import(opis_sample_csv)

    assert report.rows_read == 7
    assert report.created == 2
    assert report.updated == 0
    assert report.skipped_other_country == 1
    assert report.skipped_invalid == 2
    assert report.duplicates_merged == 1
    assert report.skipped_not_geocoded == 1  # Atlantis, TX

    station = Station.objects.get(source="opis", external_id="2")
    assert station.fuel_price == Decimal("3.799")  # lowest duplicate
    assert (station.country, station.currency) == ("US", "USD")
    assert (station.lat, station.lng) == (32.9478, -112.7168)
    assert str(station) == "BRAVO #2 (Gila Bend, AZ)"


def test_import_is_idempotent(opis_sample_csv):
    """Importing the same file again creates nothing and keeps the rows."""
    run_import(opis_sample_csv)
    ids_before = set(Station.objects.values_list("id", flat=True))

    report = run_import(opis_sample_csv)

    assert set(Station.objects.values_list("id", flat=True)) == ids_before
    assert (report.created, report.updated) == (0, 2)


def test_import_updates_prices_and_never_deletes(opis_sample_csv, tmp_path):
    """A newer file updates prices; stations missing from it stay."""
    run_import(opis_sample_csv)
    newer = tmp_path / "newer.csv"
    newer.write_text(
        CSV_HEADER + "1,ALPHA STOP,I-44,Big Cabin,OK,307,2.5\n",
        encoding="utf-8",
    )

    report = run_import(newer)

    assert (report.created, report.updated) == (0, 1)
    assert Station.objects.get(external_id="1").fuel_price == Decimal("2.5")
    assert Station.objects.count() == 2


def test_import_clears_trip_cache_after_commit(
    opis_sample_csv, django_capture_on_commit_callbacks
):
    """After the commit, cached trips are cleared; other caches are not."""
    caches["trips"].set("trip:any", 42)
    caches["default"].set("other-app", "kept")

    with django_capture_on_commit_callbacks(execute=True):
        run_import(opis_sample_csv)

    assert caches["trips"].get("trip:any") is None
    assert caches["default"].get("other-app") == "kept"


@pytest.mark.parametrize(
    "overrides",
    [{"fuel_price": Decimal("0")}, {"lat": 91.0}, {"lng": -181.0}],
)
def test_database_rejects_invalid_stations(overrides):
    """The database refuses a zero price and impossible coordinates."""
    values = {
        "source": "opis",
        "external_id": "1",
        "name": "X",
        "city": "Y",
        "country": "US",
        "fuel_price": Decimal("3.1"),
        "currency": "USD",
        "lat": 36.5,
        "lng": -95.2,
    }
    with pytest.raises(IntegrityError), transaction.atomic():
        Station.objects.create(**(values | overrides))


def test_database_rejects_duplicate_source_ids(opis_sample_csv):
    """The database refuses two stations with the same source and id."""
    run_import(opis_sample_csv)
    duplicate = Station.objects.get(external_id="1")
    duplicate.pk = None

    with pytest.raises(IntegrityError), transaction.atomic():
        duplicate.save()


def test_queryset_filters_by_country_and_bounding_box(opis_sample_csv):
    """Stations can be filtered by country and by a lat/lng rectangle."""
    run_import(opis_sample_csv)

    stations = Station.objects.in_country("US")
    in_oklahoma = stations.in_bounding_box(35, 37, -96, -94)

    assert [station.external_id for station in in_oklahoma] == ["1"]
    assert not Station.objects.in_country("CA").exists()


def test_command_prints_the_report(opis_sample_csv, settings):
    """The command imports the file and prints the report."""
    settings.GEOCODER = "tests.fakes.FakeGeocoder"
    out = StringIO()

    call_command("import_stations", path=opis_sample_csv, stdout=out)

    assert "created: 2" in out.getvalue()
    assert Station.objects.count() == 2


def test_command_rejects_an_unknown_source(settings):
    """A source without a reader stops the command and lists the known."""
    settings.STATIONS_SOURCE = "nope"

    with pytest.raises(CommandError, match="Known: opis"):
        call_command("import_stations")


def test_rows_with_coordinates_are_not_geocoded(monkeypatch, tmp_path):
    """A source that gives coordinates skips geocoding for its rows."""

    def read_with_coordinates(path, country, report):
        """Read a fake source whose rows carry coordinates.

        Args:
            path: Ignored.
            country: Ignored.
            report: Receives the count of rows read.

        Yields:
            One row, with coordinates.
        """
        report.rows_read += 1
        yield StationRow(
            external_id="9",
            name="GEO STOP",
            address="",
            city="Nowhere",
            region="TX",
            fuel_price=Decimal("3.1"),
            coordinates=Coordinates(31.0, -100.0),
        )

    monkeypatch.setitem(READERS, "geo", read_with_coordinates)

    report = import_stations(
        tmp_path / "unused.csv",
        FakeGeocoder(places={}),  # knows no place at all
        source="geo",
        country="US",
        currency="USD",
    )

    station = Station.objects.get(source="geo", external_id="9")
    assert (report.created, report.skipped_not_geocoded) == (1, 0)
    assert (station.lat, station.lng) == (31.0, -100.0)


def test_command_fails_clearly_when_the_file_is_missing(tmp_path):
    """A missing file stops the command with a clear message."""
    with pytest.raises(CommandError, match="not found"):
        call_command("import_stations", path=tmp_path / "missing.csv")
