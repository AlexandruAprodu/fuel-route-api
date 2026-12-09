"""A geocoder that looks places up in a local file: no network calls."""

import csv
from pathlib import Path

from integrations.geocoding.base import Geocoder, LocationNotFoundError
from integrations.geocoding.names import normalize_place_name
from integrations.geocoding.us_states import US_STATES
from integrations.types import Coordinates

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
DEFAULT_PLACES_PATH = DATA_DIR / "us_places.csv"

_STATE_CODES_BY_NAME = {
    normalize_place_name(name): code for code, name in US_STATES.items()
}
_COUNTRY_NAMES = {"US", "USA", "UNITEDSTATES", "UNITEDSTATESOFAMERICA"}


class LocalGeocoder(Geocoder):
    """Finds US places in data/us_places.csv, in microseconds.

    The file is built once by scripts/build_places.py and loaded into
    memory when the geocoder is created.
    """

    def __init__(self, path: Path = DEFAULT_PLACES_PATH) -> None:
        """Load the places file.

        Args:
            path: CSV with the columns name, state, lat, lng, source.
        """
        self._places = _load_places(path)

    def geocode(self, query: str) -> Coordinates:
        """Find the coordinates of a US city.

        Args:
            query: "City, ST" or "City, Full State Name", with an optional
                trailing ", USA". Case, spacing and common abbreviations
                (St./Saint, Ft./Fort, Mt./Mount) do not matter.

        Returns:
            The coordinates of the city.

        Raises:
            LocationNotFoundError: The state is missing or unknown, or the
                city is not in that state.
        """
        city, state = _split_query(query)
        coordinates = self._places.get((normalize_place_name(city), state))
        if coordinates is None:
            raise LocationNotFoundError(
                f"'{query}' was not found in {US_STATES[state]}."
            )
        return coordinates


def _load_places(path: Path) -> dict[tuple[str, str], Coordinates]:
    """Read the places file into a lookup table.

    Args:
        path: CSV with the columns name, state, lat, lng, source.

    Returns:
        (normalized name, state code) -> coordinates. On duplicate keys the
        first row wins: the file lists the preferred source first.
    """
    places: dict[tuple[str, str], Coordinates] = {}
    with path.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            key = (normalize_place_name(row["name"]), row["state"])
            coordinates = Coordinates(float(row["lat"]), float(row["lng"]))
            places.setdefault(key, coordinates)
    return places


def _split_query(query: str) -> tuple[str, str]:
    """Split "City, State" into the city and the state code.

    The state is required because city names repeat a lot across states.

    Args:
        query: "City, ST", "City, Full State Name", optionally ", USA".

    Returns:
        The city as written and the 2-letter state code, e.g.
        ("Springfield", "IL").

    Raises:
        LocationNotFoundError: The query has no state, or the state is not
            a US state.
    """
    parts = [part.strip() for part in query.split(",")]
    if len(parts) == 3 and normalize_place_name(parts[2]) in _COUNTRY_NAMES:
        parts.pop()
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise LocationNotFoundError(
            f"'{query}' is not a 'City, State' location. "
            "Include the state, e.g. 'Springfield, IL'."
        )
    city, state = parts
    state_code = state.upper()
    if state_code not in US_STATES:
        state_code = _STATE_CODES_BY_NAME.get(normalize_place_name(state))
    if state_code is None:
        raise LocationNotFoundError(
            f"'{state}' is not a US state. Use e.g. 'IL' or 'Illinois'."
        )
    return city, state_code
