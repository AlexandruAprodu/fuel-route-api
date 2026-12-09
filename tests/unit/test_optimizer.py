"""Unit tests of the fuel optimizer, with hand-computed expected values.

The vehicle is the exercise's: 500 mi range, 10 mpg, so a 50 gal tank.
Each test states its arithmetic in comments.
"""

import ast
from decimal import Decimal
from pathlib import Path

import pytest

from planner import exceptions
from planner.exceptions import (
    InsufficientStartFuelError,
    NoStationInRangeError,
)
from planner.services import optimizer
from planner.services.optimizer import (
    FuelPlan,
    FuelStation,
    Vehicle,
    plan_fuel_stops,
)

TRUCK = Vehicle(range=500, efficiency=10)
FULL = Decimal(50)


def station(station_id: int, distance: float, price: str) -> FuelStation:
    """Build a station on the route.

    Args:
        station_id: The station id.
        distance: Distance from the start, in miles.
        price: Price per gallon, as text.

    Returns:
        The station.
    """
    return FuelStation(station_id, distance, Decimal(price))


def bought(plan: FuelPlan) -> list[tuple[int, str, str]]:
    """Summarize the stops as (station id, gallons, dollars), as text.

    Args:
        plan: A fuel plan.

    Returns:
        One tuple per stop, in route order.
    """
    return [
        (stop.station_id, str(stop.fuel_bought), str(stop.amount_paid))
        for stop in plan.stops
    ]


def test_tank_capacity_is_range_over_efficiency():
    """500 mi at 10 mpg is a 50 gal tank."""
    assert TRUCK.tank_capacity == 50


def test_route_within_the_start_fuel_needs_no_stop():
    """300 mi on a full tank (500 mi): no stop, nothing paid."""
    plan = plan_fuel_stops(300, [station(1, 100, "3.00")], TRUCK, FULL)

    assert plan.stops == []
    assert plan.total_cost == 0
    assert plan.fuel_used == Decimal("30.000")  # 300 / 10


def test_exactly_one_stop():
    """600 mi, full tank, one station at 200 mi.

    Arrive at 200 with 30 gal; 400 mi to go need 40 gal: buy 10 at $3.
    """
    plan = plan_fuel_stops(600, [station(1, 200, "3.00")], TRUCK, FULL)

    assert bought(plan) == [(1, "10.000", "30.00")]
    assert plan.total_cost == Decimal("30.00")


def test_cheaper_station_ahead_buys_only_enough_to_reach_it():
    """1000 mi: A at 400 ($4), B at 600 ($3).

    At A with 10 gal, B is cheaper and 200 mi away: buy 10 gal at $4.
    At B with 0 gal, the destination is 400 mi away: buy 40 gal at $3.
    """
    stations = [station(1, 400, "4.00"), station(2, 600, "3.00")]

    plan = plan_fuel_stops(1000, stations, TRUCK, FULL)

    assert bought(plan) == [(1, "10.000", "40.00"), (2, "40.000", "120.00")]
    assert plan.total_cost == Decimal("160.00")


def test_no_cheaper_station_in_range_fills_the_tank():
    """1000 mi: A at 400 ($3), B at 600 ($4).

    At A with 10 gal, nothing cheaper within 500 mi and the destination is
    600 mi away: fill up, 40 gal at $3. Arrive at B with 30 gal; the
    destination is 400 mi away: buy 10 gal at $4.
    """
    stations = [station(1, 400, "3.00"), station(2, 600, "4.00")]

    plan = plan_fuel_stops(1000, stations, TRUCK, FULL)

    assert bought(plan) == [(1, "40.000", "120.00"), (2, "10.000", "40.00")]


def test_skips_the_dearer_stations_and_stops_at_the_cheapest():
    """1000 mi: A 300 ($3.50), B 450 ($3.00), C 700 ($3.80), D 900 ($3.20).

    The start fuel reaches B, the cheapest ahead: A is skipped. At B with
    5 gal nothing is cheaper up to 950 mi: fill up, 45 gal = $135, then go
    to D, the cheapest in range (C skipped). At D with 5 gal, 100 mi to
    go: buy 5 gal = $16. Total $151.
    """
    stations = [
        station(1, 300, "3.50"),
        station(2, 450, "3.00"),
        station(3, 700, "3.80"),
        station(4, 900, "3.20"),
    ]

    plan = plan_fuel_stops(1000, stations, TRUCK, FULL)

    assert bought(plan) == [(2, "45.000", "135.00"), (4, "5.000", "16.00")]
    assert plan.total_cost == Decimal("151.00")


def test_gap_longer_than_the_range_is_reported():
    """1200 mi: stations at 300 and 900 leave a 600 mi gap."""
    stations = [station(1, 300, "3.00"), station(2, 900, "3.00")]

    with pytest.raises(NoStationInRangeError) as error:
        plan_fuel_stops(1200, stations, TRUCK, FULL)

    assert error.value.details == {"gap_start": 300.0, "gap_end": 900.0}


def test_no_station_at_all_on_a_long_route_is_a_gap_from_the_start():
    """600 mi with no station: the gap runs from the start to the end."""
    with pytest.raises(NoStationInRangeError) as error:
        plan_fuel_stops(600, [], TRUCK, FULL)

    assert error.value.details == {"gap_start": 0.0, "gap_end": 600.0}


def test_start_fuel_short_of_the_first_station_reports_the_minimum():
    """10 gal reach 100 mi; the first station is at 150 mi: 15 gal needed."""
    with pytest.raises(InsufficientStartFuelError) as error:
        plan_fuel_stops(400, [station(1, 150, "3.00")], TRUCK, Decimal("10"))

    assert error.value.details == {"minimum_start_fuel": 15.0}


def test_empty_tank_with_a_station_at_the_start():
    """0 gal, station at mile 0, 300 mi route: buy 30 gal at $3 = $90."""
    plan = plan_fuel_stops(300, [station(1, 0, "3.00")], TRUCK, Decimal(0))

    assert bought(plan) == [(1, "30.000", "90.00")]


def test_station_exactly_at_the_range_limit_is_reachable():
    """A full tank reaches the station at 500 mi exactly; 300 mi remain."""
    plan = plan_fuel_stops(800, [station(1, 500, "3.00")], TRUCK, FULL)

    assert bought(plan) == [(1, "30.000", "90.00")]


def test_equal_prices_give_the_same_plan_in_any_input_order():
    """1200 mi, A 400, B 600, C 800, all $3.

    Equal is not cheaper: at A (10 gal) fill up, 40 gal; go to the nearest
    of the equally cheap, B (30 gal), fill up, 20 gal; at C (30 gal) buy
    the 10 gal still needed. 70 gal * $3 = $210.
    """
    stations = [
        station(1, 400, "3.00"),
        station(2, 600, "3.00"),
        station(3, 800, "3.00"),
    ]

    plan = plan_fuel_stops(1200, stations, TRUCK, FULL)
    shuffled = plan_fuel_stops(1200, stations[::-1], TRUCK, FULL)

    assert bought(plan) == [
        (1, "40.000", "120.00"),
        (2, "20.000", "60.00"),
        (3, "10.000", "30.00"),
    ]
    assert shuffled == plan


def test_totals_add_up():
    """Total cost and fuel are the sums of the stops; fuel used = route/10."""
    stations = [station(1, 400, "4.00"), station(2, 600, "3.00")]

    plan = plan_fuel_stops(1000, stations, TRUCK, FULL)

    assert plan.total_cost == sum(s.amount_paid for s in plan.stops)
    assert plan.fuel_bought == sum(s.fuel_bought for s in plan.stops)
    assert plan.fuel_used == Decimal("100.000")
    assert plan.fuel_used == FULL + plan.fuel_bought  # arrives empty


def test_fuel_and_money_are_rounded():
    """733.33 mi, station at 400 ($3.333), full tank.

    At 400 with 10 gal, 333.33 mi left need 33.333 gal: buy 23.333 gal.
    23.333 * 3.333 = 77.768889 -> $77.77.
    """
    plan = plan_fuel_stops(733.33, [station(1, 400, "3.333")], TRUCK, FULL)

    assert bought(plan) == [(1, "23.333", "77.77")]


def test_stations_outside_the_route_are_ignored():
    """Stations before the start or past the destination are never used."""
    stations = [station(1, -5, "1.00"), station(2, 1100, "1.00")]

    plan = plan_fuel_stops(400, stations, TRUCK, FULL)

    assert plan.stops == []


@pytest.mark.parametrize("start_fuel", [Decimal("-1"), Decimal("50.001")])
def test_start_fuel_must_fit_the_tank(start_fuel):
    """Start fuel below zero or above a full tank is a programming error."""
    with pytest.raises(ValueError, match="start_fuel"):
        plan_fuel_stops(100, [], TRUCK, start_fuel)


@pytest.mark.parametrize("module", [optimizer, exceptions])
def test_module_imports_nothing_from_django(module):
    """The optimizer and its errors are pure Python."""
    tree = ast.parse(Path(module.__file__).read_text(encoding="utf-8"))
    imported = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported.append(node.module or "")

    assert not [name for name in imported if name.startswith("django")]
