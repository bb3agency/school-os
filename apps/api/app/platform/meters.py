"""Usage meters against plan limits (ADR-0076; FR-PLT-030, FR-PLT-072; docs/16 §5.18).

Pure function, no database: one school's latest usage counts (a ``platform.usage_daily`` row,
or the ``usage`` object of ``core.current_subscription()``) measured against its plan's limits.
Used by the school's Plan and billing page on the shared tier (``tenant_api``) and by the signed
heartbeat answer's billing summary for a dedicated host (``billing.billing_summary``). Counts
only: no student, document or person ever appears here.
"""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict

# plan limit key -> usage field (the names of core.current_subscription()["usage"])
USAGE_FOR_LIMIT: dict[str, str] = {
    "students": "students_active",
    "staff_users": "staff_users",
    "documents": "documents",
    "storage_gb": "storage_bytes",
    "ai_tokens_month": "ai_tokens",
    "ai_budget_inr": "ai_cost_inr",
}

_GB = Decimal(10**9)


class UsageMeter(BaseModel):
    """One metric of the school's latest usage day against its plan limit (``None``: no limit;
    storage in GB)."""

    model_config = ConfigDict(frozen=True)
    metric: str
    used: Decimal
    limit: Decimal | None
    percent: int | None


def usage_fields(row: Mapping[Any, Any]) -> dict[str, Any]:
    """A ``platform.usage_daily`` row in the field names of ``core.current_subscription()``."""
    return {
        "usage_date": row["usage_date"],
        "staff_users": row["staff_users"],
        "students_active": row["students_active"],
        "documents": row["documents"],
        "storage_bytes": row["storage_bytes"],
        "ai_tokens": int(row["ai_input_tokens"]) + int(row["ai_output_tokens"]),
        "ai_cost_inr": row["ai_cost_inr"],
    }


def against_limits(limits: Mapping[str, Any], usage: Mapping[str, Any] | None) -> list[UsageMeter]:
    """Every metric of :data:`USAGE_FOR_LIMIT`; a missing usage row counts as 0."""
    out: list[UsageMeter] = []
    for key, field in USAGE_FOR_LIMIT.items():
        raw = (usage or {}).get(field, 0) or 0
        used = Decimal(str(raw))
        if key == "storage_gb":
            used = (used / _GB).quantize(Decimal("0.01"))
        limit = limits.get(key)
        lim = Decimal(str(limit)) if limit not in (None, "") else None
        pct = int(used * 100 / lim) if lim else None
        out.append(UsageMeter(metric=key, used=used, limit=lim, percent=pct))
    return out
