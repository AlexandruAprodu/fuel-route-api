"""Integration tests of the station search, on PostgreSQL.

The route runs north along the 100th meridian, 35 to 45 degrees:
690.934 mi. One degree of latitude is 69.093 mi; at 40 degrees north,
half a degree of longitude is 26.5 mi.
"""

from decimal import Decimal

import pytest

from integrations.types import Coordinates
from planner.models import Station
from planner.services.station_search import find_stations_along_route

pytestmark = pytest.mark.django_db

ROUTE = [Coordinates(35.0, -100.0), Coordinates(45.0, -100.0)]
ROUTE_LENGTH = 690.934


def add_station(
    external_id: str, lat: float, lng: float = -100.0, country: str = "US"
) -> Station:
    """Save a station.

    Args:
        external_id: Its id in the source.
        lat: Its latitude.
        lng: Its longitude; on the route by default.
        country: Its country; the US by default.

    Returns:
        The station.
    """
    return Station.objects.create(
        source="opis",
        external_id=external_id,
        name=external_id,
        city="Town",
        region="XX",
        country=country,
        fuel_price=Decimal("3.000"),
        currency="USD",
        lat=lat,
        lng=lng,
    )


def search(route_length: float = ROUTE_LENGTH) -> list[tuple[str, float]]:
    """Search the stations along ROUTE, with a 10 mi corridor.

    Args:
        route_length: The driving distance to scale to.

    Returns:
        (station name, distance from start) of each station found.
    """
    found = find_stations_along_route(ROUTE, route_length, 10, "US", "mi")
    return [(item.station.name, item.distance_from_start) for item in found]


def test_stations_in_the_corridor_in_route_order():
    """Saved out of order, found in order: 1 and 4 degrees north."""
    add_station("NORTH", 39.0)
    add_station("SOUTH", 36.0)

    assert search() == [
        ("SOUTH", pytest.approx(69.093, abs=1e-3)),
        ("NORTH", pytest.approx(4 * 69.093, abs=1e-2)),
    ]


def test_a_station_just_inside_the_corridor_is_kept():
    """0.1 degree east at 40 north: 5.3 mi off the route."""
    add_station("NEAR", 40.0, lng=-99.9)

    assert [name for name, _ in search()] == ["NEAR"]


def test_a_station_beyond_the_corridor_is_left_out():
    """Half a degree east at 40 north: 26.5 mi off the route."""
    add_station("FAR", 40.0, lng=-99.5)

    assert search() == []


def test_stations_of_another_country_are_left_out():
    """On the route, but not a US station."""
    add_station("ABROAD", 40.0, country="CA")

    assert search() == []


def test_distances_are_scaled_to_the_driving_distance():
    """A road twice as long as the line doubles every distance."""
    add_station("SOUTH", 36.0)

    [(_, distance)] = search(route_length=2 * ROUTE_LENGTH)

    assert distance == pytest.approx(2 * 69.093, abs=1e-2)


def test_no_station_near_the_route():
    """An empty window gives an empty list."""
    add_station("FLORIDA", 27.99, lng=-82.46)

    assert search() == []
