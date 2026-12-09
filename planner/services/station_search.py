"""Find the fuel stations along a route.

One database query takes the stations in a window around the route;
numpy then keeps those within the corridor and places each one along the
route.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from integrations.types import Coordinates
from planner.models import Station
from planner.services.geo import (
    bounding_box,
    cumulative_distances,
    project_on_route,
)


@dataclass(frozen=True)
class StationOnRoute:
    """A station near the route, and where along the route it is.

    Attributes:
        station: The station.
        distance_from_start: Distance along the route, from the start, to
            the route point nearest to the station.
    """

    station: Station
    distance_from_start: float


def find_stations_along_route(
    route: Sequence[Coordinates],
    route_length: float,
    corridor: float,
    country: str,
    unit: str,
) -> list[StationOnRoute]:
    """List the stations within the corridor of a route, in route order.

    Distances along the route are scaled so the finish is at
    route_length: the routing service measures the road, which is a
    little longer than the simplified line through its points.

    Args:
        route: The route's points, start to finish, at least two.
        route_length: The driving distance the routing service gave.
        corridor: How far from the route a station may be.
        country: ISO 3166-1 alpha-2 code of the stations to consider.
        unit: The unit of every distance, "mi" or "km".

    Returns:
        The stations within the corridor, nearest to the start first.
    """
    box = bounding_box(route, corridor, unit)
    candidates = list(
        Station.objects.in_country(country).in_bounding_box(
            box.min_lat, box.max_lat, box.min_lng, box.max_lng
        )
    )
    if not candidates:
        return []
    positions = project_on_route(
        [Coordinates(station.lat, station.lng) for station in candidates],
        route,
        unit,
    )
    line_length = cumulative_distances(route, unit)[-1]
    scale = route_length / line_length if line_length else 1.0
    on_route = [
        StationOnRoute(station, position.distance_from_start * scale)
        for station, position in zip(candidates, positions, strict=True)
        if position.distance_to_route <= corridor
    ]
    return sorted(on_route, key=lambda found: found.distance_from_start)
