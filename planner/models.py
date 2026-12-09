"""Database models of the planner."""

from django.db import models
from model_utils.models import TimeStampedModel


class StationQuerySet(models.QuerySet):
    """Queries on fuel stations."""

    def in_country(self, country: str) -> "StationQuerySet":
        """Keep the stations of one country.

        Args:
            country: ISO 3166-1 alpha-2 code, e.g. "US".

        Returns:
            The stations located in that country.
        """
        return self.filter(country=country)

    def in_bounding_box(
        self, min_lat: float, max_lat: float, min_lng: float, max_lng: float
    ) -> "StationQuerySet":
        """Keep the stations inside a latitude/longitude rectangle.

        Args:
            min_lat: Southern edge, in degrees.
            max_lat: Northern edge, in degrees.
            min_lng: Western edge, in degrees.
            max_lng: Eastern edge, in degrees.

        Returns:
            The stations inside the rectangle, edges included.
        """
        return self.filter(
            lat__range=(min_lat, max_lat), lng__range=(min_lng, max_lng)
        )


class Station(TimeStampedModel):
    """A fuel station and its current price, as given by a price source.

    Field names are generic (region, fuel_price, currency), so the model is
    not tied to one country, fuel unit or currency. ``created`` and
    ``modified`` come from TimeStampedModel.

    Attributes:
        source: The price source, e.g. "opis".
        external_id: The station's id in that source.
        name: The station's name.
        address: Free-text address, e.g. a highway exit.
        city: The city the station is in.
        region: State or province code, e.g. "OK".
        country: ISO 3166-1 alpha-2 code, e.g. "US".
        fuel_price: Price of one fuel unit, 3 decimals.
        currency: ISO 4217 code of the price, e.g. "USD".
        lat: Latitude in degrees (city level).
        lng: Longitude in degrees (city level).
    """

    source = models.CharField(max_length=50)
    external_id = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    address = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    region = models.CharField(max_length=50, blank=True)
    country = models.CharField(max_length=2)
    fuel_price = models.DecimalField(max_digits=6, decimal_places=3)
    currency = models.CharField(max_length=3)
    lat = models.FloatField()
    lng = models.FloatField()

    objects = StationQuerySet.as_manager()

    class Meta:
        """Ordering, the rules the database enforces, and the search index."""

        ordering = ["region", "city", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["source", "external_id"],
                name="station_unique_source_id",
            ),
            models.CheckConstraint(
                condition=models.Q(fuel_price__gt=0),
                name="station_fuel_price_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(lat__gte=-90, lat__lte=90),
                name="station_lat_valid",
            ),
            models.CheckConstraint(
                condition=models.Q(lng__gte=-180, lng__lte=180),
                name="station_lng_valid",
            ),
        ]
        indexes = [
            models.Index(
                fields=["country", "lat", "lng"],
                name="station_country_lat_lng",
            ),
        ]

    def __str__(self) -> str:
        """Return a readable label, e.g. "PILOT #1243 (Big Cabin, OK)"."""
        return f"{self.name} ({self.city}, {self.region})"


class TripQuerySet(models.QuerySet):
    """Queries on planned trips."""

    def with_stops(self) -> "TripQuerySet":
        """Load the stops and their stations along with the trips.

        Three queries in all (trips, stops, stations), however many stops.

        Returns:
            The trips, with their stops and stations prefetched.
        """
        return self.prefetch_related("stops__station")


class Trip(TimeStampedModel):
    """A planned trip: the route, and the cheapest way to fuel it.

    The units and the vehicle are stored with each trip, so an old plan
    stays correct if the settings change. Distances are in
    ``distance_unit``, fuel in ``fuel_unit``, money in ``currency``.

    Attributes:
        start_query: The start as the client wrote it; empty if the client
            sent coordinates.
        start_lat: Latitude of the start, in degrees.
        start_lng: Longitude of the start, in degrees.
        finish_query: The finish as the client wrote it, or empty.
        finish_lat: Latitude of the finish, in degrees.
        finish_lng: Longitude of the finish, in degrees.
        start_fuel: Fuel in the tank at departure.
        vehicle_range: Distance on a full tank.
        vehicle_efficiency: Distance per fuel unit.
        distance_unit: E.g. "mi".
        fuel_unit: E.g. "gal".
        currency: E.g. "USD".
        estimated_distance: Driving distance, from the routing service.
        estimated_duration: Driving time in hours, from the routing
            service: no traffic, fueling or breaks.
        route: The simplified route, a GeoJSON LineString ([lng, lat]).
        fuel_used: Fuel burned over the whole route.
        fuel_bought: Fuel bought at all stops.
        total_cost: Money paid at all stops.
        routing_provider: Which routing service computed the route.
        execution_time_ms: How long planning took, in milliseconds.
    """

    start_query = models.CharField(max_length=255, blank=True)
    start_lat = models.FloatField()
    start_lng = models.FloatField()
    finish_query = models.CharField(max_length=255, blank=True)
    finish_lat = models.FloatField()
    finish_lng = models.FloatField()
    start_fuel = models.DecimalField(max_digits=10, decimal_places=3)

    vehicle_range = models.FloatField()
    vehicle_efficiency = models.FloatField()
    distance_unit = models.CharField(max_length=8)
    fuel_unit = models.CharField(max_length=8)
    currency = models.CharField(max_length=3)

    estimated_distance = models.FloatField()
    estimated_duration = models.FloatField()
    route = models.JSONField()
    fuel_used = models.DecimalField(max_digits=10, decimal_places=3)
    fuel_bought = models.DecimalField(max_digits=10, decimal_places=3)
    total_cost = models.DecimalField(max_digits=12, decimal_places=2)

    routing_provider = models.CharField(max_length=50)
    execution_time_ms = models.FloatField()

    objects = TripQuerySet.as_manager()

    class Meta:
        """Newest first, and the rules the database enforces."""

        ordering = ["-created"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(start_fuel__gte=0),
                name="trip_start_fuel_not_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(estimated_distance__gte=0),
                name="trip_estimated_distance_not_negative",
            ),
            models.CheckConstraint(
                condition=models.Q(total_cost__gte=0),
                name="trip_total_cost_not_negative",
            ),
        ]

    def __str__(self) -> str:
        """Return a readable label, e.g. "Trip 7: Austin, TX -> Waco, TX"."""
        start = self.start_query or f"{self.start_lat}, {self.start_lng}"
        finish = self.finish_query or f"{self.finish_lat}, {self.finish_lng}"
        return f"Trip {self.pk}: {start} -> {finish}"

    @property
    def tank_capacity(self) -> float:
        """Fuel in a full tank: range / efficiency. Derived, not stored."""
        return self.vehicle_range / self.vehicle_efficiency


class TripStop(TimeStampedModel):
    """A fuel stop of a trip.

    The price is copied from the station when the trip is planned, so the
    plan stays as it was when prices change.

    Attributes:
        trip: The trip.
        stop_number: 1 for the first stop, in route order.
        station: Where to stop.
        distance_from_start: Distance along the route from the start.
        fuel_price: The station's price when the trip was planned.
        fuel_bought: Fuel bought here.
        amount_paid: Money paid here.
    """

    trip = models.ForeignKey(
        Trip, on_delete=models.CASCADE, related_name="stops"
    )
    stop_number = models.PositiveSmallIntegerField()
    station = models.ForeignKey(
        Station, on_delete=models.PROTECT, related_name="trip_stops"
    )
    distance_from_start = models.FloatField()
    fuel_price = models.DecimalField(max_digits=6, decimal_places=3)
    fuel_bought = models.DecimalField(max_digits=10, decimal_places=3)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        """Route order, and the rules the database enforces."""

        ordering = ["trip", "stop_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["trip", "stop_number"],
                name="trip_stop_unique_number",
            ),
            models.CheckConstraint(
                condition=models.Q(stop_number__gte=1),
                name="trip_stop_number_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(fuel_bought__gt=0),
                name="trip_stop_fuel_bought_positive",
            ),
            models.CheckConstraint(
                condition=models.Q(amount_paid__gte=0),
                name="trip_stop_amount_paid_not_negative",
            ),
        ]

    def __str__(self) -> str:
        """Return a readable label, e.g. "Trip 7, stop 1"."""
        return f"Trip {self.trip_id}, stop {self.stop_number}"
