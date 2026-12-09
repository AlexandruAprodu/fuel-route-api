"""The trip endpoints. Thin: validate, call the planner, serialize."""

from typing import Any

from django.urls import reverse
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)
from rest_framework.generics import RetrieveAPIView
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from planner.models import Trip
from planner.serializers import (
    ErrorSerializer,
    TripCreateResponseSerializer,
    TripDetailResponseSerializer,
    TripRequestSerializer,
)
from planner.services.trip_planning import get_trip_planner
from planner.timing import Stopwatch


def _error(description: str) -> OpenApiResponse:
    """Describe an error response for the API docs.

    Args:
        description: When it happens.

    Returns:
        The error format, with that description.
    """
    return OpenApiResponse(ErrorSerializer, description=description)


class TripCreateView(APIView):
    """POST /api/v1/trips: plan the cheapest fuel stops of a trip.

    APIView, not CreateAPIView: input and output serializers differ, the
    service (not the serializer) creates the trip, and a cache hit
    returns 200.
    """

    @extend_schema(
        summary="Plan a trip",
        description=(
            "Plans the route and the cheapest fuel stops between two US "
            "places. A new plan answers 201 with a Location header; the "
            "same request again answers 200 from the cache, with no call "
            "to the routing service."
        ),
        request=TripRequestSerializer,
        responses={
            201: OpenApiResponse(
                TripCreateResponseSerializer, description="New plan."
            ),
            200: OpenApiResponse(
                TripCreateResponseSerializer,
                description="Same plan as an earlier request (cache).",
            ),
            400: _error("Invalid body or malformed JSON."),
            415: _error("The body is not JSON."),
            422: _error(
                "Unknown place, outside the US, no route, or the route "
                "cannot be fueled."
            ),
            502: _error("The routing service failed."),
            504: _error("The routing service did not answer in time."),
        },
    )
    def post(self, request: Request) -> Response:
        """Plan a trip, or give the same plan again.

        Args:
            request: The HTTP request.

        Returns:
            201 with the new plan, or 200 with the cached one.
        """
        stopwatch = Stopwatch()
        body = TripRequestSerializer(data=request.data)
        body.is_valid(raise_exception=True)

        result = get_trip_planner().plan(body.trip_request())

        data = TripCreateResponseSerializer(
            result.trip, context={"result": result, "stopwatch": stopwatch}
        ).data
        if not result.created:
            return Response(data, status=200)
        location = reverse("trip-detail", args=[result.trip.pk])
        return Response(data, status=201, headers={"Location": location})


@extend_schema_view(
    get=extend_schema(
        summary="Get a planned trip",
        description=(
            "Returns a plan made earlier, as it was planned. Not in the "
            "assignment: added so a plan can be read again by its id."
        ),
        responses={
            200: TripDetailResponseSerializer,
            404: _error("No trip with this id."),
        },
    )
)
class TripDetailView(RetrieveAPIView):
    """GET /api/v1/trips/{id}: a plan made earlier, from the database."""

    queryset = Trip.objects.with_stops()
    serializer_class = TripDetailResponseSerializer

    def retrieve(
        self, request: Request, *args: Any, **kwargs: Any
    ) -> Response:
        """Serialize the trip, timing the request for its meta.

        Args:
            request: The HTTP request.
            *args: URL arguments.
            **kwargs: URL keyword arguments: the trip's pk.

        Returns:
            200 with the plan.
        """
        stopwatch = Stopwatch()
        trip = self.get_object()
        serializer = self.get_serializer(
            trip, context={"stopwatch": stopwatch}
        )
        return Response(serializer.data)
