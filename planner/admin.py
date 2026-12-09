"""Django admin pages: read-only inspection of the planner's data."""

from django.contrib import admin
from django.db.models import Model, QuerySet
from django.http import HttpRequest

from planner.models import Station, Trip, TripStop


class ReadOnlyMixin:
    """Lets an admin page list and show objects, but never change them.

    The data is written only by the station import and by the API.
    """

    def has_add_permission(
        self, request: HttpRequest, obj: Model | None = None
    ) -> bool:
        """Forbid adding objects.

        Args:
            request: The admin request.
            obj: The object being viewed, if any.

        Returns:
            Always False.
        """
        return False

    def has_change_permission(
        self, request: HttpRequest, obj: Model | None = None
    ) -> bool:
        """Forbid editing objects; they can still be viewed.

        Args:
            request: The admin request.
            obj: The object being viewed, if any.

        Returns:
            Always False.
        """
        return False

    def has_delete_permission(
        self, request: HttpRequest, obj: Model | None = None
    ) -> bool:
        """Forbid deleting objects.

        Args:
            request: The admin request.
            obj: The object being viewed, if any.

        Returns:
            Always False.
        """
        return False


class ReadOnlyAdmin(ReadOnlyMixin, admin.ModelAdmin):
    """An admin page that can list and show objects, but never change them."""


@admin.register(Station)
class StationAdmin(ReadOnlyAdmin):
    """Fuel stations: searchable by name, city or id, filterable by state."""

    list_display = [
        "name",
        "city",
        "region",
        "fuel_price",
        "currency",
        "modified",
    ]
    list_filter = ["region"]
    search_fields = ["name", "city", "external_id"]


class TripStopInline(ReadOnlyMixin, admin.TabularInline):
    """The stops of a trip, in route order, shown on the trip's page."""

    model = TripStop
    fields = [
        "stop_number",
        "station",
        "distance_from_start",
        "fuel_price",
        "fuel_bought",
        "amount_paid",
    ]
    extra = 0

    def get_queryset(self, request: HttpRequest) -> QuerySet:
        """Load each stop's station in the same query.

        Args:
            request: The admin request.

        Returns:
            The stops, with their stations.
        """
        return super().get_queryset(request).select_related("station")


@admin.register(Trip)
class TripAdmin(ReadOnlyAdmin):
    """Planned trips, newest first, each with its stops."""

    list_display = [
        "id",
        "start_query",
        "finish_query",
        "estimated_distance",
        "total_cost",
        "currency",
        "created",
    ]
    search_fields = ["start_query", "finish_query"]
    inlines = [TripStopInline]
