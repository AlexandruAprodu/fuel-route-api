"""Unit tests of the place-name lookup key."""

import pytest

from integrations.geocoding.names import normalize_place_name


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("Saint Louis", "St. Louis"),
        ("Fort Worth", "Ft Worth"),
        ("Mount Vernon", "Mt. Vernon"),
        ("McLean", "Mc Lean"),
        ("LaPlace", "La Place"),
        ("Bois D'Arc", "Bois D Arc"),
        ("Winston-Salem", "Winston Salem"),
        ("South Coffeyville", "S Coffeyville"),
        ("Cañon City", "Canon City"),
        ("  big   cabin ", "BIG CABIN"),
    ],
)
def test_spelling_variants_give_the_same_key(first, second):
    """Two spellings of the same place give the same key."""
    assert normalize_place_name(first) == normalize_place_name(second)


def test_different_places_keep_different_keys():
    """Different places keep different keys."""
    springfield = normalize_place_name("Springfield")

    assert springfield != normalize_place_name("Springdale")
