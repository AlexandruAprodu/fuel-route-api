"""Integration tests of trip planning, on PostgreSQL with real commits.

The route (tests.fakes.SAMPLE_ROUTE) runs straight north along the 100th
meridian, from 35 to 45 degrees: 690.934 mi, 10 h. Its stations (the
route_stations fixture) are on the meridian, so their distances are
exact:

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
from django.utils import timezone

from integrations.routing import base as routing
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
from tests.fakes import (
    NORTHTOWN,
    SAMPLE_PLACES,
    SAMPLE_ROUTE,
    SOUTHTOWN,
    FakeGeocoder,
    FakeRouter,
)

pytestmark = pytest.mark.django_db(transaction=True)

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


def planner(
    router: FakeRouter | None = None, geocoder: FakeGeocoder | None = None
) -> TripPlanner:
    """Build a planner on the fake geocoder and router.

    Args:
        router: The router; one that returns SAMPLE_ROUTE by default.
        geocoder: The geocoder; one that knows SAMPLE_PLACES by default.

    Returns:
        The planner.
    """
    return TripPlanner(
        geocoder or FakeGeocoder(), router or FakeRouter(SAMPLE_ROUTE), CONFIG
    )


def test_a_plan_is_saved_with_its_stops(route_stations):
    """One trip, its one stop at B, and everything the trip records."""
    result = planner().plan(north_trip())

    trip = result.trip
    assert result.created
    assert Trip.objects.count() == 1
    assert (trip.start_query, trip.finish_query) == (
        "Southtown, TX",
        "Northtown, SD",
    )
    assert (trip.start_lat, trip.start_lng) == SOUTHTOWN
    assert (trip.finish_lat, trip.finish_lng) == NORTHTOWN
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
    assert stop.station == route_stations["B"]
    assert stop.distance_from_start == pytest.approx(345.467, abs=1e-3)
    assert stop.fuel_price == Decimal("3.000")
    assert stop.fuel_bought == Decimal("19.093")
    assert stop.amount_paid == Decimal("57.28")


def test_the_times_are_computed_for_the_request(route_stations):
    """Arrival is departure plus the 10 h of driving."""
    result = planner().plan(north_trip())

    assert result.departure_time == DEPARTURE
    assert result.estimated_arrival == DEPARTURE + timedelta(hours=10)


def test_the_arrival_is_rounded_to_the_second(route_stations):
    """10 h and 0.6 s of driving: the arrival is 1 s later, no fraction."""
    route = routing.Route(
        points=SAMPLE_ROUTE.points,
        distance_m=SAMPLE_ROUTE.distance_m,
        duration_s=36_000.6,
        provider="fake",
    )

    result = planner(FakeRouter(route)).plan(north_trip())

    assert result.estimated_arrival == DEPARTURE + timedelta(seconds=36_001)


def test_the_arrival_counts_real_hours_across_a_clock_change(route_stations):
    """Clocks go forward at 2:00 on 2099-03-08 in Chicago.

    10 h after 20:00 CST is 7:00 CDT; adding to the clock time gave 6:00.
    """
    departure = datetime(2099, 3, 7, 20, 0, tzinfo=ZoneInfo("America/Chicago"))

    result = planner().plan(north_trip(departure_time=departure))

    assert result.estimated_arrival.isoformat() == "2099-03-08T07:00:00-05:00"


def test_departure_defaults_to_now(route_stations):
    """No departure time means now, to the second, in the local zone."""
    before = datetime.now(ZoneInfo("UTC")).replace(microsecond=0)

    departure = planner().plan(north_trip(departure_time=None)).departure_time

    assert before <= departure <= datetime.now(ZoneInfo("UTC"))
    assert departure.microsecond == 0
    assert departure.utcoffset() == timezone.localtime().utcoffset()


def test_the_price_is_copied_at_planning_time(route_stations):
    """A later price change does not change the plan."""
    trip = planner().plan(north_trip()).trip

    Station.objects.filter(pk=route_stations["B"].pk).update(
        fuel_price="9.999"
    )

    assert TripStop.objects.get(trip=trip).fuel_price == Decimal("3.000")


def test_the_same_request_comes_from_the_cache(route_stations):
    """Same trip, other departure: no new call, no new row, new times."""
    router = FakeRouter(SAMPLE_ROUTE)
    first = planner(router).plan(north_trip())
    later = DEPARTURE + timedelta(days=1)

    second = planner(router).plan(north_trip(departure_time=later))

    assert not second.created
    assert second.trip.pk == first.trip.pk
    assert len(router.calls) == 1
    assert Trip.objects.count() == 1
    assert second.estimated_arrival == later + timedelta(hours=10)


def test_spelling_variants_share_the_cache(route_stations):
    """Case and spacing do not matter: one plan, one routing call."""
    router = FakeRouter(SAMPLE_ROUTE)
    geocoder = FakeGeocoder(
        SAMPLE_PLACES
        | {" southtown ,TX": SOUTHTOWN, "NORTHTOWN,  sd": NORTHTOWN}
    )
    planner(router, geocoder).plan(north_trip())

    again = planner(router, geocoder).plan(
        by_name(" southtown ,TX", "NORTHTOWN,  sd")
    )

    assert not again.created
    assert len(router.calls) == 1


def test_a_place_is_checked_even_when_its_plan_is_cached(route_stations):
    """The answer does not depend on what the cache holds.

    The variant has the cached plan's key, but this geocoder does not
    know it: refused, as it would be with an empty cache.
    """
    planner().plan(north_trip())

    with pytest.raises(exceptions.LocationNotFoundError):
        planner().plan(by_name(" southtown ,TX", "Northtown, SD"))


def test_a_cache_that_is_down_only_costs_the_cache(
    route_stations, settings, caplog
):
    """Redis unreachable: each request is planned anew, none fails.

    After the first failure the cache is left alone: one warning, not
    one per read and write.
    """
    settings.CACHES = settings.CACHES | {
        "trips": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": "redis://127.0.0.1:1/1",  # nothing listens here
        }
    }
    router = FakeRouter(SAMPLE_ROUTE)

    first = planner(router).plan(north_trip())
    second = planner(router).plan(north_trip())

    assert first.created
    assert second.created
    assert len(router.calls) == 2
    assert Trip.objects.count() == 2
    warnings = [r for r in caplog.records if "Trip cache" in r.getMessage()]
    assert len(warnings) == 1


def test_a_full_tank_is_the_default(route_stations):
    """No start fuel and 50 gal are the same request."""
    router = FakeRouter(SAMPLE_ROUTE)
    planner(router).plan(north_trip())

    again = planner(router).plan(north_trip(start_fuel=Decimal("50")))

    assert not again.created


def test_another_start_fuel_is_another_plan(route_stations):
    """40 gal: B buys 69.093 - 40 = 29.093 gal, $87.28."""
    router = FakeRouter(SAMPLE_ROUTE)
    planner(router).plan(north_trip())

    other = planner(router).plan(north_trip(start_fuel=Decimal("40")))

    assert other.created
    assert len(router.calls) == 2
    assert Trip.objects.count() == 2
    assert other.trip.fuel_bought == Decimal("29.093")
    assert other.trip.total_cost == Decimal("87.28")


def test_coordinates_can_replace_names(route_stations):
    """Coordinates are used as given, and no query is stored."""
    request = TripRequest(
        start=LocationInput("", SOUTHTOWN),
        finish=LocationInput("", NORTHTOWN),
        start_fuel=None,
        departure_time=DEPARTURE,
    )

    trip = planner().plan(request).trip

    assert (trip.start_query, trip.finish_query) == ("", "")
    assert (trip.start_lat, trip.start_lng) == SOUTHTOWN
    assert trip.total_cost == Decimal("57.28")


def test_coordinates_outside_the_country_are_refused(route_stations):
    """Paris is not in the US; the router is not called."""
    router = FakeRouter(SAMPLE_ROUTE)
    request = TripRequest(
        start=LocationInput("", Coordinates(48.8566, 2.3522)),
        finish=LocationInput("", NORTHTOWN),
        start_fuel=None,
        departure_time=DEPARTURE,
    )

    with pytest.raises(exceptions.LocationOutsideCountryError) as error:
        planner(router).plan(request)

    assert error.value.details == {"lat": 48.8566, "lng": 2.3522}
    assert router.calls == []
    assert Trip.objects.count() == 0


def test_coordinates_far_from_any_road_are_refused(route_stations):
    """The route starts at Southtown, 69.1 mi from the point sent."""
    request = TripRequest(
        start=LocationInput("", Coordinates(36.0, -100.0)),
        finish=LocationInput("", NORTHTOWN),
        start_fuel=None,
        departure_time=DEPARTURE,
    )

    with pytest.raises(exceptions.NoRouteFoundError) as error:
        planner().plan(request)

    assert error.value.details == {
        "location": "start",
        "distance_to_road": 69.1,
    }
    assert Trip.objects.count() == 0


def test_a_place_name_is_not_checked_against_the_road(route_stations):
    """A name stands for a whole place: its centre may be off the road."""
    geocoder = FakeGeocoder(
        SAMPLE_PLACES | {"Wide, TX": Coordinates(36, -100)}
    )

    result = planner(geocoder=geocoder).plan(
        by_name("Wide, TX", "Northtown, SD")
    )

    assert result.created


def test_an_unknown_place_is_not_found(route_stations):
    """A name the geocoder does not know; the router is not called."""
    router = FakeRouter(SAMPLE_ROUTE)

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
    route_stations, routing_error, planner_error, status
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


def test_a_failed_save_leaves_nothing(route_stations, monkeypatch):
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

    router = FakeRouter(SAMPLE_ROUTE)
    monkeypatch.setattr(TripStop.objects, "bulk_create", fail)

    with pytest.raises(IntegrityError):
        planner(router).plan(north_trip())

    assert Trip.objects.count() == 0
    assert TripStop.objects.count() == 0
    monkeypatch.undo()
    assert planner(router).plan(north_trip()).created  # not cached
    assert len(router.calls) == 2


def test_a_cached_trip_that_is_gone_is_planned_again(route_stations):
    """A cached id whose trip was deleted is not an error."""
    router = FakeRouter(SAMPLE_ROUTE)
    planner(router).plan(north_trip())
    Trip.objects.all().delete()

    again = planner(router).plan(north_trip())

    assert again.created
    assert len(router.calls) == 2


def test_a_trip_with_stops_loads_in_three_queries(
    route_stations, django_assert_num_queries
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
        (Coordinates(24.5551, -81.7800), True),  # Key West
        (Coordinates(42.3314, -83.0458), True),  # Detroit
        (Coordinates(32.5550, -117.0450), True),  # San Ysidro, CA
        (Coordinates(48.9850, -123.0680), True),  # Point Roberts, WA
        (Coordinates(52.93, 173.2), True),  # Attu, AK: east of 180
        (Coordinates(48.8566, 2.3522), False),  # Paris
        (Coordinates(19.4326, -99.1332), False),  # Mexico City
        (Coordinates(35.6762, 139.6503), False),  # Tokyo
        (Coordinates(25.6866, -100.3161), False),  # Monterrey
        (Coordinates(32.5149, -117.0382), False),  # Tijuana
        (Coordinates(43.6532, -79.3832), False),  # Toronto
        (Coordinates(42.3149, -83.0364), False),  # Windsor, Ontario
        (Coordinates(49.2827, -123.1207), False),  # Vancouver
        (Coordinates(26.0, -90.0), False),  # Gulf of Mexico
    ],
)
def test_the_country_check(point, inside):
    """The US outline: borders and coasts, not boxes around them."""
    assert is_inside_country(point, "US") is inside


def test_a_country_without_outline_is_not_checked():
    """Unknown outline: every point is accepted."""
    assert is_inside_country(Coordinates(48.8566, 2.3522), "XX")
