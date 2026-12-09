"""``manage.py import_stations``: load the fuel price file into the DB."""

from argparse import ArgumentParser
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from integrations.geocoding.base import get_geocoder
from planner.config import get_planner_config
from planner.services.station_import import READERS, import_stations


class Command(BaseCommand):
    """Import fuel stations from the configured price file.

    The file is STATIONS_CSV_PATH, read by the reader of STATIONS_SOURCE.
    Runs at every container start. Safe to re-run: it upserts.
    """

    help = "Import fuel stations from the price file (safe to re-run)."

    def add_arguments(self, parser: ArgumentParser) -> None:
        """Add the optional ``--path`` argument.

        Args:
            parser: The command's argument parser.
        """
        parser.add_argument(
            "--path",
            type=Path,
            help="File to import (default: STATIONS_CSV_PATH).",
        )

    def handle(self, *args: str, path: Path | None = None, **options) -> None:
        """Import the file and print the report.

        Args:
            *args: Positional arguments (none are used).
            path: The file; defaults to the configured one.
            **options: The other standard command options.

        Raises:
            CommandError: The source has no reader, or the file does not
                exist.
        """
        config = get_planner_config()
        if config.stations_source not in READERS:
            raise CommandError(
                f"Unknown STATIONS_SOURCE '{config.stations_source}'. "
                f"Known: {', '.join(READERS)}."
            )
        path = path or config.stations_csv_path
        if not path.is_file():
            raise CommandError(f"Station file not found: {path}")

        report = import_stations(
            path,
            get_geocoder(),
            source=config.stations_source,
            country=config.country,
            currency=config.currency,
        )
        self.stdout.write(self.style.SUCCESS(f"Stations imported ({report})."))
