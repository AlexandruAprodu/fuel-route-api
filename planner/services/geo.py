"""Geometry on the Earth's surface, for routes and the stations near them.

Pure Python and numpy: no Django, no database, no network. Distances are
great-circle (haversine) on a spherical Earth, within about 0.5% of the
real ellipsoid: plenty for fuel planning. Every function takes the
distance unit ("mi" or "km") its caller works in.

Finding the route segment nearest to a point is done on a flat local map
(equirectangular, centred on the route's mean latitude), fast with numpy.
The distances then returned are measured on the sphere again.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

import numpy as np

from integrations.types import Coordinates

EARTH_RADIUS_M = 6_371_008.8  # mean radius
METERS_PER_UNIT = {"mi": 1609.344, "km": 1000.0}
# project_on_route measures a few stations against every segment per
# pass. At this many station-segment pairs its work arrays stay in the
# CPU cache: measured 2.5 times faster than passes twice as large.
PAIRS_PER_PASS = 16_384


@dataclass(frozen=True)
class RoutePosition:
    """Where a point lies relative to a route.

    Attributes:
        distance_from_start: Distance along the route, from its start, to
            the route point nearest to the point.
        distance_to_route: Distance from the point to that route point.
    """

    distance_from_start: float
    distance_to_route: float


@dataclass(frozen=True)
class BoundingBox:
    """A latitude and longitude window, in degrees.

    Attributes:
        min_lat: Southern edge.
        max_lat: Northern edge.
        min_lng: Western edge.
        max_lng: Eastern edge.
    """

    min_lat: float
    max_lat: float
    min_lng: float
    max_lng: float


@dataclass(frozen=True, eq=False)
class Outline:
    """The outline of a region, e.g. a country: rings of [lng, lat] points.

    A point is inside when a ray from it, due east, crosses the rings an
    odd number of times. Holes (lakes) and islands are rings like any
    other, so they need no special handling. Degrees are used as flat
    coordinates: right for an outline that does not cross the 180th
    meridian (each ring of the US stays on one side of it).

    Attributes:
        edges: One row per edge of every ring: lng1, lat1, lng2, lat2.
    """

    edges: np.ndarray

    @classmethod
    def from_rings(
        cls, rings: Iterable[Sequence[Sequence[float]]]
    ) -> "Outline":
        """Build an outline from its rings.

        Args:
            rings: Each ring's [lng, lat] points, in order; closed (first
                point repeated at the end) or not.

        Returns:
            The outline.
        """
        edges = []
        for ring in rings:
            points = np.asarray(ring, dtype=float).reshape(-1, 2)
            # Each point with the next one; the last with the first.
            edges.append(np.hstack([points, np.roll(points, -1, axis=0)]))
        return cls(np.vstack(edges))

    def contains(self, point: Coordinates) -> bool:
        """Tell whether a point is inside the outline.

        Args:
            point: The point.

        Returns:
            True if it is inside.
        """
        # The edges that span the point's latitude, and the longitude at
        # which the ray meets each of them.
        lat1, lat2 = self.edges[:, 1], self.edges[:, 3]
        spans = (lat1 > point.lat) != (lat2 > point.lat)
        lng1, lat1, lng2, lat2 = self.edges[spans].T
        crossing = lng1 + (point.lat - lat1) * (lng2 - lng1) / (lat2 - lat1)
        return bool(np.count_nonzero(crossing > point.lng) % 2)


def meters_to(unit: str, meters: float) -> float:
    """Convert a distance in meters to the given unit.

    Args:
        unit: "mi" or "km".
        meters: The distance in meters.

    Returns:
        The distance in that unit.
    """
    return meters / _meters_per(unit)


def distance_between(a: Coordinates, b: Coordinates, unit: str) -> float:
    """Measure the great-circle distance between two points.

    Args:
        a: The first point.
        b: The second point.
        unit: "mi" or "km".

    Returns:
        The distance in that unit.
    """
    lat, lng = _radians([a, b])
    meters = _haversine_m(lat[0], lng[0], lat[1], lng[1])
    return meters_to(unit, float(meters))


def simplify(
    points: Sequence[Coordinates], tolerance: float, unit: str
) -> list[Coordinates]:
    """Drop the points a line can lose without moving more than tolerance.

    Douglas-Peucker: keep the two ends, then keep the point farthest from
    the line between them while it is farther than the tolerance, and
    repeat on both halves. Every dropped point stays within the tolerance
    of the simplified line.

    Args:
        points: The line, in order.
        tolerance: The most a dropped point may be from the result.
        unit: The unit of the tolerance, "mi" or "km".

    Returns:
        The kept points, in order, always with the first and the last.
    """
    if len(points) < 3:
        return list(points)
    lat, lng = _radians(points)
    tolerance_m = tolerance * _meters_per(unit)
    keep = np.zeros(len(points), dtype=bool)
    keep[[0, -1]] = True
    pending = [(0, len(points) - 1)]
    while pending:
        first, last = pending.pop()
        if last - first < 2:
            continue
        # A flat map true at this stretch's own latitude.
        stretch = slice(first, last + 1)
        x, y = _to_plane(lat[stretch], lng[stretch], lat[stretch].mean())
        distances = _distances_to_segment(
            x[1:-1], y[1:-1], (x[0], y[0]), (x[-1], y[-1])
        )
        farthest = int(np.argmax(distances))
        if distances[farthest] > tolerance_m:
            middle = first + 1 + farthest
            keep[middle] = True
            pending += [(first, middle), (middle, last)]
    return [point for point, kept in zip(points, keep, strict=True) if kept]


def cumulative_distances(
    points: Sequence[Coordinates], unit: str
) -> list[float]:
    """Measure the distance from the first point to each point, along them.

    Args:
        points: The line, in order.
        unit: "mi" or "km".

    Returns:
        One distance per point; the first is 0, the last is the length.
    """
    if not points:
        return []
    lat, lng = _radians(points)
    cumulative = _cumulative_m(_step_lengths_m(lat, lng))
    return (cumulative / _meters_per(unit)).tolist()


def bounding_box(
    points: Sequence[Coordinates], margin: float, unit: str
) -> BoundingBox:
    """Find the smallest window around the points, widened by a margin.

    Every place within the margin of a point is inside the window; the
    window may hold a little more. Latitude stays within -90..90 and
    longitude within -180..180; a line across the 180th meridian is not
    supported.

    Args:
        points: The points to enclose.
        margin: How far beyond the points the window reaches.
        unit: The unit of the margin, "mi" or "km".

    Returns:
        The window.

    Raises:
        ValueError: If there are no points.
    """
    if not points:
        raise ValueError("A bounding box needs at least one point.")
    lats = [point.lat for point in points]
    lngs = [point.lng for point in points]
    margin_deg = math.degrees(margin * _meters_per(unit) / EARTH_RADIUS_M)
    min_lat = max(min(lats) - margin_deg, -90.0)
    max_lat = min(max(lats) + margin_deg, 90.0)
    # A degree of longitude shrinks away from the equator: widen it for
    # the edge farthest from the equator, so no place is left out.
    farthest = math.radians(max(abs(min_lat), abs(max_lat)))
    lng_margin = margin_deg / math.cos(farthest)
    return BoundingBox(
        min_lat=min_lat,
        max_lat=max_lat,
        min_lng=max(min(lngs) - lng_margin, -180.0),
        max_lng=min(max(lngs) + lng_margin, 180.0),
    )


def project_on_route(
    stations: Sequence[Coordinates],
    route: Sequence[Coordinates],
    unit: str,
) -> list[RoutePosition]:
    """Place each station on the route: how far along, how far off.

    Each station is matched to the nearest point of the route, which may
    lie between two route points. A station before the start or past the
    finish is matched to that end of the route.

    Args:
        stations: The stations' coordinates.
        route: The route, in order, at least two points.
        unit: "mi" or "km".

    Returns:
        One position per station, in the same order.

    Raises:
        ValueError: If the route has fewer than two points.
    """
    if len(route) < 2:
        raise ValueError("A route needs at least two points.")
    if not stations:
        return []
    route_lat, route_lng = _radians(route)
    station_lat, station_lng = _radians(stations)
    center_lat = route_lat.mean()
    route_x, route_y = _to_plane(route_lat, route_lng, center_lat)
    station_x, station_y = _to_plane(station_lat, station_lng, center_lat)

    dx, dy = np.diff(route_x), np.diff(route_y)
    lengths2 = dx * dx + dy * dy
    segments = _Segments(
        start_x=route_x[:-1],
        start_y=route_y[:-1],
        dx=dx,
        dy=dy,
        inverse_length2=np.divide(
            1.0, lengths2, out=np.zeros_like(lengths2), where=lengths2 > 0
        ),
    )
    nearest = np.empty(len(stations), dtype=int)
    fraction = np.empty(len(stations))
    per_pass = max(1, PAIRS_PER_PASS // len(dx))
    for first in range(0, len(stations), per_pass):
        part = slice(first, first + per_pass)
        nearest[part], fraction[part] = _nearest_segments(
            station_x[part], station_y[part], segments
        )

    # Back on the sphere: the matched route point, and both distances.
    foot_lat = route_lat[nearest] + fraction * np.diff(route_lat)[nearest]
    foot_lng = route_lng[nearest] + fraction * np.diff(route_lng)[nearest]
    steps = _step_lengths_m(route_lat, route_lng)
    along = _cumulative_m(steps)[nearest] + fraction * steps[nearest]
    across = _haversine_m(station_lat, station_lng, foot_lat, foot_lng)
    meters_per_unit = _meters_per(unit)
    return [
        RoutePosition(
            distance_from_start=along_m / meters_per_unit,
            distance_to_route=across_m / meters_per_unit,
        )
        for along_m, across_m in zip(
            along.tolist(), across.tolist(), strict=True
        )
    ]


@dataclass(frozen=True)
class _Segments:
    """The route's segments on the flat map, in meters.

    Attributes:
        start_x: Where each segment starts, east-west.
        start_y: Where each segment starts, north-south.
        dx: How far each segment goes east-west.
        dy: How far each segment goes north-south.
        inverse_length2: 1 / squared length of each segment; 0 for a
            segment of no length (a route point sent twice).
    """

    start_x: np.ndarray
    start_y: np.ndarray
    dx: np.ndarray
    dy: np.ndarray
    inverse_length2: np.ndarray


def _nearest_segments(
    x: np.ndarray, y: np.ndarray, segments: _Segments
) -> tuple[np.ndarray, np.ndarray]:
    """Find, for each point, the nearest segment and the spot on it.

    Every point is measured against every segment at once (numpy), so
    the caller passes the points a few at a time. The arrays are updated
    in place, to keep memory traffic down.

    Args:
        x: The points, east-west, in meters on the flat map.
        y: The points, north-south, in meters on the flat map.
        segments: The route's segments on the same map.

    Returns:
        For each point, the index of the nearest segment, and how far
        along it the nearest spot is, from 0 (its start) to 1 (its end).
    """
    off_x = x[:, None] - segments.start_x
    off_y = y[:, None] - segments.start_y
    along = off_x * segments.dx
    along += off_y * segments.dy
    along *= segments.inverse_length2
    np.clip(along, 0.0, 1.0, out=along)
    # What is left of each offset after the step along the segment.
    off_x -= along * segments.dx
    off_y -= along * segments.dy
    off_x *= off_x
    off_y *= off_y
    off_x += off_y
    nearest = np.argmin(off_x, axis=1)
    return nearest, along[np.arange(len(x)), nearest]


def _distances_to_segment(
    x: np.ndarray,
    y: np.ndarray,
    start: tuple[float, float],
    end: tuple[float, float],
) -> np.ndarray:
    """Measure how far each point is from one segment, on the flat map.

    Args:
        x: The points, east-west, in meters.
        y: The points, north-south, in meters.
        start: The segment's start, (x, y).
        end: The segment's end, (x, y).

    Returns:
        One distance per point, in meters.
    """
    dx, dy = end[0] - start[0], end[1] - start[1]
    off_x, off_y = x - start[0], y - start[1]
    length2 = dx * dx + dy * dy
    along = (off_x * dx + off_y * dy) / length2 if length2 else 0.0
    along = np.clip(along, 0.0, 1.0)
    return np.hypot(off_x - along * dx, off_y - along * dy)


def _meters_per(unit: str) -> float:
    """Give the length of one unit, in meters.

    Args:
        unit: "mi" or "km".

    Returns:
        Meters in one unit.

    Raises:
        ValueError: If the unit is unknown.
    """
    try:
        return METERS_PER_UNIT[unit]
    except KeyError:
        known = ", ".join(sorted(METERS_PER_UNIT))
        raise ValueError(
            f"Unknown distance unit {unit!r}. Known: {known}."
        ) from None


def _radians(
    points: Sequence[Coordinates],
) -> tuple[np.ndarray, np.ndarray]:
    """Split points into latitudes and longitudes, in radians.

    Args:
        points: The points.

    Returns:
        The latitudes and the longitudes.
    """
    lat_lng = np.radians(np.asarray(points, dtype=float).reshape(-1, 2))
    return lat_lng[:, 0], lat_lng[:, 1]


def _to_plane(
    lat: np.ndarray, lng: np.ndarray, center_lat: float
) -> tuple[np.ndarray, np.ndarray]:
    """Lay points on a flat map, in meters (equirectangular projection).

    Accurate near the centre latitude; it only ranks distances here.

    Args:
        lat: Latitudes, in radians.
        lng: Longitudes, in radians.
        center_lat: The latitude where the map is true, in radians.

    Returns:
        East-west and north-south positions, in meters.
    """
    x = EARTH_RADIUS_M * lng * math.cos(center_lat)
    y = EARTH_RADIUS_M * lat
    return x, y


def _haversine_m(
    lat1: np.ndarray, lng1: np.ndarray, lat2: np.ndarray, lng2: np.ndarray
) -> np.ndarray:
    """Measure great-circle distances, element by element.

    Args:
        lat1: Latitudes of the first points, in radians.
        lng1: Longitudes of the first points, in radians.
        lat2: Latitudes of the second points, in radians.
        lng2: Longitudes of the second points, in radians.

    Returns:
        The distances, in meters.
    """
    h = (
        np.sin((lat2 - lat1) / 2) ** 2
        + np.cos(lat1) * np.cos(lat2) * np.sin((lng2 - lng1) / 2) ** 2
    )
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(np.minimum(h, 1.0)))


def _step_lengths_m(lat: np.ndarray, lng: np.ndarray) -> np.ndarray:
    """Measure each step of a line, from one point to the next.

    Args:
        lat: Latitudes of the line's points, in radians.
        lng: Longitudes of the line's points, in radians.

    Returns:
        One length per step, in meters (one fewer than the points).
    """
    return _haversine_m(lat[:-1], lng[:-1], lat[1:], lng[1:])


def _cumulative_m(steps: np.ndarray) -> np.ndarray:
    """Add up step lengths into distances from the first point.

    Args:
        steps: The length of each step, in meters.

    Returns:
        One distance per point, starting at 0, in meters.
    """
    return np.concatenate(([0.0], np.cumsum(steps)))
