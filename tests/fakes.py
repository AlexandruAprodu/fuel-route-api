"""Test doubles that implement the real interfaces.

They are passed in or selected through settings, never patched in.
"""

from integrations.geocoding.base import Geocoder, LocationNotFoundError
from integrations.types import Coordinates

SAMPLE_PLACES = {
    "Big Cabin, OK": Coordinates(36.5376, -95.22937),
    "Gila Bend, AZ": Coordinates(32.9478, -112.7168),
    "Tomah, WI": Coordinates(43.9786, -90.5040),
}


class FakeGeocoder(Geocoder):
    """A geocoder that knows only a fixed set of exact queries."""

    def __init__(self, places: dict[str, Coordinates] | None = None) -> None:
        """Set the known places.

        Args:
            places: Exact query -> coordinates; SAMPLE_PLACES by default.
        """
        self.places = SAMPLE_PLACES if places is None else places

    def geocode(self, query: str) -> Coordinates:
        """Return the coordinates of a known query.

        Args:
            query: The exact query, e.g. "Big Cabin, OK".

        Returns:
            The coordinates of the place.

        Raises:
            LocationNotFoundError: The query is not a known place.
        """
        try:
            return self.places[query]
        except KeyError:
            raise LocationNotFoundError(f"'{query}' not found.") from None
