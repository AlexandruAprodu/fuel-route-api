"""Integration tests of the admin pages."""

from decimal import Decimal

import pytest

from planner.models import Station, Trip, TripStop
from planner.services.station_import import import_stations
from tests.fakes import FakeGeocoder

pytestmark = pytest.mark.django_db


def test_stations_are_listed_read_only_in_admin(admin_client, opis_sample_csv):
    """Stations are listed in the admin, and cannot be added there."""
    import_stations(
        opis_sample_csv,
        FakeGeocoder(),
        source="opis",
        country="US",
        currency="USD",
    )

    listing = admin_client.get("/admin/planner/station/")
    add_page = admin_client.get("/admin/planner/station/add/")

    assert listing.status_code == 200
    assert b"ALPHA STOP" in listing.content
    assert add_page.status_code == 403


def test_trips_are_shown_read_only_with_their_stops(admin_client):
    """A trip's page lists its stops; trips cannot be added."""
    station = Station.objects.create(
        source="opis",
        external_id="1",
        name="TEMPLE TRUCK STOP",
        city="Temple",
        region="TX",
        country="US",
        fuel_price=Decimal("3.000"),
        currency="USD",
        lat=31.0982,
        lng=-97.3428,
    )
    trip = Trip.objects.create(
        start_query="Austin, TX",
        start_lat=30.2672,
        start_lng=-97.7431,
        finish_query="Waco, TX",
        finish_lat=31.5493,
        finish_lng=-97.1467,
        start_fuel=Decimal("5"),
        vehicle_range=500,
        vehicle_efficiency=10,
        distance_unit="mi",
        fuel_unit="gal",
        currency="USD",
        estimated_distance=101.2,
        estimated_duration=1.6,
        route={"type": "LineString", "coordinates": []},
        fuel_used=Decimal("10.12"),
        fuel_bought=Decimal("5.12"),
        total_cost=Decimal("15.36"),
        routing_provider="fake",
        execution_time_ms=12.5,
    )
    TripStop.objects.create(
        trip=trip,
        stop_number=1,
        station=station,
        distance_from_start=65.0,
        fuel_price=Decimal("3.000"),
        fuel_bought=Decimal("5.120"),
        amount_paid=Decimal("15.36"),
    )

    listing = admin_client.get("/admin/planner/trip/")
    page = admin_client.get(f"/admin/planner/trip/{trip.pk}/change/")
    add_page = admin_client.get("/admin/planner/trip/add/")

    assert listing.status_code == 200
    assert b"Austin, TX" in listing.content
    assert page.status_code == 200
    assert b"TEMPLE TRUCK STOP" in page.content
    assert add_page.status_code == 403
