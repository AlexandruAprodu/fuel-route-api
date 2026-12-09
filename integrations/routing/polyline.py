"""The encoded polyline format, with 6 decimals (OSRM's polyline6).

Each coordinate is stored as the difference from the previous one, in
millionths of a degree, written as base-64 text: a route of thousands
of points fits in a fraction of the size of the same route as JSON.
"""

from integrations.types import Coordinates

POLYLINE6_SCALE = 1e6


def decode_polyline6(encoded: str) -> list[Coordinates]:
    """Decode a polyline with 6 decimals.

    Args:
        encoded: The encoded polyline.

    Returns:
        The points, in order.

    Raises:
        ValueError: If the text is not a valid polyline.
    """
    values = _decode_values(encoded)
    if len(values) % 2:
        raise ValueError("Polyline has a latitude without a longitude.")
    points = []
    lat = lng = 0
    for index in range(0, len(values), 2):
        lat += values[index]
        lng += values[index + 1]
        points.append(
            Coordinates(lat / POLYLINE6_SCALE, lng / POLYLINE6_SCALE)
        )
    return points


def _decode_values(encoded: str) -> list[int]:
    """Decode the signed integers of an encoded polyline.

    Args:
        encoded: The encoded polyline.

    Returns:
        The integers, in order.

    Raises:
        ValueError: If a character is invalid or the text ends mid-value.
    """
    values = []
    result = shift = 0
    for char in encoded:
        chunk = ord(char) - 63
        if not 0 <= chunk < 64:
            raise ValueError(f"Invalid polyline character {char!r}.")
        result |= (chunk & 0x1F) << shift
        shift += 5
        if chunk < 0x20:
            values.append(~(result >> 1) if result & 1 else result >> 1)
            result = shift = 0
    if shift:
        raise ValueError("Polyline ends in the middle of a value.")
    return values
