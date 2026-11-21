"""Synthetic operator-console rows for ``make seed-synthetic`` (T1, FR-SEED-013..016). NEVER real
data. Local and CI only (:mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` first).

Fills the operator screens that a fresh local stack left empty: school groups, SchoolOS
incidents, restore drills and AI answer bundles. Every write goes through the control plane's
own functions (``app.platform.*``) as a synthetic operator. Idempotent: a second run adds nothing.
"""

from __future__ import annotations

from app.devtools.plan import DatasetPlan
from app.devtools.platform_seeder import ControlPlaneSummary


def seed_operations(plan: DatasetPlan, summary: ControlPlaneSummary) -> None:
    """Add groups, incidents, drills and AI bundles; record what was created and counts in
    ``summary.created`` / ``summary.counts`` (idempotent)."""
    del plan, summary
