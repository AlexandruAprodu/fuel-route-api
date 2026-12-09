"""End-to-end tests: the whole stack against the live OSRM demo server.

Excluded by default; run them by hand with ``pytest -m e2e``. They need
the network. They use the real Spotter stations, the local geocoder and
the router the settings name (by default the OSRM demo server), and make
four routing calls in all, as the server's usage policy asks for light
use. CI never runs them.

Measured on 2026-12-09 with STATION_CORRIDOR=10: the longest stretch
without a station is 251 mi (Chicago -> Los Angeles, in California),
well under the 500 mi range, so the default corridor is kept.
"""

import pytest
from django.core.management import call_command
from rest_framework.test import APIClient

from planner.config import get_planner_config

pytestmark = [pytest.mark.e2e, pytest.mark.django_db(transaction=True)]

TRIPS = "/api/v1/trips"
ROUNDING = 0.1  # the API rounds distances to 1 decimal


@pytest.fixture(autouse=True)
def real_stations() -> None:
    """Import the real Spotter stations, as the container does on start."""
    call_command("import_stations")


@pytest.fixture
def api() -> APIClient:
    """Give an API client.

    Returns:
        The client.
    """
    return APIClient()


def plan(api: APIClient, start: str, finish: str) -> tuple[int, dict]:
    """POST a trip with a full tank.

    Args:
        api: The API client.
        start: Where the trip starts, "City, ST".
        finish: Where the trip ends, "City, ST".

    Returns:
        The status code and the JSON body.
    """
    response = api.post(
        TRIPS, {"start": start, "finish": finish}, format="json"
    )
    return response.status_code, response.json()


def assert_plan_is_consistent(body: dict) -> None:
    """Check that a plan can be driven and that its totals add up.

    Every stretch (start to first stop, stop to stop, last stop to
    finish) fits in the range, and the fuel totals are the sums of the
    stops.

    Args:
        body: A trip, as the API returns it.
    """
    vehicle_range = get_planner_config().vehicle.range
    stops = body["stops"]
    marks = [0.0]
    marks += [stop["distance_from_start"] for stop in stops]
    marks += [body["estimated_distance"]]

    longest = max(b - a for a, b in zip(marks, marks[1:], strict=False))
    paid = sum(stop["amount_paid"] for stop in stops)
    bought = sum(stop["fuel_bought"] for stop in stops)

    assert longest <= vehicle_range + ROUNDING
    assert body["fuel"]["total_cost"] == pytest.approx(paid, abs=0.005)
    assert body["fuel"]["fuel_bought"] == pytest.approx(bought, abs=0.0005)


def test_a_cross_country_trip_is_planned_then_served_from_the_cache(api):
    """Chicago -> Los Angeles: a real plan, then the same one from cache."""
    status, first = plan(api, "Chicago, IL", "Los Angeles, CA")
    again_status, again = plan(api, "Chicago, IL", "Los Angeles, CA")

    assert status == 201
    assert len(first["stops"]) >= 3
    assert_plan_is_consistent(first)
    assert first["meta"]["routing_api_calls"] == 1
    assert again_status == 200
    assert again["trip_id"] == first["trip_id"]
    assert again["meta"]["cache"] == "hit"
    assert again["meta"]["routing_api_calls"] == 0
    assert (
        again["meta"]["execution_time_ms"] < first["meta"]["execution_time_ms"]
    )


@pytest.mark.parametrize(
    ("start", "finish"),
    [("New York, NY", "Miami, FL"), ("Seattle, WA", "Denver, CO")],
)
def test_interstate_trips_find_stations_within_range(api, start, finish):
    """Long trips on other interstates get a plan that can be driven."""
    status, body = plan(api, start, finish)

    assert status == 201, body
    assert body["stops"]
    assert_plan_is_consistent(body)


def test_a_trip_shorter_than_the_range_needs_no_stop(api):
    """Dallas -> Oklahoma City (~207 mi) is driven on the starting tank."""
    status, body = plan(api, "Dallas, TX", "Oklahoma City, OK")

    assert status == 201
    assert body["estimated_distance"] < get_planner_config().vehicle.range
    assert body["stops"] == []
    assert body["fuel"]["total_cost"] == 0
