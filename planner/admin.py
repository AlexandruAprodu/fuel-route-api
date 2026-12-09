"""Django admin pages: read-only inspection of the planner's data."""

from django.contrib import admin
from django.db.models import Model
from django.http import HttpRequest

from planner.models import Station


class ReadOnlyAdmin(admin.ModelAdmin):
    """An admin page that can list and show objects, but never change them.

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
