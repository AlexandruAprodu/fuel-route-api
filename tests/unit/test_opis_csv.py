"""Unit tests of reading and deduplicating the OPIS price file."""

from decimal import Decimal

from planner.services.station_import import (
    ImportReport,
    StationRow,
    keep_cheapest_per_station,
    read_opis_csv,
)


def row(station_id: str, name: str, price: str) -> StationRow:
    """Build a row in Gila Bend, AZ.

    Args:
        station_id: The station id.
        name: The station name.
        price: The price, as text.

    Returns:
        The row.
    """
    return StationRow(station_id, name, "", "Gila Bend", "AZ", Decimal(price))


def test_read_keeps_valid_rows_of_the_country(opis_sample_csv):
    """Rows of other countries and rows with bad prices are counted out."""
    report = ImportReport()

    rows = list(read_opis_csv(opis_sample_csv, "US", report))

    assert [row.external_id for row in rows] == ["1", "2", "2", "6"]
    assert report.rows_read == 7
    assert report.skipped_other_country == 1  # Calgary, AB
    assert report.skipped_invalid == 2  # "not-a-price" and 0


def test_read_cleans_values_and_rounds_the_price(opis_sample_csv):
    """Values are stripped and the price is rounded to 3 decimals."""
    first = next(read_opis_csv(opis_sample_csv, "US", ImportReport()))

    assert first == StationRow(
        external_id="1",
        name="ALPHA STOP",
        address="I-44, EXIT 283 & US-69",
        city="Big Cabin",
        region="OK",
        fuel_price=Decimal("3.007"),
    )


def test_duplicates_keep_the_lowest_price():
    """One row per station is kept: the one with the lowest price."""
    report = ImportReport()
    rows = [
        row("2", "BRAVO TRAVEL CENTER #2", "3.899"),
        row("2", "BRAVO #2", "3.799"),
        row("2", "BRAVO", "3.999"),
        row("7", "OTHER", "3.100"),
    ]

    result = keep_cheapest_per_station(rows, report)

    assert [(r.external_id, r.fuel_price) for r in result] == [
        ("2", Decimal("3.799")),
        ("7", Decimal("3.100")),
    ]
    assert report.duplicates_merged == 2
