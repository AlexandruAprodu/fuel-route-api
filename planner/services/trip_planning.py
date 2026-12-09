"""Plan a trip: the work behind POST /api/v1/trips.

    resolve start and finish -> cache -> one routing call -> stations
    along the route -> cheapest fuel stops -> one short transaction

Everything that can fail runs before the first write, and no network
call happens inside the transaction. The cache maps a normalized request
to a trip id, written only after the commit; the database stays the one
source of truth. The cache only saves work: when it is down, every
request is planned anew.

Known and accepted: two identical requests that miss the cache at the
same moment both plan the trip (two routing calls, two trips).
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_DOWN, Decimal
from functools import lru_cache, partial
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from integrations.geocoding import base as geocoding
from integrations.geocoding.names import normalize_place_name
from integrations.routing import base as routing
from integrations.types import Coordinates
from planner.config import PlannerConfig, get_planner_config
from planner.exceptions import (
    LocationNotFoundError,
    LocationOutsideCountryError,
    NoRouteFoundError,
    RoutingTimeoutError,
    RoutingUnavailableError,
)
from planner.models import Trip, TripStop
from planner.services.geo import (
    Outline,
    distance_between,
    meters_to,
    simplify,
)
from planner.services.optimizer import (
    FuelPlan,
    FuelStation,
    FuelStop,
    plan_fuel_stops,
)
from planner.services.station_search import find_stations_along_route
from planner.services.trip_cache import get_trip_cache
from planner.timing import Stopwatch

logger = logging.getLogger(__name__)

ROUTE_TOLERANCE_M = 800.0  # route simplification: about half a mile
COORDINATE_DECIMALS = 4  # about 11 m: closer points share a cached plan
FUEL_STEP = Decimal("0.001")

DATA_DIR = Path(__file__).resolve().parents[2] / "data"
# The outline of each country served, for coordinates sent by clients;
# built by scripts/build_outline.py. A country not listed is not checked.
COUNTRY_OUTLINES = {"US": DATA_DIR / "us_outline.json"}
# Coordinates sent by a client may be at most this far from a road: the
# routing service starts the route at the nearest road, however far.
MAX_DISTANCE_TO_ROAD_M = 8_000.0  # about 5 mi


@dataclass(frozen=True)
class LocationInput:
    """A start or finish, as the client gave it.

    Attributes:
        query: The place as written, e.g. "Chicago, IL"; empty when the
            client sent coordinates.
        coordinates: The coordinates the client sent, or None.
    """

    query: str
    coordinates: Coordinates | None


@dataclass(frozen=True)
class TripRequest:
    """What the client asks to plan.

    Attributes:
        start: Where the trip starts.
        finish: Where the trip ends.
        start_fuel: Fuel in the tank at departure; None for a full tank.
        departure_time: When the trip starts; None for now.
    """

    start: LocationInput
    finish: LocationInput
    start_fuel: Decimal | None
    departure_time: datetime | None


@dataclass(frozen=True)
class PlanningResult:
    """A planned trip, and the times of this request.

    The times are computed for each request, never stored or cached.

    Attributes:
        trip: The trip, with its stops and their stations loaded.
        created: True if it was planned now, False if it came from the
            cache.
        departure_time: When the trip starts.
        estimated_arrival: Departure plus driving time.
    """

    trip: Trip
    created: bool
    departure_time: datetime
    estimated_arrival: datetime


def is_inside_country(point: Coordinates, country: str) -> bool:
    """Tell whether a point is inside a country.

    Args:
        point: The point.
        country: ISO 3166-1 alpha-2 code, e.g. "US".

    Returns:
        True if it is inside the country's outline, or if the country has
        no outline.
    """
    path = COUNTRY_OUTLINES.get(country)
    if path is None:
        return True
    return _load_outline(path).contains(point)


@lru_cache
def _load_outline(path: Path) -> Outline:
    """Read an outline file, once per process.

    Args:
        path: JSON with "rings": lists of [lng, lat] points.

    Returns:
        The outline.
    """
    with path.open(encoding="utf-8") as file:
        return Outline.from_rings(json.load(file)["rings"])


class TripPlanner:
    """Plans trips; built from a geocoder, a router and the settings."""

    def __init__(
        self,
        geocoder: geocoding.Geocoder,
        router: routing.RoutingProvider,
        config: PlannerConfig,
    ) -> None:
        """Set the services and the settings the planner uses.

        Args:
            geocoder: Turns place names into coordinates.
            router: Computes driving routes.
            config: The planner's domain settings.
        """
        self.geocoder = geocoder
        self.router = router
        self.config = config

    def plan(self, request: TripRequest) -> PlanningResult:
        """Plan a trip, or take the same plan from the cache.

        Args:
            request: What the client asks to plan.

        Returns:
            The trip, whether it is new, and the times of this request.

        Raises:
            PlannerError: A location is unknown or outside the country,
                there is no route, the routing service fails, or the
                route cannot be fueled (see planner.exceptions).
        """
        # Times are added in UTC: added to the local clock time, a drive
        # across a daylight-saving change would be an hour off.
        departure = (
            request.departure_time or timezone.now().replace(microsecond=0)
        ).astimezone(UTC)
        # Resolved before the cache, so a request is valid or not whatever
        # the cache holds. Local lookups: no network call.
        start = self._resolve(request.start)
        finish = self._resolve(request.finish)
        start_fuel = self._start_fuel(request)
        key = self._cache_key(request, start_fuel)

        trip = self._load(get_trip_cache().get(key))
        created = trip is None
        if created:
            trip_id = self._plan_new_trip(
                request, start, finish, start_fuel, key
            )
            trip = self._load(trip_id)

        # To the second, like the departure.
        driving = timedelta(seconds=round(trip.estimated_duration * 3600))
        return PlanningResult(
            trip=trip,
            created=created,
            departure_time=timezone.localtime(departure),
            estimated_arrival=timezone.localtime(departure + driving),
        )

    def _plan_new_trip(
        self,
        request: TripRequest,
        start: Coordinates,
        finish: Coordinates,
        start_fuel: Decimal,
        key: str,
    ) -> int:
        """Compute a new plan and save it.

        Args:
            request: What the client asks to plan.
            start: Where the trip starts, resolved.
            finish: Where the trip ends, resolved.
            start_fuel: Fuel in the tank at departure.
            key: The request's cache key.

        Returns:
            The id of the saved trip.
        """
        stopwatch = Stopwatch()
        route = self._fetch_route(start, finish)
        self._check_near_road(request.start, route.points[0], "start")
        self._check_near_road(request.finish, route.points[-1], "finish")

        unit = self.config.distance_unit
        distance = meters_to(unit, route.distance_m)
        points = simplify(
            route.points, meters_to(unit, ROUTE_TOLERANCE_M), unit
        )
        plan = self._build_plan(points, distance, start_fuel)

        trip = Trip(
            start_query=request.start.query,
            start_lat=start.lat,
            start_lng=start.lng,
            finish_query=request.finish.query,
            finish_lat=finish.lat,
            finish_lng=finish.lng,
            start_fuel=start_fuel,
            vehicle_range=self.config.vehicle.range,
            vehicle_efficiency=self.config.vehicle.efficiency,
            distance_unit=unit,
            fuel_unit=self.config.fuel_unit,
            currency=self.config.currency,
            estimated_distance=distance,
            estimated_duration=route.duration_s / 3600,
            route=_geojson_line(points),
            fuel_used=plan.fuel_used,
            fuel_bought=plan.fuel_bought,
            total_cost=plan.total_cost,
            routing_provider=route.provider,
            execution_time_ms=stopwatch.elapsed_ms,
        )
        self._save(trip, plan.stops, key)
        logger.info(
            "Planned trip %s: %.1f %s, %d stops, %.0f ms",
            trip.pk,
            distance,
            unit,
            len(plan.stops),
            trip.execution_time_ms,
        )
        return trip.pk

    def _start_fuel(self, request: TripRequest) -> Decimal:
        """Give the fuel at departure, a full tank if not given.

        Args:
            request: What the client asks to plan.

        Returns:
            The fuel, 3 decimals.
        """
        if request.start_fuel is not None:
            return request.start_fuel.quantize(FUEL_STEP)
        vehicle = self.config.vehicle
        capacity = Decimal(str(vehicle.range)) / Decimal(
            str(vehicle.efficiency)
        )
        return capacity.quantize(FUEL_STEP, ROUND_DOWN)

    def _cache_key(self, request: TripRequest, start_fuel: Decimal) -> str:
        """Build the cache key: the same trip gives the same key.

        It covers the normalized start and finish, the start fuel, and
        every setting that changes the plan. The departure time is left
        out: it changes the arrival time only, computed per request.

        Args:
            request: What the client asks to plan.
            start_fuel: Fuel in the tank at departure.

        Returns:
            "trip:" and the SHA-256 of all that.
        """
        config = self.config
        parts = [
            _location_key(request.start),
            _location_key(request.finish),
            str(start_fuel),
            config.vehicle.range,
            config.vehicle.efficiency,
            config.station_corridor,
            config.country,
            config.distance_unit,
            config.fuel_unit,
        ]
        digest = hashlib.sha256(json.dumps(parts).encode()).hexdigest()
        return f"trip:{digest}"

    def _load(self, trip_id: int | None) -> Trip | None:
        """Load a trip with its stops and their stations.

        Args:
            trip_id: The trip's id, or None.

        Returns:
            The trip, or None if there is no id or no such trip (e.g. a
            cached id of a trip that no longer exists).
        """
        if trip_id is None:
            return None
        return Trip.objects.with_stops().filter(pk=trip_id).first()

    def _resolve(self, location: LocationInput) -> Coordinates:
        """Turn a start or finish into coordinates.

        Args:
            location: The start or finish, as the client gave it.

        Returns:
            Its coordinates.

        Raises:
            LocationNotFoundError: The place name is not known.
            LocationOutsideCountryError: The coordinates are outside the
                country.
        """
        if location.coordinates is None:
            try:
                return self.geocoder.geocode(location.query)
            except geocoding.LocationNotFoundError as error:
                raise LocationNotFoundError(
                    str(error), details={"query": location.query}
                ) from error
        point = location.coordinates
        if not is_inside_country(point, self.config.country):
            raise LocationOutsideCountryError(
                f"({point.lat}, {point.lng}) is outside the area served "
                f"({self.config.country}).",
                details={"lat": point.lat, "lng": point.lng},
            )
        return point

    def _fetch_route(
        self, start: Coordinates, finish: Coordinates
    ) -> routing.Route:
        """Get the driving route: the one call to the routing service.

        This is the only place that turns routing errors into planner
        errors.

        Args:
            start: Where the trip starts.
            finish: Where the trip ends.

        Returns:
            The route.

        Raises:
            RoutingTimeoutError: The service did not answer in time.
            NoRouteFoundError: No road connects start and finish.
            RoutingUnavailableError: The service failed.
        """
        try:
            return self.router.get_route(start, finish)
        except routing.RoutingTimeoutError as error:
            raise RoutingTimeoutError(
                "The routing service did not answer in time."
            ) from error
        except routing.NoRouteError as error:
            raise NoRouteFoundError(
                "No drivable route connects the start and the finish."
            ) from error
        except routing.RoutingError as error:
            raise RoutingUnavailableError(
                "The routing service is unavailable."
            ) from error

    def _check_near_road(
        self, location: LocationInput, road: Coordinates, label: str
    ) -> None:
        """Refuse coordinates far from where the route starts or ends.

        The routing service starts (or ends) the route at the road nearest
        to the coordinates, however far that is, so the plan would be for
        another place. Place names are not checked: they come from the
        list of US places, and a big place is measured from its centre.

        Args:
            location: The start or finish, as the client gave it.
            road: Where the route starts or ends, on the road.
            label: "start" or "finish", for the message.

        Raises:
            NoRouteFoundError: The coordinates are too far from the road.
        """
        if location.coordinates is None:
            return
        unit = self.config.distance_unit
        distance = distance_between(location.coordinates, road, unit)
        limit = meters_to(unit, MAX_DISTANCE_TO_ROAD_M)
        if distance > limit:
            raise NoRouteFoundError(
                f"The {label} is {distance:.1f} {unit} from the nearest "
                f"road; at most {limit:.0f} {unit} is accepted.",
                details={
                    "location": label,
                    "distance_to_road": round(distance, 1),
                },
            )

    def _build_plan(
        self,
        points: list[Coordinates],
        distance: float,
        start_fuel: Decimal,
    ) -> FuelPlan:
        """Find the stations along the route and the cheapest stops.

        Args:
            points: The simplified route.
            distance: The driving distance.
            start_fuel: Fuel in the tank at departure.

        Returns:
            The fuel plan.
        """
        found = find_stations_along_route(
            points,
            distance,
            self.config.station_corridor,
            self.config.country,
            self.config.distance_unit,
        )
        stations = [
            FuelStation(
                station_id=item.station.pk,
                distance_from_start=item.distance_from_start,
                fuel_price=item.station.fuel_price,
            )
            for item in found
        ]
        return plan_fuel_stops(
            distance, stations, self.config.vehicle, start_fuel
        )

    @transaction.atomic
    def _save(self, trip: Trip, stops: list[FuelStop], key: str) -> None:
        """Save the trip and its stops, then cache it once committed.

        Args:
            trip: The new trip, not saved yet.
            stops: Its fuel stops, in route order.
            key: The request's cache key.
        """
        trip.save()
        TripStop.objects.bulk_create(
            TripStop(
                trip=trip,
                stop_number=number,
                station_id=stop.station_id,
                distance_from_start=stop.distance_from_start,
                fuel_price=stop.fuel_price,
                fuel_bought=stop.fuel_bought,
                amount_paid=stop.amount_paid,
            )
            for number, stop in enumerate(stops, start=1)
        )
        transaction.on_commit(partial(get_trip_cache().set, key, trip.pk))


def get_trip_planner() -> TripPlanner:
    """Build the planner from the configured services and settings.

    Returns:
        The planner.
    """
    return TripPlanner(
        geocoding.get_geocoder(),
        routing.get_routing_provider(),
        get_planner_config(),
    )


def _location_key(location: LocationInput) -> str:
    """Normalize a start or finish for the cache key.

    Coordinates are rounded; names lose case, spacing and punctuation,
    and Saint/St., Fort/Ft. are unified.

    Args:
        location: The start or finish, as the client gave it.

    Returns:
        E.g. "41.8781,-87.6298" or "STLOUISMO".
    """
    if location.coordinates is not None:
        lat, lng = location.coordinates
        return f"{lat:.{COORDINATE_DECIMALS}f},{lng:.{COORDINATE_DECIMALS}f}"
    return normalize_place_name(location.query)


def _geojson_line(points: list[Coordinates]) -> dict:
    """Write points as a GeoJSON LineString, longitude first.

    Args:
        points: The points, in order.

    Returns:
        The LineString, coordinates rounded to 5 decimals (about 1 m).
    """
    return {
        "type": "LineString",
        "coordinates": [
            [round(point.lng, 5), round(point.lat, 5)] for point in points
        ],
    }
