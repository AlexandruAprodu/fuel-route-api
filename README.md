# Fuel Route API

A Django REST API that plans the cheapest fuel stops for a truck driving
between two places in the USA. It returns the route as a map line, where
to stop, how much fuel to buy at each stop, and the total cost.

Built for the Spotter "Backend Django Engineer" assessment.

## Contents

1. [What it does](#1-what-it-does)
2. [Run it](#2-run-it)
3. [API](#3-api)
4. [How it works](#4-how-it-works)
5. [Choosing the routing and geocoding APIs](#5-choosing-the-apis)
6. [Assumptions](#6-assumptions)
7. [Design for extension](#7-design-for-extension)
8. [Scope](#8-scope)
9. [Data sources and licenses](#9-data-sources-and-licenses)

## 1. What it does

`POST /api/v1/trips` takes a start and a finish in the USA, as
`"City, ST"` or as coordinates. It answers with:

| The exercise asks for | The answer has |
|-----------------------|----------------|
| A map of the route | `route`: a GeoJSON LineString |
| Optimal, cost-effective fuel stops | `stops`, with fuel and money |
| A 500 mi range, so several stops | `vehicle.range`, from settings |
| Total money spent at 10 mpg | `fuel.total_cost` |
| Prices from the attached file | Stations imported from the CSV |
| A free routing API, called little | One OSRM call; none if cached |
| Quick results | 0.1–1 s planned, ~4 ms cached |
| Latest stable Django | Django 6.1.4, DRF 3.18.3 |

The stops are the cheapest possible plan for the route: the fuel bill is
the lowest the stations along it allow.

## 2. Run it

Needs Docker with Compose.

```bash
cp .env.example .env
docker compose up --build
```

On start the container migrates the database, imports the stations from
the CSV and creates an admin user from `.env`. Then:

| What | URL |
|------|-----|
| API | `POST http://localhost:8000/api/v1/trips` |
| Swagger UI | http://localhost:8000/api/docs/ |
| OpenAPI schema | http://localhost:8000/api/schema/ |
| Admin (read-only) | http://localhost:8000/admin/ (`admin` / `admin`) |

```bash
curl -s -X POST http://localhost:8000/api/v1/trips \
  -H 'Content-Type: application/json' \
  -d '{"start": "Chicago, IL", "finish": "Los Angeles, CA"}'
```

**Postman:** Import `postman/fuel-route-api.postman_collection.json`,
then Run. It has small, medium and large trips, the cache hit, edge
cases and every error, each request with its tests.

### Tests

Needs Python 3.12 or newer and a PostgreSQL to create the test database
in (no Redis: tests keep the cache in memory).

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt

docker run -d --rm --name fuel-test-db -p 5433:5432 \
  -e POSTGRES_USER=fuel -e POSTGRES_PASSWORD=fuel -e POSTGRES_DB=fuel \
  postgres:19-alpine
export DATABASE_URL=postgres://fuel:fuel@localhost:5433/fuel

pytest              # unit + integration; no network, fake router
pytest -m e2e       # end to end, against the live OSRM server
ruff check . && ruff format --check .

docker rm -f fuel-test-db
```

CI runs ruff, the tests, Django's deploy checks for staging and
production, and a `docker compose` smoke test on every pull request.
The end-to-end tests make real calls to a public server, so they run by
hand only.

## 3. API

### `POST /api/v1/trips`

```json
{
  "start": "Dallas, TX",
  "finish": "Denver, CO",
  "start_fuel": 25,
  "departure_time": "2026-12-14T08:00:00-06:00"
}
```

| Field | Required | Meaning |
|-------|----------|---------|
| `start`, `finish` | yes | `"City, ST"` or `{"lat": .., "lng": ..}` |
| `start_fuel` | no | Gallons at departure, 0–50; default full |
| `departure_time` | no | ISO 8601, not in the past; default now |

A time without a UTC offset is read in `TIME_ZONE` (America/Chicago).
Unknown fields are ignored. JSON only.

**201 Created**, with `Location: /api/v1/trips/16` (a real answer; the
route is cut to two of its 100 points):

```json
{
  "trip_id": 16,
  "start": {"query": "Dallas, TX", "lat": 32.79333, "lng": -96.76651},
  "finish": {"query": "Denver, CO", "lat": 39.76185, "lng": -104.88111},
  "units": {
    "distance": "mi", "fuel": "gal", "currency": "USD", "duration": "h"
  },
  "estimated_distance": 779.4,
  "estimated_duration": 14.48,
  "departure_time": "2026-12-14T08:00:00-06:00",
  "estimated_arrival": "2026-12-14T22:28:31-06:00",
  "vehicle": {"range": 500.0, "efficiency": 10.0, "tank_capacity": 50.0},
  "fuel": {
    "start_fuel": 25.0,
    "fuel_used": 77.938,
    "fuel_bought": 52.938,
    "total_cost": 143.9
  },
  "stops": [
    {
      "stop_number": 1,
      "station_id": 2727,
      "name": "7-ELEVEN #218",
      "address": "I-44, EXIT 4",
      "city": "Harrold",
      "region": "TX",
      "lat": 34.06757,
      "lng": -99.03309,
      "distance_from_start": 175.4,
      "fuel_price": 2.687,
      "fuel_bought": 42.544,
      "amount_paid": 114.32
    },
    {
      "stop_number": 2,
      "station_id": 6400,
      "name": "QUIKTRIP #7914",
      "address": "I-27 EXIT 117",
      "city": "Amarillo",
      "region": "TX",
      "lat": 35.1999,
      "lng": -101.83019,
      "distance_from_start": 367.8,
      "fuel_price": 2.846,
      "fuel_bought": 10.394,
      "amount_paid": 29.58
    }
  ],
  "route": {
    "type": "LineString",
    "coordinates": [[-96.76642, 32.79325], [-96.81135, 32.77835]]
  },
  "meta": {
    "cache": "miss",
    "execution_time_ms": 110.5,
    "original_execution_time_ms": 102.6,
    "routing_api_calls": 1
  }
}
```

- `route` is GeoJSON (`[lng, lat]`): paste it into
  [geojson.io](https://geojson.io) to see the map.
- Units are never in field names; they are in `units`.
- `estimated_arrival` = departure + driving time.

**201 vs 200.** A new plan answers **201** with `Location`. The same
request again answers **200** with the saved plan: nothing is created,
the routing API is not called, and only the times are new.

```json
"meta": {
  "cache": "hit",
  "execution_time_ms": 4.0,
  "original_execution_time_ms": 102.6,
  "routing_api_calls": 0
}
```

### `GET /api/v1/trips/{id}`

**Our addition, not required by the exercise:** a saved plan can be
retrieved later without recomputing it or calling the routing API. Same
body as the POST, without `departure_time` and `estimated_arrival` (they
belong to a request); `meta` has `execution_time_ms` only.

### Errors

One format for every error:

```json
{
  "error": {
    "code": "location_not_found",
    "message": "'Atlantis, TX' was not found in Texas.",
    "details": {"query": "Atlantis, TX"}
  }
}
```

| Status | `code` | When |
|--------|--------|------|
| 400 | `validation_error` | Missing or invalid field; `details` per field |
| 400 | `parse_error` | Malformed JSON |
| 404 | `not_found` | Unknown trip id, or no such URL |
| 405 | `method_not_allowed` | E.g. `GET /trips`; `Allow` header set |
| 415 | `unsupported_media_type` | Body is not JSON |
| 422 | `location_not_found` | Unknown place, or no state given |
| 422 | `location_outside_country` | Coordinates outside the USA |
| 422 | `route_not_found` | No road (e.g. Hawaii), or a point 5+ mi from one |
| 422 | `no_station_in_range` | A stretch longer than 500 mi, no station |
| 422 | `insufficient_start_fuel` | Cannot reach the first station |
| 502 | `routing_unavailable` | The routing API failed |
| 504 | `routing_timeout` | The routing API did not answer in time |
| 500 | `internal_error` | A bug: logged in full, never leaked |

400, 404, 405 and 415 are answered before anything is called. No
error leaves a saved row or a cache entry behind.

## 4. How it works

### The flow of a POST

```
1 validate the body                         400 / 415, nothing touched
2 place the start and finish (local data)   422
3 cache key: sha256 of the normalized input
4 cache hit -> load the saved trip          200, no call, no write
5 ONE routing call (OSRM)                   502 / 504 / 422
6 stations along the route + optimizer      422
7 one transaction: Trip + its stops         all or nothing
8 after the commit: cache key -> trip id
9 answer with fresh times and meta          201 + Location
```

Code: `TripPlanner.plan` in `planner/services/trip_planning.py`.

**One external call per request, zero on a cache hit.** Geocoding is a
local lookup (section 5), so OSRM is the only call. The start and finish
are placed before the cache is read, so whether a request is valid never
depends on what the cache holds.

**Inside the USA.** Coordinates are checked against the US outline
(Census, 1:5,000,000, in `data/us_outline.json`): Toronto, Monterrey,
Tijuana or a point at sea are a 422 `location_outside_country`. OSRM
starts a route at the road nearest to the coordinates, however far, so
coordinates more than 5 mi from a road are a 422 `route_not_found`
rather than a plan for somewhere else. Names are only looked up among US
places.

**Stations along the route.** OSRM gives the full road geometry (22,000
points for Chicago to Los Angeles). It is simplified to a few hundred
points (Douglas-Peucker, 800 m tolerance); one SQL query takes the
stations in the route's bounding box; numpy measures each one's
distance to the route and its position along it, and keeps those within
`STATION_CORRIDOR` (10 mi). 5,000 stations against 2,000 route points
take about 50 ms.

**The optimizer** (`planner/services/optimizer.py`, pure Python).
Visit the stations in route order, the finish counting as a station
with price 0:

- if a cheaper station is within range, buy **just enough** to reach
  the first one;
- otherwise **fill up** and drive to the cheapest station within range.

This is the classic greedy for refueling on a fixed route, and it is
optimal. Fuel bought at a higher price is never carried past a cheaper
station. When no station in range is cheaper, a full tank is burned
before the truck can get out of range, where every station costs at
least as much as here, so each gallon bought here replaces one that
would cost the same or more later. A stretch longer than the range with no
station, or a start fuel that cannot reach the first station, is a 422
with the numbers in `details`.

**Atomicity.** Everything that can fail runs before the first write.
The trip and its stops are saved in one transaction; no network call
happens inside it. The cache is written only after the commit, so a
failed save leaves no rows and no cache entry.

**Cache.** Redis, on its own database (`trips` cache alias), shared by
all gunicorn workers. It stores **only `cache key -> trip_id`**: the
database stays the one source of truth, and the times are computed per
request. Entries live 24 h. Importing stations clears this cache, since
new prices make saved plans stale; the container imports on every
start, so a restart clears it too. The cache only saves work: if Redis
is down, trips are planned without it, and each worker leaves it alone
for 30 s after a failure instead of waiting on it at every request.

**Times.** The arrival is the departure plus the driving time, added in
UTC, so a drive across a daylight-saving change is not an hour off.

**Speed** (measured on a laptop, develop stack): a new plan takes
0.1–1 s, almost all of it the OSRM call; a cached one 2–10 ms.

### Layout

```
config/          settings per environment: develop, staging,
                 production, test
planner/         the Django app: models, serializers, views, admin
  services/      trip_planning (the flow), trip_cache, optimizer,
                 geo, station_search, station_import
integrations/    plain Python, imports nothing from planner
  routing/       RoutingProvider, OSRMProvider
  geocoding/     Geocoder, LocalGeocoder
data/            the Spotter CSV, us_places.csv, us_outline.json
scripts/         build_places.py, build_outline.py: build the two
                 data files above, offline
tests/           unit, integration, e2e
postman/         the Postman collection
```

## 5. Choosing the APIs

### Routing

Free services without an API key, measured on 2026-12-08 with real
Chicago to Los Angeles requests, full geometry, median of 3:

| Service | Time | Payload | Verdict |
|---------|------|---------|---------|
| OSRM demo, `polyline6` | 0.29 s | 107 KB | **Chosen** |
| OSRM demo, `geojson` | 0.38 s | 527 KB | 5× the payload |
| FOSSGIS OSRM | 0.29 s | 107 KB | Same; a ready second provider |
| Valhalla (FOSSGIS) | — | — | Rejected: 1,500 km limit |

The request is `overview=full&geometries=polyline6`, simplified locally.
`overview=simplified` was rejected: it gives 41 points for 2,018 mi,
one every ~50 mi, far too coarse to find stations within 10 mi of the
road. Keyed services (OpenRouteService, GraphHopper, Mapbox) were not
tried: they need a key.

### Geocoding: local, not an API

Geocoding cities with an API on each request (Nominatim: 0.1–0.3 s)
would mean 3 external calls instead of 1, and Nominatim's policy allows
at most 1 request per second, so start and finish alone would take over
a second. Instead, `data/us_places.csv` (47,800 US places) is built once
by `scripts/build_places.py` and committed; a lookup takes microseconds.

| Source | US stations placed |
|--------|--------------------|
| Census Gazetteer 2026: places | 94.4% of rows |
| + county subdivisions | 95.9% |
| + name rules, Nominatim at build time | 6,620 of 6,626 stations |

The 6 stations left (5 cities) are skipped at import and counted.

## 6. Assumptions

- The truck leaves with a **full tank** (50 gal) unless `start_fuel` is
  given.
- **500 mi range, 10 mpg**, from settings (`VEHICLE_RANGE`,
  `VEHICLE_EFFICIENCY`).
- **Strict minimum cost.** The plan may include a small stop (1–2 gal)
  when that is cheaper; stopping itself is free.
- **Detours are not counted**: a station within the corridor is treated
  as on the route.
- **Stations are placed at their city.** The CSV gives a highway exit,
  not coordinates. The 10 mi corridor allows for that; on Chicago to Los
  Angeles, New York to Miami and Seattle to Denver the longest stretch
  without a station is 251 mi (measured, `tests/e2e`).
- Duplicate station ids in the CSV keep their **lowest price**; non-US
  rows are dropped.
- **Estimates exclude** traffic, fueling time and driver hours of
  service; times are given in one time zone (`TIME_ZONE`).
- Coordinates are checked against the **US outline** at 1:5,000,000:
  right to within about a mile of a border or a coast.
- Prices are those at planning time, copied into each stop.

## 7. Design for extension

- **Another routing provider or geocoder:** one class in
  `integrations/` and one env value (`ROUTING_PROVIDER`, `GEOCODER`).
  The planner depends on the `RoutingProvider` and `Geocoder`
  interfaces only; tests plug in fakes the same way.
- **Units and country in env:** `COUNTRY`, `CURRENCY`, `DISTANCE_UNIT`
  (`mi` or `km`), `FUEL_UNIT`, `TIME_ZONE`, `STATION_CORRIDOR`. Every
  trip stores the units it was planned in.
- **New prices:** replace the CSV and `docker compose up`; the import
  updates stations in place and clears the cached plans.
- **Another data source:** one reader function in `station_import.py`
  and `STATIONS_SOURCE`.
- **Environments:** one image; `config.settings.develop`, `staging` or
  `production` picked by `DJANGO_SETTINGS_MODULE`.
  `.github/workflows/cd.yml` is the release path (draft): build and
  push to GHCR, then staging, then production.

The core is country-agnostic; a new country = data + importer.

## 8. Scope

**Implemented:** POST plan; GET plan (our addition); minimum-cost
optimizer; Redis cache; timing in `meta`; Swagger; read-only admin;
Docker Compose; CI; draft CD; unit, integration and end-to-end tests;
Postman collection.

**Designed for, not built:** a second routing provider as fallback;
other countries; removed-station handling; a lock against two identical
requests planning at once (both call OSRM today); auth; rate limiting;
a map page; `v2`.

**Out of scope:** time zones per location; driver hours of service;
live traffic; live prices; detour cost; trading cost for fewer stops.

## 9. Data sources and licenses

- **Fuel prices:** `data/fuel-prices-for-be-assessment.csv`, provided by
  Spotter for this assessment.
- **US places:** [US Census Bureau Gazetteer files][gazetteer], public
  domain.
- **US outline:** [US Census Bureau cartographic boundary file][cb] of
  the nation, 1:5,000,000, public domain.
- **Places the Gazetteer misses:** [Nominatim](https://nominatim.org/),
  queried once at build time, never per request. Data © OpenStreetMap
  contributors, [ODbL](https://www.openstreetmap.org/copyright).
- **Routing:** the [OSRM demo server](https://project-osrm.org/), with
  OpenStreetMap data (ODbL). It is a best-effort public service: its
  usage policy asks for light use and an identifying User-Agent, which
  the API sends (`ROUTING_USER_AGENT`). For production, point
  `ROUTING_BASE_URL` at your own OSRM.

[gazetteer]: https://www.census.gov/geographies/reference-files/time-series/geo/gazetteer-files.html
[cb]: https://www.census.gov/geographies/mapping-files/time-series/geo/cartographic-boundary.html
