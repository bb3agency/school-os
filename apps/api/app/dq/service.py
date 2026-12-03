"""Data-quality public API: runs, findings workflow, catalog and summary (US-501, US-502;
FR-DQ-001..006, FR-DQ-020; NFR-PERF-005).

Other modules call only these functions.

- **Runs.** :func:`request_run` (``POST /dq/runs``) checks small scopes inside the request and
  queues bigger ones for the worker (outbox ``dq.run.requested`` -> ``dq.execute_run`` on queue
  ``dq``; the requester gets the ``dq.run.completed`` notification). :func:`run_checks` is the
  synchronous core. Runs started by events (:func:`run_for_event`) re-check the students a write
  touched: ``student.values.changed``, ``import.committed``/``import.reverted``,
  ``extraction.confirmed`` and ``change_request.approved`` (outbox -> ``dq.run_incremental``).
  Every run is audited (``dq.run.completed``) with counts only.
- **Findings** are idempotent per fingerprint and reopen when a resolved conflict returns
  (:mod:`app.dq.engine`). Stored and returned values are masked; the current C2 value is added
  for display, C3 values never (they are revealed on the student record, with its own audit).
- **Scope (SEC-015).** A holder of a scoped grant (class teacher) sees only findings of students
  in their sections this year; anything else, including other schools' ids, is 404.
- **Workflow (FR-DQ-020).** Resolve needs a note or a change request; waive needs
  ``dq.findings.waive`` (route) and a reason, and step-up MFA for blockers (428). Both audited.
  A **blocker** is resolved by hand only by a ``dq.findings.waive`` holder with step-up, the same
  as waiving it (403 ``blocker_needs_waive``, 428; audit DL-06, FR-CERT-002): otherwise a clerk
  could note it away and print the mismatched record. The change request that corrects it closes
  it on approval (below) without that.
- **Change requests** are linked through outbox events (payload
  ``{change_request_id, student_id, attribute_key}``): ``submitted`` links the student's
  unresolved findings of that attribute, ``approved`` re-checks the student and resolves the
  findings the correction removed with resolution ``change_request``, ``rejected`` unlinks.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Final

from sqlalchemy import RowMapping
from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.authz.http import Page, decode_cursor, encode_cursor
from app.changes import service as changes
from app.core import purge as purging
from app.core.config import get_settings
from app.core.db import tenant_session
from app.core.errors import (
    Conflict,
    Forbidden,
    NotFound,
    PreconditionFailed,
    StepUpRequired,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.languages import telugu_text
from app.core.logging import get_context, get_logger
from app.core.pdf import PrintDocument
from app.core.records import RecordTable
from app.core.redaction import contains_full_aadhaar
from app.dq import board_marks, engine, readiness
from app.dq import followup_repository as followup_repo
from app.dq import repository as repo
from app.dq.board_marks_schemas import BoardMarksProfileOut, BoardMarksSectionOut
from app.dq.explanations import Language, load_explanations
from app.dq.masking import FULL_MASK
from app.dq.matching import classify as _classify_names
from app.dq.models import ACTIVE_STATUSES
from app.dq.profiles import load_engine_config, load_profiles, profile_board, superseded_keys
from app.dq.rules import Severity, load_rules
from app.dq.schemas import (
    Bilingual,
    BoardFieldOut,
    BulkFindingsOut,
    BulkResolveIn,
    BulkWaiveIn,
    FindingFilters,
    FindingOut,
    FindingValue,
    ProfileOut,
    ResolveIn,
    RuleCount,
    RuleOut,
    RunCreate,
    RunOut,
    SeverityPolicyOut,
    StudentRef,
    SummaryOut,
    WaiveIn,
)
from app.dq.subjects import subject_report
from app.identity.principal import STEP_UP_MAX_AGE
from app.notifications import service as notifications
from app.ops import service as ops
from app.students import service as students
from app.tenancy import service as tenancy

log = get_logger(__name__)

READ: Final = "dq.findings.read"
RESOLVE: Final = "dq.findings.resolve"
WAIVE: Final = "dq.findings.waive"
STUDENT_READ: Final = "student.read_basic"

RUN_REQUESTED_EVENT: Final = "dq.run.requested"
EXECUTE_TASK: Final = "dq.execute_run"
INCREMENTAL_TASK: Final = "dq.run_incremental"
LINK_TASK: Final = "dq.link_change_request"
UNLINK_TASK: Final = "dq.unlink_change_request"
INCREMENTAL_EVENTS: Final = (
    "student.values.changed",
    "import.committed",
    "import.reverted",
    "extraction.confirmed",
    "change_request.approved",
)
for _event in INCREMENTAL_EVENTS:
    ops.register_outbox_route(_event, INCREMENTAL_TASK)
ops.register_outbox_route("change_request.submitted", LINK_TASK)
# A request that closes without being applied releases its findings.
for _closed in ("change_request.rejected", "change_request.cancelled", "change_request.expired"):
    ops.register_outbox_route(_closed, UNLINK_TASK)
ops.register_outbox_route(RUN_REQUESTED_EVENT, EXECUTE_TASK)

MAX_OFFSET: Final = 100_000
AADHAAR_ERROR: Final = {
    "code": "aadhaar_full_number_rejected",
    "message_key": "errors.aadhaar_last4_only",
}


# --- plumbing -------------------------------------------------------------------------------------


def _audit(
    session: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: uuid.UUID,
    summary: Mapping[str, Any],
    system: bool = False,
    actor_id: uuid.UUID | None = None,
) -> None:
    request_id = get_context().get("request_id")
    audit.record(
        session,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        summary=summary,
        actor_type="system" if system else "user",
        actor_id=actor_id,
        request_id=request_id if isinstance(request_id, str) else None,
    )


def _reach(session: Session, ctx: UserContext) -> frozenset[uuid.UUID] | None:
    """Students whose findings the caller may see (``None`` = the whole school)."""
    if (
        ctx.has(READ)
        and ctx.has(STUDENT_READ)
        and ctx.scope_for(READ).school_wide
        and ctx.scope_for(STUDENT_READ).school_wide
    ):
        return None
    if not ctx.has(READ):
        return frozenset()
    # Both grants' scopes apply (SEC-015): a school-wide read_basic from one role must not
    # widen a scoped dq.findings.read from another.
    return frozenset(students.list_students_in_scope(session, ctx, permissions=(READ,)))


def _require_action_scope(
    session: Session, ctx: UserContext, permission: str, row: RowMapping
) -> None:
    """Resolve and waive reach a finding through their OWN scope too (custom roles may grant
    them narrower than ``dq.findings.read``): 403 ``out_of_scope`` for a finding the caller
    may read but not act on."""
    if not ctx.has(permission) or ctx.scope_for(permission).school_wide:
        return  # the route checks the permission; other callers (change requests) as before
    reach = frozenset(students.list_students_in_scope(session, ctx, permissions=(permission,)))
    if row["student_id"] not in reach:
        raise Forbidden(
            "This finding is about a student outside your classes. Ask someone who looks "
            "after that class.",
            code="out_of_scope",
        )


def _visible(reach: frozenset[uuid.UUID] | None, student_id: uuid.UUID | None) -> bool:
    return student_id is not None and (reach is None or student_id in reach)


def _reject_aadhaar(field: str, value: str | None) -> None:
    if value and contains_full_aadhaar(value):
        raise ValidationFailed(
            [{"field": field, **AADHAAR_ERROR}],
            detail="Aadhaar numbers are never stored. Remove the number and try again.",
        )


# --- rendering ------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Labels:
    attributes: Mapping[str, tuple[str, str]]
    sensitive: frozenset[str]

    @classmethod
    def load(cls, session: Session) -> _Labels:
        catalog = students.attribute_catalog(session)
        return cls(
            attributes={a.key: (a.label_en, a.label_te) for a in catalog},
            sensitive=frozenset(a.key for a in catalog if a.classification == "C3"),
        )


def _param_text(
    name: str, value: Any, language: Language, labels: _Labels, related_visible: bool
) -> str:
    text = str(value)
    if name == "profile":
        profile = load_profiles().get(text)
        return profile.label(language.value) if profile is not None else text
    if name == "field":
        pair = labels.attributes.get(text)
        return (pair[1] if language is Language.TE else pair[0]) if pair else text
    if name == "issue":
        issue = load_engine_config().format_issues.get(text)
        return issue.text(language.value) if issue is not None else text
    if name == "student" and not related_visible:
        return FULL_MASK
    # DQ-031 (ADR-0040): the record to correct and the kinds of difference, as codes.
    readiness_text = {"source": readiness.source_text, "diff": readiness.kinds_text}.get(name)
    if readiness_text is not None:
        return readiness_text(text, readiness.load_readiness_config(), language.value)
    return text


def _shown(code: str, en: str, te: str) -> Bilingual:
    """An explanation as shown: the Telugu text is empty while Telugu is hidden (ADR-0036).
    Matching and the rules themselves never read it."""
    return Bilingual(code=code, en=en, te=telugu_text(te) or "")


def _explanation(
    code: str, params: Mapping[str, Any], labels: _Labels, related_visible: bool
) -> Bilingual:
    catalog = load_explanations()
    texts = {
        lang: catalog.render(
            code,
            lang,
            **{k: _param_text(k, v, lang, labels, related_visible) for k, v in params.items()},
        )
        for lang in Language
    }
    return _shown(code, texts[Language.EN], texts[Language.TE])


def _bilingual(code: str) -> Bilingual:
    text = load_explanations().get(code)
    return _shown(code, text.en, text.te)


@dataclass(frozen=True, slots=True)
class _Display:
    """Current C2 values, student names and admission numbers for one page of findings."""

    values: Mapping[uuid.UUID, str | None]
    names: Mapping[uuid.UUID, tuple[str | None, str | None]]
    classes: Mapping[uuid.UUID, tuple[str, str | None]]


def _display(session: Session, rows: Sequence[RowMapping], labels: _Labels) -> _Display:
    student_ids = {r["student_id"] for r in rows}
    keys = {
        v["attribute_key"]
        for r in rows
        for v in (r["details"] or {}).get("values", [])
        if v.get("attribute_key") not in labels.sensitive
    }
    current: dict[uuid.UUID, str | None] = {}
    if keys:
        by_student = students.source_values(session, list(student_ids), keys)
        for per_key in by_student.values():
            for per_source in per_key.values():
                for sv in per_source.values():
                    current[sv.value_id] = sv.value
    canon = students.canonical_values(session, list(student_ids), ["full_name", "admission_no"])
    names = {
        sid: (
            per["full_name"].value if "full_name" in per else None,
            per["admission_no"].value if "admission_no" in per else None,
        )
        for sid, per in canon.items()
    }
    return _Display(
        values=current, names=names, classes=students.class_labels(session, list(student_ids))
    )


def _uuid_or_none(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


def _finding_out(
    row: RowMapping, labels: _Labels, display: _Display, reach: frozenset[uuid.UUID] | None
) -> FindingOut:
    details = dict(row["details"] or {})
    raw_values = details.pop("values", [])
    match = details.get("match")
    related = row["related_student_id"]
    # DQ-021 names another student without pairing (ADR-0037): same masking as DQ-008.
    named = related or _uuid_or_none(details.get("other_student_id"))
    related_visible = named is None or _visible(reach, named)
    if not related_visible:
        # Outside the reader's reach the other record is not identified at all, not even by id.
        related = None
        details.pop("other_student_id", None)
    values = []
    for v in raw_values:
        value_id = uuid.UUID(str(v["value_id"]))
        sensitive = v["attribute_key"] in labels.sensitive
        values.append(
            FindingValue(
                attribute_key=v["attribute_key"],
                source=v["source"],
                value_id=value_id,
                masked=v.get("masked"),
                value=None if sensitive else display.values.get(value_id),
                sensitive=sensitive,
            )
        )
    name, admission_no = display.names.get(row["student_id"], (None, None))
    class_section, _roll = display.classes.get(row["student_id"], (None, None))
    return FindingOut(
        id=row["id"],
        student=StudentRef(
            id=row["student_id"],
            display_name=name,
            admission_no=admission_no,
            class_section=class_section,
        ),
        related_student_id=related,
        rule_id=row["rule_id"],
        rule_version=row["rule_version"],
        profile_key=row["profile_key"],
        attribute_key=row["attribute_key"],
        sources=list(row["sources"] or []),
        match_class=row["match_class"],
        severity=row["severity"],
        blocker=row["severity"] == Severity.BLOCKER.value,
        status=row["status"],
        explanation=_explanation(
            row["explanation_code"], row["explanation_params"] or {}, labels, related_visible
        ),
        match_explanation=(
            _bilingual(str(match["explanation_code"]))
            if isinstance(match, dict) and match.get("explanation_code")
            else None
        ),
        routes=[_bilingual(code) for code in row["route_codes"]],
        values=values,
        details=details,
        resolution=row["resolution"],
        resolution_note=row["resolution_note"],
        change_request_id=row["change_request_id"],
        resolved_by=row["resolved_by"],
        resolved_at=row["resolved_at"],
        waived_by=row["waived_by"],
        waived_at=row["waived_at"],
        waived_reason=row["waived_reason"],
        reopened_count=row["reopened_count"],
        first_seen_at=row["first_seen_at"],
        last_seen_at=row["last_seen_at"],
        first_seen_run_id=row["first_seen_run_id"],
        last_seen_run_id=row["last_seen_run_id"],
        version=row["version"],
    )


def _render(
    session: Session, rows: Sequence[RowMapping], reach: frozenset[uuid.UUID] | None
) -> list[FindingOut]:
    if not rows:
        return []
    labels = _Labels.load(session)
    display = _display(session, rows, labels)
    return [_finding_out(r, labels, display, reach) for r in rows]


def _run_out(row: RowMapping) -> RunOut:
    return RunOut(
        id=row["id"],
        trigger=row["trigger"],
        event_type=row["event_type"],
        status=row["status"],
        profile_key=row["profile_key"],
        scope=dict(row["scope"] or {}),
        stats=dict(row["stats"]) if row["stats"] is not None else None,
        created_at=row["created_at"],
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        error_code=row["error_code"],
    )


# --- runs -----------------------------------------------------------------------------------------


def _check_profile(profile_key: str | None) -> None:
    if profile_key is not None and profile_key not in load_profiles():
        raise ValidationFailed(
            [
                {
                    "field": "profile_key",
                    "code": "unknown_profile",
                    "message_key": "errors.dq.unknown_profile",
                }
            ]
        )


def _not_found(field: str) -> ValidationFailed:
    return ValidationFailed(
        [{"field": field, "code": "not_found", "message_key": "errors.not_found"}]
    )


def _check_structure(
    session: Session, ctx: UserContext, scope: engine.Scope, *, also: Sequence[str] = ()
) -> None:
    """Unknown (or other schools') sections and classes are a 422, like any bad reference.

    So are existing ones outside the caller's scope (audit 2026-10-04 AA-18): the answer must
    not show whether an id exists. A section is in reach when both ``dq.findings.read`` and
    ``student.read_basic`` reach it (school-wide, the section, or its class); a class when both
    reach the class or one of its sections (SEC-015)."""
    grants = [ctx.scope_for(READ), ctx.scope_for(STUDENT_READ), *(ctx.scope_for(p) for p in also)]
    scoped = [g for g in grants if not g.school_wide]
    own_classes: dict[uuid.UUID, uuid.UUID] = {}
    if scoped:
        for section_id in {s for g in scoped for s in g.section_ids}:
            try:
                own_classes[section_id] = tenancy.get_section(session, section_id).class_id
            except NotFound:  # pragma: no cover - a scope names a section of this school
                continue
    for i, section_id in enumerate(scope.section_ids or ()):
        try:
            section = tenancy.get_section(session, section_id)
        except NotFound:
            raise _not_found(f"scope.section_ids.{i}") from None
        if not all(section_id in g.section_ids or section.class_id in g.class_ids for g in scoped):
            raise _not_found(f"scope.section_ids.{i}")
    for i, class_id in enumerate(scope.class_ids or ()):
        try:
            tenancy.get_class(session, class_id)
        except NotFound:
            raise _not_found(f"scope.class_ids.{i}") from None
        if not all(
            class_id in g.class_ids or any(own_classes.get(s) == class_id for s in g.section_ids)
            for g in scoped
        ):
            raise _not_found(f"scope.class_ids.{i}")


def _scope_of(data: RunCreate) -> engine.Scope:
    s = data.scope
    return engine.Scope(
        section_ids=tuple(s.section_ids) if s.section_ids else None,
        class_ids=tuple(s.class_ids) if s.class_ids else None,
        student_ids=tuple(s.student_ids) if s.student_ids else None,
        batch_id=s.batch_id,
    )


def _complete(
    session: Session,
    run: RowMapping,
    stats: engine.RunStats,
    profiles: Sequence[str],
    *,
    system: bool,
) -> RowMapping:
    at = repo.now(session)
    row = repo.update_run(
        session,
        run["id"],
        {"status": "completed", "finished_at": at, "stats": stats.as_json(profiles)},
    )
    _audit(
        session,
        action="dq.run.completed",
        resource_type="dq_run",
        resource_id=run["id"],
        summary={
            "trigger": run["trigger"],
            "event_type": run["event_type"],
            "profile_key": run["profile_key"],
            "students": stats.students,
            "new": stats.new,
            "reopened": stats.reopened,
            "cleared": stats.cleared,
            "needs_confirmation": stats.needs_confirmation,
            "blockers": stats.blockers,
            "warnings": stats.warnings,
        },
        system=system,
        actor_id=None if system else run["started_by"],
    )
    log.info(
        "dq.run.completed",
        resource_type="dq_run",
        resource_id=run["id"],
        count=stats.students,
        duration_ms=stats.duration_ms,
    )
    return row


def run_checks(
    session: Session,
    ctx: UserContext,
    *,
    section_ids: Collection[uuid.UUID] | None = None,
    class_ids: Collection[uuid.UUID] | None = None,
    student_ids: Collection[uuid.UUID] | None = None,
    batch_id: uuid.UUID | None = None,
    profile_key: str | None = None,
) -> RunOut:
    """Check the scope now, in the caller's transaction (manual run); returns the finished run.

    The scope is limited to the students ``ctx`` may read. Audit: ``dq.run.completed``.
    """
    _check_profile(profile_key)
    scope = engine.Scope(
        section_ids=tuple(section_ids) if section_ids else None,
        class_ids=tuple(class_ids) if class_ids else None,
        student_ids=tuple(student_ids) if student_ids else None,
        batch_id=batch_id,
    )
    ids = engine.resolve_students(session, ctx, scope)
    return _run_now(session, ctx, scope, ids, profile_key)


def _run_now(
    session: Session,
    ctx: UserContext,
    scope: engine.Scope,
    ids: Sequence[uuid.UUID],
    profile_key: str | None,
) -> RunOut:
    at = repo.now(session)
    run = repo.insert_run(
        session,
        id=new_id(),
        tenant_id=ctx.tenant_id,
        trigger="manual",
        scope=scope.as_json(),
        profile_key=profile_key,
        status="running",
        started_by=ctx.user_id,
        requested_by_membership=ctx.membership_id,
        started_at=at,
    )
    profiles = [profile_key] if profile_key else []
    stats = engine.execute(session, run_id=run["id"], student_ids=ids, profile_keys=profiles)
    return _run_out(_complete(session, run, stats, profiles, system=False))


def request_run(
    session: Session, ctx: UserContext, data: RunCreate, *, also: Sequence[str] = ()
) -> RunOut:
    """``POST /dq/runs``: run now when the scope has at most ``sync_max_students`` students,
    else queue it for the worker (status ``queued``; the requester is notified when done).
    ``also``: the route's own permission when it is not ``dq.findings.read`` (a readiness run:
    ``dq.readiness.manage``); its scope limits the run too (SEC-044)."""
    _check_profile(data.profile_key)
    scope = _scope_of(data)
    _check_structure(session, ctx, scope, also=also)
    ids = engine.resolve_students(session, ctx, scope, also=also)
    if len(ids) <= load_engine_config().sync_max_students:
        return _run_now(session, ctx, scope, ids, data.profile_key)
    # The worker runs with a whole-school context: freeze a scoped caller's reach now.
    school_wide = _reach(session, ctx) is None and all(ctx.scope_for(p).school_wide for p in also)
    effective = scope if school_wide else engine.Scope(student_ids=tuple(ids))
    run = repo.insert_run(
        session,
        id=new_id(),
        tenant_id=ctx.tenant_id,
        trigger="manual",
        scope=effective.as_json(),
        profile_key=data.profile_key,
        status="queued",
        started_by=ctx.user_id,
        requested_by_membership=ctx.membership_id,
    )
    ops.enqueue_event(session, RUN_REQUESTED_EVENT, {"run_id": run["id"]})
    log.info("dq.run.queued", resource_type="dq_run", resource_id=run["id"], count=len(ids))
    return _run_out(run)


def get_run(session: Session, ctx: UserContext, run_id: uuid.UUID) -> RunOut:
    """A run; scoped callers see only their own runs (else 404)."""
    row = repo.get_run(session, run_id)
    if row is None:
        raise NotFound("Check run not found")
    if _reach(session, ctx) is not None and row["requested_by_membership"] != ctx.membership_id:
        raise NotFound("Check run not found")
    return _run_out(row)


def _worker_session(tenant_id: uuid.UUID) -> Any:
    return tenant_session(
        tenant_id, statement_timeout_ms=get_settings().worker_statement_timeout_ms
    )


def execute_queued_run(tenant_id: uuid.UUID, run_id: uuid.UUID) -> str:
    """Worker: run a queued manual run and notify the requester (idempotent: a finished run is
    left alone). Returns the final status."""
    try:
        with _worker_session(tenant_id) as session:
            run = repo.get_run(session, run_id, lock=True)
            if run is None:
                return "missing"
            if run["status"] not in ("queued", "running"):
                return str(run["status"])
            run = repo.update_run(
                session, run_id, {"status": "running", "started_at": repo.now(session)}
            )
            ctx = engine.system_context(tenant_id)
            ids = engine.resolve_students(session, ctx, engine.Scope.from_json(run["scope"]))
            profiles = [run["profile_key"]] if run["profile_key"] else []
            stats = engine.execute(session, run_id=run_id, student_ids=ids, profile_keys=profiles)
            done = _complete(session, run, stats, profiles, system=False)
            if run["requested_by_membership"] is not None:
                notifications.notify(
                    session,
                    tenant_id=tenant_id,
                    recipients=[run["requested_by_membership"]],
                    template_key="dq.run.completed",
                    params={
                        "run_id": run_id,
                        "blockers": stats.blockers,
                        "warnings": stats.warnings,
                    },
                    resource_id=run_id,
                    dedupe_key=f"dq.run:{run_id}",
                )
            return str(done["status"])
    except Exception as exc:
        with _worker_session(tenant_id) as session:
            if repo.get_run(session, run_id) is not None:
                repo.update_run(
                    session,
                    run_id,
                    {
                        "status": "failed",
                        "finished_at": repo.now(session),
                        "error_code": type(exc).__name__[:100],
                    },
                )
        log.error(
            "dq.run.failed",
            resource_type="dq_run",
            resource_id=run_id,
            error_type=type(exc).__name__,
        )
        raise


def _uuid(value: object) -> uuid.UUID:
    return uuid.UUID(str(value))


@dataclass(frozen=True, slots=True)
class _EventScope:
    event_type: str
    scope: engine.Scope
    change_request: engine.ChangeRequestLink | None = None


def _event_scope(payload: Mapping[str, Any]) -> _EventScope:
    """Which students an outbox event touched (payload shapes of CONTRACT §9)."""
    if "change_request_id" in payload:
        student = _uuid(payload["student_id"])
        attribute = payload.get("attribute_key")
        link = engine.ChangeRequestLink(
            change_request_id=_uuid(payload["change_request_id"]),
            student_id=student,
            attribute_key=str(attribute) if attribute else None,
        )
        return _EventScope("change_request.approved", engine.Scope(student_ids=(student,)), link)
    if "student_ids" in payload:
        ids = tuple(_uuid(s) for s in payload["student_ids"])
        return _EventScope("student.values.changed", engine.Scope(student_ids=ids))
    if "item_id" in payload and payload.get("student_id"):
        student = _uuid(payload["student_id"])
        return _EventScope("extraction.confirmed", engine.Scope(student_ids=(student,)))
    if "batch_id" in payload:
        return _EventScope("import.batch", engine.Scope(batch_id=_uuid(payload["batch_id"])))
    raise ValueError("unrecognised data-quality event payload")


def run_for_event(tenant_id: uuid.UUID, payload: Mapping[str, Any]) -> RunOut | None:
    """Worker: incremental run for the students an event touched (system actor, whole-school
    reach). Profiles with unresolved findings for those students are re-checked too, so a
    corrected value clears its profile finding. ``None`` when no student is affected."""
    target = _event_scope(payload)
    with _worker_session(tenant_id) as session:
        ctx = engine.system_context(tenant_id)
        ids = engine.resolve_students(session, ctx, target.scope)
        if not ids:
            return None
        link = target.change_request
        if link is not None:
            repo.link_change_request(
                session,
                student_id=link.student_id,
                attribute_key=link.attribute_key,
                change_request_id=link.change_request_id,
            )
        profiles = repo.profiles_in_use(session, ids)
        run = repo.insert_run(
            session,
            id=new_id(),
            tenant_id=tenant_id,
            trigger="event",
            event_type=target.event_type,
            scope=engine.Scope(student_ids=tuple(ids)).as_json(),
            status="running",
            started_at=repo.now(session),
        )
        stats = engine.execute(
            session, run_id=run["id"], student_ids=ids, profile_keys=profiles, change_request=link
        )
        return _run_out(_complete(session, run, stats, profiles, system=True))


def link_change_request(tenant_id: uuid.UUID, payload: Mapping[str, Any]) -> int:
    """Worker (``change_request.submitted``): link the student's unresolved findings of the
    attribute to the request. Audit: ``dq.findings.linked`` (ids and counts)."""
    cr, student = _uuid(payload["change_request_id"]), _uuid(payload["student_id"])
    attribute = payload.get("attribute_key")
    with tenant_session(tenant_id) as session:
        ids = repo.link_change_request(
            session,
            student_id=student,
            attribute_key=str(attribute) if attribute else None,
            change_request_id=cr,
        )
        if ids:
            _audit(
                session,
                action="dq.findings.linked",
                resource_type="change_request",
                resource_id=cr,
                summary={"student_id": student, "count": len(ids), "finding_ids": ids[:50]},
                system=True,
            )
        return len(ids)


def unlink_change_request(tenant_id: uuid.UUID, payload: Mapping[str, Any]) -> int:
    """Worker (``change_request.rejected``/``cancelled``/``expired``): unresolved findings
    forget the request."""
    cr = _uuid(payload["change_request_id"])
    with tenant_session(tenant_id) as session:
        ids = repo.unlink_change_request(session, cr)
        if ids:
            _audit(
                session,
                action="dq.findings.unlinked",
                resource_type="change_request",
                resource_id=cr,
                summary={"count": len(ids), "finding_ids": ids[:50]},
                system=True,
            )
        return len(ids)


# --- findings: read -------------------------------------------------------------------------------


def _offset(cursor: str | None) -> int:
    decoded = decode_cursor(cursor)
    if decoded is None:
        return 0
    offset = decoded.get("o")
    if not isinstance(offset, int) or isinstance(offset, bool) or not 0 <= offset <= MAX_OFFSET:
        raise ValidationFailed(
            [{"field": "cursor", "code": "invalid", "message_key": "errors.invalid_cursor"}]
        )
    return offset


def _student_filter(
    session: Session,
    ctx: UserContext,
    reach: frozenset[uuid.UUID] | None,
    *,
    section_ids: Collection[uuid.UUID] | None,
    student_id: uuid.UUID | None,
) -> frozenset[uuid.UUID] | None:
    ids = reach
    if section_ids:
        in_sections = frozenset(
            students.list_students_in_scope(session, ctx, section_ids=list(section_ids))
        )
        ids = in_sections if ids is None else ids & in_sections
    if student_id is not None:
        ids = frozenset({student_id}) if ids is None else ids & {student_id}
    return ids


def list_findings(
    session: Session,
    ctx: UserContext,
    filters: FindingFilters,
    *,
    limit: int = 50,
    cursor: str | None = None,
) -> Page[FindingOut]:
    """Findings, most severe first (US-501 AC1). ``status`` defaults to the unresolved ones
    (``open``, ``reopened``); ``profile_key`` keeps the base rules plus that profile's."""
    offset = _offset(cursor)
    _check_profile(filters.profile_key)
    reach = _reach(session, ctx)
    ids = _student_filter(
        session,
        ctx,
        reach,
        section_ids=[filters.section_id] if filters.section_id else None,
        student_id=filters.student_id,
    )
    if ids is not None and not ids:
        return Page[FindingOut](data=[], next_cursor=None)
    rows = repo.list_findings(
        session,
        repo.FindingFilter(
            student_ids=ids,
            statuses=filters.status or ACTIVE_STATUSES,
            severities=filters.severity,
            rule_ids=filters.rule_id,
            profile_key=filters.profile_key,
            attribute_key=filters.attribute_key,
            match_classes=filters.match_class,
        ),
        offset=offset,
        limit=limit + 1,
        by_student=filters.order == "student",
    )
    more = len(rows) > limit
    return Page[FindingOut](
        data=_render(session, rows[:limit], reach),
        next_cursor=encode_cursor({"o": offset + limit}) if more else None,
    )


def _visible_finding(
    session: Session, ctx: UserContext, finding_id: uuid.UUID, *, lock: bool = False
) -> tuple[RowMapping, frozenset[uuid.UUID] | None]:
    row = repo.get_finding(session, finding_id, lock=lock)
    reach = _reach(session, ctx)
    if row is None or not _visible(reach, row["student_id"]):
        raise NotFound("Finding not found")
    return row, reach


def get_finding(session: Session, ctx: UserContext, finding_id: uuid.UUID) -> FindingOut:
    row, reach = _visible_finding(session, ctx, finding_id)
    return _render(session, [row], reach)[0]


def findings_for_student(
    session: Session, ctx: UserContext, student_id: uuid.UUID
) -> list[FindingOut]:
    """Every finding of one student, most severe first (student record, change requests);
    404 outside the caller's scope."""
    reach = _reach(session, ctx)
    if not _visible(reach, student_id):
        raise NotFound("Student not found")
    rows = repo.list_findings(
        session, repo.FindingFilter(student_ids=[student_id]), offset=0, limit=1000
    )
    return _render(session, rows, reach)


def findings_for_students(
    session: Session,
    ctx: UserContext,
    student_ids: Collection[uuid.UUID],
    *,
    profile_key: str | None = None,
    limit: int = 20_000,
) -> list[FindingOut]:
    """Unresolved findings (``open``, ``reopened``) of ``student_ids``, most severe first, for
    pre-check exports (US-501 AC4). ``profile_key`` keeps the base rules plus that profile's.
    Students outside the caller's reach are silently left out (the caller asked for a list, not
    for one object); at most ``limit`` findings are returned."""
    _check_profile(profile_key)
    reach = _reach(session, ctx)
    wanted = frozenset(student_ids)
    ids = wanted if reach is None else wanted & reach
    if not ids:
        return []
    rows = repo.list_findings(
        session,
        repo.FindingFilter(student_ids=ids, statuses=ACTIVE_STATUSES, profile_key=profile_key),
        offset=0,
        limit=max(1, min(limit, 100_000)),
    )
    return _render(session, rows, reach)


# --- findings: workflow ---------------------------------------------------------------------------


def _open_for_change(row: RowMapping, expected_version: int | None) -> None:
    if row["status"] not in ACTIVE_STATUSES:
        raise Conflict(
            "This finding is already resolved or waived. Reload the list.",
            code="finding_not_open",
        )
    if expected_version is not None and row["version"] != expected_version:
        raise PreconditionFailed("The finding was changed by someone else. Reload and try again.")


def _check_change_request(
    session: Session,
    change_request_id: uuid.UUID,
    students_of_finding: Collection[object],
    attribute_key: str | None,
) -> None:
    """A finding is resolved only by an APPROVED request of this school about one of its
    students and, for a finding about one field, about that field (audit 2026-10-06: a
    pending request may still be rejected, so it corrects nothing yet)."""
    link = changes.request_link(session, change_request_id)
    if link is None:
        code, detail = "not_found", "No change request with this id. Check the id and try again."
    elif link.student_id not in students_of_finding:
        code, detail = (
            "other_student",
            "This change request is about another student. Choose a request for this student.",
        )
    elif attribute_key is not None and link.attribute_key != attribute_key:
        code, detail = (
            "other_attribute",
            "This change request corrects another field. Choose a request for this field.",
        )
    elif link.status != "approved":
        code, detail = (
            "not_approved",
            "This change request is not approved yet. Resolve the finding once it is approved.",
        )
    else:
        return
    raise ValidationFailed(
        [{"field": "change_request_id", "code": code, "message_key": f"errors.{code}"}],
        detail=detail,
    )


def resolve_finding(
    session: Session,
    ctx: UserContext,
    finding_id: uuid.UUID,
    data: ResolveIn,
    *,
    expected_version: int | None = None,
) -> FindingOut:
    """Resolve with a note and/or a change request (US-502 AC1, FR-DQ-020). Permission
    ``dq.findings.resolve``; a **blocker** also needs ``dq.findings.waive`` (403
    ``blocker_needs_waive``) and step-up MFA (428), like waiving it (DL-06, FR-CERT-002). A
    re-run reopens it if the conflict is still there (AC2). Audit: ``dq.finding.resolved``."""
    _reject_aadhaar("note", data.note)
    row, reach = _visible_finding(session, ctx, finding_id, lock=True)
    _require_action_scope(session, ctx, RESOLVE, row)
    _open_for_change(row, expected_version)
    blocker = row["severity"] == Severity.BLOCKER.value
    if blocker:
        _require_blocker_clearance(ctx)
    if data.change_request_id is not None:
        _check_change_request(
            session,
            data.change_request_id,
            (row["student_id"], row["related_student_id"]),
            row["attribute_key"],
        )
    note = data.note.strip() if data.note else None
    updated = repo.update_finding(
        session,
        finding_id,
        {
            "status": "resolved",
            "resolution": "change_request" if data.change_request_id else "note",
            "resolution_note": note,
            "change_request_id": data.change_request_id or row["change_request_id"],
            "resolved_by": ctx.user_id,
            "resolved_at": repo.now(session),
        },
        expected_version=row["version"],
    )
    if updated is None:  # pragma: no cover - the row is locked
        raise PreconditionFailed("The finding was changed by someone else. Reload and try again.")
    _audit(
        session,
        action="dq.finding.resolved",
        resource_type="dq_finding",
        resource_id=finding_id,
        summary={
            "student_id": row["student_id"],
            "rule_id": row["rule_id"],
            "severity": row["severity"],
            "resolution": updated["resolution"],
            "change_request_id": data.change_request_id,
            "has_note": note is not None,
            "step_up": blocker,
        },
    )
    return _render(session, [updated], reach)[0]


def _require_blocker_clearance(ctx: UserContext) -> None:
    """DL-06: only a ``dq.findings.waive`` holder with a fresh MFA sign-in clears a blocker by
    hand. The waive grant must reach the school (it is ``school_step_up`` in roles.yaml)."""
    if not ctx.has(WAIVE) or not ctx.scope_for(WAIVE).school_wide:
        raise Forbidden(
            "Only someone who may waive findings can resolve a blocker, after signing in again. "
            "Ask the office admin or the principal, or correct the record with a change request.",
            code="blocker_needs_waive",
        )
    _require_step_up(ctx)


def resolve_with_change_request(
    session: Session, ctx: UserContext, finding_id: uuid.UUID, change_request_id: uuid.UUID
) -> FindingOut:
    """Resolve a finding by linking the change request that corrects it (``app.changes``)."""
    return resolve_finding(session, ctx, finding_id, ResolveIn(change_request_id=change_request_id))


def _require_step_up(ctx: UserContext) -> None:
    """SEC-005: MFA-backed sign-in within 5 minutes (428 ``step_up_required``)."""
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def waive_finding(
    session: Session,
    ctx: UserContext,
    finding_id: uuid.UUID,
    data: WaiveIn,
    *,
    expected_version: int | None = None,
) -> FindingOut:
    """Accept a finding with a reason (US-502 AC1, FR-DQ-020). Permission
    ``dq.findings.waive``; blockers also need step-up MFA (428). The waiver covers this exact
    conflict: a re-run with different values reopens it. Audit: ``dq.finding.waived``."""
    _reject_aadhaar("reason", data.reason)
    row, reach = _visible_finding(session, ctx, finding_id, lock=True)
    _require_action_scope(session, ctx, WAIVE, row)
    _open_for_change(row, expected_version)
    if row["severity"] == Severity.BLOCKER.value:
        _require_step_up(ctx)
    updated = repo.update_finding(
        session,
        finding_id,
        {
            "status": "waived",
            "waived_by": ctx.user_id,
            "waived_at": repo.now(session),
            "waived_reason": data.reason.strip(),
        },
        expected_version=row["version"],
    )
    if updated is None:  # pragma: no cover - the row is locked
        raise PreconditionFailed("The finding was changed by someone else. Reload and try again.")
    _audit(
        session,
        action="dq.finding.waived",
        resource_type="dq_finding",
        resource_id=finding_id,
        summary={
            "student_id": row["student_id"],
            "rule_id": row["rule_id"],
            "severity": row["severity"],
            "step_up": row["severity"] == Severity.BLOCKER.value,
        },
    )
    return _render(session, [updated], reach)[0]


# --- findings: many at once (FR-FIT-065) ----------------------------------------------------------


def _bulk_rows(
    session: Session, ctx: UserContext, permission: str, data: BulkWaiveIn | BulkResolveIn
) -> tuple[list[RowMapping], int]:
    """The findings a bulk action may change, locked, and how many are skipped because someone
    changed or closed them meanwhile. One finding outside the caller's reach: 404 for all. A
    blocker: 422, each needs its own look (lead decision D114)."""
    versions = {item.id: item.version for item in data.items}
    rows = repo.lock_findings(session, versions)
    reach = _reach(session, ctx)
    if len(rows) != len(versions) or not all(_visible(reach, r["student_id"]) for r in rows):
        raise NotFound("Finding not found")
    for row in rows:
        _require_action_scope(session, ctx, permission, row)
    if any(r["severity"] == Severity.BLOCKER.value for r in rows):
        raise ValidationFailed(
            [{"field": "items", "code": "blocker", "message_key": "errors.dq.bulk_blocker"}],
            detail="Blockers are decided one at a time: open each one.",
        )
    fresh = [
        r for r in rows if r["status"] in ACTIVE_STATUSES and r["version"] == versions[r["id"]]
    ]
    return fresh, len(rows) - len(fresh)


def _bulk_update(
    session: Session,
    rows: Sequence[RowMapping],
    values: Mapping[str, Any],
    *,
    action: str,
    summary: Mapping[str, Any],
) -> None:
    for row in rows:
        if repo.update_finding(session, row["id"], values, expected_version=row["version"]) is None:
            raise PreconditionFailed(  # pragma: no cover - the rows are locked
                "The finding was changed by someone else. Reload and try again."
            )
        _audit(
            session,
            action=action,
            resource_type="dq_finding",
            resource_id=row["id"],
            summary={
                "student_id": row["student_id"],
                "rule_id": row["rule_id"],
                "severity": row["severity"],
                "together": len(rows),
                **summary,
            },
        )


def waive_findings(session: Session, ctx: UserContext, data: BulkWaiveIn) -> BulkFindingsOut:
    """Accept several findings with one reason (US-502, FR-FIT-065), e.g. every child whose
    Aadhaar leaves out the surname. Permission ``dq.findings.waive``; each finding keeps its own
    waiver and its own audit event ``dq.finding.waived``."""
    _reject_aadhaar("reason", data.reason)
    rows, skipped = _bulk_rows(session, ctx, WAIVE, data)
    _bulk_update(
        session,
        rows,
        {
            "status": "waived",
            "waived_by": ctx.user_id,
            "waived_at": repo.now(session),
            "waived_reason": data.reason.strip(),
        },
        action="dq.finding.waived",
        summary={"step_up": False},
    )
    log.info("dq.findings.waived_together", count=len(rows))
    return BulkFindingsOut(done=len(rows), skipped=skipped)


def resolve_findings(session: Session, ctx: UserContext, data: BulkResolveIn) -> BulkFindingsOut:
    """Resolve several findings with one note (FR-FIT-065). Permission ``dq.findings.resolve``; a
    conflict that is still there comes back at the next check, like a single resolve."""
    _reject_aadhaar("note", data.note)
    rows, skipped = _bulk_rows(session, ctx, RESOLVE, data)
    _bulk_update(
        session,
        rows,
        {
            "status": "resolved",
            "resolution": "note",
            "resolution_note": data.note.strip(),
            "resolved_by": ctx.user_id,
            "resolved_at": repo.now(session),
        },
        action="dq.finding.resolved",
        summary={"resolution": "note", "has_note": True, "step_up": False},
    )
    log.info("dq.findings.resolved_together", count=len(rows))
    return BulkFindingsOut(done=len(rows), skipped=skipped)


# --- catalog and summary --------------------------------------------------------------------------


def rules_catalog() -> list[RuleOut]:
    """DQ-001..DQ-012 with EN/TE explanation templates and correction routes (FR-DQ-001)."""
    catalog = load_explanations()
    out = []
    for rule in load_rules().values():
        text = catalog.summary(rule.explanation_key)
        policy = rule.severity
        out.append(
            RuleOut(
                id=rule.id,
                version=rule.version,
                check=rule.check.value,
                scope=rule.scope.value,
                attribute_keys=list(rule.attribute_keys),
                sources=list(rule.sources),
                requires_profile=rule.requires_profile,
                severity=SeverityPolicyOut(
                    mode=policy.mode,
                    level=policy.level.value if policy.level else None,
                    floor=policy.floor.value if policy.floor else None,
                    cap=policy.cap.value if policy.cap else None,
                ),
                explanation=_shown(rule.explanation_key, text.en, text.te),
                routes=[_bilingual(code) for code in rule.routes],
            )
        )
    return out


def board_students(
    session: Session, profile_key: str, student_ids: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
    """``student_ids`` without those whose current class the school mapped to another board
    than the profile's (FR-TEN-021, audit 2026-10-17 L-10), in the given order. Portal
    profiles, schools without a class map and students without a current class keep
    everyone. ``student_ids`` must come from the caller's own scoped reads."""
    profile = load_profiles().get(profile_key)
    board = profile_board(profile) if profile is not None else None
    if board is None:
        return list(student_ids)
    _, class_boards = tenancy.school_boards(session)
    others = {code for code, b in class_boards.items() if b != board}
    if not others:
        return list(student_ids)
    placements = students.current_placements(session, student_ids)
    class_of = {s.id: s.class_id for s in tenancy.list_sections(session)}
    codes = {c.id: c.code for c in tenancy.list_classes(session)}

    def code(sid: uuid.UUID) -> str | None:
        section = placements.get(sid)
        klass = class_of.get(section) if section is not None else None
        return codes.get(klass) if klass is not None else None

    return [sid for sid in student_ids if code(sid) not in others]


def profiles_catalog() -> list[ProfileOut]:
    """Every packaged profile (any board), e.g. to validate a stored profile key."""
    profiles = load_profiles()
    older = superseded_keys(profiles)
    # A superseded profile written before boards were recorded (cisce-registration-2026) takes
    # its board from the profile that replaces it; its file stays as it was.
    successor_board = {p.supersedes: p.board for p in profiles.values() if p.supersedes}
    return [
        ProfileOut(
            key=p.key,
            version=p.version,
            label_en=p.label_en,
            label_te=telugu_text(p.label_te) or "",  # empty while Telugu is hidden (ADR-0036)
            required_fields=list(p.required_fields),
            needs_apaar=p.needs_apaar,
            board=p.board or successor_board.get(p.key),
            classes=list(p.classes),
            applies_to_classes=list(p.classes),
            verified=p.verified,
            source=list(p.source),
            supersedes=p.supersedes,
            superseded=p.key in older,
            parent_verification_slip=p.parent_verification_slip,
            board_fields=[BoardFieldOut.model_validate(f.model_dump()) for f in p.board_fields],
            readiness=p.readiness is not None,
        )
        for p in profiles.values()
    ]


def profile_shown(profile: ProfileOut, boards: Collection[str]) -> bool:
    """FR-TEN-020: portal profiles (no board) always; board profiles for the school's boards;
    every profile while the school has declared no board."""
    return profile.board is None or not boards or profile.board in boards


def school_profiles(session: Session, *, include_all: bool = False) -> list[ProfileOut]:
    """The profiles for this school's boards (FR-TEN-020), each with the classes that follow
    its board here (FR-TEN-021). ``include_all`` lists other boards' profiles too."""
    boards, class_boards = tenancy.school_boards(session)
    out: list[ProfileOut] = []
    for profile in profiles_catalog():
        if not include_all and not profile_shown(profile, boards):
            continue
        board = profile.board
        applies = [c for c in profile.classes if class_boards.get(c, board) == board]
        out.append(profile.model_copy(update={"applies_to_classes": applies}))
    return out


def summary(
    session: Session,
    ctx: UserContext,
    *,
    profile_key: str | None = None,
    section_ids: Iterable[uuid.UUID] | None = None,
) -> SummaryOut:
    """Unresolved findings counted by severity and rule; blockers apart from warnings
    (US-501 AC2). Limited to the caller's scope and, if given, to sections."""
    _check_profile(profile_key)
    reach = _reach(session, ctx)
    sections = list(section_ids or [])
    ids = _student_filter(session, ctx, reach, section_ids=sections or None, student_id=None)
    last = repo.last_manual_run(session, profile_key)
    if ids is not None and not ids:
        rows: list[RowMapping] = []
        with_blockers = 0
    else:
        flt = repo.FindingFilter(student_ids=ids, statuses=ACTIVE_STATUSES, profile_key=profile_key)
        rows = repo.count_findings(session, flt)
        with_blockers = repo.students_with_severity(session, flt, Severity.BLOCKER.value)
    by_severity = {s.value: 0 for s in Severity}
    for r in rows:
        by_severity[r["severity"]] += int(r["n"])
    blockers = by_severity[Severity.BLOCKER.value]
    return SummaryOut(
        profile_key=profile_key,
        blockers=blockers,
        warnings=sum(by_severity.values()) - blockers,
        students_with_blockers=with_blockers,
        by_severity=by_severity,
        by_rule=[
            RuleCount(rule_id=r["rule_id"], severity=r["severity"], count=int(r["n"])) for r in rows
        ],
        last_run=(
            _run_out(last)
            if last is not None
            and (reach is None or last["requested_by_membership"] == ctx.membership_id)
            else None
        ),
    )


@dataclass(frozen=True, slots=True)
class BlockerRef:
    """An open blocker finding (IDs and codes only)."""

    finding_id: uuid.UUID
    rule_id: str
    attribute_key: str | None


def open_blockers(
    session: Session, student_id: uuid.UUID, attribute_keys: Collection[str]
) -> list[BlockerRef]:
    """Open or reopened **blocker** findings of base rules (no export profile) on one student
    that concern ``attribute_keys`` or the student as a whole (no attribute), for
    ``app.certificates`` (FR-CERT-002: a certificate is issued only from a checked record).

    No permission check (like :func:`app.changes.service.request_student`): the caller holds
    its own permission on the student and must not learn more than that a blocker exists and
    where (IDs and codes). Findings are not filtered by the caller's ``dq.findings.read``, so a
    clerk without it is still stopped."""
    keys = frozenset(attribute_keys)
    rows = repo.list_findings(
        session,
        repo.FindingFilter(
            student_ids=[student_id], statuses=ACTIVE_STATUSES, severities=("blocker",)
        ),
        offset=0,
        limit=1000,
    )
    return [
        BlockerRef(finding_id=r["id"], rule_id=r["rule_id"], attribute_key=r["attribute_key"])
        for r in rows
        if r["profile_key"] is None and (r["attribute_key"] is None or r["attribute_key"] in keys)
    ]


# --- parent verification slips as PDF (FR-DQ-047; printed by app.exports) ----------------------
# app.dq.readiness_service imports this module, so it is imported where it is used.

READINESS_READ: Final = "dq.readiness.read"


def readiness_slip_students(
    session: Session,
    ctx: UserContext,
    profile_key: str,
    *,
    student_id: uuid.UUID | None = None,
    section_id: uuid.UUID | None = None,
    include_ready: bool = True,
) -> tuple[int, list[uuid.UUID]]:
    """The readiness profile's version and the students a print of parent verification slips
    covers (one student or one section, as ``GET /dq/readiness/{key}/slips``; 404 outside the
    caller's ``dq.readiness.read`` reach). For ``app.exports``, which freezes and audits them."""
    from app.dq import readiness_service  # noqa: PLC0415 - imports this module

    return readiness_service.slip_students(
        session,
        ctx,
        profile_key,
        student_id=student_id,
        section_id=section_id,
        include_ready=include_ready,
    )


def readiness_slips_document(
    session: Session,
    ctx: UserContext,
    profile_key: str,
    student_ids: Sequence[uuid.UUID],
    *,
    include_sensitive: bool,
) -> tuple[PrintDocument, int]:
    """Worker: the parent verification slips page of ``student_ids`` to print to PDF (the
    students the caller still reaches), and the number of slips. For ``app.exports``."""
    from app.dq import readiness_service  # noqa: PLC0415 - imports this module

    return readiness_service.slips_document(
        session, ctx, profile_key, student_ids, include_sensitive=include_sensitive
    )


def export_records(session: Session) -> list[RecordTable]:
    """Worker only: every data-quality run and finding of the current school for its full data
    export (``app.admin``; the caller checked ``tenant.export_all`` and audits the export).
    Findings carry the masked values the engine stored (FR-DQ-006), never C3 values."""
    return [*repo.export_record_tables(session), *followup_repo.export_record_tables(session)]


def name_match_class(a: str | None, b: str | None) -> str:
    """The docs/02 §6 match class of two names (``EXACT`` .. ``DIFFERENT``, ``MISSING``) with
    the packaged policy and variant dictionary (ADR-0061: admission enquiry duplicate warnings,
    FR-ENQ-013). Pure; never raises."""
    return str(_classify_names(a, b).match_class)


__all__ = [
    "EXECUTE_TASK",
    "INCREMENTAL_EVENTS",
    "INCREMENTAL_TASK",
    "LINK_TASK",
    "READ",
    "READINESS_READ",
    "RESOLVE",
    "RUN_REQUESTED_EVENT",
    "UNLINK_TASK",
    "WAIVE",
    "BlockerRef",
    "BoardWindow",
    "CalendarReview",
    "CheckProgress",
    "ClosingWindow",
    "ReadinessClassCounts",
    "ReadinessForAsk",
    "ReadinessTotals",
    "board_marks_profile",
    "board_marks_section",
    "board_windows",
    "calendar_review",
    "check_progress",
    "execute_queued_run",
    "export_records",
    "findings_for_student",
    "findings_for_students",
    "get_finding",
    "get_run",
    "link_change_request",
    "list_findings",
    "name_match_class",
    "open_blockers",
    "profiles_catalog",
    "purge_tenant_data",
    "readiness_for_ask",
    "readiness_slip_students",
    "readiness_slips_document",
    "readiness_totals",
    "request_run",
    "resolve_finding",
    "resolve_with_change_request",
    "rules_catalog",
    "run_checks",
    "run_for_event",
    "subject_report",
    "summary",
    "tenant_data_counts",
    "unlink_change_request",
    "waive_finding",
    "windows_closing",
]


# --- offboarding purge (FR-PLT-005, ADR-0029) ------------------------------------------------
# Data-quality findings and runs, and the portal calendar (confirmed dates, reminders).
# Registered with app.tenancy at import; the offboarding job counts them as sos_app and deletes
# them as sos_purger (children before parents) inside the school's tenant_session.
_PURGE = purging.PurgeTables(
    # R3-1D portal calendar (ops; migration 0067): reminders reference ops.tasks, so dq is
    # purged before circulars (app/tenancy/offboarding.yaml).
    deleted=(
        # FO-01/FO-03 (0091_udise_followup): the follow-up log and the UDISE+ to-do ticks.
        "sis.dq_followups",
        "sis.udise_movement_marks",
        "ops.portal_reminders",
        "ops.portal_calendar_dates",
        # FO-02 (0092_udise_corrections): lines reference their request.
        "sis.udise_correction_lines",
        "sis.udise_correction_requests",
        # FT-10 (0118_board_marks): exam per board marks component (references sis.exams, so
        # dq is purged before academics; app/tenancy/offboarding.yaml).
        "sis.dq_board_mark_sources",
        "sis.dq_findings",
        "sis.dq_runs",
    ),
)


def tenant_data_counts(session: Session) -> dict[str, int]:
    """Rows of the current school in this module's tables (offboarding inventory)."""
    return _PURGE.count(session)


def purge_tenant_data(session: Session) -> dict[str, int]:
    """Delete the current school's rows of this module (offboarding only: the database allows it
    only as ``sos_purger`` for a school in ``offboarding``)."""
    return _PURGE.delete(session)


# --- weekly management brief (FA-05; FR-BRF-003, FR-BRF-006) --------------------------------


@dataclass(frozen=True, slots=True)
class ReadinessTotals:
    """School-level readiness of one profile (counts only)."""

    profile_key: str
    label_en: str
    students: int
    ready: int
    needs_parent: int
    needs_school: int
    blocked: int


@dataclass(frozen=True, slots=True)
class ClosingWindow:
    """A portal window of the school's calendar that closes soon (no student data)."""

    event_key: str
    portal: str
    label_en: str
    closes_on: dt.date
    days_left: int
    confirmed: bool


def readiness_totals(session: Session, ctx: UserContext, *, limit: int) -> list[ReadinessTotals]:
    """Readiness totals of the school's readiness profiles (at most ``limit``), in ``ctx``'s
    reach: the same counts as ``GET /dq/readiness/{profile_key}`` (FR-BRF-003)."""
    from app.dq import readiness_service  # noqa: PLC0415 - imports this module

    out: list[ReadinessTotals] = []
    for profile in [p for p in school_profiles(session) if p.readiness][:limit]:
        totals = readiness_service.summary(session, ctx, profile.key).totals
        out.append(
            ReadinessTotals(
                profile_key=profile.key,
                label_en=profile.label_en,
                students=totals.students,
                ready=totals.ready,
                needs_parent=totals.needs_parent,
                needs_school=totals.needs_school,
                blocked=totals.blocked,
            )
        )
    return out


# --- "Ask the school" readiness summary (FA-04; FR-KB-066..069) -----------------------------


@dataclass(frozen=True, slots=True)
class ReadinessClassCounts:
    """Readiness of one class of a profile, summed over the sections the caller reaches
    (``class_id`` ``None``: every class the caller reaches)."""

    class_id: uuid.UUID | None
    label_en: str
    students: int
    ready: int
    needs_parent: int
    needs_school: int
    blocked: int


@dataclass(frozen=True, slots=True)
class ReadinessForAsk:
    """One readiness profile for "Ask the school": totals and per class counts (counts only)."""

    profile_key: str
    label_en: str
    totals: ReadinessClassCounts
    classes: tuple[ReadinessClassCounts, ...]


def readiness_for_ask(
    session: Session, ctx: UserContext, *, profile_key: str | None, limit: int
) -> list[ReadinessForAsk]:
    """Readiness by class of one profile (``profile_key``) or of the school's readiness profiles
    (at most ``limit``), in ``ctx``'s reach: the same counts as ``GET /dq/readiness/{profile_key}``
    summed per class (``dq.readiness.read``; class teachers: their sections). Unknown profile, or
    one without a readiness check: ``NotFound``. Never a student id or name (FA-04)."""
    from app.dq import readiness_service  # noqa: PLC0415 - imports this module

    if not ctx.has(readiness_service.READ):
        return []
    if profile_key is not None:
        keys = [readiness_service.readiness_profile(profile_key).key]
    else:
        keys = [p.key for p in school_profiles(session) if p.readiness][:limit]
    labels = {c.id: c.display_en for c in tenancy.list_classes(session)}
    out: list[ReadinessForAsk] = []
    for key in keys:
        found = readiness_service.summary(session, ctx, key)
        per_class: dict[uuid.UUID, list[int]] = {}
        for row in found.sections:
            sums = per_class.setdefault(row.class_id, [0, 0, 0, 0, 0])
            for i, n in enumerate(
                (row.students, row.ready, row.needs_parent, row.needs_school, row.blocked)
            ):
                sums[i] += n
        t = found.totals
        out.append(
            ReadinessForAsk(
                profile_key=key,
                label_en=found.profile.label_en,
                totals=ReadinessClassCounts(
                    None,
                    "All classes",
                    t.students,
                    t.ready,
                    t.needs_parent,
                    t.needs_school,
                    t.blocked,
                ),
                classes=tuple(
                    ReadinessClassCounts(class_id, labels.get(class_id, "Class"), *sums)
                    for class_id, sums in per_class.items()
                ),
            )
        )
    return out


def windows_closing(session: Session, today: dt.date, days: int) -> list[ClosingWindow]:
    """Portal calendar windows of the current academic years that close within ``days`` days of
    ``today`` (not yet closed), soonest first (FR-BRF-006; the dates of ``GET /readiness/
    calendar``)."""
    from app.dq import calendar as cal  # noqa: PLC0415 - pure, kept local like its service
    from app.dq import calendar_service  # noqa: PLC0415 - imports this module

    years = [
        y
        for y in tenancy.list_academic_years(session, include_archived=False)
        if y.ends_on >= today
    ]
    out = [
        ClosingWindow(
            event_key=e.key,
            portal=e.portal,
            label_en=e.label_en,
            closes_on=e.window.closes_on,
            days_left=cal.days_left(e.window, today),
            confirmed=e.window.confirmed,
        )
        for e in calendar_service.events_in_force(session, years)
        if 0 <= cal.days_left(e.window, today) <= days
    ]
    return sorted(out, key=lambda w: (w.closes_on, w.event_key))


# --- go-live checklist (FR-ONB-007, FR-ONB-012) -------------------------------------------------


@dataclass(frozen=True, slots=True)
class CheckProgress:
    """Whether the school's records have been checked against the admission register, and the
    unresolved findings of the whole school (counts only)."""

    checked: bool
    blockers: int
    warnings: int


def check_progress(session: Session) -> CheckProgress:
    """School-level: a manual check run has finished, and the unresolved findings by severity
    (the same counts as ``GET /dq/summary`` for a school-wide reader). No permission check:
    counts only, never which students."""
    rows = repo.count_findings(session, repo.FindingFilter(statuses=ACTIVE_STATUSES))
    blockers = sum(int(r["n"]) for r in rows if r["severity"] == Severity.BLOCKER.value)
    total = sum(int(r["n"]) for r in rows)
    return CheckProgress(
        checked=repo.last_manual_run(session, None) is not None,
        blockers=blockers,
        warnings=total - blockers,
    )


@dataclass(frozen=True, slots=True)
class CalendarReview:
    """Board and portal windows of the current academic years still open within the horizon,
    and how many of them the school has confirmed (no student data)."""

    upcoming: int
    confirmed: int


def calendar_review(session: Session, today: dt.date, horizon_days: int) -> CalendarReview:
    """Portal calendar windows of the current academic years (calendar-file events, not the
    school's own) that have not closed and open within ``horizon_days`` of ``today``, and how
    many of them carry the school's confirmed dates (FR-RDY-002; ``GET /readiness/calendar``)."""
    from app.dq import calendar as cal  # noqa: PLC0415 - pure, kept local like its service
    from app.dq import calendar_service  # noqa: PLC0415 - imports this module

    years = [
        y
        for y in tenancy.list_academic_years(session, include_archived=False)
        if y.ends_on >= today
    ]
    horizon = today + dt.timedelta(days=horizon_days)
    events = [
        e
        for e in calendar_service.events_in_force(session, years)
        if not e.own and cal.days_left(e.window, today) >= 0 and e.window.opens_on <= horizon
    ]
    return CalendarReview(
        upcoming=len(events), confirmed=sum(1 for e in events if e.window.confirmed)
    )


@dataclass(frozen=True, slots=True)
class BoardWindow:
    """A board window of the current academic year's portal calendar, or one of the school's own
    calendar events (FR-FEE-143: the "before exams" dues picture; school-level configuration, no
    student data). ``classes`` are the event's class codes (empty: every class)."""

    event_key: str
    portal: str
    label_en: str
    opens_on: dt.date
    closes_on: dt.date
    confirmed: bool
    verified: bool
    own: bool
    classes: tuple[str, ...]


BOARD_PORTALS: Final = frozenset({"bseap", "cbse", "cisce"})


def board_windows(session: Session) -> list[BoardWindow]:
    """Board windows (BSEAP, CBSE, CISCE events that name boards) and the school's own events of
    the current academic year, soonest first (FR-FEE-143). Dates from the calendar file are
    expectations (``verified: false``, owner decision D3) unless the school confirmed them."""
    from app.dq import calendar_service  # noqa: PLC0415 - imports this module

    year = tenancy.get_current_academic_year(session)
    if year is None:
        return []
    out = [
        BoardWindow(
            event_key=e.key,
            portal=e.portal,
            label_en=e.label_en,
            opens_on=e.window.opens_on,
            closes_on=e.window.closes_on,
            confirmed=e.window.confirmed,
            verified=e.verified,
            own=e.own,
            classes=tuple(e.classes),
        )
        for e in calendar_service.events_in_force(session, [year])
        if e.own or (e.portal in BOARD_PORTALS and e.boards)
    ]
    return sorted(out, key=lambda w: (w.opens_on, w.event_key))


tenancy.register_data_owner(
    tenancy.TenantDataOwner(name="dq", count=tenant_data_counts, purge=purge_tenant_data)
)


# --- FT-10 board marks pre-check (FR-EXP-031..040) -----------------------------------------------


def board_marks_profile(
    session: Session, ctx: UserContext, profile_key: str
) -> BoardMarksProfileOut:
    """One marks or second-exam profile with this year's chosen exams and whether its check
    sheet is final (for the check sheets of ``app.exports``). 422 ``unknown_profile``."""
    profile = board_marks.marks_profile(profile_key)
    found = board_marks.overview(session, ctx, include_all=True).profiles
    return next(p for p in found if p.key == profile.key)


def board_marks_section(
    session: Session, ctx: UserContext, profile_key: str, section_id: uuid.UUID
) -> BoardMarksSectionOut:
    """One section's board marks lines (``marks.read`` reaching the section, 404 otherwise),
    the same lines DQ-033 checks; for the check sheet of ``app.exports``."""
    return board_marks.section_marks(session, ctx, profile_key, section_id)
