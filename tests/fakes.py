"""Test doubles that implement the real interfaces.

They are passed in or selected through settings, never patched in.
"""

from integrations.geocoding.base import Geocoder, LocationNotFoundError
from integrations.routing.base import Route, RoutingError, RoutingProvider
from integrations.types import Coordinates

SAMPLE_PLACES = {
    "Big Cabin, OK": Coordinates(36.5376, -95.22937),
    "Gila Bend, AZ": Coordinates(32.9478, -112.7168),
    "Tomah, WI": Coordinates(43.9786, -90.5040),
}

# Tomah, WI -> Big Cabin, OK -> Gila Bend, AZ, as straight lines.
# Length: 919.0 + 1,644.4 = 2,563.4 km great-circle; a road is longer.
SAMPLE_ROUTE = Route(
    points=[
        SAMPLE_PLACES["Tomah, WI"],
        SAMPLE_PLACES["Big Cabin, OK"],
        SAMPLE_PLACES["Gila Bend, AZ"],
    ],
    distance_m=2_900_000.0,
    duration_s=100_000.0,
    provider="fake",
)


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


class FakeRouter(RoutingProvider):
    """A router that returns one fixed route, or fails, and counts calls.

    It takes the same settings as a real provider, so ROUTING_PROVIDER
    can name it: "tests.fakes.FakeRouter".
    """

    def __init__(
        self,
        route: Route = SAMPLE_ROUTE,
        error: RoutingError | None = None,
        base_url: str = "",
        timeout: float = 0.0,
        user_agent: str = "",
    ) -> None:
        """Set what every call returns or raises.

        Args:
            route: The route to return; SAMPLE_ROUTE by default.
            error: If given, raised by every call instead.
            base_url: Unused; accepted like a real provider's.
            timeout: Unused; accepted like a real provider's.
            user_agent: Unused; accepted like a real provider's.
        """
        self.route = route
        self.error = error
        self.calls: list[tuple[Coordinates, Coordinates]] = []

    def get_route(self, start: Coordinates, finish: Coordinates) -> Route:
        """Record the call, then return the route or raise the error.

        Args:
            start: Where the trip starts.
            finish: Where the trip ends.

        Returns:
            The fixed route.

        Raises:
            RoutingError: The configured error, if any.
        """
        self.calls.append((start, finish))
        if self.error is not None:
            raise self.error
        return self.route
