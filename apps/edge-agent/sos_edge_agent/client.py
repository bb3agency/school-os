"""HTTP to SchoolOS (outbound HTTPS, signed) and to Tally (this PC only), over the standard
library (ADR-0032 §1, §3).

- :class:`UrllibTransport`: TLS verification on with the system trust store, **no redirects**
  (a signed request is never replayed to another address), timeouts, bounded response size.
- :class:`SchoolOSClient`: the agent routes of ``/api/v1/edge/tally``. Every request after
  enrolment is signed (:mod:`.signing`); answers map to typed errors the sync loop understands
  (401 credential refused, or ``clock_skew`` when the server's ``Date`` shows this PC's clock is
  off, 404 connector switched off, 409 ``agent_outdated``, 413 ``snapshot_too_large``, 429 rate
  limited, 5xx or network: try again later). Bodies are compact UTF-8 JSON and are checked
  against the server's 1 MiB limit before they are sent.
- :class:`TallyClient`: POSTs export envelopes to Tally's XML server on 127.0.0.1 and checks each
  one is an export first.
"""

from __future__ import annotations

import email.utils
import json
import logging
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Protocol
from urllib.parse import urlsplit

from sos_edge_agent import __version__
from sos_edge_agent.config import AgentConfig, check_tally_url
from sos_edge_agent.signing import new_nonce, signed_headers
from sos_edge_agent.tally_xml import assert_export_only

API_PREFIX: Final = "/api/v1/edge/tally"
MAX_RESPONSE_BYTES: Final = 8 * 1024 * 1024
MAX_REQUEST_BYTES: Final = 1024 * 1024
"""The server's ``MAX_BODY_BYTES`` (app/tally/agent_auth.py): a larger body is refused."""
TIMEOUT_S: Final = 30.0
USER_AGENT: Final = f"SchoolOS-Edge-Agent/{__version__}"
"""Sent on every request (D63): urllib's default ``Python-urllib/x.y`` is blocked by common
web-application-firewall rule sets (e.g. the AWS managed CommonRuleSet)."""

log = logging.getLogger("sos_edge_agent")


@dataclass(frozen=True, slots=True)
class HttpResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes


class Transport(Protocol):
    def request(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> HttpResponse: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


class UrllibTransport:
    """``direct=True`` (Tally on this PC): never through a proxy, whatever the environment or
    the Windows proxy setting says, so ledger names and balances never leave the PC in clear."""

    def __init__(self, *, timeout_s: float = TIMEOUT_S, direct: bool = False) -> None:
        context = ssl.create_default_context()
        handlers: list[urllib.request.BaseHandler] = [
            _NoRedirect(),
            urllib.request.HTTPSHandler(context=context),
        ]
        if direct:
            handlers.append(urllib.request.ProxyHandler({}))
        self._opener = urllib.request.build_opener(*handlers)
        self._timeout = timeout_s

    def request(
        self, method: str, url: str, headers: Mapping[str, str], body: bytes | None
    ) -> HttpResponse:
        if urlsplit(url).scheme not in ("http", "https"):
            raise TransientError("unsupported URL scheme")
        sent = {"User-Agent": USER_AGENT, **dict(headers)}
        req = urllib.request.Request(url, data=body, headers=sent, method=method)  # noqa: S310
        try:
            with self._opener.open(req, timeout=self._timeout) as res:
                data = res.read(MAX_RESPONSE_BYTES + 1)
                return HttpResponse(res.status, dict(res.headers.items()), data)
        except urllib.error.HTTPError as err:
            data = err.read(MAX_RESPONSE_BYTES + 1) if err.fp is not None else b""
            return HttpResponse(err.code, dict(err.headers.items()), data)
        except (urllib.error.URLError, TimeoutError, OSError) as err:
            raise TransientError("network error") from err


# --- errors the sync loop acts on ---------------------------------------------------------------


class AgentError(RuntimeError):
    """Base class; ``code`` is safe to log (no personal data, no secrets)."""

    code = "agent_error"


class TransientError(AgentError):
    code = "transient"


class CredentialRefused(AgentError):
    """401: the device was revoked, the key is wrong, or the clock is off by over 5 minutes."""

    code = "credential_refused"


class ClockSkew(CredentialRefused):
    """401 while this PC's clock and the server's ``Date`` differ by more than the signing
    window: set the PC's date and time (the key is probably fine)."""

    code = "clock_skew"


SKEW_LIMIT_S: Final = 300.0
"""The server's ``signing.skew_seconds`` (app/tally/config.yaml)."""


def _clock_off(res: HttpResponse, now: float) -> bool:
    raw = res.headers.get("Date") or res.headers.get("date")
    if not raw:
        return False
    try:
        server = email.utils.parsedate_to_datetime(raw).timestamp()
    except (TypeError, ValueError, IndexError):
        return False
    return abs(server - now) > SKEW_LIMIT_S


class ConnectorOff(AgentError):
    code = "connector_off"


class Outdated(AgentError):
    code = "agent_outdated"


class RateLimited(AgentError):
    code = "rate_limited"

    def __init__(self, retry_after_s: float | None = None) -> None:
        super().__init__(self.code)
        self.retry_after_s = retry_after_s


class PayloadTooLarge(AgentError):
    """The body is over the server's limit (checked before sending, or a 413): sending the same
    snapshot again cannot succeed, so the run fails and the loop waits like a refusal."""

    code = "snapshot_too_large"


class Refused(AgentError):
    """422/409 other than the above: the server refused this snapshot (code from the problem)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _problem_code(body: bytes) -> str:
    try:
        data = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return "unknown"
    if not isinstance(data, dict):
        return "unknown"
    errors = data.get("errors")
    if isinstance(errors, list) and errors and isinstance(errors[0], dict):
        return str(errors[0].get("code", data.get("code", "unknown")))[:64]
    return str(data.get("code", "unknown"))[:64]


def _raise_for(res: HttpResponse, now: float | None = None) -> None:
    if 200 <= res.status < 300:
        return
    if res.status == 401:
        if _clock_off(res, now if now is not None else time.time()):
            raise ClockSkew("clock_skew")
        raise CredentialRefused("credential_refused")
    if res.status == 404:
        raise ConnectorOff("connector_off")
    if res.status == 429:
        after = res.headers.get("Retry-After") or res.headers.get("retry-after")
        raise RateLimited(float(after) if after and after.isdigit() else None)
    code = _problem_code(res.body)
    if res.status == 409 and code == "agent_outdated":
        raise Outdated("agent_outdated")
    if res.status == 413:
        raise PayloadTooLarge("snapshot_too_large")
    if res.status in (409, 422):
        raise Refused(code)
    raise TransientError(f"http_{res.status}")


def _json(res: HttpResponse) -> dict[str, Any]:
    if len(res.body) > MAX_RESPONSE_BYTES:
        raise TransientError("response_too_large")
    try:
        data = json.loads(res.body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as err:
        raise TransientError("bad_response") from err
    if not isinstance(data, dict):
        raise TransientError("bad_response")
    return data


# --- SchoolOS -----------------------------------------------------------------------------------


class SchoolOSClient:
    def __init__(
        self,
        config: AgentConfig,
        secret: Callable[[], bytes],
        transport: Transport,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._config = config
        self._secret = secret
        self._transport = transport
        self._clock = clock

    @property
    def config(self) -> AgentConfig:
        return self._config

    def use(self, config: AgentConfig) -> None:
        """After a key rotation: sign with the new key id from now on."""
        self._config = config

    def _url(self, route: str) -> str:
        return f"{self._config.server_url}{API_PREFIX}{route}"

    def enrol(self, code: str, platform: str) -> dict[str, Any]:
        body = json.dumps(
            {"code": code, "agent_version": __version__, "platform": platform}
        ).encode()
        now = self._clock() if self._clock is not None else None
        headers = {
            "Content-Type": "application/json",
            "X-SOS-Tenant": str(self._config.tenant_id),
            "X-SOS-Timestamp": str(int(now if now is not None else time.time())),
            "X-SOS-Nonce": new_nonce(),
            "X-SOS-Agent-Version": __version__,
            "User-Agent": USER_AGENT,
        }
        res = self._transport.request("POST", self._url("/enrol"), headers, body)
        _raise_for(res, now)
        return _json(res)

    def signed(
        self, method: str, route: str, payload: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        cfg = self._config
        if cfg.device_id is None or cfg.key_id is None:
            raise CredentialRefused("not_enrolled")
        body = (
            b""
            if payload is None
            else json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        if len(body) > MAX_REQUEST_BYTES:
            # Counts only: the body holds ledger names.
            extra = {"code": PayloadTooLarge.code, "count": len(body)}
            log.warning("tally.request.too_large", extra=extra)
            raise PayloadTooLarge(PayloadTooLarge.code)
        headers = signed_headers(
            secret=self._secret(),
            tenant_id=cfg.tenant_id,
            device_id=cfg.device_id,
            key_id=cfg.key_id,
            method=method,
            path=API_PREFIX + route,
            body=body,
            agent_version=__version__,
            now=self._clock() if self._clock is not None else None,
        )
        if payload is not None:
            headers["Content-Type"] = "application/json"
        headers["User-Agent"] = USER_AGENT
        res = self._transport.request(method, self._url(route), headers, body or None)
        _raise_for(res, self._clock() if self._clock is not None else None)
        return _json(res)

    def get_config(self) -> dict[str, Any]:
        return self.signed("GET", "/config")

    def put_catalog(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self.signed("PUT", "/catalog", payload)

    def post_sync(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        return self.signed("POST", "/syncs", payload)

    def rotate_key(self) -> dict[str, Any]:
        return self.signed("POST", "/key-rotation")

    def get_release(self) -> dict[str, Any]:
        """The release SchoolOS offers (a signed envelope or null) and whether this PC installs
        automatically (ADR-0079). The agent verifies the envelope itself."""
        return self.signed("GET", "/release")


# --- Tally ----------------------------------------------------------------------------------------


class TallyClient:
    """Tally's XML server on this PC (``tally_url`` is checked to be local)."""

    def __init__(self, tally_url: str, transport: Transport) -> None:
        self._url = check_tally_url(tally_url)
        self._transport = transport

    def export(self, envelope: bytes) -> bytes:
        assert_export_only(envelope)
        headers = {"Content-Type": "text/xml; charset=utf-8", "User-Agent": USER_AGENT}
        try:
            res = self._transport.request("POST", self._url, headers, envelope)
        except TransientError as err:
            raise TallyUnavailable("tally_unreachable") from err
        if res.status != 200:
            raise TallyUnavailable(f"tally_http_{res.status}")
        if len(res.body) > MAX_RESPONSE_BYTES:
            raise TallyUnavailable("tally_response_too_large")
        return res.body


class TallyUnavailable(AgentError):
    """Tally is not running, its XML server is off, or the company is not open."""

    code = "tally_unavailable"


__all__ = [
    "API_PREFIX",
    "USER_AGENT",
    "AgentError",
    "ClockSkew",
    "ConnectorOff",
    "CredentialRefused",
    "HttpResponse",
    "Outdated",
    "PayloadTooLarge",
    "RateLimited",
    "Refused",
    "SchoolOSClient",
    "TallyClient",
    "TallyUnavailable",
    "TransientError",
    "Transport",
    "UrllibTransport",
]
