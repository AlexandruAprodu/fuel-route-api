"""Build data/us_outline.json, the outline of the US for the country check.

Coordinates sent by clients must fall inside it. Run once by the
developer; the output is committed. Never runs during ``docker build`` or
at runtime.

    python -m scripts.build_outline

Source: US Census Bureau cartographic boundary file of the nation,
1:5,000,000 (public domain): the 50 states, DC and Puerto Rico, clipped
to the shoreline. At this scale Windsor (Canada) is outside and Point
Roberts (US) inside; at 1:20,000,000 Windsor was inside.

The output holds the outline's rings, [lng, lat] points. A point is
inside when a ray from it crosses the rings an odd number of times, so
lakes cut out of the land need no special handling.
"""

import io
import json
import struct
import zipfile
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
OUTPUT_JSON = ROOT / "data" / "us_outline.json"
SOURCE_URL = (
    "https://www2.census.gov/geo/tiger/GENZ2025/shp/cb_2025_us_nation_5m.zip"
)
DECIMALS = 4  # about 11 m: finer than the 1:5,000,000 source
SHAPEFILE_HEADER_BYTES = 100
POLYGON = 5  # shapefile shape type


def main() -> None:
    """Download the Census outline and write it to data/us_outline.json."""
    response = requests.get(SOURCE_URL, timeout=60)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".shp"))
        rings = read_polygon_rings(archive.read(name))

    outline = {
        "source": SOURCE_URL,
        "rings": [
            [[round(lng, DECIMALS), round(lat, DECIMALS)] for lng, lat in ring]
            for ring in rings
        ],
    }
    with OUTPUT_JSON.open("w", encoding="utf-8") as file:
        json.dump(outline, file, separators=(",", ":"))
        file.write("\n")
    points = sum(len(ring) for ring in rings)
    print(f"Wrote {len(rings)} rings, {points:,} points to {OUTPUT_JSON}")


def read_polygon_rings(shp: bytes) -> list[list[tuple[float, float]]]:
    """Read the rings of every polygon in a shapefile (.shp).

    The format: a 100-byte header, then records of a big-endian header
    (number, length in 16-bit words) and a little-endian polygon (type,
    bounding box, number of parts and points, part starts, points).

    Args:
        shp: The content of the .shp file.

    Returns:
        Every ring, as (lng, lat) points.
    """
    rings = []
    offset = SHAPEFILE_HEADER_BYTES
    while offset < len(shp):
        _, words = struct.unpack(">ii", shp[offset : offset + 8])
        record = shp[offset + 8 : offset + 8 + 2 * words]
        offset += 8 + 2 * words
        if struct.unpack("<i", record[:4])[0] != POLYGON:
            continue
        num_parts, num_points = struct.unpack("<ii", record[36:44])
        starts = struct.unpack(
            f"<{num_parts}i", record[44 : 44 + 4 * num_parts]
        )
        first_point = 44 + 4 * num_parts
        values = struct.unpack(
            f"<{2 * num_points}d",
            record[first_point : first_point + 16 * num_points],
        )
        points = list(zip(values[0::2], values[1::2], strict=True))
        ends = [*starts[1:], num_points]
        rings += [points[s:e] for s, e in zip(starts, ends, strict=True)]
    return rings


if __name__ == "__main__":
    main()
