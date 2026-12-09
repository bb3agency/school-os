"""Incident drills, SchoolOS's CERT-In point of contact and restore drills (wave F11-E;
FR-PLT-090..109; docs/10 §9.2; docs/runbooks/drills.md; lead decisions D94, PO to confirm).

**Incident drills.** An operator opens an incident with ``is_drill: true``
(:mod:`app.platform.incidents`). It runs the same timeline, the same two-operator confirmation,
the same CERT-In clock (T0 + 6 h) and the same close gate as a real incident, but it never
reaches a school: :func:`app.platform.incidents.notices_for_school` and ``mark_notice_pulled``
skip drills (so the school-side ``app.privacy.breach_sync`` stores nothing), and the on-call clock
alerts skip them. A school of a drill is "notified" only by the operator recording the phone call
(``notified_tenant_ids``), which writes the platform row and nothing else. The flag is set when
the record is opened and frozen (DB trigger).

Each step's time is kept in ``platform.incident_drill_steps``: the incident service records the
``auto_steps`` of ``drills.yaml`` itself (:func:`record_auto_step`), once each; an operator
records the ``manual_steps`` by hand (:func:`record_manual_step`; audit
``incident.drill_step_recorded`` with the step code). :func:`drill_report` gives the timeline and,
for each target of ``drills.yaml``, the minutes from its clock (T0 or the second confirmation C)
to the step against the target.

**CERT-In point of contact.** A platform setting: the name and role of the person who files
SchoolOS's CERT-In reports (docs/08 PRV-017), no phone, e-mail or other number (CHECK). One is
current; a new designation ends the previous one (audit ``incident.cert_in_contact_designated``,
never the name). Only ``platform.incidents.contact`` (platform owners) may designate.

**Restore drills.** An operator records a drill: environment (``local``, ``staging`` or
``dedicated`` with the host label), the backup point, the simulated failure (defaults to the
restore start), the restore start and finish, every check of the ``drills.yaml`` checklist
(``pass``, ``fail`` or ``skipped``) and the result. SchoolOS computes the achieved RPO (failure -
backup point) and RTO (restore finished - failure) against the targets of ``drills.yaml``
(docs/10 §10 and §15.3), which are stored with the record. Records are append-only (audit
``restore_drill.recorded``). ``python -m app.devtools.restore_drill`` prints the figures of a local
drill in this shape.

Platform tables only; nothing here reads or writes a tenant table (ADR-0020).
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from functools import lru_cache
from importlib import resources
from typing import Annotated, Any, Final, Literal

import yaml
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.db import platform_session
from app.core.errors import Conflict, NotFound, PreconditionFailed, ValidationFailed
from app.core.ids import new_id
from app.platform import models as m
from app.platform import repository as repo
from app.platform.common import (
    Actor,
    audit_platform,
    clamp_limit,
    db_errors,
    must,
    now,
    parse_cursor,
)

CERT_IN_HOURS: Final = 6  # docs/08 PRV-017; the same clock as app.platform.incidents

Environment = Literal["local", "staging", "dedicated"]
CheckResult = Literal["pass", "fail", "skipped"]
DrillResult = Literal["passed", "failed"]
ClockName = Literal["t0", "confirmed"]
CheckCode = Annotated[
    str, StringConstraints(min_length=2, max_length=40, pattern=r"^[a-z][a-z_]{1,39}$")
]


# --- configuration ----------------------------------------------------------------------------


@lru_cache(maxsize=1)
def drills_cfg() -> dict[str, Any]:
    raw: dict[str, Any] = yaml.safe_load(
        resources.files("app.platform").joinpath("drills.yaml").read_text("utf-8")
    )
    return raw


def auto_steps() -> tuple[str, ...]:
    return tuple(drills_cfg()["incident_drill"]["auto_steps"])


def manual_steps() -> tuple[str, ...]:
    return tuple(drills_cfg()["incident_drill"]["manual_steps"])


def incident_targets() -> dict[str, dict[str, Any]]:
    targets: dict[str, dict[str, Any]] = drills_cfg()["incident_drill"]["targets"]
    return targets


def restore_checks() -> tuple[str, ...]:
    return tuple(drills_cfg()["restore_drill"]["checks"])


def restore_targets(environment: str) -> tuple[int, int]:
    t = drills_cfg()["restore_drill"]["targets"][environment]
    return int(t["rpo_minutes"]), int(t["rto_minutes"])


def _minutes(a: dt.datetime, b: dt.datetime) -> float:
    return round((b - a).total_seconds() / 60, 1)


def _not_future(value: dt.datetime, field: str) -> None:
    if value > now() + dt.timedelta(minutes=5):
        raise ValidationFailed(
            [{"field": field, "code": "date_in_future", "message_key": "errors.date_in_future"}]
        )


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


# --- incident drills --------------------------------------------------------------------------


class DrillStepIn(_In):
    """A drill step recorded by hand (one of ``manual_steps`` in ``drills.yaml``), with when it
    happened."""

    step: str = Field(min_length=2, max_length=40, pattern=r"^[a-z][a-z_]{1,39}$")
    at: AwareDatetime


class DrillStepOut(_Out):
    step: str
    at: dt.datetime
    source: Literal["auto", "operator"]
    recorded_by: uuid.UUID | None
    minutes_from_t0: float


class DrillTargetOut(_Out):
    step: str
    from_clock: ClockName = Field(description="t0 (noticed) or confirmed (second confirmation).")
    target_minutes: int
    due_at: dt.datetime | None = Field(description="None while the clock has not started.")
    achieved_minutes: float | None = Field(description="None while the step is not recorded.")
    met: bool | None = Field(description="None while the step is not recorded.")


class IncidentDrillReportOut(_Out):
    incident_id: uuid.UUID
    status: str
    severity: str
    opened_at: dt.datetime = Field(description="T0: when the drill incident was noticed.")
    confirmed_at: dt.datetime | None
    cert_in_due_at: dt.datetime = Field(description="T0 + 6 h, the CERT-In report deadline.")
    cert_in_reported_at: dt.datetime | None
    cert_in_contact_designated: bool
    steps: list[DrillStepOut]
    targets: list[DrillTargetOut]
    targets_met: int
    targets_total: int
    passed: bool = Field(description="Every target met and a CERT-In point of contact designated.")


def record_auto_step(s: Session, incident: Any, step: str, at: dt.datetime | None = None) -> None:
    """Record ``step`` of a drill incident once (the first time wins); no-op for a real incident.
    Called by :mod:`app.platform.incidents` inside its own transaction (its action is audited)."""
    if not incident["is_drill"]:
        return
    if step not in auto_steps():  # pragma: no cover - a programming error, caught by tests
        raise ValueError(f"unknown drill step {step}")
    s.execute(
        insert(m.incident_drill_steps)
        .values(
            id=new_id(),
            incident_id=incident["id"],
            step=step,
            at=at or now(),
            source="auto",
            recorded_by=None,
        )
        .on_conflict_do_nothing(index_elements=["incident_id", "step"])
    )


def _drill(s: Session, incident_id: uuid.UUID, *, for_update: bool = False) -> Any:
    row = repo.get(s, m.incidents, incident_id, for_update=for_update)
    if row is None:
        raise NotFound("Incident not found")
    if not row["is_drill"]:
        raise Conflict(
            "This is a real incident, not a drill. Drill steps and reports are for drills only.",
            code="not_a_drill",
        )
    return row


def record_manual_step(
    actor: Actor, incident_id: uuid.UUID, data: DrillStepIn
) -> IncidentDrillReportOut:
    """Record a hand-kept drill step (``manual_steps``), once (409 ``drill_step_recorded``).
    Allowed on a closed drill (a postmortem comes after the close). 422 ``unknown_step``,
    ``date_in_future`` or ``before_t0``. Audit ``incident.drill_step_recorded`` (the code)."""
    if data.step not in manual_steps():
        raise ValidationFailed(
            [{"field": "step", "code": "unknown_step", "message_key": "errors.invalid_value"}]
        )
    _not_future(data.at, "at")
    with platform_session() as s, db_errors():
        row = _drill(s, incident_id, for_update=True)
        if data.at < row["opened_at"]:
            raise ValidationFailed(
                [{"field": "at", "code": "before_t0", "message_key": "errors.invalid_value"}]
            )
        t = m.incident_drill_steps
        if repo.get_by(s, t, t.c.incident_id == incident_id, t.c.step == data.step) is not None:
            raise Conflict("This drill step is already recorded.", code="drill_step_recorded")
        repo.insert_row(
            s,
            t,
            {
                "id": new_id(),
                "incident_id": incident_id,
                "step": data.step,
                "at": data.at,
                "source": "operator",
                "recorded_by": must(actor.operator_id),
            },
        )
        audit_platform(
            s,
            actor,
            "incident.drill_step_recorded",
            "incident",
            incident_id,
            {"step": data.step, "minutes_from_t0": round(_minutes(row["opened_at"], data.at))},
        )
        return _report(s, row)


def _report(s: Session, row: Any) -> IncidentDrillReportOut:
    t0: dt.datetime = row["opened_at"]
    confirmed: dt.datetime | None = row["confirmed_at"]
    t = m.incident_drill_steps
    found = list(
        s.execute(
            select(t).where(t.c.incident_id == row["id"]).order_by(t.c.at, t.c.step)
        ).mappings()
    )
    steps = [
        DrillStepOut(
            step=r["step"],
            at=r["at"],
            source=r["source"],
            recorded_by=r["recorded_by"],
            minutes_from_t0=_minutes(t0, r["at"]),
        )
        for r in found
    ]
    at_by_step = {r["step"]: r["at"] for r in found}
    targets = []
    for step, target in incident_targets().items():
        clock: ClockName = target["from"]
        start = t0 if clock == "t0" else confirmed
        minutes = int(target["minutes"])
        at = at_by_step.get(step)
        achieved = _minutes(start, at) if at is not None and start is not None else None
        targets.append(
            DrillTargetOut(
                step=step,
                from_clock=clock,
                target_minutes=minutes,
                due_at=None if start is None else start + dt.timedelta(minutes=minutes),
                achieved_minutes=achieved,
                met=None if achieved is None else achieved <= minutes,
            )
        )
    met = sum(1 for x in targets if x.met)
    designated = _current_contact(s) is not None
    return IncidentDrillReportOut(
        incident_id=row["id"],
        status=row["status"],
        severity=row["severity"],
        opened_at=t0,
        confirmed_at=confirmed,
        cert_in_due_at=t0 + dt.timedelta(hours=CERT_IN_HOURS),
        cert_in_reported_at=row["cert_in_reported_at"],
        cert_in_contact_designated=designated,
        steps=steps,
        targets=targets,
        targets_met=met,
        targets_total=len(targets),
        passed=designated and met == len(targets),
    )


def drill_report(incident_id: uuid.UUID) -> IncidentDrillReportOut:
    """The drill's timeline and the minutes to each deadline against ``drills.yaml`` (409
    ``not_a_drill`` for a real incident)."""
    with platform_session() as s:
        return _report(s, _drill(s, incident_id))


# --- CERT-In point of contact -----------------------------------------------------------------


def _name_rule(value: str) -> str:
    text = " ".join(unicodedata.normalize("NFC", value).split())
    if any(ch.isdigit() for ch in text) or "@" in text:
        raise ValueError("Write the name and role only: no phone number, e-mail or other number.")
    return text


class CertInContactIn(_In):
    """Designate SchoolOS's CERT-In point of contact: the person's name and role only (no phone,
    e-mail or other number; reach them through the on-call list)."""

    name: str = Field(min_length=2, max_length=120)
    role_title: str = Field(min_length=2, max_length=80)

    @field_validator("name", "role_title")
    @classmethod
    def _clean(cls, value: str) -> str:
        return _name_rule(value)


class CertInContactOut(_Out):
    id: uuid.UUID
    name: str
    role_title: str
    designated_by: uuid.UUID
    designated_at: dt.datetime


class CertInContactStateOut(_Out):
    current: CertInContactOut | None = Field(description="None until an owner designates one.")
    version: int = Field(
        description="How many designations were made so far (0 before the first); sent back as "
        "If-Match when designating (FR-QA5-167)."
    )


def _current_contact(s: Session) -> Any:
    t = m.cert_in_contacts
    return repo.get_by(s, t, t.c.ended_at.is_(None))


def _contact_version(s: Session) -> int:
    """Designations are only ever added (a new one ends the previous one), so their number grows
    with every change: the state's version."""
    return int(s.execute(select(func.count()).select_from(m.cert_in_contacts)).scalar_one())


def _contact_state(s: Session, row: Any) -> CertInContactStateOut:
    return CertInContactStateOut(
        current=None if row is None else CertInContactOut.model_validate(dict(row)),
        version=_contact_version(s),
    )


def get_cert_in_contact() -> CertInContactStateOut:
    with platform_session() as s:
        return _contact_state(s, _current_contact(s))


def designate_cert_in_contact(
    actor: Actor, data: CertInContactIn, *, expected_version: int | None = None
) -> CertInContactStateOut:
    """Designate (or replace) the CERT-In point of contact. The same name and role again change
    nothing. ``expected_version``: the state the owner read (412 when another owner designated
    someone since; FR-QA5-167). Audit ``incident.cert_in_contact_designated`` (whether one was
    replaced; never the name or role)."""
    operator_id = must(actor.operator_id)
    t = m.cert_in_contacts
    with platform_session() as s, db_errors():
        current = repo.get_by(s, t, t.c.ended_at.is_(None), for_update=True)
        if expected_version is not None and _contact_version(s) != expected_version:
            raise PreconditionFailed()
        if (
            current is not None
            and current["name"] == data.name
            and current["role_title"] == data.role_title
        ):
            return _contact_state(s, current)
        at = now()
        if current is not None:
            repo.update_row(
                s, t, current["id"], {"ended_at": at, "ended_by": operator_id}, bump_version=False
            )
            s.flush()
        row = repo.insert_row(
            s,
            t,
            {
                "id": new_id(),
                "name": data.name,
                "role_title": data.role_title,
                "designated_by": operator_id,
                "designated_at": at,
            },
        )
        audit_platform(
            s,
            actor,
            "incident.cert_in_contact_designated",
            "cert_in_contact",
            row["id"],
            {"replaced": current is not None},
        )
        return _contact_state(s, row)


# --- restore drills ---------------------------------------------------------------------------


class RestoreDrillIn(_In):
    """One restore drill as run: where, the backup point restored, the simulated failure (the
    restore start when not given), when the restore started and finished, every check of the
    checklist and the result. IDs, labels and times only: no personal data."""

    environment: Environment
    host_label: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9][a-z0-9-]{1,62}$",
        description="The staging instance or dedicated host label (required for dedicated).",
    )
    backup_point_at: AwareDatetime = Field(description="The newest transaction recovered.")
    failure_at: AwareDatetime | None = Field(
        default=None, description="When the simulated failure was declared (RPO and RTO clock)."
    )
    restore_started_at: AwareDatetime
    restore_finished_at: AwareDatetime = Field(
        description="When the restored database passed its checks and served again."
    )
    checks: dict[CheckCode, CheckResult] = Field(
        max_length=20,
        description="Every check code of the drills.yaml checklist: pass, fail or skipped.",
    )
    result: DrillResult

    @model_validator(mode="after")
    def _rules(self) -> RestoreDrillIn:
        if self.environment == "dedicated" and self.host_label is None:
            raise ValueError("host_label is required for a dedicated-host drill")
        failure = self.failure_at or self.restore_started_at
        if not (
            self.backup_point_at <= failure <= self.restore_started_at <= self.restore_finished_at
        ):
            raise ValueError(
                "Times must run backup point <= failure <= restore start <= restore finish"
            )
        known = set(restore_checks())
        if set(self.checks) != known:
            raise ValueError(
                f"Record every check of the checklist, and only those: {sorted(known)}"
            )
        if self.result == "passed" and "fail" in self.checks.values():
            raise ValueError("A drill with a failed check cannot be recorded as passed")
        return self


class RestoreDrillOut(_Out):
    id: uuid.UUID
    environment: Environment
    host_label: str | None
    backup_point_at: dt.datetime
    failure_at: dt.datetime
    restore_started_at: dt.datetime
    restore_finished_at: dt.datetime
    checks: dict[str, CheckResult]
    result: DrillResult
    rpo_minutes: float = Field(description="Achieved RPO: failure - backup point.")
    rto_minutes: float = Field(description="Achieved RTO: restore finished - failure.")
    rpo_target_minutes: int
    rto_target_minutes: int
    rpo_met: bool
    rto_met: bool
    recorded_by: uuid.UUID
    created_at: dt.datetime | None


def _restore_out(row: Any) -> RestoreDrillOut:
    data = dict(row)
    data["rpo_minutes"] = _minutes(row["backup_point_at"], row["failure_at"])
    data["rto_minutes"] = _minutes(row["failure_at"], row["restore_finished_at"])
    data["rpo_met"] = data["rpo_minutes"] <= row["rpo_target_minutes"]
    data["rto_met"] = data["rto_minutes"] <= row["rto_target_minutes"]
    return RestoreDrillOut.model_validate(data)


def record_restore_drill(actor: Actor, data: RestoreDrillIn) -> RestoreDrillOut:
    """Record a restore drill (append-only) with the targets of ``drills.yaml`` for its
    environment. 422 ``date_in_future``. Audit ``restore_drill.recorded`` (environment, result,
    achieved RPO/RTO minutes and whether they met the targets; never the host label)."""
    _not_future(data.restore_finished_at, "restore_finished_at")
    rpo_target, rto_target = restore_targets(data.environment)
    with platform_session() as s, db_errors():
        row = repo.insert_row(
            s,
            m.restore_drills,
            {
                "id": new_id(),
                "environment": data.environment,
                "host_label": data.host_label,
                "backup_point_at": data.backup_point_at,
                "failure_at": data.failure_at or data.restore_started_at,
                "restore_started_at": data.restore_started_at,
                "restore_finished_at": data.restore_finished_at,
                "checks": dict(data.checks),
                "result": data.result,
                "rpo_target_minutes": rpo_target,
                "rto_target_minutes": rto_target,
                "recorded_by": must(actor.operator_id),
            },
        )
        out = _restore_out(row)
        audit_platform(
            s,
            actor,
            "restore_drill.recorded",
            "restore_drill",
            row["id"],
            {
                "environment": data.environment,
                "result": data.result,
                "rpo_minutes": round(out.rpo_minutes),
                "rto_minutes": round(out.rto_minutes),
                "rpo_met": out.rpo_met,
                "rto_met": out.rto_met,
                "checks_failed": sorted(k for k, v in data.checks.items() if v == "fail"),
            },
        )
        return out


def get_restore_drill(drill_id: uuid.UUID) -> RestoreDrillOut:
    with platform_session() as s:
        row = repo.get(s, m.restore_drills, drill_id)
        if row is None:
            raise NotFound("Restore drill not found")
        return _restore_out(row)


def list_restore_drills(
    *, limit: int = 50, cursor: str | None = None
) -> tuple[list[RestoreDrillOut], str | None]:
    """Newest first, keyset-paged on the UUIDv7 id."""
    limit = clamp_limit(limit)
    with platform_session() as s:
        rows = repo.list_rows(s, m.restore_drills, limit=limit, cursor=parse_cursor(cursor))
        items = [_restore_out(r) for r in rows[:limit]]
    return items, (str(rows[limit - 1]["id"]) if len(rows) > limit else None)


__all__ = [
    "CertInContactIn",
    "CertInContactOut",
    "CertInContactStateOut",
    "DrillStepIn",
    "DrillStepOut",
    "DrillTargetOut",
    "IncidentDrillReportOut",
    "RestoreDrillIn",
    "RestoreDrillOut",
    "auto_steps",
    "designate_cert_in_contact",
    "drill_report",
    "drills_cfg",
    "get_cert_in_contact",
    "get_restore_drill",
    "incident_targets",
    "list_restore_drills",
    "manual_steps",
    "record_auto_step",
    "record_manual_step",
    "record_restore_drill",
    "restore_checks",
    "restore_targets",
]
