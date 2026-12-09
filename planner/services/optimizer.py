"""Cheapest fuel stops along a fixed route. Pure Python: no Django import.

Greedy algorithm, optimal for a fixed route ("To fill or not to fill",
Khuller, Malekian and Mestre). At each station:

- a cheaper station is within range: buy only enough fuel to reach the
  first one;
- no cheaper station is within range: fill the tank and go to the
  cheapest station within range.

The destination counts as a station with price 0, so the vehicle never
arrives with fuel it paid for and did not use. The fuel in the tank at
departure is not paid for.

Unit-agnostic: distances, fuel and money are in whatever units the caller
uses (e.g. miles, gallons and USD). Money and fuel are Decimal.
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, ROUND_UP, Decimal

from planner.exceptions import (
    InsufficientStartFuelError,
    NoStationInRangeError,
)

FUEL_STEP = Decimal("0.001")  # fuel quantities: 3 decimals
MONEY_STEP = Decimal("0.01")  # money: 2 decimals


@dataclass(frozen=True)
class Vehicle:
    """The vehicle's fuel characteristics.

    Attributes:
        range: Distance on a full tank, e.g. 500 (miles).
        efficiency: Distance per fuel unit, e.g. 10 (miles per gallon).
    """

    range: float
    efficiency: float

    @property
    def tank_capacity(self) -> float:
        """Fuel in a full tank: range / efficiency, e.g. 50 (gallons)."""
        return self.range / self.efficiency


@dataclass(frozen=True)
class FuelStation:
    """A station on the route: only what the optimizer needs.

    Attributes:
        station_id: The station's database id.
        distance_from_start: Distance along the route from the start.
        fuel_price: Price per fuel unit.
    """

    station_id: int
    distance_from_start: float
    fuel_price: Decimal


@dataclass(frozen=True)
class FuelStop:
    """A planned stop: where, at what price, how much fuel, for how much.

    Attributes:
        station_id: The station's database id.
        distance_from_start: Distance along the route from the start.
        fuel_price: Price per fuel unit.
        fuel_bought: Fuel bought here, 3 decimals.
        amount_paid: fuel_bought * fuel_price, 2 decimals.
    """

    station_id: int
    distance_from_start: float
    fuel_price: Decimal
    fuel_bought: Decimal
    amount_paid: Decimal


@dataclass(frozen=True)
class FuelPlan:
    """The cheapest way to fuel the trip.

    Attributes:
        stops: The stops in route order; a stop always buys some fuel.
        fuel_used: Fuel burned over the whole route, 3 decimals.
        fuel_bought: Fuel bought at all stops, 3 decimals.
        total_cost: Money paid at all stops, 2 decimals.
    """

    stops: list[FuelStop]
    fuel_used: Decimal
    fuel_bought: Decimal
    total_cost: Decimal


def plan_fuel_stops(
    route_length: float,
    stations: list[FuelStation],
    vehicle: Vehicle,
    start_fuel: Decimal,
) -> FuelPlan:
    """Plan where to stop and how much fuel to buy, at minimum cost.

    Stations before the start or at/after the destination are ignored.

    Args:
        route_length: Distance from the start to the destination.
        stations: The stations along the route, in any order.
        vehicle: Range and efficiency of the vehicle.
        start_fuel: Fuel in the tank at departure, 0 to a full tank.

    Returns:
        The stops and the totals of fuel used, fuel bought and money paid.

    Raises:
        ValueError: start_fuel is negative or more than the tank holds.
        NoStationInRangeError: A stretch longer than the vehicle range has
            no station.
        InsufficientStartFuelError: The start fuel does not reach the
            first station.
    """
    max_range = _decimal(vehicle.range)
    efficiency = _decimal(vehicle.efficiency)
    capacity = max_range / efficiency
    if not 0 <= start_fuel <= capacity:
        raise ValueError(f"start_fuel must be between 0 and {capacity}.")

    destination = FuelStation(-1, route_length, Decimal(0))
    on_route = [
        station
        for station in stations
        if 0 <= station.distance_from_start < route_length
    ]
    path = [*sorted(on_route, key=_distance), destination]
    _check_gaps(path, max_range)

    needed = _decimal(path[0].distance_from_start) / efficiency
    if start_fuel < needed:
        raise InsufficientStartFuelError(
            f"The start fuel ({start_fuel}) does not reach the first fuel "
            f"station, {path[0].distance_from_start:.1f} away.",
            details={"minimum_start_fuel": float(_round_up(needed))},
        )

    fuel = start_fuel - needed
    stops: list[FuelStop] = []
    here = 0
    while path[here] is not destination:
        ahead = _within_range(path, here, max_range)
        target = _next_cheaper_station(path, here, ahead)
        if target is not None:
            needed = _fuel_between(path[here], path[target], efficiency)
            to_buy = max(Decimal(0), needed - fuel)
        else:
            target = _cheapest_in_range(path, ahead)
            to_buy = capacity - fuel

        stop = _stop(path[here], to_buy)
        if stop.fuel_bought > 0:
            stops.append(stop)
        fuel += to_buy - _fuel_between(path[here], path[target], efficiency)
        here = target

    route_fuel = _decimal(route_length) / efficiency
    return FuelPlan(
        stops=stops,
        fuel_used=route_fuel.quantize(FUEL_STEP, ROUND_HALF_UP),
        fuel_bought=sum((s.fuel_bought for s in stops), Decimal(0)),
        total_cost=sum((s.amount_paid for s in stops), Decimal(0)),
    )


def _check_gaps(path: list[FuelStation], max_range: Decimal) -> None:
    """Make sure no stretch between two stops is longer than the range.

    Args:
        path: The stations in route order, ending with the destination.
        max_range: The vehicle range.

    Raises:
        NoStationInRangeError: The first stretch that is too long.
    """
    previous = Decimal(0)
    for station in path:
        position = _decimal(station.distance_from_start)
        if position - previous > max_range:
            # Rounded like every distance the API gives.
            start, end = round(float(previous), 1), round(float(position), 1)
            limit = float(max_range)
            raise NoStationInRangeError(
                f"No fuel station between {start} and {end} from the "
                f"start: longer than the vehicle range ({limit:g}).",
                details={"gap_start": start, "gap_end": end},
            )
        previous = position


def _within_range(
    path: list[FuelStation], here: int, max_range: Decimal
) -> list[int]:
    """List the stations ahead that a full tank reaches.

    Args:
        path: The stations in route order, ending with the destination.
        here: Index of the current station.
        max_range: The vehicle range.

    Returns:
        Their indexes in path, nearest first; never empty after
        _check_gaps.
    """
    position = _decimal(path[here].distance_from_start)
    return [
        index
        for index in range(here + 1, len(path))
        if _decimal(path[index].distance_from_start) - position <= max_range
    ]


def _next_cheaper_station(
    path: list[FuelStation], here: int, ahead: list[int]
) -> int | None:
    """Find the nearest station ahead that is strictly cheaper.

    Args:
        path: The stations in route order, ending with the destination.
        here: Index of the current station.
        ahead: Indexes of the stations within range, nearest first.

    Returns:
        Its index in path, or None when none is cheaper.
    """
    price = path[here].fuel_price
    return next((i for i in ahead if path[i].fuel_price < price), None)


def _cheapest_in_range(path: list[FuelStation], ahead: list[int]) -> int:
    """Find the cheapest station within range; on a tie, the nearest.

    Args:
        path: The stations in route order, ending with the destination.
        ahead: Indexes of the stations within range, nearest first.

    Returns:
        Its index in path.
    """
    return min(ahead, key=lambda index: path[index].fuel_price)


def _fuel_between(
    origin: FuelStation, target: FuelStation, efficiency: Decimal
) -> Decimal:
    """Compute the fuel burned driving from one station to another.

    Args:
        origin: Where the vehicle is.
        target: Where it goes, further along the route.
        efficiency: Distance per fuel unit.

    Returns:
        The fuel needed, not rounded.
    """
    distance = _decimal(target.distance_from_start) - _decimal(
        origin.distance_from_start
    )
    return distance / efficiency


def _stop(station: FuelStation, fuel: Decimal) -> FuelStop:
    """Build a stop, rounding fuel to 3 decimals and money to 2.

    Args:
        station: Where the fuel is bought.
        fuel: Fuel bought, not rounded.

    Returns:
        The stop.
    """
    fuel_bought = fuel.quantize(FUEL_STEP, ROUND_HALF_UP)
    amount_paid = (fuel_bought * station.fuel_price).quantize(
        MONEY_STEP, ROUND_HALF_UP
    )
    return FuelStop(
        station_id=station.station_id,
        distance_from_start=station.distance_from_start,
        fuel_price=station.fuel_price,
        fuel_bought=fuel_bought,
        amount_paid=amount_paid,
    )


def _distance(station: FuelStation) -> float:
    """Sort key: the station's distance from the start.

    Args:
        station: A station.

    Returns:
        Its distance from the start.
    """
    return station.distance_from_start


def _round_up(fuel: Decimal) -> Decimal:
    """Round fuel up to 3 decimals, so the amount is always enough.

    Args:
        fuel: A fuel quantity.

    Returns:
        The quantity, rounded up.
    """
    return fuel.quantize(FUEL_STEP, ROUND_UP)


def _decimal(value: float) -> Decimal:
    """Convert a float to the Decimal of its shortest repr (500.0 -> 500.0).

    Args:
        value: A float, e.g. a distance.

    Returns:
        The exact Decimal of how the float prints.
    """
    return Decimal(str(value))
