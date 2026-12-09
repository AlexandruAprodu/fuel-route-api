"""Integration tests of the trip models: the rules the database enforces."""

from decimal import Decimal

import pytest
from django.db import IntegrityError, transaction

from planner.models import Station, Trip, TripStop

pytestmark = pytest.mark.django_db


def make_trip(**fields: object) -> Trip:
    """Save a valid trip, with some fields replaced.

    Args:
        **fields: The fields to replace.

    Returns:
        The trip.
    """
    values = {
        "start_query": "Austin, TX",
        "start_lat": 30.2672,
        "start_lng": -97.7431,
        "finish_query": "Waco, TX",
        "finish_lat": 31.5493,
        "finish_lng": -97.1467,
        "start_fuel": Decimal("50"),
        "vehicle_range": 500,
        "vehicle_efficiency": 10,
        "distance_unit": "mi",
        "fuel_unit": "gal",
        "currency": "USD",
        "estimated_distance": 101.2,
        "estimated_duration": 1.6,
        "route": {"type": "LineString", "coordinates": []},
        "fuel_used": Decimal("10.12"),
        "fuel_bought": Decimal("0"),
        "total_cost": Decimal("0"),
        "routing_provider": "fake",
        "execution_time_ms": 12.5,
    }
    return Trip.objects.create(**(values | fields))


def make_stop(trip: Trip, **fields: object) -> TripStop:
    """Save a valid stop of a trip, with some fields replaced.

    Args:
        trip: The trip.
        **fields: The fields to replace.

    Returns:
        The stop.
    """
    station = Station.objects.create(
        source="opis",
        external_id=f"S{Station.objects.count()}",
        name="STOP",
        city="Temple",
        region="TX",
        country="US",
        fuel_price=Decimal("3.000"),
        currency="USD",
        lat=31.0982,
        lng=-97.3428,
    )
    values = {
        "trip": trip,
        "stop_number": 1,
        "station": station,
        "distance_from_start": 65.0,
        "fuel_price": Decimal("3.000"),
        "fuel_bought": Decimal("5.000"),
        "amount_paid": Decimal("15.00"),
    }
    return TripStop.objects.create(**(values | fields))


def test_tank_capacity_is_derived():
    """500 mi at 10 mpg: 50 gal, not stored."""
    assert make_trip().tank_capacity == 50


def test_labels():
    """Names when the client sent names, coordinates otherwise."""
    named = make_trip()
    by_coordinates = make_trip(start_query="", finish_query="")

    assert str(named) == f"Trip {named.pk}: Austin, TX -> Waco, TX"
    assert str(by_coordinates) == (
        f"Trip {by_coordinates.pk}: 30.2672, -97.7431 -> 31.5493, -97.1467"
    )
    assert str(make_stop(named)) == f"Trip {named.pk}, stop 1"


@pytest.mark.parametrize(
    "fields",
    [
        {"start_fuel": Decimal("-1")},
        {"estimated_distance": -1.0},
        {"total_cost": Decimal("-0.01")},
    ],
)
def test_a_trip_cannot_hold_negative_values(fields):
    """The database refuses them."""
    with pytest.raises(IntegrityError), transaction.atomic():
        make_trip(**fields)


@pytest.mark.parametrize(
    "fields",
    [
        {"stop_number": 0},
        {"fuel_bought": Decimal("0")},
        {"amount_paid": Decimal("-0.01")},
    ],
)
def test_a_stop_cannot_hold_invalid_values(fields):
    """Stops start at 1, always buy fuel, never cost less than 0."""
    trip = make_trip()

    with pytest.raises(IntegrityError), transaction.atomic():
        make_stop(trip, **fields)


def test_stop_numbers_are_unique_per_trip():
    """Two stops of one trip cannot share a number."""
    trip = make_trip()
    make_stop(trip)

    with pytest.raises(IntegrityError), transaction.atomic():
        make_stop(trip)


def test_a_station_with_stops_cannot_be_deleted():
    """Plans keep their stations (PROTECT)."""
    stop = make_stop(make_trip())

    with pytest.raises(IntegrityError), transaction.atomic():
        Station.objects.filter(pk=stop.station_id).delete()
