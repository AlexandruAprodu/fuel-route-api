"""The routing interface, its errors, and the factory for the configured one.

A provider is any RoutingProvider subclass. settings.ROUTING_PROVIDER
names it by dotted path and the ROUTING_* settings configure it, so
another provider is a new module plus one environment value.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from functools import lru_cache

from django.conf import settings
from django.utils.module_loading import import_string

from integrations.types import Coordinates


@dataclass(frozen=True)
class Route:
    """A driving route, as the provider computed it.

    Attributes:
        points: The route's geometry, from start to finish. The first and
            last points are on the road: where the route really starts
            and ends, near the points asked for.
        distance_m: Driving distance, in meters.
        duration_s: Driving time, in seconds.
        provider: Short name of the provider, e.g. "osrm".
    """

    points: list[Coordinates]
    distance_m: float
    duration_s: float
    provider: str


class RoutingError(Exception):
    """The provider failed: an error answer, a bad payload, no connection."""


class RoutingTimeoutError(RoutingError):
    """The provider did not answer in time."""


class NoRouteError(RoutingError):
    """No drivable road connects the two points."""


class RoutingProvider(ABC):
    """Computes driving routes."""

    @abstractmethod
    def get_route(self, start: Coordinates, finish: Coordinates) -> Route:
        """Compute the driving route from start to finish.

        Args:
            start: Where the trip starts.
            finish: Where the trip ends.

        Returns:
            The route.

        Raises:
            NoRouteError: No road connects the two points.
            RoutingTimeoutError: The provider did not answer in time.
            RoutingError: Any other failure of the provider.
        """


@lru_cache
def get_routing_provider() -> RoutingProvider:
    """Build the provider named by ``settings.ROUTING_PROVIDER``, once.

    Every provider is built with the same three settings: its base URL,
    the timeout in seconds and the User-Agent to identify ourselves with.

    Returns:
        An instance of the configured provider class.
    """
    provider_class = import_string(settings.ROUTING_PROVIDER)
    return provider_class(
        base_url=settings.ROUTING_BASE_URL,
        timeout=settings.ROUTING_TIMEOUT,
        user_agent=settings.ROUTING_USER_AGENT,
    )
