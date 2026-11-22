"""Start-up warm-up of the route table (wave F14; NFR-PERF-033, NFR-PERF-034; docs/10 §6).

FastAPI builds the matchable route of every endpoint under an ``include_router()`` lazily, on
the first request that walks the route list (OpenTelemetry's ``http.route`` lookup and FastAPI's
matching both do). The API's lifespan builds it at start-up instead. The checks are structural:
they count how often FastAPI builds a route context during a request, never wall-clock time.
The opt-in timing check (``SOS_PERF_REPORT=1``) prints the first-request times and asserts
nothing about them.
"""

from __future__ import annotations

import os
import socket
import time
from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.routing import _IncludedRouter
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from app.core.config import Settings
from app.core.warmup import lifespan, warm_route_table
from app.main import create_app

# Not a route: matched against every route (and looked up by OpenTelemetry), answered 404.
UNMATCHED = "/api/v1/no-such-route-warm-up-probe"


@pytest.fixture
def builds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every route context FastAPI builds from now on (the lazy work the warm-up moves)."""
    built: list[str] = []
    original = _IncludedRouter._build_effective_context

    def counting(self: _IncludedRouter, route: Any) -> Any:
        built.append(str(getattr(route, "path", route)))
        return original(self, route)

    monkeypatch.setattr(_IncludedRouter, "_build_effective_context", counting)
    return built


def _no_io(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the warm-up must not open a connection")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(Engine, "connect", refuse)


def test_NFR_PERF_033_the_route_table_is_built_at_start_up(builds: list[str]) -> None:
    app = create_app(Settings(env="ci"))
    with TestClient(app) as client:  # runs the lifespan, as uvicorn does before serving
        built_at_start = len(builds)
        # An unmatched path walks the whole table (the most a first request can need).
        res = client.get(UNMATCHED)
    assert res.status_code == 404
    # The API has hundreds of included endpoints, all built before the first request...
    assert built_at_start > 500
    # ... so the first request builds none (OpenTelemetry's lookup and the matching reuse them).
    assert builds[built_at_start:] == []


def test_NFR_PERF_033_without_the_lifespan_the_first_request_pays(builds: list[str]) -> None:
    """The control: the counter sees the lazy build when nothing warmed the table."""
    app = create_app(Settings(env="ci"))
    res = TestClient(app).get(UNMATCHED)  # no context manager: no lifespan
    assert res.status_code == 404
    assert len(builds) > 500


def test_NFR_PERF_034_the_warm_up_makes_no_network_or_database_call(
    monkeypatch: pytest.MonkeyPatch, builds: list[str]
) -> None:
    app = create_app(Settings(env="ci"))
    _no_io(monkeypatch)
    assert warm_route_table(app) > 500
    assert len(builds) > 500


def test_NFR_PERF_034_safe_without_opentelemetry(builds: list[str]) -> None:
    """An app the instrumentation never touched warms the same way (FastAPI's own cache)."""
    router = APIRouter(prefix="/things")

    @router.get("/{thing_id}")
    def read_thing(thing_id: int) -> dict[str, int]:
        return {"id": thing_id}

    app = FastAPI(lifespan=lifespan)
    app.include_router(router)
    assert not getattr(app, "_is_instrumented_by_opentelemetry", False)
    with TestClient(app) as client:
        at_start = len(builds)
        assert client.get("/things/7").json() == {"id": 7}
    assert at_start == 1
    assert len(builds) == at_start


@pytest.mark.skipif(os.environ.get("SOS_PERF_REPORT") != "1", reason="set SOS_PERF_REPORT=1")
def test_NFR_PERF_033_first_request_timing_report(capsys: pytest.CaptureFixture[str]) -> None:
    """Measures, does not judge: the first request of a fresh app, cold and warmed."""

    def first_request(warm: bool) -> tuple[float, float]:
        app = create_app(Settings(env="ci"))
        started = time.perf_counter()
        if warm:
            warm_route_table(app)
        warmed = time.perf_counter() - started
        client = TestClient(app)
        started = time.perf_counter()
        client.get(UNMATCHED)
        return warmed, time.perf_counter() - started

    _, cold = first_request(warm=False)
    warm_up, warm = first_request(warm=True)
    with capsys.disabled():
        print(  # noqa: T201 (report)
            f"\nfirst request cold {cold * 1000:.0f} ms; warm-up {warm_up * 1000:.0f} ms, "
            f"then first request {warm * 1000:.0f} ms"
        )
