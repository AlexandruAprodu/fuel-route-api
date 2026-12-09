"""Every API error in one format.

    {"error": {"code": "...", "message": "...", "details": {}}}

Planner errors carry their own code and status; DRF's errors (validation,
malformed JSON, not found, wrong method, wrong media type) keep their
status and are rewritten in this format. Anything else is logged and
answered with a generic 500, never with the stack trace.

Errors outside the API views (a URL that matches no route, a failure in
a middleware) reach Django's own handlers, set in config.urls to
not_found and server_error below, so they get this format too.
"""

import logging
from typing import Any

from django.http import Http404, HttpRequest, JsonResponse
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler

from planner.exceptions import PlannerError

logger = logging.getLogger(__name__)


def handle_exception(exc: Exception, context: dict[str, Any]) -> Response:
    """Turn any error raised by an API view into the error format.

    Set as REST_FRAMEWORK["EXCEPTION_HANDLER"].

    Args:
        exc: The error.
        context: DRF's context: the view and the request.

    Returns:
        The error response.
    """
    if isinstance(exc, PlannerError):
        return error_response(
            exc.http_status, exc.code, exc.message, exc.details
        )
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()

    response = exception_handler(exc, context)
    if response is None:
        logger.exception("Unexpected error in %s", context.get("view"))
        return error_response(
            500, "internal_error", "An unexpected error occurred."
        )

    if isinstance(exc, exceptions.ValidationError):
        code, message = "validation_error", "The request is not valid."
        details = response.data
    else:
        code, message, details = exc.default_code, str(exc.detail), {}
    response.data = _body(code, message, details)
    return response


def error_response(
    status: int,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> Response:
    """Build an error response.

    Args:
        status: The HTTP status.
        code: Stable, machine-readable error code.
        message: What went wrong, safe to show to clients.
        details: Extra data; empty by default.

    Returns:
        The response.
    """
    return Response(_body(code, message, details or {}), status=status)


def not_found(
    request: HttpRequest, exception: Exception | None = None
) -> JsonResponse:
    """Answer a URL that matches no route. Django's handler404.

    Args:
        request: The request.
        exception: Why nothing was found; not shown.

    Returns:
        A 404 in the error format.
    """
    return JsonResponse(_body("not_found", "Not found.", {}), status=404)


def server_error(request: HttpRequest) -> JsonResponse:
    """Answer an error raised outside the API views. Django's handler500.

    Django has already logged it.

    Args:
        request: The request.

    Returns:
        A 500 in the error format.
    """
    return JsonResponse(
        _body("internal_error", "An unexpected error occurred.", {}),
        status=500,
    )


def _body(code: str, message: str, details: Any) -> dict[str, Any]:
    """Build the error body.

    Args:
        code: Stable, machine-readable error code.
        message: What went wrong, safe to show to clients.
        details: Extra data, e.g. the invalid fields.

    Returns:
        {"error": {"code": ..., "message": ..., "details": ...}}.
    """
    return {"error": {"code": code, "message": message, "details": details}}
