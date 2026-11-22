"""Start-up warm-up of the API process (wave F14; NFR-PERF-033, NFR-PERF-034; docs/10 §6).

FastAPI (0.137 and later) keeps each ``include_router()`` as one tree node and builds the
matchable route of every endpoint below it (about 990 in SchoolOS) lazily, on the first
request that walks the route list, then caches them. The OpenTelemetry route lookup
(``http.route``) and FastAPI's own matching both walk it, so the first request after every start
paid about 1.5-2 s. :func:`warm_route_table` builds that cache once, in the app's lifespan, before
uvicorn accepts connections.

It only walks in-memory route objects: no network call, no database, no settings read, and it
does not depend on OpenTelemetry being configured (it warms FastAPI's cache, which the
instrumentation merely reuses).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts


def warm_route_table(app: FastAPI) -> int:
    """Build and cache the effective route of every endpoint; returns how many there are."""
    return sum(1 for _ in iter_route_contexts(app.routes))


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """The API's lifespan: warm the route table at start-up; nothing to undo at shutdown."""
    warm_route_table(app)
    yield


__all__ = ["lifespan", "warm_route_table"]
