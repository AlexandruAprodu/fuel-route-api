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
