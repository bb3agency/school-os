"""Synthetic operator-console rows for ``make seed-synthetic`` (T1, FR-SEED-013..016). NEVER real
data. Local and CI only (:mod:`app.devtools.seed_synthetic` checks ``SOS_ENV`` first).

Fills the operator screens that a fresh local stack left empty. Every write goes through the
control plane's own functions (``app.platform.*``) as the synthetic operator of the role that
holds the permission (:mod:`app.devtools.platform_seeder` created them), so validation and the
platform audit chain apply as for an operator:

- **School group** (FR-SEED-013): one trust per dataset, ``Synthetic Educational Trust
  (<prefix>)``, with its own billing account and the first two schools attached (only the first
  when the dataset has one school), by the billing admin (``groups.create_group``,
  ``put_group_billing_account``, ``attach_school``). A school already in another group is left
  there.
- **Incidents** (FR-SEED-014): a real P3 record noticed three days ago that was contained,
  resolved and closed with no school affected and no CERT-In report due; and a P2 **drill**
  (``is_drill``: no school ever sees it, no clock pages anyone) noticed two hours ago with the
  first school listed (categories and counts only), the first of the two confirmations given and
  status contained, plus one hand-kept drill step. The second confirmation is left open on
  purpose: the two-person rule needs operators whose role is at least 7 days old.
  The CERT-In point of contact is designated (a synthetic name and role) only when none is.
- **Restore drills** (FR-SEED-015): a passed local drill (every check passed, inside the RPO and
  RTO targets) and a failed staging drill (the row count check failed), told apart by their host
  labels ``synth-seed-passed`` and ``synth-seed-failed``.
- **AI answer bundle** (FR-SEED-016): the bundles are catalogue rows (migrations); the first
  school's subscription (monthly ``synth-standard``) takes the smallest published bundle
  (``billing.set_ai_bundle``), so the Plan and billing pages and the AI usage view have one.

Texts are fixed English sentences with no personal data; times are relative to the run.
Idempotent: groups by name, incidents by summary, restore drills by host label, the bundle when
the subscription has none, the point of contact when none is current.
"""

from __future__ import annotations

import datetime as dt
from typing import Final

from app.core.errors import Conflict, NotFound
from app.devtools.plan import DatasetPlan
from app.devtools.platform_seeder import REQUEST_ID, ControlPlaneSummary
from app.platform import billing, drills, groups, incidents
from app.platform.common import Actor, now
from app.platform.schemas import BillingAccountIn, SchoolGroupIn, SchoolGroupOut

PAGE: Final = 200
GROUP_NAME: Final = "Synthetic Educational Trust ({prefix})"
GROUP_SCHOOLS: Final = 2
CLOSED_SUMMARY: Final = (
    "Synthetic: suspected misdirected export of a summary report; checked, no school data left "
    "SchoolOS. Categories: none. People affected: 0."
)
DRILL_SUMMARY: Final = (
    "Synthetic drill: rehearsal of a lost office laptop with a cached attendance export. "
    "Categories: attendance. People affected: about 40."
)
DRILL_APPROX_PEOPLE: Final = 40
CERT_IN_CONTACT = drills.CertInContactIn(name="Synthetic Security Lead", role_title="CISO (dev)")
PASSED_LABEL: Final = "synth-seed-passed"
FAILED_LABEL: Final = "synth-seed-failed"
SYNTHETIC_LABELS: Final = (PASSED_LABEL, FAILED_LABEL)


def _actor(summary: ControlPlaneSummary, role: str) -> Actor:
    return Actor(summary.operator_ids[role], REQUEST_ID)


def _prefix(plan: DatasetPlan) -> str:
    return plan.tenants[0].code.rsplit("-", 1)[0]


# --- school group --------------------------------------------------------------------------------


def _all_groups() -> list[SchoolGroupOut]:
    out: list[SchoolGroupOut] = []
    cursor: str | None = None
    while True:
        page, cursor = groups.list_groups(limit=PAGE, cursor=cursor)
        out.extend(page)
        if cursor is None:
            return out


def _group_account(prefix: str) -> BillingAccountIn:
    return BillingAccountIn(
        legal_name=GROUP_NAME.format(prefix=prefix),
        billing_email=f"billing@group-{prefix}.example.invalid",
        address_line1="1 Synthetic Road",
        city="Vijayawada",
        district="NTR",
        postal_code="520001",
        state_code="37",
    )


def _ensure_group(plan: DatasetPlan, summary: ControlPlaneSummary) -> None:
    actor = _actor(summary, "billing_admin")
    prefix = _prefix(plan)
    name = GROUP_NAME.format(prefix=prefix)
    found = next((g for g in _all_groups() if g.name == name), None)
    if found is None:
        group_id = groups.create_group(
            actor,
            SchoolGroupIn(
                name=name,
                legal_name=name,
                kind="trust",
                notes="Synthetic group for local demos.",
            ),
        ).id
        summary.created["school_groups"] += 1
    else:
        group_id = found.id
    try:
        groups.get_group_billing_account(group_id)
    except NotFound:
        groups.put_group_billing_account(
            actor, group_id, _group_account(prefix), expected_version=None
        )
        summary.created["group_billing_accounts"] += 1
    attached = {s.tenant_id for s in groups.get_group(group_id).schools}
    for school in plan.tenants[:GROUP_SCHOOLS]:
        if school.tenant_id in attached:
            continue
        try:
            groups.attach_school(actor, group_id, school.tenant_id)
        except Conflict:
            continue  # already in another group (or leaving): leave it as it is
        summary.created["group_schools"] += 1


# --- incidents -----------------------------------------------------------------------------------


def _incidents_by_summary() -> dict[str, incidents.IncidentOut]:
    out: dict[str, incidents.IncidentOut] = {}
    cursor: str | None = None
    while True:
        page, cursor = incidents.list_incidents(limit=PAGE, cursor=cursor)
        for row in page:
            out.setdefault(row.summary, row)
        if cursor is None:
            return out


def _ensure_contact(summary: ControlPlaneSummary) -> None:
    if drills.get_cert_in_contact().current is None:
        drills.designate_cert_in_contact(_actor(summary, "platform_owner"), CERT_IN_CONTACT)
        summary.created["cert_in_contacts"] += 1


def _ensure_closed_incident(
    summary: ControlPlaneSummary, existing: incidents.IncidentOut | None
) -> None:
    actor = _actor(summary, "platform_engineer")
    if existing is None:
        detail = incidents.create_incident(
            actor,
            incidents.IncidentIn(
                opened_at=now() - dt.timedelta(days=3),
                severity="P3",
                summary=CLOSED_SUMMARY,
                cert_in_required=False,
            ),
        )
        summary.created["incidents"] += 1
        status, version, incident_id = detail.status, detail.version, detail.id
    else:
        status, version, incident_id = existing.status, existing.version, existing.id
    path = ("open", "contained", "resolved", "closed")
    if status not in path:
        return
    for step in path[path.index(status) + 1 :]:
        version = incidents.update_incident(
            actor, incident_id, incidents.IncidentPatch(status=step), expected_version=version
        ).version
        summary.created["incident_steps"] += 1


def _ensure_drill_incident(
    plan: DatasetPlan, summary: ControlPlaneSummary, existing: incidents.IncidentOut | None
) -> None:
    actor = _actor(summary, "platform_engineer")
    if existing is None:
        detail = incidents.create_incident(
            actor,
            incidents.IncidentIn(
                opened_at=now() - dt.timedelta(hours=2),
                severity="P2",
                summary=DRILL_SUMMARY,
                cert_in_required=False,
                is_drill=True,
            ),
        )
        summary.created["incidents"] += 1
    else:
        detail = incidents.get_incident(existing.id)
    if detail.status == "closed":
        return
    if not detail.schools and detail.confirmed_at is None:
        detail = incidents.add_school(
            actor,
            detail.id,
            incidents.IncidentSchoolIn(
                tenant_id=plan.tenants[0].tenant_id,
                categories=["attendance"],
                approx_people=DRILL_APPROX_PEOPLE,
            ),
        )
        summary.created["incident_schools"] += 1
    if detail.schools and detail.confirmed_by is None and detail.confirmed_at is None:
        detail = incidents.confirm(actor, detail.id)
        summary.created["incident_confirmations"] += 1
    if detail.status == "open":
        detail = incidents.update_incident(
            actor,
            detail.id,
            incidents.IncidentPatch(status="contained"),
            expected_version=detail.version,
        )
        summary.created["incident_steps"] += 1
    report = drills.drill_report(detail.id)
    if not any(s.step == "poc_contacted" for s in report.steps):
        drills.record_manual_step(
            actor,
            detail.id,
            drills.DrillStepIn(
                step="poc_contacted", at=detail.opened_at + dt.timedelta(minutes=20)
            ),
        )
        summary.created["incident_drill_steps"] += 1


def _ensure_incidents(plan: DatasetPlan, summary: ControlPlaneSummary) -> None:
    _ensure_contact(summary)
    known = _incidents_by_summary()
    _ensure_closed_incident(summary, known.get(CLOSED_SUMMARY))
    _ensure_drill_incident(plan, summary, known.get(DRILL_SUMMARY))


# --- restore drills ------------------------------------------------------------------------------


def _drill_labels() -> set[str]:
    labels: set[str] = set()
    cursor: str | None = None
    while True:
        page, cursor = drills.list_restore_drills(limit=PAGE, cursor=cursor)
        labels.update(d.host_label for d in page if d.host_label)
        if cursor is None:
            return labels


def _restore_drill(label: str) -> drills.RestoreDrillIn:
    checks: dict[str, drills.CheckResult] = dict.fromkeys(drills.restore_checks(), "pass")
    if label == PASSED_LABEL:
        finished = now() - dt.timedelta(days=7)
        started = finished - dt.timedelta(minutes=95)
        return drills.RestoreDrillIn(
            environment="local",
            host_label=label,
            backup_point_at=started - dt.timedelta(minutes=10),
            restore_started_at=started,
            restore_finished_at=finished,
            checks=checks,
            result="passed",
        )
    finished = now() - dt.timedelta(days=21)
    started = finished - dt.timedelta(minutes=180)
    checks["row_counts"] = "fail"
    checks["app_health"] = "skipped"
    return drills.RestoreDrillIn(
        environment="staging",
        host_label=label,
        backup_point_at=started - dt.timedelta(minutes=25),
        restore_started_at=started,
        restore_finished_at=finished,
        checks=checks,
        result="failed",
    )


def _ensure_restore_drills(summary: ControlPlaneSummary) -> None:
    actor = _actor(summary, "platform_engineer")
    have = _drill_labels()
    for label in SYNTHETIC_LABELS:
        if label not in have:
            drills.record_restore_drill(actor, _restore_drill(label))
            summary.created["restore_drills"] += 1


# --- AI answer bundle ----------------------------------------------------------------------------


def _ensure_ai_bundle(plan: DatasetPlan, summary: ControlPlaneSummary) -> None:
    sub_id = summary.subscription_ids.get(plan.tenants[0].tenant_id)
    bundles = billing.list_ai_bundles("published")
    if sub_id is None or not bundles:
        return
    sub = billing.get_subscription(sub_id)
    if sub.ai_bundle_id is not None or sub.status == "cancelled":
        return
    billing.set_ai_bundle(
        _actor(summary, "billing_admin"), sub_id, bundles[0].id, expected_version=sub.version
    )
    summary.created["ai_bundle_subscriptions"] += 1


# --- counts --------------------------------------------------------------------------------------


def _counts(plan: DatasetPlan, summary: ControlPlaneSummary) -> dict[str, int]:
    name = GROUP_NAME.format(prefix=_prefix(plan))
    group = next((g for g in _all_groups() if g.name == name), None)
    known = _incidents_by_summary()
    sub_id = summary.subscription_ids.get(plan.tenants[0].tenant_id)
    return {
        "school_groups": int(group is not None),
        "group_schools": len(groups.get_group(group.id).schools) if group else 0,
        "incidents": sum(1 for s in (CLOSED_SUMMARY, DRILL_SUMMARY) if s in known),
        "restore_drills": len(set(SYNTHETIC_LABELS) & _drill_labels()),
        "ai_bundle_subscriptions": int(
            sub_id is not None and billing.get_subscription(sub_id).ai_bundle_id is not None
        ),
    }


def seed_operations(plan: DatasetPlan, summary: ControlPlaneSummary) -> None:
    """Add the school group, incidents, restore drills and the first school's AI bundle; record
    what was created and counts in ``summary.created`` / ``summary.counts`` (idempotent)."""
    _ensure_group(plan, summary)
    _ensure_incidents(plan, summary)
    _ensure_restore_drills(summary)
    _ensure_ai_bundle(plan, summary)
    summary.counts.update(_counts(plan, summary))


__all__ = ["seed_operations"]
