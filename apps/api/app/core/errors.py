"""Domain exceptions mapped centrally to RFC 9457 problem+json (09 §3).

Responses never include stack traces, SQL, or hints about other tenants' data.
"""

from __future__ import annotations

from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.crypto import KeyServiceUnavailable
from app.core.logging import get_logger
from app.core.redaction import mask_aadhaar, redact

PROBLEM_JSON = "application/problem+json"
ERROR_TYPE_BASE = "https://docs.schoolos.example/errors/"


class DomainError(Exception):
    status: int = 500
    code: str = "internal_error"
    title: str = "Something went wrong"

    # Extra RFC 9457 extension members of the problem body (ids and codes only, never personal
    # data), e.g. ``existing_document_id`` on ``duplicate_document`` (FR-DOC-012).
    extensions: dict[str, Any] | None = None

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        extensions: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail
        if code is not None:
            self.code = code
        if extensions:
            self.extensions = dict(extensions)


class BadRequest(DomainError):
    status, code, title = 400, "bad_request", "Bad request"


class Unauthenticated(DomainError):
    status, code, title = 401, "unauthenticated", "Sign in required"


class Forbidden(DomainError):
    status, code, title = 403, "forbidden", "You do not have permission to do this"


class NotFound(DomainError):
    """Also used for resources outside the caller's tenant or scope (never reveal existence)."""

    status, code, title = 404, "not_found", "Not found"


class Conflict(DomainError):
    status, code, title = 409, "conflict", "The resource changed or is in the wrong state"


class PreconditionFailed(DomainError):
    status, code, title = 412, "precondition_failed", "The resource was changed by someone else"


class ValidationFailed(DomainError):
    status, code, title = 422, "validation_error", "Validation failed"

    def __init__(self, errors: list[dict[str, str]], detail: str | None = None) -> None:
        super().__init__(detail or f"{len(errors)} field(s) need attention")
        self.errors = errors


class StepUpRequired(DomainError):
    status, code, title = 428, "step_up_required", "Please confirm it's you with MFA"


class RateLimited(DomainError):
    """429 (RFC 6585). ``retry_after_s`` becomes the ``Retry-After`` header (RFC 9110 §10.2.3)
    and the ``retry_after`` member of the problem body, so the UI can say how long to wait."""

    status, code, title = 429, "rate_limited", "Too many requests"
    retry_after_s: int | None = None

    def __init__(
        self,
        detail: str | None = None,
        *,
        code: str | None = None,
        retry_after_s: int | None = None,
    ) -> None:
        super().__init__(detail, code=code)
        if retry_after_s is not None:
            self.retry_after_s = max(1, int(retry_after_s))


class ServiceUnavailable(DomainError):
    status, code, title = 503, "service_unavailable", "Service temporarily unavailable"


# Paths whose segments may be keys (parent link tokens, certificate codes, Razorpay route values):
# their problem ``instance`` is the route template, never the raw path (R2-3I; SEC-037).
_KEYED_PREFIXES = ("/api/v1/public/", "/api/v1/webhooks/")


def _instance(request: Request) -> str:
    path = request.url.path
    if not path.startswith(_KEYED_PREFIXES):
        # The caller's own path, but never with an Aadhaar or mobile number in it (invariant 4;
        # NFR-SEC-011): the fuzz suite put one in a path segment and saw it come back.
        return redact(path)
    template = getattr(request.scope.get("route"), "path", None)
    if isinstance(template, str) and template.startswith(_KEYED_PREFIXES):
        return template
    return next(p for p in _KEYED_PREFIXES if path.startswith(p))


def problem(
    request: Request,
    *,
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {
        "type": ERROR_TYPE_BASE + code,
        "title": title,
        "status": status,
        "code": code,
        "instance": _instance(request),
        "request_id": getattr(request.state, "request_id", None),
    }
    if detail:
        body["detail"] = detail
    if extra:
        body.update(extra)
    if isinstance(body.get("errors"), list):
        # The name of a field the caller made up is the caller's text too (invariant 4).
        body["errors"] = [
            {**e, "field": mask_aadhaar(e["field"])}
            if isinstance(e, dict) and isinstance(e.get("field"), str)
            else e
            for e in body["errors"]
        ]
    return JSONResponse(body, status_code=status, media_type=PROBLEM_JSON, headers=headers)


_STANDARD_MEMBERS = frozenset(
    {"type", "title", "status", "code", "instance", "request_id", "detail", "errors"}
)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError) -> JSONResponse:
        extra: dict[str, Any] | None = (
            {"errors": exc.errors} if isinstance(exc, ValidationFailed) else None
        )
        headers: dict[str, str] | None = None
        if isinstance(exc, RateLimited) and exc.retry_after_s is not None:
            headers = {"Retry-After": str(exc.retry_after_s)}
            extra = {"retry_after": exc.retry_after_s}
        if exc.extensions:
            # The standard members (type, title, status, code, errors...) always win.
            own = {k: v for k, v in exc.extensions.items() if k not in _STANDARD_MEMBERS}
            extra = {**own, **(extra or {})}
        return problem(
            request,
            status=exc.status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            extra=extra,
            headers=headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {
                "field": ".".join(str(p) for p in err.get("loc", ())[1:]) or "body",
                "code": str(err.get("type", "invalid")),
                "message_key": f"errors.{err.get('type', 'invalid')}",
            }
            for err in exc.errors()
        ]
        # Never echo submitted values back (they may contain personal data).
        return problem(
            request,
            status=422,
            code="validation_error",
            title="Validation failed",
            detail=f"{len(errors)} field(s) need attention",
            extra={"errors": errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        return problem(request, status=exc.status_code, code=code, title=str(exc.detail))

    @app.exception_handler(KeyServiceUnavailable)
    async def _key_service(request: Request, exc: KeyServiceUnavailable) -> JSONResponse:
        # KMS is slow or refused the call (logged where it happened); nothing was changed.
        del exc
        error = ServiceUnavailable
        return problem(
            request,
            status=error.status,
            code=error.code,
            title=error.title,
            detail="SchoolOS can't read protected data right now. Try again in a minute.",
        )

    async def _database(request: Request, exc: Exception) -> JSONResponse:
        # Runs inside the middleware (Starlette's ExceptionMiddleware), so the request-context
        # middleware sees the 422 instead of answering 500 itself (D55). Anything else is
        # re-raised and stays a logged 500 (a genuine server bug must stay visible).
        response = _database_refusal(request, exc)
        if response is None:
            raise exc
        return response

    app.add_exception_handler(DBAPIError, _database)
    app.add_exception_handler(psycopg.Error, _database)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        response = _database_refusal(request, exc)
        if response is not None:
            return response
        return problem(request, status=500, code="internal_error", title="Something went wrong")


def _refusal_422(request: Request, code: str, detail: str) -> JSONResponse:
    return problem(
        request,
        status=422,
        code=code,
        title="Validation failed",
        detail=detail,
        extra={"errors": [{"field": "body", "code": code, "message_key": f"errors.{code}"}]},
    )


def _database_refusal(request: Request, exc: BaseException) -> JSONResponse | None:
    """A database refusal of a value the request supplied (and the input checks missed), as a
    422; ``None`` for anything else. A module's own translation of the same SQLSTATE (for
    example ``platform.repository.translate_db_error``) raises a ``DomainError`` before this
    runs, so it keeps precedence. The transaction has already been rolled back by the session
    scope (``core.db``), together with any audit event written in it."""
    if _is_nul_refusal(exc):
        return _refusal_422(
            request,
            "invalid_characters",
            "Remove the invisible NUL character from the text and try again.",
        )
    if _is_out_of_range(exc):
        return _refusal_422(
            request,
            "value_out_of_range",
            "A number or date is too large. Use a smaller value and try again.",
        )
    violation = _check_violation(exc)
    if violation is not None:
        # The constraint name only: never the values, the SQL or its parameters (invariant 5).
        # It is not in the response either (no schema details for the caller).
        get_logger(__name__).warning(
            "db.check_violation",
            constraint=_constraint_name(violation),
            error_code="invalid_value",
            error_type=type(violation).__name__,
        )
        return _refusal_422(
            request,
            "invalid_value",
            "One of the values isn't allowed. Check the form and try again.",
        )
    return None


# SQLSTATE 23514 check_violation.
_CHECK_VIOLATION = "23514"


def _check_violation(exc: BaseException) -> BaseException | None:
    """The driver error for a CHECK constraint refusal (SQLSTATE 23514), raised directly or
    wrapped by SQLAlchemy (``IntegrityError``); D55."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "sqlstate", None) == _CHECK_VIOLATION:
            return current
        orig = getattr(current, "orig", None)
        current = orig if isinstance(orig, BaseException) else current.__cause__
    return None


def _constraint_name(error: BaseException) -> str:
    name = getattr(getattr(error, "diag", None), "constraint_name", None)
    return name if isinstance(name, str) and name else "unknown"


# SQLSTATE 22003 numeric_value_out_of_range, 22008 datetime_field_overflow.
_OUT_OF_RANGE_STATES = frozenset({"22003", "22008"})


def _is_out_of_range(exc: BaseException) -> bool:
    """PostgreSQL's refusal of a number or date its column cannot hold (for example a computed
    invoice amount past Numeric(14, 2)), raised directly or wrapped by SQLAlchemy. The request
    asked for an impossible value, so it is a 422, not a 500 (audit 2026-10-06 R-13). The
    transaction has already been rolled back by the session scope."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if getattr(current, "sqlstate", None) in _OUT_OF_RANGE_STATES:
            return True
        orig = getattr(current, "orig", None)
        current = orig if isinstance(orig, BaseException) else current.__cause__
    return False


_NUL_MESSAGE = "cannot contain NUL"


def _is_nul_refusal(exc: BaseException) -> bool:
    """The driver's refusal of a NUL (U+0000) in text (psycopg ``DataError``), raised directly or
    wrapped by SQLAlchemy. Free text in many request models may carry one; the database is the
    last place it is refused, so it is answered as a 422, not a 500 (audit 2026-10-06 R-12)."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if type(current).__name__ == "DataError" and _NUL_MESSAGE in str(current):
            return True
        orig = getattr(current, "orig", None)
        current = orig if isinstance(orig, BaseException) else current.__cause__
    return False
