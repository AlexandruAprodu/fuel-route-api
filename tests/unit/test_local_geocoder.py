"""Unit tests of LocalGeocoder, on a small places file."""

import pytest

from integrations.geocoding.base import LocationNotFoundError
from integrations.geocoding.local import LocalGeocoder
from integrations.types import Coordinates

PLACES_CSV = """name,state,lat,lng,source
Springfield,IL,39.8,-89.6,census_place
Springfield,MO,37.2,-93.3,census_place
St. Louis,MO,38.6,-90.2,census_place
Fort Worth,TX,32.7,-97.3,census_place
McLean,VA,38.9,-77.2,census_place
"""


@pytest.fixture
def geocoder(tmp_path) -> LocalGeocoder:
    """Give a geocoder loaded from PLACES_CSV.

    Args:
        tmp_path: pytest's temporary directory for this test.

    Returns:
        The geocoder.
    """
    path = tmp_path / "places.csv"
    path.write_text(PLACES_CSV, encoding="utf-8")
    return LocalGeocoder(path)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("Springfield, IL", Coordinates(39.8, -89.6)),
        ("Springfield, MO", Coordinates(37.2, -93.3)),
        ("Springfield, Illinois", Coordinates(39.8, -89.6)),
        ("  springfield ,  il ", Coordinates(39.8, -89.6)),
        ("Saint Louis, MO", Coordinates(38.6, -90.2)),
        ("St Louis, Missouri", Coordinates(38.6, -90.2)),
        ("Ft. Worth, TX", Coordinates(32.7, -97.3)),
        ("Mc Lean, VA", Coordinates(38.9, -77.2)),
        ("Springfield, IL, USA", Coordinates(39.8, -89.6)),
    ],
)
def test_finds_known_places(geocoder, query, expected):
    """Known places are found, whatever the spelling of city and state."""
    assert geocoder.geocode(query) == expected


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("Springfield", "Include the state"),
        (", IL", "Include the state"),
        ("Springfield, ", "Include the state"),
        ("Springfield, XX", "not a US state"),
        ("Atlantis, TX", "not found in Texas"),
        ("Springfield, IL, France", "Include the state"),
    ],
)
def test_rejects_unknown_or_incomplete_locations(geocoder, query, message):
    """Unknown or incomplete locations fail with a helpful message."""
    with pytest.raises(LocationNotFoundError, match=message):
        geocoder.geocode(query)
