"""Build data/us_places.csv, the lookup table of the local geocoder.

Each row maps a US place (name, state) to its coordinates. Run once by the
developer; the output is committed. Never runs during ``docker build`` or
at runtime, so API requests make no geocoding calls.

    python -m scripts.build_places                   # full build, ~3 min
    python -m scripts.build_places --skip-nominatim  # Census data only

Sources, in order of precedence (the first to provide a name wins):

1. US Census Bureau 2026 Gazetteer, places (public domain): incorporated
   places first, then census-designated places (CDPs).
2. US Census Bureau 2026 Gazetteer, county subdivisions (New England
   towns, NYC boroughs).
3. Short names of consolidated city-counties ("Athens-Clarke County ..."
   -> "Athens").
4. Nominatim / OpenStreetMap (ODbL), only for the station cities still
   missing, at most one request per second.
"""

import argparse
import csv
import io
import re
import time
import zipfile
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

import requests

from integrations.geocoding.names import normalize_place_name
from integrations.geocoding.us_states import US_STATES

ROOT = Path(__file__).resolve().parent.parent
STATIONS_CSV = ROOT / "data" / "fuel-prices-for-be-assessment.csv"
OUTPUT_CSV = ROOT / "data" / "us_places.csv"

GAZETTEER_URL = (
    "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2026_Gazetteer/"
)
PLACES_FILE = "2026_Gaz_place_national.zip"
COUNTY_SUBDIVISIONS_FILE = "2026_Gaz_cousubs_national.zip"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "fuel-route-api/1.0 (one-off data build)"
NOMINATIM_DELAY_SECONDS = 1.1

# Area types the Census appends to names ("Jersey City city", "Brooklyn
# borough"). Case-sensitive and longest first, so "Boise City city"
# becomes "Boise City".
LSAD_SUFFIXES = sorted(
    [
        "city", "town", "village", "borough", "CDP", "municipality",
        "comunidad", "zona urbana", "corporation", "consolidated government",
        "unified government", "metropolitan government", "metro government",
        "urban county", "township", "charter township", "CCD", "barrio",
        "barrio-pueblo", "precinct", "district", "UT", "census subarea",
        "plantation", "grant", "purchase", "gore", "location",
    ],
    key=len,
    reverse=True,
)  # fmt: skip
CONSOLIDATED_ENDINGS = ("(balance)", "government", "county", "County")


@dataclass(frozen=True)
class Place:
    """One row of the output file.

    Attributes:
        name: The place name as written by its source.
        state: USPS state code, e.g. "IL".
        lat: Latitude in degrees, 5 decimals (~1 m).
        lng: Longitude in degrees, 5 decimals (~1 m).
        source: "census_place", "census_cousub" or "nominatim".
    """

    name: str
    state: str
    lat: float
    lng: float
    source: str


# (normalized name, state) -> Place
Places = dict[tuple[str, str], Place]


def main() -> None:
    """Build the places table and write it to data/us_places.csv.

    Prints how many station cities the Census data misses, each Nominatim
    lookup, and the cities still missing at the end.
    """
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-nominatim", action="store_true")
    args = parser.parse_args()

    places = build_census_places()
    station_cities = read_station_cities()
    missing = {
        key: city for key, city in station_cities.items() if key not in places
    }
    print(f"Census places: {len(places):,}.")
    print(f"Station cities: {len(station_cities):,}, missing: {len(missing)}")

    if not args.skip_nominatim:
        add_nominatim_places(places, missing)

    still_missing = sorted(
        f"{city}, {state}"
        for (key, state), city in missing.items()
        if (key, state) not in places
    )
    print(f"Still missing ({len(still_missing)}): {still_missing}")
    write_places(places.values())
    print(f"Wrote {len(places):,} rows to {OUTPUT_CSV.relative_to(ROOT)}")


def build_census_places() -> Places:
    """Build the table from the two Census Gazetteer files.

    Returns:
        The places, by lookup key, in order of precedence: incorporated
        places, CDPs, county subdivisions, then consolidated short names.
    """
    places: Places = {}
    short_names: Places = {}
    place_rows = list(read_gazetteer(PLACES_FILE))
    incorporated = [
        row for row in place_rows if not row["NAME"].endswith(" CDP")
    ]
    cdps = [row for row in place_rows if row["NAME"].endswith(" CDP")]
    subdivisions = read_gazetteer(COUNTY_SUBDIVISIONS_FILE)

    add_gazetteer_rows(places, short_names, incorporated, "census_place")
    add_gazetteer_rows(places, short_names, cdps, "census_place")
    add_gazetteer_rows(places, short_names, subdivisions, "census_cousub")
    for key, place in short_names.items():
        places.setdefault(key, place)
    return places


def read_gazetteer(file_name: str) -> Iterator[dict[str, str]]:
    """Download one Gazetteer file and read its US rows.

    Args:
        file_name: The zip file name on the Census server.

    Yields:
        One dict per row of a US state, DC or Puerto Rico, keyed by the
        column names (USPS, NAME, INTPTLAT, INTPTLONG, ...).
    """
    response = requests.get(GAZETTEER_URL + file_name, timeout=60)
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        text = archive.read(archive.namelist()[0]).decode("utf-8")
    lines = text.splitlines()
    header = [column.strip() for column in lines[0].split("|")]
    for line in lines[1:]:
        values = [value.strip() for value in line.split("|")]
        row = dict(zip(header, values, strict=True))
        if row["USPS"] in US_STATES:
            yield row


def add_gazetteer_rows(
    places: Places,
    short_names: Places,
    rows: Iterable[dict[str, str]],
    source: str,
) -> None:
    """Add Gazetteer rows to the table; names already there are kept.

    Args:
        places: The table, updated in place.
        short_names: Short names of consolidated city-counties, updated in
            place; added to the table last, so they never hide a real name.
        rows: Gazetteer rows.
        source: Source label stored on the new places.
    """
    for row in rows:
        if "not defined" in row["NAME"]:
            continue
        state = row["USPS"]
        lat = round(float(row["INTPTLAT"]), 5)
        lng = round(float(row["INTPTLONG"]), 5)
        name = clean_gazetteer_name(row["NAME"])
        key = (normalize_place_name(name), state)
        places.setdefault(key, Place(name, state, lat, lng, source))

        short_name = consolidated_short_name(row["NAME"], name)
        if short_name:
            key = (normalize_place_name(short_name), state)
            place = Place(short_name, state, lat, lng, source)
            short_names.setdefault(key, place)


def clean_gazetteer_name(raw_name: str) -> str:
    """Remove the area type the Census appends to a name.

    Args:
        raw_name: A Gazetteer NAME, e.g. "Indianapolis city (balance)".

    Returns:
        The plain name, e.g. "Indianapolis"; "Boise City city" gives
        "Boise City".
    """
    name = raw_name.removesuffix(" (balance)")
    for suffix in LSAD_SUFFIXES:
        if name.endswith(" " + suffix):
            return name.removesuffix(" " + suffix)
    return name


def consolidated_short_name(raw_name: str, name: str) -> str | None:
    """Give the short name of a consolidated city-county.

    Args:
        raw_name: The Gazetteer NAME, e.g. "Nashville-Davidson
            metropolitan government (balance)".
        name: The same name, cleaned by clean_gazetteer_name.

    Returns:
        The part before the first "-", "/" or ",", e.g. "Nashville", or
        None when the place is not a consolidated city-county.
    """
    if not raw_name.endswith(CONSOLIDATED_ENDINGS):
        return None
    short_name = re.split(r"[-/,]", name)[0].strip()
    return short_name if short_name != name else None


def read_station_cities() -> dict[tuple[str, str], str]:
    """Read the cities of the US stations in the Spotter CSV.

    Returns:
        (normalized name, state) -> the city name as written in the file.
    """
    cities = {}
    with STATIONS_CSV.open(newline="", encoding="utf-8") as file:
        for row in csv.DictReader(file):
            city, state = row["City"].strip(), row["State"].strip()
            if state in US_STATES:
                cities[(normalize_place_name(city), state)] = city
    return cities


def add_nominatim_places(
    places: Places, missing: dict[tuple[str, str], str]
) -> None:
    """Look up the missing cities in Nominatim, one per second.

    Args:
        places: The table, updated in place with the cities found.
        missing: (normalized name, state) -> city name, for the cities the
            Census data does not have.
    """
    for (key, state), city in sorted(missing.items()):
        coordinates = nominatim_lookup(city, state)
        if coordinates:
            places[(key, state)] = Place(
                city, state, *coordinates, "nominatim"
            )
        print(f"  Nominatim {city}, {state}: {coordinates or 'not found'}")
        time.sleep(NOMINATIM_DELAY_SECONDS)


def nominatim_lookup(city: str, state: str) -> tuple[float, float] | None:
    """Search one city with Nominatim's structured search.

    Args:
        city: The city name.
        state: Its USPS state code.

    Returns:
        (lat, lng) rounded to 5 decimals, or None when nothing is found
        in that state.
    """
    response = requests.get(
        NOMINATIM_URL,
        params={
            "city": city,
            "state": US_STATES[state],
            "countrycodes": "us",
            "format": "jsonv2",
            "addressdetails": 1,
            "limit": 1,
        },
        headers={"User-Agent": USER_AGENT},
        timeout=20,
    )
    response.raise_for_status()
    results = response.json()
    if not results:
        return None
    best = results[0]
    if best["address"].get("ISO3166-2-lvl4") != f"US-{state}":
        return None
    return round(float(best["lat"]), 5), round(float(best["lon"]), 5)


def write_places(places: Iterable[Place]) -> None:
    """Write the table to OUTPUT_CSV, sorted by state then name.

    Args:
        places: The rows to write.
    """
    with OUTPUT_CSV.open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, lineterminator="\n")
        writer.writerow(["name", "state", "lat", "lng", "source"])
        for place in sorted(places, key=lambda p: (p.state, p.name)):
            writer.writerow(
                [place.name, place.state, place.lat, place.lng, place.source]
            )


if __name__ == "__main__":
    main()
