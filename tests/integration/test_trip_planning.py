"""Integration tests of trip planning, on PostgreSQL with real commits.

The route runs straight north along the 100th meridian, from 35 to 45
degrees: 10 x 111,195.08 m = 1,111,950.8 m = 690.934 mi; 36,000 s = 10 h.
Its stations are on the meridian, so their distances are exact:

    A  36 N   69.093 mi  $3.500
    B  40 N  345.467 mi  $3.000
    C  43 N  552.747 mi  $3.200

The truck: 500 mi, 10 mpg, a 50 gal tank. With a full tank it reaches
A with 43.091 gal and B with 15.453 gal. Nothing ahead of A within range
is dearer than B, so it buys nothing at A; at B the only cheaper "station"
is the finish, 34.547 gal away: it buys 19.093 gal, $57.28. Fuel used:
69.093 gal.

These tests commit for real (transaction=True), so the cache is written
after the commit exactly as in production.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from django.db import IntegrityError

from integrations.routing import base as routing
from integrations.routing.base import Route
from integrations.types import Coordinates
from planner import exceptions
from planner.config import PlannerConfig, get_planner_config
from planner.models import Station, Trip, TripStop
from planner.services.optimizer import Vehicle
from planner.services.trip_planning import (
    LocationInput,
    TripPlanner,
    TripRequest,
    get_trip_planner,
    is_inside_country,
)
from tests.fakes import FakeGeocoder, FakeRouter

pytestmark = pytest.mark.django_db(transaction=True)

SOUTH = Coordinates(35.0, -100.0)
NORTH = Coordinates(45.0, -100.0)
NORTHBOUND = Route(
    points=[SOUTH, Coordinates(40.0, -100.0), NORTH],
    distance_m=1_111_950.8,
    duration_s=36_000.0,
    provider="fake",
)
PLACES = {"Southtown, TX": SOUTH, "Northtown, SD": NORTH}
CONFIG = PlannerConfig(
    country="US",
    currency="USD",
    distance_unit="mi",
    fuel_unit="gal",
    vehicle=Vehicle(range=500, efficiency=10),
    station_corridor=10,
    departure_tolerance_s=300,
    stations_csv_path=Path("unused.csv"),
    stations_source="opis",
)
DEPARTURE = datetime(2026, 12, 10, 8, 0, tzinfo=ZoneInfo("America/Chicago"))


def add_station(
    external_id: str,
    lat: float,
    price: str,
    lng: float = -100.0,
    country: str = "US",
) -> Station:
    """Save a station.

    Args:
        external_id: Its id in the source, also used in its name.
        lat: Its latitude.
        price: Its price, as text.
        lng: Its longitude; on the route by default.
        country: Its country; the US by default.

    Returns:
        The station.
    """
    return Station.objects.create(
        source="opis",
        external_id=external_id,
        name=f"STATION {external_id}",
        city="Town",
        region="XX",
        country=country,
        fuel_price=Decimal(price),
        currency="USD",
        lat=lat,
        lng=lng,
    )


@pytest.fixture
def stations() -> dict[str, Station]:
    """Save the stations of the route, and two that must be ignored.

    Returns:
        The stations on the route, by id.
    """
    on_route = {
        "A": add_station("A", 36.0, "3.500"),
        "B": add_station("B", 40.0, "3.000"),
        "C": add_station("C", 43.0, "3.200"),
    }
    add_station("FAR", 40.0, "1.000", lng=-99.5)  # 26 mi off the route
    add_station("CANADA", 41.0, "0.500", country="CA")
    return on_route


def by_name(start: str, finish: str, **fields: object) -> TripRequest:
    """Build a request for a trip between two place names.

    Args:
        start: Where the trip starts.
        finish: Where the trip ends.
        **fields: start_fuel or departure_time, if not the defaults
            (a full tank, DEPARTURE).

    Returns:
        The request.
    """
    return TripRequest(
        start=LocationInput(start, None),
        finish=LocationInput(finish, None),
        start_fuel=fields.get("start_fuel"),
        departure_time=fields.get("departure_time", DEPARTURE),
    )


def north_trip(**fields: object) -> TripRequest:
    """Build the request for the northbound test trip.

    Args:
        **fields: start_fuel or departure_time, as in by_name.

    Returns:
        The request.
    """
    return by_name("Southtown, TX", "Northtown, SD", **fields)


def planner(router: FakeRouter | None = None) -> TripPlanner:
    """Build a planner on the fake geocoder and router.

    Args:
        router: The router; one that returns NORTHBOUND by default.

    Returns:
        The planner.
    """
    return TripPlanner(
        FakeGeocoder(PLACES), router or FakeRouter(NORTHBOUND), CONFIG
    )


def test_a_plan_is_saved_with_its_stops(stations):
    """One trip, its one stop at B, and everything the trip records."""
    result = planner().plan(north_trip())

    trip = result.trip
    assert result.created
    assert Trip.objects.count() == 1
    assert (trip.start_query, trip.finish_query) == (
        "Southtown, TX",
        "Northtown, SD",
    )
    assert (trip.start_lat, trip.start_lng) == SOUTH
    assert (trip.finish_lat, trip.finish_lng) == NORTH
    assert trip.start_fuel == Decimal("50.000")  # a full tank
    assert (trip.vehicle_range, trip.vehicle_efficiency) == (500, 10)
    assert (trip.distance_unit, trip.fuel_unit, trip.currency) == (
        "mi",
        "gal",
        "USD",
    )
    assert trip.estimated_distance == pytest.approx(690.934, abs=1e-3)
    assert trip.estimated_duration == 10.0
    # The middle point is on the straight line: simplified away.
    assert trip.route == {
        "type": "LineString",
        "coordinates": [[-100.0, 35.0], [-100.0, 45.0]],
    }
    assert trip.fuel_used == Decimal("69.093")
    assert trip.fuel_bought == Decimal("19.093")
    assert trip.total_cost == Decimal("57.28")
    assert trip.routing_provider == "fake"
    assert trip.execution_time_ms > 0

    [stop] = trip.stops.all()
    assert stop.stop_number == 1
    assert stop.station == stations["B"]
    assert stop.distance_from_start == pytest.approx(345.467, abs=1e-3)
    assert stop.fuel_price == Decimal("3.000")
    assert stop.fuel_bought == Decimal("19.093")
    assert stop.amount_paid == Decimal("57.28")


def test_the_times_are_computed_for_the_request(stations):
    """Arrival is departure plus the 10 h of driving."""
    result = planner().plan(north_trip())

    assert result.departure_time == DEPARTURE
    assert result.estimated_arrival == DEPARTURE + timedelta(hours=10)


def test_departure_defaults_to_now(stations):
    """No departure time means now, in the configured time zone."""
    before = datetime.now(ZoneInfo("UTC"))

    result = planner().plan(north_trip(departure_time=None))

    assert before <= result.departure_time <= datetime.now(ZoneInfo("UTC"))


def test_the_price_is_copied_at_planning_time(stations):
    """A later price change does not change the plan."""
    trip = planner().plan(north_trip()).trip

    Station.objects.filter(pk=stations["B"].pk).update(fuel_price="9.999")

    assert TripStop.objects.get(trip=trip).fuel_price == Decimal("3.000")


def test_the_same_request_comes_from_the_cache(stations):
    """Same trip, other departure: no new call, no new row, new times."""
    router = FakeRouter(NORTHBOUND)
    first = planner(router).plan(north_trip())
    later = DEPARTURE + timedelta(days=1)

    second = planner(router).plan(north_trip(departure_time=later))

    assert not second.created
    assert second.trip.pk == first.trip.pk
    assert len(router.calls) == 1
    assert Trip.objects.count() == 1
    assert second.estimated_arrival == later + timedelta(hours=10)


def test_spelling_variants_share_the_cache(stations):
    """Case, spacing and Saint/St. do not matter.

    The fake geocoder knows only the exact spelling, so the variant can
    only be answered from the cache.
    """
    router = FakeRouter(NORTHBOUND)
    planner(router).plan(north_trip())

    again = planner(router).plan(by_name(" southtown ,TX", "NORTHTOWN,  sd"))

    assert not again.created
    assert len(router.calls) == 1


def test_a_full_tank_is_the_default(stations):
    """No start fuel and 50 gal are the same request."""
    router = FakeRouter(NORTHBOUND)
    planner(router).plan(north_trip())

    again = planner(router).plan(north_trip(start_fuel=Decimal("50")))

    assert not again.created


def test_another_start_fuel_is_another_plan(stations):
    """40 gal: B buys 69.093 - 40 = 29.093 gal, $87.28."""
    router = FakeRouter(NORTHBOUND)
    planner(router).plan(north_trip())

    other = planner(router).plan(north_trip(start_fuel=Decimal("40")))

    assert other.created
    assert len(router.calls) == 2
    assert Trip.objects.count() == 2
    assert other.trip.fuel_bought == Decimal("29.093")
    assert other.trip.total_cost == Decimal("87.28")


def test_coordinates_can_replace_names(stations):
    """Coordinates are used as given, and no query is stored."""
    request = TripRequest(
        start=LocationInput("", SOUTH),
        finish=LocationInput("", NORTH),
        start_fuel=None,
        departure_time=DEPARTURE,
    )

    trip = planner().plan(request).trip

    assert (trip.start_query, trip.finish_query) == ("", "")
    assert (trip.start_lat, trip.start_lng) == SOUTH
    assert trip.total_cost == Decimal("57.28")


def test_coordinates_outside_the_country_are_refused(stations):
    """Paris is not in the US; the router is not called."""
    router = FakeRouter(NORTHBOUND)
    request = TripRequest(
        start=LocationInput("", Coordinates(48.8566, 2.3522)),
        finish=LocationInput("", NORTH),
        start_fuel=None,
        departure_time=DEPARTURE,
    )

    with pytest.raises(exceptions.LocationOutsideCountryError) as error:
        planner(router).plan(request)

    assert error.value.details == {"lat": 48.8566, "lng": 2.3522}
    assert router.calls == []
    assert Trip.objects.count() == 0


def test_an_unknown_place_is_not_found(stations):
    """A name the geocoder does not know; the router is not called."""
    router = FakeRouter(NORTHBOUND)

    with pytest.raises(exceptions.LocationNotFoundError) as error:
        planner(router).plan(by_name("Atlantis, TX", "Northtown, SD"))

    assert error.value.code == "location_not_found"
    assert error.value.details == {"query": "Atlantis, TX"}
    assert router.calls == []


@pytest.mark.parametrize(
    ("routing_error", "planner_error", "status"),
    [
        (
            routing.RoutingTimeoutError("slow"),
            exceptions.RoutingTimeoutError,
            504,
        ),
        (routing.NoRouteError("no road"), exceptions.NoRouteFoundError, 422),
        (
            routing.RoutingError("HTTP 500"),
            exceptions.RoutingUnavailableError,
            502,
        ),
    ],
)
def test_routing_failures_become_planner_errors(
    stations, routing_error, planner_error, status
):
    """Each routing failure has its error and status; nothing is kept.

    A retry with a working router plans anew: nothing was cached.
    """
    with pytest.raises(planner_error) as error:
        planner(FakeRouter(error=routing_error)).plan(north_trip())

    assert error.value.http_status == status
    assert Trip.objects.count() == 0
    assert planner().plan(north_trip()).created


def test_a_route_without_stations_cannot_be_fueled():
    """No station at all: the 690.934 mi exceed the 500 mi range."""
    with pytest.raises(exceptions.NoStationInRangeError):
        planner().plan(north_trip())

    assert Trip.objects.count() == 0


def test_a_failed_save_leaves_nothing(stations, monkeypatch):
    """The stops fail to save: no trip, no stop, nothing cached."""

    def fail(*args: object, **kwargs: object) -> None:
        """Fail like the database would.

        Args:
            *args: Ignored.
            **kwargs: Ignored.

        Raises:
            IntegrityError: Always.
        """
        raise IntegrityError("simulated failure")

    router = FakeRouter(NORTHBOUND)
    monkeypatch.setattr(TripStop.objects, "bulk_create", fail)

    with pytest.raises(IntegrityError):
        planner(router).plan(north_trip())

    assert Trip.objects.count() == 0
    assert TripStop.objects.count() == 0
    monkeypatch.undo()
    assert planner(router).plan(north_trip()).created  # not cached
    assert len(router.calls) == 2


def test_a_cached_trip_that_is_gone_is_planned_again(stations):
    """A cached id whose trip was deleted is not an error."""
    router = FakeRouter(NORTHBOUND)
    planner(router).plan(north_trip())
    Trip.objects.all().delete()

    again = planner(router).plan(north_trip())

    assert again.created
    assert len(router.calls) == 2


def test_a_trip_with_stops_loads_in_three_queries(
    stations, django_assert_num_queries
):
    """Trip, stops, stations: three queries, however many stops."""
    trip_id = planner().plan(north_trip()).trip.pk

    with django_assert_num_queries(3):
        trip = Trip.objects.with_stops().get(pk=trip_id)
        names = [stop.station.name for stop in trip.stops.all()]

    assert names == ["STATION B"]


def test_the_planner_is_built_from_the_settings(settings):
    """The geocoder and the router are the ones the settings name."""
    settings.GEOCODER = "tests.fakes.FakeGeocoder"
    settings.ROUTING_PROVIDER = "tests.fakes.FakeRouter"

    built = get_trip_planner()

    assert isinstance(built.geocoder, FakeGeocoder)
    assert isinstance(built.router, FakeRouter)
    assert built.config == get_planner_config()


@pytest.mark.parametrize(
    ("point", "inside"),
    [
        (Coordinates(41.8781, -87.6298), True),  # Chicago
        (Coordinates(61.2181, -149.9003), True),  # Anchorage
        (Coordinates(21.3069, -157.8583), True),  # Honolulu
        (Coordinates(48.8566, 2.3522), False),  # Paris
        (Coordinates(19.4326, -99.1332), False),  # Mexico City
        (Coordinates(35.6762, 139.6503), False),  # Tokyo
    ],
)
def test_the_country_check(point, inside):
    """Contiguous states, Alaska and Hawaii are in; the rest is out."""
    assert is_inside_country(point, "US") is inside


def test_a_country_without_outline_is_not_checked():
    """Unknown outline: every point is accepted."""
    assert is_inside_country(Coordinates(48.8566, 2.3522), "XX")
