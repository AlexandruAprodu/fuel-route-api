"""The geocoder interface and the factory that picks the configured one."""

from abc import ABC, abstractmethod
from functools import lru_cache

from django.conf import settings
from django.utils.module_loading import import_string

from integrations.types import Coordinates


class LocationNotFoundError(Exception):
    """A query could not be turned into coordinates.

    The message explains why and is safe to show to API clients.
    """


class Geocoder(ABC):
    """Turns a place name into coordinates."""

    @abstractmethod
    def geocode(self, query: str) -> Coordinates:
        """Find the coordinates of a place.

        Args:
            query: The place, e.g. "Chicago, IL".

        Returns:
            The coordinates of the place.

        Raises:
            LocationNotFoundError: The place is unknown or ambiguous.
        """


@lru_cache
def get_geocoder() -> Geocoder:
    """Build the geocoder named by ``settings.GEOCODER``, once per process.

    Returns:
        An instance of the configured Geocoder class.
    """
    return import_string(settings.GEOCODER)()
