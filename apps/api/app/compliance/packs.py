"""Inspection readiness packs (FC-07 merged with FO-12; FR-COMP-024..FR-COMP-045; docs/05 §16.9).

Before a DEO/MEO, APSERMC, CBSE or fire department visit the office sees, per authority, what
SchoolOS already holds and what is missing, then makes the pack: a printable index (cover,
contents, the state of every item) plus the files it lists, which the office prints from their
own screens (certificate copies, register print views, the Appendix IX page, the privacy notice).

- **Definitions (FR-COMP-024, FR-COMP-025).** ``packs_catalogue.yaml`` (``verified: false``):
  packs per authority for the school's boards; certificate items follow their kind's boards.
- **Readiness (FR-COMP-026..FR-COMP-031).** Live, ``compliance.read``: certificate items take
  the FC-01 register's state (``ready`` valid or no expiry, ``expiring``, ``expired``,
  ``missing``, ``no_copy`` when held without a copy in Documents); registers are ``ready``
  (they print from SchoolOS records); the Appendix IX item is ``ready`` while a snapshot is
  live; the privacy notice ``ready`` once a parents' notice was recorded; the DPDP checklist
  ``ready`` when every applicable item is done, else ``incomplete``; evidence SchoolOS does not
  hold yet (FC-04) is ``not_tracked``, never a failure; the committees item (FC-05,
  FR-CMT-025) is ``ready`` when every applicable committee is constituted with no composition
  gap, else ``incomplete``.
- **Making a pack (FR-COMP-032..FR-COMP-037).** ``compliance.manage``: the items' states are
  frozen in ``ops.inspection_packs`` with the academic year, visit date and the registers the
  office chose (student lists: only when chosen, and only by holders of ``register.read``;
  registers not chosen print as ``left_out``). Audited in the same transaction
  (``compliance.inspection_pack.generated``: pack key, version, counts, register keys).
- **Index (FR-COMP-038..FR-COMP-040).** ``compliance.read``: an A4 HTML page with one hashed
  style block (no scripts, links or images), school name, authority, date, the "unverified"
  note and the contents with states and dates; counts only, no personal data.
- **Log (FR-COMP-041, FR-COMP-042).** The packs made, newest first; another school's pack is 404.
- **One PDF (FR-COMP-071..073; lead default D88).** "Download as one PDF" queues a print job (an
  ``exports`` module document, worker queue ``pdf``): the index, then each register the pack
  includes (as its print view prints it, for the pack's academic year; audited
  ``register.viewed``), the Appendix IX page as published now and the parents' privacy notice,
  each printed separately and joined in order (at most ``max_combined_parts``). Certificate
  copies are uploaded files and stay in Documents (the index lists them). A pack with registers
  needs ``register.read`` and a recent MFA sign-in to make and to download its PDF. Audited
  ``export.requested`` / ``export.completed`` / ``export.downloaded``.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Mapping, Sequence
from functools import cached_property
from typing import Any, Final, cast
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.certificates import service as certificates
from app.compliance import checks, committees, wellbeing
from app.compliance import config as cfg
from app.compliance import packs_page as page
from app.compliance import packs_repository as packs_repo
from app.compliance import repository as repo
from app.compliance import safety_repository as safety_repo
from app.compliance.models import ComplianceCertificate
from app.compliance.packs_config import Pack, PackItem, pack_catalogue
from app.compliance.packs_models import InspectionPack
from app.compliance.packs_schemas import (
    InspectionPackCountsOut,
    InspectionPackCreate,
    InspectionPackDetailOut,
    InspectionPackDownloadOut,
    InspectionPackFileOut,
    InspectionPackItemOut,
    InspectionPackOut,
    InspectionPackPaperOut,
    InspectionPackReadinessOut,
    InspectionReadinessOut,
    ItemState,
)
from app.compliance.safety_schemas import CheckStatusOut
from app.core.errors import DomainError, Forbidden, NotFound, StepUpRequired, ValidationFailed
from app.core.ids import new_id
from app.core.logging import get_context, get_logger
from app.core.pdf import PrintDocument
from app.disclosure import service as disclosure
from app.exports import service as exports
from app.identity import service as identity
from app.identity.principal import STEP_UP_MAX_AGE
from app.privacy import readiness_service as dpdp
from app.privacy import service as privacy
from app.staff import service as staff
from app.staff.schemas import StaffCounts
from app.tenancy import service as tenancy

READ: Final = "compliance.read"
MANAGE: Final = "compliance.manage"
REGISTER_READ: Final = "register.read"
RESOURCE: Final = "inspection_pack"
ACTION: Final = "compliance.inspection_pack.generated"
IST: Final = ZoneInfo("Asia/Kolkata")

ATTENTION: Final = frozenset({"expiring", "no_copy", "incomplete"})
MISSING: Final = frozenset({"expired", "missing"})

log = get_logger(__name__)

# A bad pack file stops the API at start-up (FR-COMP-024).
pack_catalogue()


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _error(field: str, code: str) -> dict[str, str]:
    return {"field": field, "code": code, "message_key": f"errors.{code}"}


def _boards(session: Session) -> list[str]:
    boards, _ = tenancy.school_boards(session)
    return boards


class _Sources:
    """What SchoolOS holds today, each read at most once per request (no personal data)."""

    def __init__(self, session: Session, ctx: UserContext) -> None:
        self.session = session
        self.ctx = ctx
        self.today = repo.now(session).astimezone(IST).date()
        self.certificates: dict[str, list[ComplianceCertificate]] = {}
        for row in repo.current_rows(session):
            if row.kind != cfg.OTHER:
                self.certificates.setdefault(row.kind, []).append(row)

    @cached_property
    def disclosure(self) -> tuple[uuid.UUID, dt.datetime] | None:
        return disclosure.live_snapshot_published_at(self.session)

    @cached_property
    def notice(self) -> tuple[uuid.UUID, dt.date] | None:
        parents = [n for n in privacy.list_notices(self.session) if n.audience == "parents"]
        latest = max(parents, key=lambda n: (n.issued_on, str(n.id)), default=None)
        return (latest.id, latest.issued_on) if latest is not None else None

    @cached_property
    def dpdp(self) -> tuple[int, int]:
        out = dpdp.readiness(self.session, self.ctx)
        return out.done, out.applicable

    @cached_property
    def wellbeing(self) -> tuple[int, int]:
        out = wellbeing.summary(self.session, self.ctx)
        return out.met, out.applicable

    @cached_property
    def committees(self) -> tuple[int, int]:
        out = committees.readiness(self.session)
        return out.ready, out.applicable

    @cached_property
    def checks(self) -> list[CheckStatusOut]:
        return checks.statuses(self.session, self.today)

    @cached_property
    def policies(self) -> tuple[int, int]:
        rows = safety_repo.policies(self.session, active_only=True)
        return sum(1 for r in rows if r.review_due >= self.today), len(rows)

    @cached_property
    def staff(self) -> StaffCounts:
        """Counts only, made for this (FR-STF-031); zeros while the register is off."""
        return staff.staff_counts(self.session)


_WORST: Final = {"expired": 0, "no_copy": 1, "expiring": 2, "ready": 3}


def _paper(row: ComplianceCertificate, src: _Sources) -> InspectionPackPaperOut:
    soon = cfg.catalogue().soon_days(row.kind)
    cert_state = cfg.state(row.valid_until, src.today, expiring_days=soon)
    state: ItemState
    if cert_state == "expired":
        state = "expired"
    elif row.document_id is None:
        state = "no_copy"
    elif cert_state == "expiring":
        state = "expiring"
    else:
        state = "ready"
    return InspectionPackPaperOut(
        certificate_id=row.id,
        covers=row.covers,
        reference_no=row.reference_no,
        valid_until=row.valid_until,
        has_copy=row.document_id is not None,
        state=state,
    )


def _certificate_item(item: PackItem, src: _Sources) -> InspectionPackItemOut:
    """The kind's current papers; the item is as good as the worst of them (FR-FIT-100)."""
    base = _base(item)
    papers = [_paper(r, src) for r in src.certificates.get(item.kind or "", [])]
    if not papers:
        return base.model_copy(update={"state": "missing", "kind": item.kind})
    worst = min(papers, key=lambda p: (_WORST[p.state], p.valid_until or dt.date.max))
    return base.model_copy(
        update={
            "state": worst.state,
            "kind": item.kind,
            "papers": papers,
            "certificate_id": worst.certificate_id,
            "valid_until": worst.valid_until,
            "has_copy": worst.has_copy,
        }
    )


def _progress(
    base: InspectionPackItemOut, done: int, applicable: int, **extra: object
) -> InspectionPackItemOut:
    """Done of applicable: ``missing`` while nothing is there, ``ready`` when all is."""
    state = "missing" if applicable == 0 or done == 0 else "incomplete"
    if applicable and done >= applicable:
        state = "ready"
    return base.model_copy(update={"state": state, "done": done, "applicable": applicable, **extra})


def _check_item(item: PackItem, src: _Sources) -> InspectionPackItemOut:
    """FR-FIT-107: the safety checks that prove the item, by their due dates."""
    found = [s for s in src.checks if s.kind in item.checks]
    last = max((s.last_done_on for s in found if s.last_done_on), default=None)
    good = sum(1 for s in found if s.state in ("ok", "due_soon", "logged"))
    out = _progress(_base(item), good, len(found), last_done_on=last)
    if last is not None and out.state == "missing":
        return out.model_copy(update={"state": "incomplete"})  # logged before, overdue now
    return out


def _base(item: PackItem) -> InspectionPackItemOut:
    return InspectionPackItemOut(
        key=item.key,
        label=item.label,
        source=item.source,
        state="ready",
        fix_by=item.fix_by,
        note=item.note,
        feature=item.feature,
    )


def _item(  # noqa: PLR0911, PLR0912 - one answer per source reads best
    item: PackItem, src: _Sources, chosen: frozenset[str] | None
) -> InspectionPackItemOut:
    """One item's state now (FR-COMP-026..FR-COMP-031). ``chosen``: the registers picked when
    making a pack (None in the live view)."""
    base = _base(item)
    if item.source == "certificate":
        return _certificate_item(item, src)
    if item.source == "register":
        included = None if chosen is None else item.key in chosen
        state: ItemState = "left_out" if included is False else "ready"
        return base.model_copy(
            update={"state": state, "register_view": item.register_view, "included": included}
        )
    if item.source == "disclosure":
        live = src.disclosure
        if live is None:
            return base.model_copy(update={"state": "missing"})
        return base.model_copy(update={"snapshot_id": live[0], "published_at": live[1]})
    if item.source == "privacy_notice":
        notice = src.notice
        if notice is None:
            return base.model_copy(update={"state": "missing"})
        return base.model_copy(update={"notice_id": notice[0], "issued_on": notice[1]})
    if item.source == "dpdp_readiness":
        done, applicable = src.dpdp
        state = "ready" if done >= applicable else "incomplete"
        return base.model_copy(update={"state": state, "done": done, "applicable": applicable})
    if item.source == "wellbeing":
        # FR-WEL-023: the student wellbeing guidelines checklist (school-level, no student data).
        done, applicable = src.wellbeing
        state = "ready" if done >= applicable else "incomplete"
        return base.model_copy(update={"state": state, "done": done, "applicable": applicable})
    if item.source == "committees":
        # FC-05 (FR-CMT-025): applicable committees constituted with no composition gap.
        done, applicable = src.committees
        state = "ready" if done >= applicable else "incomplete"
        return base.model_copy(update={"state": state, "done": done, "applicable": applicable})
    if item.source == "check":
        return _check_item(item, src)
    if item.source == "policies":
        return _progress(base, *src.policies)
    if item.source == "staff_register":
        working = src.staff.working
        return _progress(base, working, working)
    if item.source == "staff_checks":
        with_children = src.staff.working_with_children
        return _progress(base, with_children - src.staff.without_clear_checks, with_children)
    return base.model_copy(update={"state": "not_tracked"})


def counts(items: Sequence[InspectionPackItemOut]) -> InspectionPackCountsOut:
    states = [i.state for i in items]
    return InspectionPackCountsOut(
        ready=states.count("ready"),
        attention=sum(1 for s in states if s in ATTENTION),
        missing=sum(1 for s in states if s in MISSING),
        not_tracked=states.count("not_tracked"),
        left_out=states.count("left_out"),
    )


def _pack_items(
    pack: Pack, boards: Sequence[str], src: _Sources, chosen: frozenset[str] | None
) -> list[InspectionPackItemOut]:
    return [
        _item(i, src, chosen)
        for i in pack.items_for(boards)
        if not i.only_if_held or i.kind in src.certificates
    ]


def readiness(session: Session, ctx: UserContext) -> InspectionReadinessOut:
    """Every pack for the school's boards with each item's state now (``compliance.read``;
    FR-COMP-026)."""
    cat = pack_catalogue()
    boards = _boards(session)
    src = _Sources(session, ctx)
    packs: list[InspectionPackReadinessOut] = []
    for key, pack in cat.packs_for(boards).items():
        items = _pack_items(pack, boards, src, None)
        packs.append(
            InspectionPackReadinessOut(
                key=key,
                label=pack.label,
                authority=pack.authority,
                note=pack.note,
                items=items,
                counts=counts(items),
            )
        )
    return InspectionReadinessOut(
        verified=cat.verified, source=cat.source, version=cat.version, packs=packs
    )


def _year(session: Session, year_id: uuid.UUID | None) -> tuple[uuid.UUID | None, str | None]:
    if year_id is None:
        current = tenancy.get_current_academic_year(session)
        return (current.id, current.label) if current is not None else (None, None)
    try:
        year = tenancy.get_academic_year(session, year_id)
    except NotFound:
        raise ValidationFailed(
            [_error("academic_year_id", "academic_year_not_found")], "Academic year not found."
        ) from None
    return year.id, year.label


def _year_labels(session: Session, rows: Sequence[InspectionPack]) -> dict[uuid.UUID, str]:
    wanted = {r.academic_year_id for r in rows if r.academic_year_id is not None}
    if not wanted:
        return {}
    return {y.id: y.label for y in tenancy.list_academic_years(session) if y.id in wanted}


def _names(session: Session, rows: Sequence[InspectionPack]) -> dict[uuid.UUID, str]:
    users = list({r.generated_by for r in rows})
    found = identity.members_for_users(session, users) if users else {}
    return {u: name for u, (_m, name) in found.items()}


def _out(
    row: InspectionPack, years: dict[uuid.UUID, str], names: dict[uuid.UUID, str]
) -> InspectionPackOut:
    return InspectionPackOut(
        id=row.id,
        pack_key=row.pack_key,
        pack_label=row.pack_label,
        authority=row.authority,
        pack_version=row.pack_version,
        verified=row.verified,
        academic_year_id=row.academic_year_id,
        academic_year_label=years.get(row.academic_year_id) if row.academic_year_id else None,
        visit_on=row.visit_on,
        registers=list(row.registers),
        counts=InspectionPackCountsOut.model_validate(row.counts),
        generated_at=row.generated_at,
        generated_by_name=names.get(row.generated_by),
    )


def _detail(session: Session, row: InspectionPack) -> InspectionPackDetailOut:
    base = _out(row, _year_labels(session, [row]), _names(session, [row]))
    items = [InspectionPackItemOut.model_validate(i) for i in row.items]
    return InspectionPackDetailOut(**base.model_dump(), items=items)


def generate(
    session: Session, ctx: UserContext, data: InspectionPackCreate
) -> InspectionPackDetailOut:
    """Make a pack (``compliance.manage``; FR-COMP-032..FR-COMP-037): freeze each item's state,
    the year, the visit date and the registers chosen; audit in the same transaction."""
    cat = pack_catalogue()
    boards = _boards(session)
    pack = cat.packs_for(boards).get(data.pack_key)
    if pack is None:
        raise ValidationFailed([_error("pack_key", "unknown_pack")], "Unknown inspection pack.")
    items_for = pack.items_for(boards)
    register_keys = {i.key for i in items_for if i.source == "register"}
    unknown = [k for k in data.registers if k not in register_keys]
    if unknown:
        raise ValidationFailed(
            [_error("registers", "unknown_register")], "That register is not in this pack."
        )
    if data.registers and not ctx.has(REGISTER_READ):
        # Registers list students: only holders of register.read may put them in a pack
        # (FR-COMP-034); the print views ask for the MFA step-up themselves.
        raise Forbidden("Choosing registers needs permission to print registers.")
    year_id, _label = _year(session, data.academic_year_id)
    src = _Sources(session, ctx)
    chosen = frozenset(data.registers)
    items = _pack_items(pack, boards, src, chosen)
    totals = counts(items)
    row = packs_repo.insert(
        session,
        id=new_id(),
        tenant_id=repo.current_tenant_id(session),
        pack_key=data.pack_key,
        pack_version=cat.version,
        pack_label=pack.label,
        authority=pack.authority,
        verified=cat.verified,
        academic_year_id=year_id,
        visit_on=data.visit_on,
        registers=sorted(chosen),
        items=[i.model_dump(mode="json") for i in items],
        counts=totals.model_dump(),
        generated_by=ctx.user_id,
    )
    audit.record(
        session,
        action=ACTION,
        resource_type=RESOURCE,
        resource_id=row.id,
        summary={
            "pack_key": data.pack_key,
            "pack_version": cat.version,
            "academic_year_id": str(year_id) if year_id else None,
            "registers": sorted(chosen),
            **totals.model_dump(),
        },
        request_id=_request_id(),
    )
    log.info("compliance.inspection_pack.generated", pack_key=data.pack_key, count=len(items))
    return _detail(session, row)


def _load(session: Session, pack_id: uuid.UUID) -> InspectionPack:
    row = packs_repo.get(session, pack_id)
    if row is None:
        raise NotFound("Inspection pack not found")
    return row


def list_packs(session: Session, ctx: UserContext) -> list[InspectionPackOut]:
    """The packs made, newest first (``compliance.read``; FR-COMP-041)."""
    del ctx
    rows = packs_repo.recent(session, pack_catalogue().log_limit)
    years, names = _year_labels(session, rows), _names(session, rows)
    return [_out(r, years, names) for r in rows]


def get_pack(session: Session, ctx: UserContext, pack_id: uuid.UUID) -> InspectionPackDetailOut:
    """One pack as it was made (``compliance.read``; FR-COMP-042). Another school's: 404."""
    del ctx
    return _detail(session, _load(session, pack_id))


def index_page(session: Session, ctx: UserContext, pack_id: uuid.UUID) -> str:
    """The pack's printable index (``compliance.read``; FR-COMP-038..FR-COMP-040)."""
    detail = get_pack(session, ctx, pack_id)
    tenant = tenancy.get_tenant(session)
    head = tenant.settings.certificate_letterhead
    return page.render(
        page.IndexData(
            school_name=tenant.name,
            school_address=head.address_en,
            pack=detail,
            printed_at=dt.datetime.now(dt.UTC),
        )
    )


# --- one PDF (FR-COMP-071..073) ------------------------------------------------------------------

PARENTS_NOTICE: Final = "notice_parents"


def _require_step_up(ctx: UserContext) -> None:
    """A recent MFA sign-in (428 ``step_up_required``), as the register print views ask."""
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def _need_registers(ctx: UserContext) -> None:
    if not ctx.has(REGISTER_READ):
        raise Forbidden("This pack includes registers: printing them needs permission.")
    _require_step_up(ctx)


def _file_out(state: exports.ModuleDocumentState) -> InspectionPackFileOut:
    status = "expired" if state.files_deleted and state.status == "ready" else state.status
    return InspectionPackFileOut(
        export_id=state.id,
        status=cast(Any, status),
        error_code=state.error_code,
        created_at=state.created_at,
        finished_at=state.finished_at,
        expires_at=state.expires_at,
    )


def request_pdf(session: Session, ctx: UserContext, pack_id: uuid.UUID) -> InspectionPackFileOut:
    """Queue the pack as one PDF (``compliance.read``; FR-COMP-071). A pack with registers
    also needs ``register.read`` (403) and a recent MFA sign-in (428). Another school's pack:
    404. Audit ``export.requested`` in this transaction."""
    row = _load(session, pack_id)
    if row.registers:
        _need_registers(ctx)
    state = exports.request_module_document(
        session,
        ctx,
        kind=exports.INSPECTION_PACK,
        scope={"pack_id": str(row.id), "registers": list(row.registers)},
        details={
            "pack_id": str(row.id),
            "pack_key": row.pack_key,
            "registers": list(row.registers),
        },
    )
    return _file_out(state)


def _pack_file(session: Session, export_id: uuid.UUID) -> exports.ModuleDocumentState:
    state = exports.module_document_state(session, export_id, kind=exports.INSPECTION_PACK)
    if state is None:
        raise NotFound("File not found")
    return state


def pdf_state(session: Session, export_id: uuid.UUID) -> InspectionPackFileOut:
    """The combined PDF's state (``compliance.read``; FR-COMP-073)."""
    return _file_out(_pack_file(session, export_id))


def pdf_download(
    session: Session, ctx: UserContext, export_id: uuid.UUID
) -> InspectionPackDownloadOut:
    """A link (5 minutes) to a ready combined PDF (``compliance.read``; with registers also
    ``register.read`` and a recent MFA sign-in). Audit ``export.downloaded``."""
    _pack_file(session, export_id)
    if exports.module_document_scope(session, export_id).get("registers"):
        _need_registers(ctx)
    out = exports.module_document_download_url(
        session, export_id, kind=exports.INSPECTION_PACK, filename_stem="inspection-pack"
    )
    return InspectionPackDownloadOut(
        url=out.url, expires_at=out.expires_at, filename=out.filename, content_type=out.content_type
    )


def _register_page(session: Session, ctx: UserContext, view: str, year_id: uuid.UUID | None) -> str:
    if view == "admission_withdrawal":
        return certificates.admission_register_page(session, ctx, academic_year_id=year_id)
    kind = "transfer" if view == "transfer_certificates" else "certificates"
    return certificates.register_page(session, ctx, kind=kind, academic_year_id=year_id)


def _checks_page(session: Session, ctx: UserContext, year_id: uuid.UUID | None) -> str:
    year = tenancy.get_academic_year(session, year_id) if year_id is not None else None
    return checks.register_page(
        session,
        ctx,
        since=year.starts_on if year else None,
        until=year.ends_on if year else None,
    )


def _pack_document(
    session: Session, ctx: UserContext, scope: Mapping[str, Any]
) -> exports.ModuleDocument:
    """Worker: the index and the parts SchoolOS prints, in pack order (FR-COMP-072)."""
    row = _load(session, uuid.UUID(str(scope.get("pack_id"))))
    detail = _detail(session, row)
    parts: list[PrintDocument] = []
    try:
        for item in detail.items:
            if item.source == "register" and item.included and item.register_view:
                if not ctx.has(REGISTER_READ):
                    raise exports.ModuleDocumentStop("permission_revoked")
                html = _register_page(session, ctx, item.register_view, row.academic_year_id)
                parts.append(PrintDocument(html=html))
            elif item.source == "disclosure" and item.state == "ready":
                page = disclosure.live_snapshot_page(session)
                if page is not None:
                    parts.append(PrintDocument(html=page))
            elif item.source == "privacy_notice" and item.state == "ready":
                parts.append(PrintDocument(html=privacy.preview_template(session, PARENTS_NOTICE)))
            elif item.source == "wellbeing":
                # FR-WEL-023: the checklist as it stands now (school-level, no student data).
                parts.append(PrintDocument(html=wellbeing.checklist_page(session, ctx)))
        if any(i.source == "check" for i in detail.items):
            # FR-FIT-107: the drills and checks register once, for the pack's academic year.
            parts.append(PrintDocument(html=_checks_page(session, ctx, row.academic_year_id)))
    except exports.ModuleDocumentStop:
        raise
    except NotFound:
        raise
    except DomainError as exc:  # e.g. a register over its row limit: no retry helps
        raise exports.ModuleDocumentStop(
            str(getattr(exc, "code", None) or "not_printable")
        ) from None
    return exports.ModuleDocument(
        document=PrintDocument(html=index_page(session, ctx, row.id)),
        parts=tuple(parts),
        filename=f"inspection-pack-{row.pack_key.replace('_', '-')}.pdf",
    )


exports.register_module_document(
    exports.INSPECTION_PACK, permissions=(READ,), builder=_pack_document
)


__all__ = [
    "ACTION",
    "MANAGE",
    "READ",
    "counts",
    "generate",
    "get_pack",
    "index_page",
    "list_packs",
    "pdf_download",
    "pdf_state",
    "readiness",
    "request_pdf",
]
