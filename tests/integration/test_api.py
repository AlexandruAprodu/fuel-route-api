"""Integration tests of the HTTP API, on PostgreSQL with real commits.

The geocoder and the router are the fakes, chosen through the settings
as a real deployment would choose its own. The trip is the northbound
one of tests.fakes.SAMPLE_ROUTE with the route_stations fixture: one stop
at B, 19.093 gal for $57.28 (worked out in that fixture's docstring).
"""

import json
import logging
from datetime import datetime, timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from integrations.routing import base as routing
from integrations.routing.base import get_routing_provider
from planner.exception_handler import server_error
from planner.models import Trip

pytestmark = pytest.mark.django_db(transaction=True)

TRIPS = "/api/v1/trips"
DEPARTURE = "2099-01-15T08:00:00-06:00"  # Chicago, winter: UTC-6
TRIP = {
    "start": "Southtown, TX",
    "finish": "Northtown, SD",
    "departure_time": DEPARTURE,
}


@pytest.fixture(autouse=True)
def fake_services(settings) -> None:
    """Choose the fake geocoder and router, and the Chicago time zone.

    Args:
        settings: pytest-django's settings override.
    """
    settings.GEOCODER = "tests.fakes.FakeGeocoder"
    settings.ROUTING_PROVIDER = "tests.fakes.FakeRouter"
    settings.TIME_ZONE = "America/Chicago"


@pytest.fixture
def api() -> APIClient:
    """Give an API client.

    Returns:
        The client.
    """
    return APIClient()


def post(api: APIClient, body: dict) -> dict:
    """POST a trip and return the decoded answer.

    Args:
        api: The API client.
        body: The request body.

    Returns:
        The response, with its status, headers and JSON body.
    """
    response = api.post(TRIPS, body, format="json")
    return {
        "status": response.status_code,
        "headers": response.headers,
        "body": response.json(),
    }


def error_of(response: dict) -> dict:
    """Give the error part of an error response.

    Args:
        response: As returned by post().

    Returns:
        {"code", "message", "details"}.
    """
    assert set(response["body"]) == {"error"}
    return response["body"]["error"]


def router_calls() -> int:
    """Count the calls made to the fake router.

    Returns:
        How many routes were asked for.
    """
    return len(get_routing_provider().calls)


def test_a_new_plan_is_created(api, route_stations):
    """201, its Location, and the body field by field."""
    response = post(api, TRIP)

    body = response["body"]
    trip_id = body["trip_id"]
    assert response["status"] == 201
    assert response["headers"]["Location"] == f"{TRIPS}/{trip_id}"
    meta = body.pop("meta")
    assert body == {
        "trip_id": trip_id,
        "start": {"query": "Southtown, TX", "lat": 35.0, "lng": -100.0},
        "finish": {"query": "Northtown, SD", "lat": 45.0, "lng": -100.0},
        "units": {
            "distance": "mi",
            "fuel": "gal",
            "currency": "USD",
            "duration": "h",
        },
        "estimated_distance": 690.9,
        "estimated_duration": 10.0,
        "departure_time": DEPARTURE,
        "estimated_arrival": "2099-01-15T18:00:00-06:00",
        "vehicle": {"range": 500, "efficiency": 10, "tank_capacity": 50},
        "fuel": {
            "start_fuel": 50,
            "fuel_used": 69.093,
            "fuel_bought": 19.093,
            "total_cost": 57.28,
        },
        "stops": [
            {
                "stop_number": 1,
                "station_id": route_stations["B"].pk,
                "name": "STATION B",
                "address": "EXIT B",
                "city": "Town",
                "region": "XX",
                "lat": 40.0,
                "lng": -100.0,
                "distance_from_start": 345.5,
                "fuel_price": 3.0,
                "fuel_bought": 19.093,
                "amount_paid": 57.28,
            }
        ],
        "route": {
            "type": "LineString",
            "coordinates": [[-100.0, 35.0], [-100.0, 45.0]],
        },
    }
    assert meta["cache"] == "miss"
    assert meta["routing_api_calls"] == 1
    assert meta["execution_time_ms"] > 0
    assert meta["original_execution_time_ms"] > 0


def test_the_same_request_is_answered_from_the_cache(api, route_stations):
    """200, a cache hit, no routing call, the same trip, its own times."""
    first = post(api, TRIP)["body"]

    response = post(
        api, TRIP | {"departure_time": "2099-01-16T09:30:00-06:00"}
    )

    body = response["body"]
    assert response["status"] == 200
    assert "Location" not in response["headers"]
    assert body["trip_id"] == first["trip_id"]
    assert body["meta"]["cache"] == "hit"
    assert body["meta"]["routing_api_calls"] == 0
    assert (
        body["meta"]["original_execution_time_ms"]
        == (first["meta"]["original_execution_time_ms"])
    )
    assert body["departure_time"] == "2099-01-16T09:30:00-06:00"
    assert body["estimated_arrival"] == "2099-01-16T19:30:00-06:00"
    assert router_calls() == 1
    assert Trip.objects.count() == 1


def test_a_plan_can_be_read_again(api, route_stations):
    """GET gives the same plan, without the request's times."""
    created = post(api, TRIP)["body"]

    response = api.get(f"{TRIPS}/{created['trip_id']}")

    body = response.json()
    assert response.status_code == 200
    assert set(body.pop("meta")) == {"execution_time_ms"}
    for field in ("departure_time", "estimated_arrival", "meta"):
        created.pop(field)
    assert body == created


def test_an_unknown_trip_is_not_found(api):
    """404, in the error format."""
    response = api.get(f"{TRIPS}/999999")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


@pytest.mark.parametrize(
    "url", ["/api/v1/trips/", "/api/v1/trips/abc", "/api/v2/trips"]
)
def test_an_unknown_url_is_not_found_in_the_error_format(api, url):
    """No route matches, so no API view runs: still JSON, not HTML."""
    response = api.get(url)

    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "not_found", "message": "Not found.", "details": {}}
    }


def test_an_error_outside_the_api_views_is_a_500_in_the_error_format(rf):
    """Django's handler500 answers in the error format too."""
    response = server_error(rf.get(TRIPS))

    assert response.status_code == 500
    assert json.loads(response.content) == {
        "error": {
            "code": "internal_error",
            "message": "An unexpected error occurred.",
            "details": {},
        }
    }


def test_coordinates_can_replace_names(api, route_stations):
    """Coordinates in, no query stored."""
    response = post(
        api,
        {
            "start": {"lat": 35.0, "lng": -100.0},
            "finish": {"lat": 45.0, "lng": -100.0},
        },
    )

    assert response["status"] == 201
    assert response["body"]["start"] == {
        "query": "",
        "lat": 35.0,
        "lng": -100.0,
    }
    assert response["body"]["fuel"]["total_cost"] == 57.28


def test_departure_defaults_to_now(api, route_stations):
    """No departure time: now, written with the Chicago offset."""
    before = timezone.now()

    body = post(api, {"start": TRIP["start"], "finish": TRIP["finish"]})[
        "body"
    ]

    departure = datetime.fromisoformat(body["departure_time"])
    assert before - timedelta(seconds=1) <= departure <= timezone.now()
    assert body["departure_time"][-6:] in {"-06:00", "-05:00"}


def test_a_clock_time_that_does_not_exist_is_written_as_the_real_one(
    api, route_stations
):
    """2:30 on 2099-03-08 does not exist in Chicago (2:00 -> 3:00).

    It is read as 2:30 CST and written as that moment, 3:30 CDT; the
    10 h drive ends at 13:30 CDT.
    """
    body = post(api, TRIP | {"departure_time": "2099-03-08T02:30:00"})["body"]

    assert body["departure_time"] == "2099-03-08T03:30:00-05:00"
    assert body["estimated_arrival"] == "2099-03-08T13:30:00-05:00"


def test_unknown_fields_are_ignored(api, route_stations):
    """Extra fields neither fail nor change the plan."""
    response = post(api, TRIP | {"vehicle": "sports car", "extra": 1})

    assert response["status"] == 201


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"start": None}, "start"),
        ({"start": ""}, "start"),
        ({"start": "   "}, "start"),
        ({"start": 42}, "start"),
        ({"start": "x" * 256}, "start"),
        ({"finish": {"lat": 100, "lng": 0}}, "finish"),
        ({"finish": {"lat": 40}}, "finish"),
        ({"start_fuel": -1}, "start_fuel"),
        ({"start_fuel": 51}, "start_fuel"),
        ({"start_fuel": "a lot"}, "start_fuel"),
        ({"departure_time": "2020-01-01T08:00:00-06:00"}, "departure_time"),
        ({"departure_time": "tomorrow"}, "departure_time"),
        # Arriving after year 9999 overflowed Python's datetime: a 500.
        ({"departure_time": "9999-12-31T23:00:00Z"}, "departure_time"),
        # Found by the geocoder, then refused by PostgreSQL: a 500.
        ({"start": "Southtown\x00, TX"}, "start"),
    ],
    ids=[
        "start null",
        "start empty",
        "start blank",
        "start a number",
        "start too long",
        "latitude out of range",
        "longitude missing",
        "negative fuel",
        "more than the tank",
        "fuel not a number",
        "departure in the past",
        "departure not a time",
        "departure too late to arrive",
        "start with a null character",
    ],
)
def test_an_invalid_body_is_refused(api, change, field):
    """400, naming the field."""
    error = error_of(post(api, TRIP | change))

    assert error["code"] == "validation_error"
    assert field in error["details"]
    assert router_calls() == 0


def test_a_wrong_location_type_says_what_is_expected(api):
    """The message shows both accepted forms."""
    error = error_of(post(api, TRIP | {"start": 42}))

    assert error["details"]["start"] == [
        'Expected "City, ST" text or {"lat": .., "lng": ..}.'
    ]


def test_a_missing_field_is_refused(api):
    """No finish at all."""
    response = post(api, {"start": "Southtown, TX"})

    assert response["status"] == 400
    assert "finish" in error_of(response)["details"]


def test_malformed_json_is_refused(api):
    """400, before anything else."""
    response = api.post(
        TRIPS, '{"start": "Southtown, TX",', content_type="application/json"
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "parse_error"


def test_a_body_that_is_not_json_is_refused(api):
    """415: JSON only."""
    response = api.post(
        TRIPS,
        "start=Southtown",
        content_type="application/x-www-form-urlencoded",
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_trips_cannot_be_listed(api):
    """GET on the collection: 405, saying POST is allowed."""
    response = api.get(TRIPS)

    assert response.status_code == 405
    assert "POST" in response.headers["Allow"]
    assert response.json()["error"]["code"] == "method_not_allowed"


@pytest.mark.parametrize("method", ["put", "patch", "delete"])
def test_a_trip_cannot_be_changed(api, route_stations, method):
    """Plans are read-only: 405, saying GET is allowed."""
    trip_id = post(api, TRIP)["body"]["trip_id"]

    response = getattr(api, method)(f"{TRIPS}/{trip_id}")

    assert response.status_code == 405
    assert "GET" in response.headers["Allow"]
    assert Trip.objects.count() == 1


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"start": "Atlantis, TX"}, "location_not_found"),
        (
            {"start": {"lat": 48.8566, "lng": 2.3522}},
            "location_outside_country",
        ),
        (  # Toronto: inside the old box around the US, not in the US
            {"start": {"lat": 43.6532, "lng": -79.3832}},
            "location_outside_country",
        ),
    ],
)
def test_places_that_cannot_be_used(api, route_stations, change, code):
    """422, with the planner's code; the router is not called."""
    response = post(api, TRIP | change)

    assert response["status"] == 422
    assert error_of(response)["code"] == code
    assert router_calls() == 0


def test_a_route_without_stations_is_refused(api):
    """422: 690.934 mi without a station, more than the 500 mi range."""
    response = post(api, TRIP)

    assert response["status"] == 422
    error = error_of(response)
    assert error["code"] == "no_station_in_range"
    assert error["details"] == {"gap_start": 0.0, "gap_end": 690.9}
    assert error["message"] == (
        "No fuel station between 0.0 and 690.9 from the start: longer "
        "than the vehicle range (500)."
    )


def test_too_little_start_fuel_is_refused(api, route_stations):
    """422: A is 69.093 mi away, 6.9093 gal, so at least 6.910 gal."""
    response = post(api, TRIP | {"start_fuel": 5})

    assert response["status"] == 422
    error = error_of(response)
    assert error["code"] == "insufficient_start_fuel"
    assert error["details"] == {"minimum_start_fuel": 6.91}
    assert error["message"] == (
        "The start fuel (5.000) does not reach the first fuel station, "
        "69.1 away."
    )


@pytest.mark.parametrize(
    ("failure", "status", "code"),
    [
        (routing.RoutingTimeoutError("slow"), 504, "routing_timeout"),
        (routing.RoutingError("HTTP 500"), 502, "routing_unavailable"),
        (routing.NoRouteError("no road"), 422, "route_not_found"),
    ],
)
def test_routing_failures(api, route_stations, failure, status, code):
    """Each routing failure has its status and code; nothing is saved."""
    get_routing_provider().error = failure

    response = post(api, TRIP)

    assert response["status"] == status
    assert error_of(response)["code"] == code
    assert Trip.objects.count() == 0


def test_an_unexpected_error_is_a_500_without_details(
    api, monkeypatch, caplog
):
    """Logged in full, answered with a generic message."""

    def broken_planner() -> None:
        """Fail as an unexpected bug would.

        Raises:
            RuntimeError: Always.
        """
        raise RuntimeError("secret internals")

    monkeypatch.setattr("planner.views.get_trip_planner", broken_planner)

    with caplog.at_level(logging.ERROR, logger="planner.exception_handler"):
        response = post(api, TRIP)

    assert response["status"] == 500
    assert error_of(response) == {
        "code": "internal_error",
        "message": "An unexpected error occurred.",
        "details": {},
    }
    assert "secret internals" not in str(response["body"])
    assert "secret internals" in caplog.text


def test_the_docs_describe_both_endpoints(api):
    """The schema has the request and every response of each endpoint."""
    schema = api.get("/api/schema/", {"format": "json"}).json()

    create = schema["paths"]["/api/v1/trips"]["post"]
    detail = schema["paths"]["/api/v1/trips/{id}"]["get"]
    assert "requestBody" in create
    assert set(create["responses"]) == {
        "200",
        "201",
        "400",
        "415",
        "422",
        "502",
        "504",
    }
    assert set(detail["responses"]) == {"200", "404"}


def test_the_schema_builds_without_warnings(tmp_path):
    """drf-spectacular validates the schema and reports no warning."""
    call_command(
        "spectacular",
        "--validate",
        "--fail-on-warn",
        "--file",
        str(tmp_path / "schema.yml"),
    )
