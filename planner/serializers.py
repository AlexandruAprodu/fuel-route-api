"""The API's request and response formats.

Requests are validated here, at the edge; the planner gets clean values.
One TripSerializer writes the plan for both endpoints; the response
serializers add what belongs to the request (times, meta), read from the
serializer context.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from integrations.types import Coordinates
from planner.config import get_planner_config
from planner.models import Trip, TripStop
from planner.services.trip_planning import LocationInput, TripRequest

LOCATION_SCHEMA = {
    "oneOf": [
        {"type": "string", "example": "Chicago, IL"},
        {
            "type": "object",
            "properties": {
                "lat": {"type": "number", "example": 41.8781},
                "lng": {"type": "number", "example": -87.6298},
            },
            "required": ["lat", "lng"],
        },
    ],
    "description": 'A US place as "City, ST", or its coordinates.',
}

# Python's dates end with year 9999; a year is room enough for any drive.
LATEST_DEPARTURE = datetime(9999, 1, 1, tzinfo=UTC)


class CoordinatesSerializer(serializers.Serializer):
    """Coordinates sent by a client: {"lat": .., "lng": ..}."""

    lat = serializers.FloatField(min_value=-90, max_value=90)
    lng = serializers.FloatField(min_value=-180, max_value=180)


@extend_schema_field(LOCATION_SCHEMA)
class LocationField(serializers.Field):
    """A start or finish: "City, ST" text, or {"lat": .., "lng": ..}."""

    default_error_messages = {
        # DRF formats these messages: {{ and }} are literal braces.
        "invalid": 'Expected "City, ST" text or {{"lat": .., "lng": ..}}.',
        "blank": "This field may not be blank.",
        "too_long": "Ensure this field has no more than 255 characters.",
        # PostgreSQL cannot store them.
        "null_characters": "Null characters are not allowed.",
    }

    def to_internal_value(self, data: Any) -> LocationInput:
        """Read a start or finish.

        Args:
            data: What the client sent.

        Returns:
            The location: text with its spaces tidied, or coordinates.
        """
        if isinstance(data, str):
            query = " ".join(data.split())
            if not query:
                self.fail("blank")
            if len(query) > 255:
                self.fail("too_long")
            if "\x00" in query:
                self.fail("null_characters")
            return LocationInput(query=query, coordinates=None)
        if isinstance(data, dict):
            coordinates = CoordinatesSerializer(data=data)
            coordinates.is_valid(raise_exception=True)
            point = coordinates.validated_data
            return LocationInput(
                query="", coordinates=Coordinates(point["lat"], point["lng"])
            )
        self.fail("invalid")

    def to_representation(self, value: LocationInput) -> Any:
        """Write a location as the client would send it.

        Args:
            value: The location.

        Returns:
            The text, or {"lat": .., "lng": ..}.
        """
        if value.coordinates is None:
            return value.query
        return {"lat": value.coordinates.lat, "lng": value.coordinates.lng}


class TripRequestSerializer(serializers.Serializer):
    """The body of POST /api/v1/trips. Unknown fields are ignored."""

    start = LocationField()
    finish = LocationField()
    start_fuel = serializers.DecimalField(
        max_digits=10,
        decimal_places=3,
        min_value=Decimal(0),
        required=False,
        help_text="Fuel in the tank at departure; a full tank by default.",
    )
    departure_time = serializers.DateTimeField(
        required=False,
        help_text=(
            "ISO 8601; now by default. Without an offset, the server's "
            "time zone is assumed."
        ),
    )

    def validate_start_fuel(self, value: Decimal) -> Decimal:
        """Refuse more fuel than the tank holds.

        Args:
            value: The start fuel.

        Returns:
            The start fuel.

        Raises:
            ValidationError: It is more than a full tank.
        """
        capacity = get_planner_config().vehicle.tank_capacity
        if value > Decimal(str(capacity)):
            raise serializers.ValidationError(
                f"Must be at most the tank capacity, {capacity:g}."
            )
        return value

    def validate_departure_time(self, value: datetime) -> datetime:
        """Refuse a departure in the past, or too late to arrive.

        Args:
            value: The departure time, with its time zone.

        Returns:
            The departure time.

        Raises:
            ValidationError: It is in the past (beyond a small
                tolerance), or so late that the arrival would fall after
                the last date Python can write.
        """
        tolerance = timedelta(
            seconds=get_planner_config().departure_tolerance_s
        )
        if value < timezone.now() - tolerance:
            raise serializers.ValidationError("Must not be in the past.")
        if value >= LATEST_DEPARTURE:
            raise serializers.ValidationError("Must be before 9999-01-01.")
        return value

    def trip_request(self) -> TripRequest:
        """Give the validated body as the planner's request.

        Returns:
            The request; absent optional fields are None.
        """
        data = self.validated_data
        return TripRequest(
            start=data["start"],
            finish=data["finish"],
            start_fuel=data.get("start_fuel"),
            departure_time=data.get("departure_time"),
        )


class PlaceSerializer(serializers.Serializer):
    """Where a trip starts or ends."""

    query = serializers.CharField(
        help_text="As the client wrote it; empty if it sent coordinates."
    )
    lat = serializers.FloatField()
    lng = serializers.FloatField()


class UnitsSerializer(serializers.Serializer):
    """The units of every value in the plan."""

    distance = serializers.CharField()
    fuel = serializers.CharField()
    currency = serializers.CharField()
    duration = serializers.CharField()


class VehicleSerializer(serializers.Serializer):
    """The vehicle the plan was made for."""

    range = serializers.FloatField()
    efficiency = serializers.FloatField()
    tank_capacity = serializers.FloatField()


class FuelSerializer(serializers.Serializer):
    """The fuel and money totals of the plan."""

    start_fuel = serializers.DecimalField(max_digits=10, decimal_places=3)
    fuel_used = serializers.DecimalField(max_digits=10, decimal_places=3)
    fuel_bought = serializers.DecimalField(max_digits=10, decimal_places=3)
    total_cost = serializers.DecimalField(max_digits=12, decimal_places=2)


class RouteSerializer(serializers.Serializer):
    """The route, a GeoJSON LineString of [lng, lat] points."""

    type = serializers.CharField()
    coordinates = serializers.ListField(
        child=serializers.ListField(child=serializers.FloatField())
    )


class TripStopSerializer(serializers.ModelSerializer):
    """A fuel stop: the station, where it is, and what is bought."""

    station_id = serializers.IntegerField()
    name = serializers.CharField(source="station.name")
    address = serializers.CharField(source="station.address")
    city = serializers.CharField(source="station.city")
    region = serializers.CharField(source="station.region")
    lat = serializers.FloatField(source="station.lat")
    lng = serializers.FloatField(source="station.lng")
    distance_from_start = serializers.SerializerMethodField()

    class Meta:
        """The stop's fields, in the contract's order."""

        model = TripStop
        fields = [
            "stop_number",
            "station_id",
            "name",
            "address",
            "city",
            "region",
            "lat",
            "lng",
            "distance_from_start",
            "fuel_price",
            "fuel_bought",
            "amount_paid",
        ]

    def get_distance_from_start(self, stop: TripStop) -> float:
        """Round the distance to one decimal.

        Args:
            stop: The stop.

        Returns:
            Its distance from the start.
        """
        return round(stop.distance_from_start, 1)


class TripSerializer(serializers.ModelSerializer):
    """The plan, as stored: shared by POST and GET."""

    trip_id = serializers.IntegerField(source="pk")
    start = serializers.SerializerMethodField()
    finish = serializers.SerializerMethodField()
    units = serializers.SerializerMethodField()
    estimated_distance = serializers.SerializerMethodField()
    estimated_duration = serializers.SerializerMethodField()
    vehicle = serializers.SerializerMethodField()
    fuel = serializers.SerializerMethodField()
    stops = TripStopSerializer(many=True)
    route = RouteSerializer()

    class Meta:
        """The plan's fields, in the contract's order."""

        model = Trip
        fields = [
            "trip_id",
            "start",
            "finish",
            "units",
            "estimated_distance",
            "estimated_duration",
            "vehicle",
            "fuel",
            "stops",
            "route",
        ]

    @extend_schema_field(PlaceSerializer)
    def get_start(self, trip: Trip) -> dict:
        """Write where the trip starts.

        Args:
            trip: The trip.

        Returns:
            The query and the coordinates.
        """
        return {
            "query": trip.start_query,
            "lat": trip.start_lat,
            "lng": trip.start_lng,
        }

    @extend_schema_field(PlaceSerializer)
    def get_finish(self, trip: Trip) -> dict:
        """Write where the trip ends.

        Args:
            trip: The trip.

        Returns:
            The query and the coordinates.
        """
        return {
            "query": trip.finish_query,
            "lat": trip.finish_lat,
            "lng": trip.finish_lng,
        }

    @extend_schema_field(UnitsSerializer)
    def get_units(self, trip: Trip) -> dict:
        """Write the units the plan uses.

        Args:
            trip: The trip.

        Returns:
            The units of distance, fuel, money and duration.
        """
        return {
            "distance": trip.distance_unit,
            "fuel": trip.fuel_unit,
            "currency": trip.currency,
            "duration": "h",
        }

    def get_estimated_distance(self, trip: Trip) -> float:
        """Round the driving distance to one decimal.

        Args:
            trip: The trip.

        Returns:
            The distance.
        """
        return round(trip.estimated_distance, 1)

    def get_estimated_duration(self, trip: Trip) -> float:
        """Round the driving time to two decimals of an hour.

        Args:
            trip: The trip.

        Returns:
            The driving time, in hours.
        """
        return round(trip.estimated_duration, 2)

    @extend_schema_field(VehicleSerializer)
    def get_vehicle(self, trip: Trip) -> dict:
        """Write the vehicle the plan was made for.

        Args:
            trip: The trip.

        Returns:
            Range, efficiency and the derived tank capacity.
        """
        return {
            "range": trip.vehicle_range,
            "efficiency": trip.vehicle_efficiency,
            "tank_capacity": trip.tank_capacity,
        }

    @extend_schema_field(FuelSerializer)
    def get_fuel(self, trip: Trip) -> dict:
        """Write the fuel and money totals.

        Args:
            trip: The trip.

        Returns:
            Start fuel, fuel used, fuel bought and total cost.
        """
        return {
            "start_fuel": trip.start_fuel,
            "fuel_used": trip.fuel_used,
            "fuel_bought": trip.fuel_bought,
            "total_cost": trip.total_cost,
        }


class MetaSerializer(serializers.Serializer):
    """How a POST was answered."""

    cache = serializers.ChoiceField(choices=["hit", "miss"])
    execution_time_ms = serializers.FloatField(
        help_text="This request, in milliseconds."
    )
    original_execution_time_ms = serializers.FloatField(
        help_text="Planning the trip the first time, in milliseconds."
    )
    routing_api_calls = serializers.IntegerField(
        help_text="Calls to the routing service: 1 on a miss, 0 on a hit."
    )


class DetailMetaSerializer(serializers.Serializer):
    """How a GET was answered."""

    execution_time_ms = serializers.FloatField(
        help_text="This request, in milliseconds."
    )


class TripCreateResponseSerializer(TripSerializer):
    """The plan, with this request's times and meta.

    Context: "result" (the PlanningResult) and "stopwatch" (started when
    the request came in).
    """

    departure_time = serializers.SerializerMethodField()
    estimated_arrival = serializers.SerializerMethodField()
    meta = serializers.SerializerMethodField()

    class Meta(TripSerializer.Meta):
        """The plan's fields, with the times after the duration."""

        fields = [
            "trip_id",
            "start",
            "finish",
            "units",
            "estimated_distance",
            "estimated_duration",
            "departure_time",
            "estimated_arrival",
            "vehicle",
            "fuel",
            "stops",
            "route",
            "meta",
        ]

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_departure_time(self, trip: Trip) -> str:
        """Write when the trip starts, with its UTC offset.

        Args:
            trip: The trip.

        Returns:
            ISO 8601 time, in the server's time zone.
        """
        return _iso(self.context["result"].departure_time)

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_estimated_arrival(self, trip: Trip) -> str:
        """Write when the trip ends: departure plus driving time.

        Args:
            trip: The trip.

        Returns:
            ISO 8601 time, in the server's time zone.
        """
        return _iso(self.context["result"].estimated_arrival)

    @extend_schema_field(MetaSerializer)
    def get_meta(self, trip: Trip) -> dict:
        """Write how this request was answered.

        Written last, so its time covers nearly all of the request.

        Args:
            trip: The trip.

        Returns:
            Cache hit or miss, times, and routing calls.
        """
        created = self.context["result"].created
        return {
            "cache": "miss" if created else "hit",
            "execution_time_ms": round(
                self.context["stopwatch"].elapsed_ms, 1
            ),
            "original_execution_time_ms": round(trip.execution_time_ms, 1),
            "routing_api_calls": 1 if created else 0,
        }


class TripDetailResponseSerializer(TripSerializer):
    """The plan, with this request's time.

    Context: "stopwatch" (started when the request came in).
    """

    meta = serializers.SerializerMethodField()

    class Meta(TripSerializer.Meta):
        """The plan's fields, then meta."""

        fields = [*TripSerializer.Meta.fields, "meta"]

    @extend_schema_field(DetailMetaSerializer)
    def get_meta(self, trip: Trip) -> dict:
        """Write how long this request took.

        Args:
            trip: The trip.

        Returns:
            The time, in milliseconds.
        """
        return {
            "execution_time_ms": round(self.context["stopwatch"].elapsed_ms, 1)
        }


class ErrorDetailSerializer(serializers.Serializer):
    """What went wrong."""

    code = serializers.CharField(help_text="Stable, machine-readable.")
    message = serializers.CharField(help_text="Readable, safe to show.")
    details = serializers.DictField(help_text="Extra data, maybe empty.")


class ErrorSerializer(serializers.Serializer):
    """Every error: {"error": {"code", "message", "details"}}."""

    error = ErrorDetailSerializer()


def _iso(moment: datetime) -> str:
    """Write a time as ISO 8601, in the server's time zone.

    Args:
        moment: A time with its time zone.

    Returns:
        E.g. "2026-12-10T08:00:00-06:00".
    """
    return serializers.DateTimeField().to_representation(moment)
