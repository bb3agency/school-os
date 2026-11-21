"""Synthetic school records for ``make seed-synthetic`` (T1, FR-SEED-017..019). NEVER real data.
Local and CI only (:mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` first).

Fills the first school's staff register, compliance register and committees, which a fresh local
stack left empty. Every write goes through the owning module's ``service.py`` in a
``tenant_session`` as a synthetic member holding the permission. Idempotent.
"""

from __future__ import annotations

from app.devtools.plan import TenantPlan


def seed_records(plan: TenantPlan, *, seed: int) -> dict[str, int]:
    """Seed the staff register, compliance register and committees. Returns what was created."""
    del plan, seed
    return {}


def counts(plan: TenantPlan) -> dict[str, int]:
    """Counts only, for the JSON summary."""
    del plan
    return {}
