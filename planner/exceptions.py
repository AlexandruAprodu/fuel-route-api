"""Domain errors of the planner. Pure Python: no Django import.

Each error has a stable ``code`` and the HTTP status the API answers with;
the API turns them into its JSON error format (#6).
"""

from typing import Any


class PlannerError(Exception):
    """Base of the planner's domain errors.

    Attributes:
        code: Stable, machine-readable error code.
        http_status: HTTP status the API answers with.
        message: What went wrong, safe to show to API clients.
        details: Extra data about the error, e.g. the size of a gap.
    """

    code = "planner_error"
    http_status = 422

    def __init__(
        self, message: str, details: dict[str, Any] | None = None
    ) -> None:
        """Create the error.

        Args:
            message: What went wrong, safe to show to API clients.
            details: Extra data about the error; empty by default.
        """
        super().__init__(message)
        self.message = message
        self.details = details or {}


class LocationNotFoundError(PlannerError):
    """A start or finish given as text is not a known place."""

    code = "location_not_found"


class LocationOutsideCountryError(PlannerError):
    """A start or finish given as coordinates is outside the country."""

    code = "location_outside_country"


class NoRouteFoundError(PlannerError):
    """No drivable road connects the start and the finish."""

    code = "route_not_found"


class RoutingUnavailableError(PlannerError):
    """The routing service failed or answered with an error."""

    code = "routing_unavailable"
    http_status = 502


class RoutingTimeoutError(PlannerError):
    """The routing service did not answer in time."""

    code = "routing_timeout"
    http_status = 504


class InsufficientStartFuelError(PlannerError):
    """The fuel in the tank at departure does not reach the first station.

    ``details["minimum_start_fuel"]`` is the fuel needed to get there.
    """

    code = "insufficient_start_fuel"


class NoStationInRangeError(PlannerError):
    """A stretch of the route longer than the vehicle range has no station.

    ``details["gap_start"]`` and ``details["gap_end"]`` are the distances
    from the start where the stretch begins and ends.
    """

    code = "no_station_in_range"
