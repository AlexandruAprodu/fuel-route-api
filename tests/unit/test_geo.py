"""Unit tests of the route geometry, with hand-computed expected values.

On the mean-radius sphere (6,371,008.8 m), one degree of latitude is
111.195 km, or 69.093 mi; one degree of longitude is that times the
cosine of the latitude (at 41 degrees: 52.145 mi).
"""

import time

import numpy as np
import pytest

from integrations.types import Coordinates
from planner.services.geo import (
    Outline,
    bounding_box,
    cumulative_distances,
    distance_between,
    meters_to,
    project_on_route,
    simplify,
)

DEGREE_MI = 69.093  # one degree of latitude
DEGREE_KM = 111.195


def chicago_to_los_angeles(count: int) -> list[Coordinates]:
    """Build a winding line from Chicago to Los Angeles, like a road.

    It bends about 20 mi north and south of the straight line, six and a
    half times along the way.

    Args:
        count: How many points the line has.

    Returns:
        The points, from Chicago to Los Angeles.
    """
    lat = np.linspace(41.88, 34.05, count)
    lat += 0.3 * np.sin(np.linspace(0, 40, count))
    lng = np.linspace(-87.63, -118.24, count)
    return [Coordinates(*point) for point in np.column_stack((lat, lng))]


def test_meters_to_miles_and_kilometers():
    """A mile is 1,609.344 m; a kilometer is 1,000 m."""
    assert meters_to("mi", 1609.344) == pytest.approx(1.0)
    assert meters_to("km", 2500) == pytest.approx(2.5)


def test_an_unknown_unit_is_rejected():
    """Only miles and kilometers are known."""
    with pytest.raises(ValueError, match="Known: km, mi"):
        meters_to("ft", 1.0)


def test_one_degree_of_latitude():
    """Along a meridian, one degree is 2 * pi * R / 360."""
    a, b = Coordinates(40.0, -100.0), Coordinates(41.0, -100.0)

    assert distance_between(a, b, "mi") == pytest.approx(DEGREE_MI, abs=1e-3)
    assert distance_between(a, b, "km") == pytest.approx(DEGREE_KM, abs=1e-3)


def test_known_city_pair_distance():
    """JFK to LAX is 2,475 mi (published airline distance, ellipsoid).

    The sphere gives 2,469.5 mi: 0.2% short, within the 0.5% expected.
    """
    jfk = Coordinates(40.6413, -73.7781)
    lax = Coordinates(33.9416, -118.4085)

    assert distance_between(jfk, lax, "mi") == pytest.approx(2475, rel=0.005)


def test_cumulative_distances():
    """Two degrees north then one east at 41: 0, 69.093, 138.186, +52.145.

    For the last step, the great circle and the 41st parallel differ by
    0.0003 mi: both are 52.145 mi.
    """
    points = [
        Coordinates(39.0, -100.0),
        Coordinates(40.0, -100.0),
        Coordinates(41.0, -100.0),
        Coordinates(41.0, -99.0),
    ]

    distances = cumulative_distances(points, "mi")

    assert distances == pytest.approx(
        [0, DEGREE_MI, 2 * DEGREE_MI, 2 * DEGREE_MI + 52.145], abs=0.01
    )


def test_cumulative_distances_of_no_points():
    """No points, no distances."""
    assert cumulative_distances([], "mi") == []


def test_simplify_a_straight_line_keeps_only_its_ends():
    """101 points on one meridian are all on the line between its ends."""
    line = [Coordinates(40 + i / 100, -100.0) for i in range(101)]

    assert simplify(line, 0.5, "mi") == [line[0], line[-1]]


def test_simplify_keeps_a_bend_larger_than_the_tolerance():
    """The middle point is 0.1 degree of longitude off: about 5.25 mi.

    0.1 * 69.093 * cos(40.5 degrees) = 5.25 mi: kept at 0.5 mi of
    tolerance, dropped at 10 mi.
    """
    bend = [
        Coordinates(40.0, -100.0),
        Coordinates(40.5, -99.9),
        Coordinates(41.0, -100.0),
    ]

    assert simplify(bend, 0.5, "mi") == bend
    assert simplify(bend, 10, "mi") == [bend[0], bend[-1]]


def test_simplify_keeps_every_dropped_point_within_the_tolerance():
    """A winding 2,000-point line shrinks, and stays within 0.5 mi of it.

    0.01 mi of slack: the check measures on the sphere, simplify on a
    flat map of each stretch.
    """
    line = chicago_to_los_angeles(2000)

    kept = simplify(line, 0.5, "mi")
    positions = project_on_route(line, kept, "mi")

    assert kept[0] == line[0]
    assert kept[-1] == line[-1]
    assert len(kept) < 2000 / 4
    assert max(p.distance_to_route for p in positions) <= 0.5 + 0.01


def test_simplify_short_lines_unchanged():
    """With fewer than three points there is nothing to drop."""
    two = [Coordinates(40.0, -100.0), Coordinates(41.0, -100.0)]

    assert simplify(two, 0.5, "mi") == two
    assert simplify([], 0.5, "mi") == []


def test_bounding_box_with_a_margin():
    """10 mi is 10 / 69.093 = 0.14473 degree of latitude.

    The farthest edge from the equator is 41.14473 degrees north, where a
    degree of longitude is cos(41.14473) = 0.75305 of a degree of
    latitude: the longitude margin is 0.14473 / 0.75305 = 0.19219.
    """
    box = bounding_box(
        [Coordinates(40.0, -100.0), Coordinates(41.0, -99.0)], 10, "mi"
    )

    assert box.min_lat == pytest.approx(40 - 0.14473, abs=1e-5)
    assert box.max_lat == pytest.approx(41 + 0.14473, abs=1e-5)
    assert box.min_lng == pytest.approx(-100 - 0.19219, abs=1e-5)
    assert box.max_lng == pytest.approx(-99 + 0.19219, abs=1e-5)


def test_bounding_box_stays_on_the_map():
    """Near a pole, the window stops at 90 degrees and at +-180."""
    box = bounding_box([Coordinates(89.99, 0.0)], 100, "km")

    assert box.max_lat == 90.0
    assert (box.min_lng, box.max_lng) == (-180.0, 180.0)


def test_bounding_box_needs_points():
    """There is no window around nothing."""
    with pytest.raises(ValueError, match="at least one point"):
        bounding_box([], 10, "mi")


NORTHBOUND = [Coordinates(40.0, -100.0), Coordinates(42.0, -100.0)]


def test_a_station_on_the_route_is_on_it():
    """Halfway up a 2-degree meridian: 69.093 mi along, 0 off."""
    [position] = project_on_route(
        [Coordinates(41.0, -100.0)], NORTHBOUND, "mi"
    )

    assert position.distance_from_start == pytest.approx(DEGREE_MI, abs=0.01)
    assert position.distance_to_route == pytest.approx(0, abs=0.01)


def test_a_station_off_the_route_is_far():
    """One degree east at 41 north: 52.145 mi off, still 69.093 mi along."""
    [position] = project_on_route([Coordinates(41.0, -99.0)], NORTHBOUND, "mi")

    assert position.distance_from_start == pytest.approx(DEGREE_MI, abs=0.01)
    assert position.distance_to_route == pytest.approx(52.145, abs=0.01)


def test_stations_beyond_the_ends_are_clamped_to_them():
    """One degree south of the start and one north of the finish."""
    before, after = project_on_route(
        [Coordinates(39.0, -100.0), Coordinates(43.0, -100.0)],
        NORTHBOUND,
        "mi",
    )

    assert before.distance_from_start == 0
    assert before.distance_to_route == pytest.approx(DEGREE_MI, abs=0.01)
    assert after.distance_from_start == pytest.approx(2 * DEGREE_MI, abs=0.01)
    assert after.distance_to_route == pytest.approx(DEGREE_MI, abs=0.01)


def test_a_station_is_matched_to_the_nearest_segment():
    """North one degree, then east one degree along the 41st parallel.

    A station at (41, -99.5) sits halfway along the second segment:
    69.093 + 52.145 / 2 = 95.166 mi from the start, on the route.
    """
    route = [
        Coordinates(40.0, -100.0),
        Coordinates(41.0, -100.0),
        Coordinates(41.0, -99.0),
    ]

    [position] = project_on_route([Coordinates(41.0, -99.5)], route, "mi")

    assert position.distance_from_start == pytest.approx(95.166, abs=0.005)
    assert position.distance_to_route == pytest.approx(0, abs=0.01)


def test_project_in_kilometers():
    """The same station as above, in kilometers: 111.195 along."""
    [position] = project_on_route(
        [Coordinates(41.0, -100.0)], NORTHBOUND, "km"
    )

    assert position.distance_from_start == pytest.approx(DEGREE_KM, abs=0.01)


def test_repeated_route_points_are_harmless():
    """A zero-length segment (a point sent twice) changes nothing."""
    route = [NORTHBOUND[0], NORTHBOUND[0], NORTHBOUND[1]]

    [position] = project_on_route([Coordinates(41.0, -100.0)], route, "mi")

    assert position.distance_from_start == pytest.approx(DEGREE_MI, abs=0.01)


def test_project_without_stations():
    """No stations, no positions."""
    assert project_on_route([], NORTHBOUND, "mi") == []


def test_project_needs_a_route():
    """A single point is not a route."""
    with pytest.raises(ValueError, match="at least two points"):
        project_on_route([NORTHBOUND[0]], NORTHBOUND[:1], "mi")


def test_projection_is_fast_enough():
    """5,000 stations on a 2,000-point route, Chicago to Los Angeles.

    The target is under 100 ms; the best of three runs is timed, so a
    busy machine does not fail the test by chance.
    """
    route = chicago_to_los_angeles(2000)
    rng = np.random.default_rng(seed=1)
    stations = [
        Coordinates(*point)
        for point in rng.uniform((33, -119), (43, -87), size=(5000, 2))
    ]

    timings = []
    for _ in range(3):
        started = time.perf_counter()
        positions = project_on_route(stations, route, "mi")
        timings.append(time.perf_counter() - started)

    assert len(positions) == 5000
    assert min(timings) < 0.1


# A 10 x 10 degree square with a 2 x 2 lake in the middle, and an island
# off its east side; [lng, lat] like GeoJSON. The square is closed (first
# point repeated), the lake and the island are not: both are accepted.
SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10], [0, 0]]
LAKE = [[4, 4], [6, 4], [6, 6], [4, 6]]
ISLAND = [[12, 4], [13, 4], [13, 5]]


@pytest.mark.parametrize(
    ("lat", "lng", "inside"),
    [
        (2.0, 2.0, True),  # on land
        (5.0, 5.0, False),  # in the lake
        (5.0, 3.0, True),  # level with the lake, west of it
        (4.2, 12.9, True),  # on the island
        (5.0, 11.0, False),  # at sea, between land and island
        (5.0, -1.0, False),  # west of everything
        (11.0, 5.0, False),  # north of everything
    ],
)
def test_outline_contains(lat, lng, inside):
    """Inside the land or the island; not in the lake, not at sea."""
    outline = Outline.from_rings([SQUARE, LAKE, ISLAND])

    assert outline.contains(Coordinates(lat, lng)) is inside
