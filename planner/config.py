"""Domain settings of the planner, read from Django settings in one place.

The rest of the app receives a PlannerConfig and never reads
``django.conf.settings`` for domain values itself.
"""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from django.conf import settings


@dataclass(frozen=True)
class PlannerConfig:
    """The planner's domain settings.

    Attributes:
        country: ISO 3166-1 alpha-2 code of the country served, e.g. "US".
        currency: ISO 4217 code of the fuel prices, e.g. "USD".
        stations_csv_path: The fuel price file imported at startup.
        stations_source: Which reader parses that file, e.g. "opis".
    """

    country: str
    currency: str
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
        stations_csv_path=Path(settings.STATIONS_CSV_PATH),
        stations_source=settings.STATIONS_SOURCE,
    )
