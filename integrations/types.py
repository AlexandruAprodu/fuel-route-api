"""Value types shared by all integrations."""

from typing import NamedTuple


class Coordinates(NamedTuple):
    """A point on Earth.

    Attributes:
        lat: Latitude in degrees, -90 to 90.
        lng: Longitude in degrees, -180 to 180.
    """

    lat: float
    lng: float
