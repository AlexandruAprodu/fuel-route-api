"""Domain settings of the planner, read from Django settings in one place.

The rest of the app receives a PlannerConfig and never reads
``django.conf.settings`` for domain values itself.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings

from planner.services.optimizer import Vehicle


@dataclass(frozen=True)
class PlannerConfig:
    """The planner's domain settings.

    Attributes:
        country: ISO 3166-1 alpha-2 code of the country served, e.g. "US".
        currency: ISO 4217 code of the fuel prices, e.g. "USD".
        distance_unit: Unit of every distance, "mi" or "km".
        fuel_unit: Label of the fuel unit, e.g. "gal".
        vehicle: Range and efficiency, in those units.
        station_corridor: How far from the route a station may be.
        departure_tolerance_s: How far in the past a departure time may
            be, in seconds, and still be accepted.
        stations_csv_path: The fuel price file imported at startup.
        stations_source: Which reader parses that file, e.g. "opis".
    """

    country: str
    currency: str
    distance_unit: str
    fuel_unit: str
    vehicle: Vehicle
    station_corridor: float
    departure_tolerance_s: int
    stations_csv_path: Path
    stations_source: str


@lru_cache
def get_planner_config() -> PlannerConfig:
    """Build the planner's settings once per process.

    Returns:
        The domain settings, taken from ``django.conf.settings``.
    """
    return PlannerConfig(
        country=settings.COUNTRY,
        currency=settings.CURRENCY,
        distance_unit=settings.DISTANCE_UNIT,
        fuel_unit=settings.FUEL_UNIT,
        vehicle=Vehicle(
            range=settings.VEHICLE_RANGE,
            efficiency=settings.VEHICLE_EFFICIENCY,
        ),
        station_corridor=settings.STATION_CORRIDOR,
        departure_tolerance_s=settings.DEPARTURE_TOLERANCE_SECONDS,
        stations_csv_path=Path(settings.STATIONS_CSV_PATH),
        stations_source=settings.STATIONS_SOURCE,
    )
