"""Load fuel stations from a price file into the database.

Steps: read the file -> keep the requested country -> drop invalid rows ->
keep one row per station (the lowest price) -> geocode -> one atomic upsert.
Safe to run again: stations are updated in place, never duplicated or
deleted.

Each price source has its own reader, registered in READERS. Today there is
one: "opis", the Spotter file. A new source is a new reader function plus
one line in READERS.
"""

import csv
import logging
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path

from django.core.cache import caches
from django.db import transaction

from integrations.geocoding.base import Geocoder, LocationNotFoundError
from integrations.geocoding.us_states import US_STATES
from integrations.types import Coordinates
from planner.models import Station

logger = logging.getLogger(__name__)

# The OPIS file mixes countries: a station's region (state or province)
# tells which country it is in.
REGIONS_BY_COUNTRY = {"US": frozenset(US_STATES)}
PRICE_STEP = Decimal("0.001")  # Station.fuel_price keeps 3 decimals
MAX_PRICE = Decimal("1000")  # Station.fuel_price holds at most 999.999
UPDATED_FIELDS = [
    "name",
    "address",
    "city",
    "region",
    "country",
    "fuel_price",
    "currency",
    "lat",
    "lng",
    "modified",
]


@dataclass(frozen=True)
class StationRow:
    """One clean row of a price file.

    Attributes:
        external_id: The station's id in the source.
        name: The station's name.
        address: Free-text address, usually a highway exit.
        city: The city the station is in.
        region: State or province code.
        fuel_price: Price per fuel unit, rounded to 3 decimals.
        coordinates: The station's position, when the source gives it;
            None means the city is geocoded instead.
    """

    external_id: str
    name: str
    address: str
    city: str
    region: str
    fuel_price: Decimal
    coordinates: Coordinates | None = None


@dataclass
class ImportReport:
    """What one import did, row by row. Filled in while importing.

    Attributes:
        rows_read: Rows in the file.
        created: Stations added to the database.
        updated: Stations already in the database, updated in place.
        skipped_other_country: Rows of another country.
        duplicates_merged: Extra rows of a station already seen.
        skipped_not_geocoded: Stations whose city was not found.
        skipped_invalid: Rows with a missing value or unusable price.
    """

    rows_read: int = 0
    created: int = 0
    updated: int = 0
    skipped_other_country: int = 0
    duplicates_merged: int = 0
    skipped_not_geocoded: int = 0
    skipped_invalid: int = 0

    def __str__(self) -> str:
        """Return all counts on one line, for logs and command output."""
        return (
            f"rows read: {self.rows_read}, created: {self.created}, "
            f"updated: {self.updated}, "
            f"other country: {self.skipped_other_country}, "
            f"duplicates merged: {self.duplicates_merged}, "
            f"not geocoded: {self.skipped_not_geocoded}, "
            f"invalid: {self.skipped_invalid}"
        )


def import_stations(
    path: Path,
    geocoder: Geocoder,
    *,
    source: str,
    country: str,
    currency: str,
) -> ImportReport:
    """Import the stations of a price file into the database.

    All stations are written in one transaction: either the whole file is
    imported or nothing changes. Once committed, the ``trips`` cache is
    cleared, because new prices make cached trip plans stale.

    Args:
        path: The price file.
        geocoder: Turns "City, ST" into coordinates.
        source: The price source: picks the reader in READERS and is
            stored on each station, e.g. "opis".
        country: ISO 3166-1 alpha-2 code of the stations to keep.
        currency: ISO 4217 code of the prices, e.g. "USD".

    Returns:
        The counts of rows read, stations created, updated and skipped.
    """
    report = ImportReport()
    read = READERS[source]
    rows = keep_cheapest_per_station(read(path, country, report), report)
    stations = []
    for row in rows:
        station = _to_station(row, geocoder, report, source, country, currency)
        if station is not None:
            stations.append(station)

    with transaction.atomic():
        existing_ids = set(
            Station.objects.filter(source=source).values_list(
                "external_id", flat=True
            )
        )
        Station.objects.bulk_create(
            stations,
            batch_size=1000,
            update_conflicts=True,
            unique_fields=["source", "external_id"],
            update_fields=UPDATED_FIELDS,
        )
        transaction.on_commit(caches["trips"].clear)

    report.updated = sum(
        station.external_id in existing_ids for station in stations
    )
    report.created = len(stations) - report.updated
    logger.info("Station import from %s finished: %s", path, report)
    return report


def read_opis_csv(
    path: Path, country: str, report: ImportReport
) -> Iterator[StationRow]:
    """Read the valid rows of one country from an OPIS price CSV.

    Args:
        path: The OPIS CSV file.
        country: ISO 3166-1 alpha-2 code of the rows to keep.
        report: Receives the counts of rows read and skipped.

    Yields:
        One clean row per valid line of that country, in file order.
    """
    regions = REGIONS_BY_COUNTRY[country]
    with path.open(newline="", encoding="utf-8") as file:
        for raw in csv.DictReader(file):
            report.rows_read += 1
            if raw["State"].strip() not in regions:
                report.skipped_other_country += 1
                continue
            row = _parse_row(raw)
            if row is None:
                report.skipped_invalid += 1
                continue
            yield row


# A reader takes (path, country, report) and yields the clean rows.
StationReader = Callable[[Path, str, ImportReport], Iterator[StationRow]]

# Price source -> its reader. A new source is one more line here.
READERS: dict[str, StationReader] = {"opis": read_opis_csv}


def keep_cheapest_per_station(
    rows: Iterable[StationRow], report: ImportReport
) -> list[StationRow]:
    """Keep one row per station: the one with the lowest price.

    The file lists some stations more than once, with different spellings
    of the name or different prices. On equal prices the first row wins.

    Args:
        rows: Clean rows, possibly with several per station.
        report: Receives the count of merged duplicates.

    Returns:
        One row per station id, in order of first appearance.
    """
    cheapest: dict[str, StationRow] = {}
    for row in rows:
        current = cheapest.get(row.external_id)
        if current is None:
            cheapest[row.external_id] = row
            continue
        report.duplicates_merged += 1
        if row.fuel_price < current.fuel_price:
            cheapest[row.external_id] = row
    return list(cheapest.values())


def _parse_row(raw: dict[str, str]) -> StationRow | None:
    """Turn one raw CSV line into a clean row.

    Args:
        raw: The line, as read by csv.DictReader.

    Returns:
        The clean row, or None when the id, name or city is missing, or the
        price is not a number between 0 and MAX_PRICE.
    """
    values = {key: (value or "").strip() for key, value in raw.items()}
    try:
        price = Decimal(values["Retail Price"])
    except InvalidOperation:
        return None
    if not price.is_finite() or not 0 < price < MAX_PRICE:
        return None
    required = ("OPIS Truckstop ID", "Truckstop Name", "City")
    if not all(values[column] for column in required):
        return None
    return StationRow(
        external_id=values["OPIS Truckstop ID"],
        name=values["Truckstop Name"],
        address=values["Address"],
        city=values["City"],
        region=values["State"],
        fuel_price=price.quantize(PRICE_STEP),
    )


def _to_station(
    row: StationRow,
    geocoder: Geocoder,
    report: ImportReport,
    source: str,
    country: str,
    currency: str,
) -> Station | None:
    """Build the (unsaved) station, geocoding its city if needed.

    Args:
        row: A clean row.
        geocoder: Turns "City, ST" into coordinates; used only when the
            row has no coordinates of its own.
        report: Receives the count of rows that could not be geocoded.
        source: Price source stored on the station.
        country: ISO 3166-1 alpha-2 code stored on the station.
        currency: ISO 4217 code stored on the station.

    Returns:
        The station, or None when its city was not found (logged).
    """
    coordinates = row.coordinates
    if coordinates is None:
        try:
            coordinates = geocoder.geocode(f"{row.city}, {row.region}")
        except LocationNotFoundError:
            report.skipped_not_geocoded += 1
            logger.warning(
                "Station %s skipped: '%s, %s' not geocoded",
                row.external_id,
                row.city,
                row.region,
            )
            return None
    lat, lng = coordinates
    return Station(
        source=source,
        external_id=row.external_id,
        name=row.name,
        address=row.address,
        city=row.city,
        region=row.region,
        country=country,
        fuel_price=row.fuel_price,
        currency=currency,
        lat=lat,
        lng=lng,
    )
