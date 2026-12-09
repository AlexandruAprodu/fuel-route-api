"""Integration tests of the admin pages."""

import pytest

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
