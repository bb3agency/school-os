"""Version skew between dedicated hosts and the control plane (ADR-0015 amendment 2026-11-17;
docs/16 §12.6; FR-PLT-106..112).

A host one release newer than the control plane may send fields the control plane does not know
yet. Those fields are ignored, never a reason to drop the whole signed request: the inbound host
models (:data:`LENIENT_HOST_MODELS`) use ``extra="ignore"``, so an unknown field is discarded by
validation and never reaches storage (``platform.deployments.last_heartbeat`` and the usage rows
are written from the validated model only). The signature is still checked first, over the exact
raw bytes received, so ignoring fields weakens neither authentication nor replay protection.

:func:`ignored_field_names` lists the dotted names of what was ignored (``usage.new_metric``) for
one log line per request, names only, never values, and only names of a machine-identifier shape
(anything else is counted as ``?``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from typing import Any, Final

from pydantic import BaseModel

from app.core.logging import get_logger
from app.platform.schemas import (
    HbAudit,
    HbBackup,
    HbDb,
    HbHealth,
    HbHost,
    HbQueue,
    HbTls,
    HbUsage,
    HeartbeatIn,
)
from app.platform.whatsapp_relay_schemas import RelayPullIn

log = get_logger(__name__)

# Every model a dedicated host sends to the control plane (FR-PLT-107). Pinned by
# tests/platform/test_host_compat.py: each one ignores unknown fields; operator and school input
# models keep ``extra="forbid"``.
LENIENT_HOST_MODELS: Final[tuple[type[BaseModel], ...]] = (
    HeartbeatIn,
    HbHealth,
    HbQueue,
    HbHost,
    HbDb,
    HbBackup,
    HbTls,
    HbAudit,
    HbUsage,
    RelayPullIn,
)

_NAME_RE: Final = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_MAX_NAMES_LOGGED: Final = 10


def _walk(raw: Any, kept: Any, path: str, out: list[str]) -> None:
    if isinstance(raw, Mapping) and isinstance(kept, Mapping):
        for key, value in raw.items():
            name = str(key) if _NAME_RE.fullmatch(str(key)) else "?"
            dotted = f"{path}.{name}" if path else name
            if key not in kept:
                out.append(dotted)
            else:
                _walk(value, kept[key], dotted, out)
    elif isinstance(raw, list) and isinstance(kept, list) and len(raw) == len(kept):
        for value, kept_value in zip(raw, kept, strict=True):
            _walk(value, kept_value, f"{path}[]", out)


def ignored_field_names(body: bytes, model: BaseModel) -> list[str]:
    """The dotted names of the fields in ``body`` that validation into ``model`` ignored, in
    body order (``[]`` when none, or when the body is not a JSON object)."""
    try:
        raw = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return []
    out: list[str] = []
    _walk(raw, model.model_dump(mode="json"), "", out)
    return out


def log_ignored_fields(event: str, body: bytes, model: BaseModel, *, tenant_id: str) -> int:
    """Log the ignored field names of one accepted host request (names only; FR-PLT-108).
    Returns how many fields were ignored."""
    names = ignored_field_names(body, model)
    if names:
        shown = names[:_MAX_NAMES_LOGGED]
        more = len(names) - len(shown)
        log.info(
            event,
            tenant_id=tenant_id,
            count=len(names),
            action=",".join(shown) + (f",+{more}" if more else ""),
            outcome="ignored",
        )
    return len(names)


__all__ = ["LENIENT_HOST_MODELS", "ignored_field_names", "log_ignored_fields"]
