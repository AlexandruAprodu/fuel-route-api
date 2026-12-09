"""Routes from an OSRM server (Open Source Routing Machine).

One GET per route: the full geometry as polyline6, no alternatives, no
turn-by-turn steps. This is the only module that knows OSRM's URLs,
payloads and error codes; the rest of the code sees a Route or a
RoutingError.
"""

import logging
import time
from typing import Any

import requests

from integrations.routing.base import (
    NoRouteError,
    Route,
    RoutingError,
    RoutingProvider,
    RoutingTimeoutError,
)
from integrations.routing.polyline import decode_polyline6
from integrations.types import Coordinates

logger = logging.getLogger(__name__)

ROUTE_OPTIONS = {
    "overview": "full",  # every point; the simplified one is too coarse
    "geometries": "polyline6",  # 5 times smaller than GeoJSON
    "alternatives": "false",
    "steps": "false",
}


class OSRMProvider(RoutingProvider):
    """Driving routes from OSRM's HTTP API."""

    name = "osrm"

    def __init__(
        self,
        base_url: str,
        timeout: float,
        user_agent: str,
        session: requests.Session | None = None,
    ) -> None:
        """Configure the connection to the OSRM server.

        Args:
            base_url: The server, e.g. "https://router.project-osrm.org".
            timeout: Seconds to wait for an answer.
            user_agent: Identifies us to the server; the public demo
                server requires one.
            session: The HTTP session to send requests with; a new one
                (which keeps the connection open) by default.
        """
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = user_agent

    def get_route(self, start: Coordinates, finish: Coordinates) -> Route:
        """Ask OSRM for the driving route from start to finish.

        Exactly one HTTP request; one log line with how long it took.

        Args:
            start: Where the trip starts.
            finish: Where the trip ends.

        Returns:
            The route.

        Raises:
            RoutingError: As described by RoutingProvider.get_route,
                including its NoRouteError and RoutingTimeoutError.
        """
        # OSRM wants longitude first.
        url = (
            f"{self.base_url}/route/v1/driving/"
            f"{start.lng},{start.lat};{finish.lng},{finish.lat}"
        )
        started = time.perf_counter()
        try:
            route = _read_route(self._fetch(url))
        except RoutingError as error:
            logger.warning(
                "OSRM route failed after %.0f ms: %s",
                _elapsed_ms(started),
                error,
            )
            raise
        logger.info(
            "OSRM route in %.0f ms: %.1f km, %d points",
            _elapsed_ms(started),
            route.distance_m / 1000,
            len(route.points),
        )
        return route

    def _fetch(self, url: str) -> Any:
        """Send the request and read the JSON answer.

        Args:
            url: The route URL, without the query options.

        Returns:
            The decoded JSON answer, whatever the HTTP status.

        Raises:
            RoutingTimeoutError: No answer within the timeout.
            RoutingError: No connection, or an answer that is not JSON.
        """
        try:
            response = self.session.get(
                url, params=ROUTE_OPTIONS, timeout=self.timeout
            )
        except requests.Timeout as error:
            raise RoutingTimeoutError(
                f"OSRM did not answer within {self.timeout:g} s."
            ) from error
        except requests.RequestException as error:
            raise RoutingError(
                f"OSRM could not be reached: {error}"
            ) from error
        try:
            return response.json()
        except ValueError as error:
            raise RoutingError(
                f"OSRM answered HTTP {response.status_code}, not JSON."
            ) from error


def _read_route(payload: Any) -> Route:
    """Turn OSRM's JSON answer into a Route.

    OSRM puts the outcome in "code" ("Ok", "NoRoute", "InvalidQuery",
    ...), also when the HTTP status is an error.

    Args:
        payload: The decoded JSON answer.

    Returns:
        The first (and only) route of the answer.

    Raises:
        NoRouteError: OSRM found no road between the points.
        RoutingError: Any other error code, or a route that cannot be
            read.
    """
    code = payload.get("code") if isinstance(payload, dict) else None
    if code == "NoRoute":
        raise NoRouteError("No drivable road connects these two places.")
    if code != "Ok":
        message = payload.get("message", "") if code else ""
        raise RoutingError(
            f"OSRM answered {code or 'without a code'}. {message}".strip()
        )
    try:
        route = payload["routes"][0]
        return Route(
            points=decode_polyline6(route["geometry"]),
            distance_m=float(route["distance"]),
            duration_s=float(route["duration"]),
            provider=OSRMProvider.name,
        )
    except (KeyError, IndexError, TypeError, ValueError) as error:
        raise RoutingError(
            "OSRM answered with an unreadable route."
        ) from error


def _elapsed_ms(started: float) -> float:
    """Measure the time since a perf_counter reading.

    Args:
        started: The earlier time.perf_counter() value.

    Returns:
        Milliseconds since then.
    """
    return (time.perf_counter() - started) * 1000
