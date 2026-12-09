"""Unit tests of the polyline6 decoder."""

import pytest

from integrations.routing.polyline import decode_polyline6
from integrations.types import Coordinates


def test_decode_polyline6_known_string():
    """Google's documented example, read with 6 decimals instead of 5.

    Its integers are (3850000, -12020000), (+220000, -75000),
    (+255200, -550300): at 6 decimals, the points below.
    """
    points = decode_polyline6("_p~iF~ps|U_ulLnnqC_mqNvxq`@")

    assert points == [
        pytest.approx(Coordinates(3.85, -12.02)),
        pytest.approx(Coordinates(4.07, -12.095)),
        pytest.approx(Coordinates(4.3252, -12.6453)),
    ]
    assert all(isinstance(point, Coordinates) for point in points)


def test_decode_polyline6_empty_string():
    """No text, no points."""
    assert decode_polyline6("") == []


@pytest.mark.parametrize("encoded", ["_p~iF~ps|U_", "_p~iF", "_p~iF ~ps|U"])
def test_decode_polyline6_rejects_broken_text(encoded):
    """Cut mid-value, a lone latitude, or a character out of range."""
    with pytest.raises(ValueError, match="Polyline|polyline"):
        decode_polyline6(encoded)
