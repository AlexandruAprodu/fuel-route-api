"""Unit tests of the OSRM provider, without network.

The HTTP session is a fake passed to the constructor. The successful
answer is a real one, captured once from the public demo server:

    curl -A fuel-route-api/1.0 'https://router.project-osrm.org/route/v1/
    driving/-87.6298,41.8781;-118.2437,34.0522?overview=full
    &geometries=polyline6&alternatives=false&steps=false'

Chicago to Los Angeles: 3,247,708.4 m (2,018 mi), 127,295.6 s (35.4 h).
"""

import json
import logging
from pathlib import Path

import pytest
import requests

from integrations.routing.base import (
    NoRouteError,
    RoutingError,
    RoutingTimeoutError,
    get_routing_provider,
)
from integrations.routing.osrm import OSRMProvider
from integrations.types import Coordinates
from tests.fakes import SAMPLE_ROUTE, FakeRouter

FIXTURES = Path(__file__).parent.parent / "fixtures"
CHICAGO = Coordinates(41.8781, -87.6298)
LOS_ANGELES = Coordinates(34.0522, -118.2437)


class FakeResponse:
    """The part of requests.Response the provider reads."""

    def __init__(self, status_code: int, text: str) -> None:
        """Set the answer.

        Args:
            status_code: The HTTP status.
            text: The body.
        """
        self.status_code = status_code
        self.text = text

    def json(self) -> object:
        """Decode the body as JSON, as requests does.

        Returns:
            The decoded body.
        """
        return json.loads(self.text)


class FakeSession:
    """An HTTP session that answers, or fails, the same way every time."""

    def __init__(
        self,
        response: FakeResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        """Set what every request gets.

        Args:
            response: The answer.
            error: If given, raised by every request instead.
        """
        self.response = response
        self.error = error
        self.headers: dict[str, str] = {}
        self.requests: list[dict] = []

    def get(self, url: str, params: dict, timeout: float) -> FakeResponse:
        """Record the request, then answer or fail.

        Args:
            url: The URL requested.
            params: The query options.
            timeout: The timeout, in seconds.

        Returns:
            The fixed answer.

        Raises:
            Exception: The configured error, if any.
        """
        self.requests.append(
            {"url": url, "params": params, "timeout": timeout}
        )
        if self.error is not None:
            raise self.error
        return self.response


def osrm(session: FakeSession) -> OSRMProvider:
    """Build the provider on a fake session.

    Args:
        session: The fake session.

    Returns:
        The provider.
    """
    return OSRMProvider(
        base_url="https://osrm.test/",
        timeout=10,
        user_agent="fuel-route-api/1.0",
        session=session,
    )


def answering(status_code: int, payload: object) -> FakeSession:
    """Build a session that answers with a JSON payload.

    Args:
        status_code: The HTTP status.
        payload: The JSON body, as Python data.

    Returns:
        The session.
    """
    return FakeSession(FakeResponse(status_code, json.dumps(payload)))


@pytest.fixture
def chicago_la_session() -> FakeSession:
    """Give a session that answers with the saved Chicago-LA route.

    Returns:
        The session.
    """
    text = (FIXTURES / "osrm_chicago_la.json").read_text(encoding="utf-8")
    return FakeSession(FakeResponse(200, text))


def test_reads_a_real_osrm_answer(chicago_la_session):
    """Distance, duration and both ends of the saved Chicago-LA route.

    OSRM starts and ends the geometry on the road nearest to the points
    asked for; the answer's "waypoints" give those spots.
    """
    route = osrm(chicago_la_session).get_route(CHICAGO, LOS_ANGELES)

    assert route.provider == "osrm"
    assert route.distance_m == 3_247_708.4
    assert route.duration_s == 127_295.6
    assert route.points[0] == pytest.approx(Coordinates(41.8781, -87.629771))
    assert route.points[-1] == pytest.approx(
        Coordinates(34.052335, -118.243564)
    )
    assert len(route.points) > 10_000  # the full geometry


def test_sends_exactly_one_request(chicago_la_session):
    """One GET, longitude first, with the options and the timeout."""
    osrm(chicago_la_session).get_route(CHICAGO, LOS_ANGELES)

    assert chicago_la_session.requests == [
        {
            "url": "https://osrm.test/route/v1/driving/"
            "-87.6298,41.8781;-118.2437,34.0522",
            "params": {
                "overview": "full",
                "geometries": "polyline6",
                "alternatives": "false",
                "steps": "false",
            },
            "timeout": 10,
        }
    ]


def test_identifies_itself():
    """The demo server's policy asks for an identifying User-Agent."""
    session = FakeSession()

    osrm(session)

    assert session.headers["User-Agent"] == "fuel-route-api/1.0"


def test_a_timeout_is_a_routing_timeout():
    """No answer within ROUTING_TIMEOUT."""
    session = FakeSession(error=requests.Timeout("read timed out"))

    with pytest.raises(RoutingTimeoutError, match="within 10 s"):
        osrm(session).get_route(CHICAGO, LOS_ANGELES)


def test_no_connection_is_a_routing_error():
    """The server cannot be reached at all; not a timeout."""
    session = FakeSession(error=requests.ConnectionError("refused"))

    with pytest.raises(RoutingError, match="could not be reached") as error:
        osrm(session).get_route(CHICAGO, LOS_ANGELES)

    assert not isinstance(error.value, RoutingTimeoutError)


def test_no_route_is_a_no_route_error():
    """OSRM's own answer when no road connects the points (HTTP 400)."""
    session = answering(
        400, {"code": "NoRoute", "message": "Impossible route between points"}
    )

    with pytest.raises(NoRouteError, match="No drivable road"):
        osrm(session).get_route(CHICAGO, LOS_ANGELES)


def test_another_osrm_error_code_is_a_routing_error():
    """Any code but Ok and NoRoute, with OSRM's message kept."""
    session = answering(
        400, {"code": "InvalidQuery", "message": "Query string malformed"}
    )

    with pytest.raises(
        RoutingError, match="InvalidQuery. Query string malformed"
    ) as error:
        osrm(session).get_route(CHICAGO, LOS_ANGELES)

    assert not isinstance(error.value, NoRouteError)


def test_an_http_error_page_is_a_routing_error():
    """HTTP 500 with an HTML page instead of JSON."""
    session = FakeSession(FakeResponse(500, "<html>Bad Gateway</html>"))

    with pytest.raises(RoutingError, match="HTTP 500, not JSON"):
        osrm(session).get_route(CHICAGO, LOS_ANGELES)


@pytest.mark.parametrize(
    "payload",
    [
        {"routes": []},
        ["not", "an", "object"],
        {"code": "Ok", "routes": []},
        {"code": "Ok", "routes": [{"geometry": "_p~iF~ps|U"}]},
        {
            "code": "Ok",
            "routes": [{"geometry": "_p~iF", "distance": 1, "duration": 1}],
        },
    ],
    ids=[
        "no code",
        "not an object",
        "no route",
        "no distance",
        "broken geometry",
    ],
)
def test_a_malformed_answer_is_a_routing_error(payload):
    """JSON that is not a readable OSRM route."""
    with pytest.raises(RoutingError):
        osrm(answering(200, payload)).get_route(CHICAGO, LOS_ANGELES)


def test_logs_one_line_per_call(chicago_la_session, caplog):
    """How long the call took, how long the route is."""
    caplog.set_level(logging.INFO, logger="integrations.routing.osrm")

    osrm(chicago_la_session).get_route(CHICAGO, LOS_ANGELES)

    [record] = caplog.records
    assert record.levelno == logging.INFO
    assert "OSRM route in" in record.getMessage()
    assert "3247.7 km" in record.getMessage()


def test_logs_a_failure(caplog):
    """A failed call is a warning, with the reason."""
    caplog.set_level(logging.INFO, logger="integrations.routing.osrm")
    session = FakeSession(error=requests.Timeout())

    with pytest.raises(RoutingTimeoutError):
        osrm(session).get_route(CHICAGO, LOS_ANGELES)

    [record] = caplog.records
    assert record.levelno == logging.WARNING
    assert "did not answer" in record.getMessage()


def test_the_factory_builds_the_configured_provider(settings):
    """The default settings give OSRM, configured from ROUTING_*."""
    settings.ROUTING_PROVIDER = "integrations.routing.osrm.OSRMProvider"
    settings.ROUTING_BASE_URL = "https://osrm.test"
    settings.ROUTING_TIMEOUT = 3.5
    settings.ROUTING_USER_AGENT = "agent/1"

    provider = get_routing_provider()

    assert isinstance(provider, OSRMProvider)
    assert provider.base_url == "https://osrm.test"
    assert provider.timeout == 3.5
    assert provider.session.headers["User-Agent"] == "agent/1"
    assert get_routing_provider() is provider  # built once


def test_another_provider_is_one_setting_away(settings):
    """Naming another class is the only change needed."""
    settings.ROUTING_PROVIDER = "tests.fakes.FakeRouter"

    provider = get_routing_provider()

    assert isinstance(provider, FakeRouter)
    assert provider.get_route(CHICAGO, LOS_ANGELES) == SAMPLE_ROUTE


def test_the_fake_router_counts_calls_and_can_fail():
    """What #5 and #6 rely on: the calls made, and a chosen failure."""
    router = FakeRouter(error=NoRouteError("no road"))

    with pytest.raises(NoRouteError):
        router.get_route(CHICAGO, LOS_ANGELES)

    assert router.calls == [(CHICAGO, LOS_ANGELES)]
