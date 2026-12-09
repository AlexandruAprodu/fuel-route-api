"""Test doubles that implement the real interfaces.

They are passed in or selected through settings, never patched in.
"""

from integrations.geocoding.base import Geocoder, LocationNotFoundError
from integrations.routing.base import Route, RoutingError, RoutingProvider
from integrations.types import Coordinates

SOUTHTOWN = Coordinates(35.0, -100.0)
NORTHTOWN = Coordinates(45.0, -100.0)

SAMPLE_PLACES = {
    "Big Cabin, OK": Coordinates(36.5376, -95.22937),
    "Gila Bend, AZ": Coordinates(32.9478, -112.7168),
    "Tomah, WI": Coordinates(43.9786, -90.5040),
    # The two ends of SAMPLE_ROUTE: made-up towns, easy numbers.
    "Southtown, TX": SOUTHTOWN,
    "Northtown, SD": NORTHTOWN,
}

# Straight north along the 100th meridian, 35 to 45 degrees north:
# 10 x 111,195.08 m = 1,111,950.8 m = 690.934 mi, driven in 10 h.
SAMPLE_ROUTE = Route(
    points=[SOUTHTOWN, Coordinates(40.0, -100.0), NORTHTOWN],
    distance_m=1_111_950.8,
    duration_s=36_000.0,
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
