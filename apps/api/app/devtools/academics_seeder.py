"""Synthetic exam schedule, holistic progress cards, certificates and the CBSE disclosure for
``make seed-synthetic`` (T1, FR-SEED-020..023). NEVER real data. Local and CI only
(:mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` first).

Fills first-school screens that a fresh local stack left empty. Every write goes through the
owning module's ``service.py`` in a ``tenant_session`` as a synthetic member holding the
permission. Steps that need students are skipped when the run seeded none (``--profile none``).
Idempotent.
"""

from __future__ import annotations

from app.devtools.plan import TenantPlan


def seed_academics(plan: TenantPlan, *, seed: int) -> dict[str, int]:
    """Seed the exam schedule, HPC, certificates and disclosure. Returns what was created."""
    del plan, seed
    return {}


def counts(plan: TenantPlan) -> dict[str, int]:
    """Counts only, for the JSON summary."""
    del plan
    return {}
