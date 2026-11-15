"""Board marks and second exam check sheets (FT-10; FR-EXP-038..040, FR-EXP-047; lead decision
D89).

A check sheet is what the exam coordinator types or uploads from on the board portal: one row
per candidate x board subject x component (board marks), or per registered student (second
exam), in the portal's column order (``config.yaml`` ``board_marks_sheets`` /
``second_exam_sheets``, ``verified: false``). There is no automated submission.

- **Final or draft (FR-EXP-039).** The sheet is final only when every component has an exam and
  every chosen exam is locked (FT-01); otherwise the title, the file name and the first column
  say DRAFT.
- **Marks printed only when valid.** A mark is printed when it is within the maximum of a paper
  out of the board maximum; any other state leaves the cell empty and says why in ``status``
  (never a rescaled or guessed value; invariant 6).
- **Access.** ``export.board`` with a recent MFA sign-in (route guard, checked again here), plus
  ``marks.read`` reaching the section (board marks; 404 otherwise) or ``student.read_basic``
  (second exam list), through the owning modules' public functions.
- **Audit (FR-EXP-003, invariant 7)** in the request's transaction:
  ``export.board_marks_sheet.downloaded`` / ``export.second_exam_sheet.downloaded`` with the
  profile, section, counts, format and layout version (ids and counts only).
- **Cells (SEC-017).** Every cell passes :func:`app.exports.tables.safe_cell`.
"""

from __future__ import annotations

import datetime as dt
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final, Literal
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.authz.context import UserContext
from app.core.errors import StepUpRequired, ValidationFailed
from app.core.logging import get_context, get_logger
from app.dq import service as dq
from app.dq.board_marks_schemas import CandidateMarksOut
from app.dq.marks_checks import mark_text
from app.exports.config import ExportsConfig, MarksSheetLayout, load_config
from app.exports.tables import Table, write_csv, write_xlsx
from app.identity.principal import STEP_UP_MAX_AGE
from app.students import service as students

log = get_logger(__name__)

SheetFormat = Literal["xlsx", "csv"]
EXPORT_BOARD: Final = "export.board"
MARKS_EVENT: Final = "export.board_marks_sheet.downloaded"
SECOND_EVENT: Final = "export.second_exam_sheet.downloaded"
IST: Final = ZoneInfo("Asia/Kolkata")
DRAFT: Final = "DRAFT"
XLSX_MIME: Final = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CSV_MIME: Final = "text/csv; charset=utf-8"

_HEADERS: Final[dict[str, str]] = {
    "roll_no": "Roll no.",
    "admission_no": "Admission no.",
    "full_name": "Candidate's name",
    "class_section": "Class and section",
    "subject_code": "Subject code",
    "subject_name": "Subject",
    "component": "Component",
    "max_marks": "Maximum marks",
    "marks": "Marks",
    "status": "Status",
    "subject_codes": "Subject codes",
    "subject_names": "Subjects",
}


@dataclass(frozen=True, slots=True)
class SheetFile:
    content: bytes
    media_type: str
    filename: str


def _request_id() -> str | None:
    value = get_context().get("request_id")
    return value if isinstance(value, str) else None


def _require_step_up(ctx: UserContext) -> None:
    """MFA-backed sign-in within 5 minutes (428 ``step_up_required``), checked again here."""
    if not ctx.mfa or ctx.auth_time is None:
        raise StepUpRequired()
    age = dt.datetime.now(dt.UTC) - ctx.auth_time
    if age > STEP_UP_MAX_AGE or age < -dt.timedelta(seconds=30):
        raise StepUpRequired()


def _stamp() -> str:
    return dt.datetime.now(IST).strftime("%Y%m%d")


def _safe_name(text: str | None) -> str:
    keep = "".join(ch if ch.isalnum() else "-" for ch in (text or "section"))
    return "-".join(p for p in keep.split("-") if p)[:40] or "section"


def _write(
    tables: Sequence[Table], fmt: SheetFormat, cfg: ExportsConfig, title: str
) -> tuple[bytes, str]:
    if fmt == "csv":
        rows = tuple(r for t in tables for r in t.rows)
        return write_csv(Table("Sheet", tables[0].header, rows), watermark=cfg.watermark_text()), (
            CSV_MIME
        )
    return write_xlsx(list(tables), watermark=cfg.watermark_text(), title=title), XLSX_MIME


def _unknown_profile() -> ValidationFailed:
    return ValidationFailed([{"field": "profile_key", "code": "unknown_profile"}])


# --- board marks ----------------------------------------------------------------------------------


def _marks_rows(
    layout: MarksSheetLayout,
    cfg: ExportsConfig,
    candidates: Sequence[CandidateMarksOut],
    class_section: str | None,
    labels: dict[str, str],
) -> dict[str, list[tuple[object, ...]]]:
    """Rows per subject code (sheet per subject), candidates in roll order."""
    states = cfg.mark_states
    by_subject: dict[str, list[tuple[object, ...]]] = {}
    for c in candidates:
        base = {
            "roll_no": c.roll_no,
            "admission_no": c.admission_no,
            "full_name": c.display_name,
            "class_section": class_section,
        }
        if c.no_subjects:
            by_subject.setdefault("", []).append(
                tuple(
                    base.get(col, states.get("no_subjects", "") if col == "status" else "")
                    for col in layout.columns
                )
            )
            continue
        for line in c.lines:
            if not line.listed:
                row = {**base, "subject_code": line.code, "status": states.get("unlisted", "")}
                by_subject.setdefault(line.code, []).append(
                    tuple(row.get(col, "") for col in layout.columns)
                )
                continue
            for mark in line.components:
                row = {
                    **base,
                    "subject_code": line.code,
                    "subject_name": line.label,
                    "component": labels.get(mark.key, mark.key),
                    "max_marks": mark_text(mark.max_marks),
                    "marks": mark_text(mark.marks) if mark.state == "ok" else "",
                    "status": states.get(mark.state, mark.state),
                }
                by_subject.setdefault(line.code, []).append(
                    tuple(row.get(col, "") for col in layout.columns)
                )
    return by_subject


def board_marks_sheet(
    session: Session,
    ctx: UserContext,
    *,
    profile_key: str,
    section_id: uuid.UUID,
    fmt: SheetFormat,
) -> SheetFile:
    """``GET /exports/board-marks/{profile_key}/sheet`` (FR-EXP-038, FR-EXP-039). 422
    ``unknown_profile`` (no sheet layout), ``not_for_this_class``; 404 for a section outside
    the caller's ``marks.read`` reach. Audit ``export.board_marks_sheet.downloaded``."""
    _require_step_up(ctx)
    cfg = load_config()
    layout = cfg.board_marks_sheets.get(profile_key)
    if layout is None:
        raise _unknown_profile()
    profile = dq.board_marks_profile(session, ctx, profile_key)
    section = dq.board_marks_section(session, ctx, profile_key, section_id)
    if not section.applies:
        raise ValidationFailed([{"field": "section_id", "code": "not_for_this_class"}])
    final = profile.final and section.final
    labels = {c.key: c.label_en for c in profile.components}
    by_subject = _marks_rows(layout, cfg, section.candidates, section.class_section, labels)
    header = tuple(_HEADERS[c] for c in layout.columns)
    prefix = () if final else (DRAFT,)
    full_header = (("Draft",) if not final else ()) + header
    order = [s.code for s in profile.subjects]
    codes = sorted(by_subject, key=lambda c: (order.index(c) if c in order else len(order), c))
    tables: list[Table] = []
    if layout.sheet_per_subject and fmt == "xlsx":
        for code in codes:
            tables.append(
                Table(
                    name=code or "No subjects",
                    header=full_header,
                    rows=tuple(prefix + r for r in by_subject[code]),
                )
            )
    if not tables:
        rows = tuple(prefix + r for code in codes for r in by_subject[code])
        tables = [Table(name="Marks", header=full_header, rows=rows)]
    status = "final" if final else "draft"
    title = f"{profile.label_en} {section.class_section or ''} ({status})"
    content, media = _write(tables, fmt, cfg, title)
    rows_count = sum(len(v) for v in by_subject.values())
    audit.record(
        session,
        action=MARKS_EVENT,
        resource_type="export",
        resource_id=None,
        summary={
            "kind": "board_marks_sheet",
            "profile_key": profile_key,
            "profile_version": profile.profile_version,
            "section_id": section_id,
            "students": len(section.candidates),
            "rows": rows_count,
            "final": final,
            "format": fmt,
            "layout_version": layout.layout_version,
        },
        request_id=_request_id(),
    )
    log.info("exports.board_marks_sheet", action=MARKS_EVENT, resource_type="export")
    name = f"{profile_key}-{_safe_name(section.class_section)}-{status}-{_stamp()}.{fmt}"
    return SheetFile(content=content, media_type=media, filename=name)


# --- second exam ----------------------------------------------------------------------------------


def second_exam_sheet(
    session: Session,
    ctx: UserContext,
    *,
    profile_key: str,
    section_id: uuid.UUID,
    fmt: SheetFormat,
) -> SheetFile:
    """``GET /exports/second-exam/{profile_key}/sheet`` (FR-EXP-047): the students registered
    for the CBSE Class X second exam with their subjects (``student.read_basic`` reaching the
    section, 404 otherwise). Draft while any registered student still has an issue. Audit
    ``export.second_exam_sheet.downloaded``."""
    _require_step_up(ctx)
    cfg = load_config()
    layout = cfg.second_exam_sheets.get(profile_key)
    if layout is None:
        raise _unknown_profile()
    profile = dq.board_marks_profile(session, ctx, profile_key)
    grid = students.second_exam_section(session, ctx, section_id)
    if grid.scheme is None or grid.class_code not in profile.classes:
        raise ValidationFailed([{"field": "section_id", "code": "not_for_this_class"}])
    labels = {c.code: c.label for c in grid.scheme.eligible}
    registered = [r for r in grid.rows if r.registered]
    final = all(r.ready for r in registered)
    rows: list[tuple[object, ...]] = []
    for r in registered:
        values = {
            "roll_no": r.roll_no,
            "admission_no": r.admission_no,
            "full_name": r.display_name,
            "class_section": grid.class_section,
            "subject_codes": ", ".join(r.subjects),
            "subject_names": ", ".join(labels.get(c, c) for c in r.subjects),
        }
        row = tuple(values.get(col, "") for col in layout.columns)
        rows.append(row if final else (DRAFT if not r.ready else "", *row))
    header = tuple(_HEADERS[c] for c in layout.columns)
    if not final:
        header = ("Draft", *header)
    status = "final" if final else "draft"
    title = f"{profile.label_en} {grid.class_section or ''} ({status})"
    content, media = _write(
        [Table(name="Second exam", header=header, rows=tuple(rows))], fmt, cfg, title
    )
    audit.record(
        session,
        action=SECOND_EVENT,
        resource_type="export",
        resource_id=None,
        summary={
            "kind": "second_exam_sheet",
            "profile_key": profile_key,
            "scheme": grid.scheme.key,
            "scheme_version": grid.scheme.version,
            "section_id": section_id,
            "students": len(registered),
            "final": final,
            "format": fmt,
            "layout_version": layout.layout_version,
        },
        request_id=_request_id(),
    )
    log.info("exports.second_exam_sheet", action=SECOND_EVENT, resource_type="export")
    name = f"{profile_key}-{_safe_name(grid.class_section)}-{status}-{_stamp()}.{fmt}"
    return SheetFile(content=content, media_type=media, filename=name)
