"""Row validation for spreadsheet imports (FR-IMP-003, SEC-013, SEC-015, SEC-017). Pure.

The service builds a :class:`ValidationContext` (attribute catalog, current-year classes and
sections, the importer's reach, existing students by admission number) and calls
:func:`validate_sheet`; nothing here touches the database, so 2,000 rows validate in well under
a second (NFR-PERF-004 budget: 60 s).

Per row: every cell is scanned for a full Aadhaar number (row error
``aadhaar_full_number_rejected``; the cell is never kept), formula cells are refused when mapped
(``formula_not_evaluated``), the admission number is required and matched against existing
students (``update``) or the row creates one (``create``, only from sources that may create),
values are converted by attribute type, identity values from the admission register must not
contradict the recorded register value (``identity_change_required``: use a change request),
class/section must exist in the current academic year and lie within the importer's scope, and
duplicate admission numbers within the file are errors on every copy.

FO-04 (FR-UDI-011..FR-UDI-016): rows of a ``pen_match_sources`` source (the UDISE+ student list)
WITHOUT an admission number are matched in this order: the office's own decision for the row
(a picked student, or ``skip``), a PEN held in SchoolOS (``pen_verified`` when that PEN value is
verified, else ``pen``), then exactly one student with the same name (capitals and repeated
spaces ignored), date of birth and class (``name_dob_class``). Anything else is a row error
(``udise_unmatched``, ``udise_match_ambiguous``) that waits for a person; such rows never create a
student (BR-01) and every match only records ``udise_plus`` values (invariant 6).

FR-IMP-040: the admission number of an ``other_school_number_sources`` file (incoming transfer
certificates) is the PREVIOUS school's: it is recorded as that source's value and never compared
with this school's numbers. Such a row finds its student by the ``own_admission_no`` column (this
school's number), else by a PEN held in SchoolOS; otherwise it is a row error
(``tc_no_matching_student``, ``tc_student_unknown``) and never creates a student.

Offices write more than the value into a cell (FR-FIT-002, FR-FIT-012, FR-FIT-014): "K. Ravi S/o
K. Rao" is the child and the father, a surname in a column of its own goes before the name, "BC-B"
in the category column is the community too, and a class with one section needs no section column.

FR-IMP-043..FR-IMP-054: parents and their numbers are planned over the whole file by
:mod:`app.imports.parents` (who is new, who is a brother's or sister's parent, which missing
number is filled in).

Errors and warnings are ``{"field", "code", "message_key"}`` (+ ``"ref"`` = another row number).
"""

from __future__ import annotations

import datetime as dt
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal

from app.core.redaction import contains_full_aadhaar
from app.imports.config import ImportConfig, import_config
from app.imports.mapping import IGNORE, OWN_ADMISSION_NO, SPECIAL_TARGETS, SURNAME
from app.imports.parents import (
    ADDRESS_TARGETS,
    CONTACT_PHONE,
    NAME_TARGETS,
    PARENT_TARGETS,
    PHONE_TARGETS,
    PRIMARY_CONTACT,
    RELATIONSHIPS,
    SENSITIVE_TARGETS,
    ParentBook,
    ParentCells,
    ParentPlan,
    PlannedRow,
    RowParents,
    is_blank,
    parse_phone,
    parse_relationship,
    plan_rows,
    plan_stats,
)
from app.imports.sheet import Cell, Sheet, SheetRow
from app.imports.values import (
    ClassResolver,
    cell_text,
    clean_text,
    day_first_proven,
    enum_lookup,
    enum_value,
    has_control_chars,
    parse_date,
    swapped_by_excel,
)

AADHAAR_CODE: Final = "aadhaar_full_number_rejected"
AADHAAR_MESSAGE_KEY: Final = "errors.aadhaar_last4_only"
FORMULA_CODE: Final = "formula_not_evaluated"
ERROR_VALUE_CODE: Final = "spreadsheet_error"
# What Excel and Google Sheets show for a formula that failed. Copied or saved as values it is
# ordinary text ("#N/A" where a lookup found nothing), and never a fact about a child (FR-DDA-441).
ERROR_VALUES: Final = frozenset(
    {
        "#n/a",
        "#ref!",
        "#value!",
        "#name?",
        "#div/0!",
        "#num!",
        "#null!",
        "#spill!",
        "#calc!",
        "#error!",
    }
)
NATIONAL_ID_CODE: Final = "national_id_in_use"
NATIONAL_ID_KEYS: Final = ("udise_pen", "apaar_id")
ANCHOR_SOURCE: Final = "admission_register"  # BR-01: the legal anchor of identity values
MIN_DATE: Final = dt.date(1900, 1, 1)
_EXPLICIT_PHONE_RE: Final = re.compile(r"\+91[ \u00a0-]?[6-9][0-9]{4}[ \u00a0-]?[0-9]{5}")
_MASKED_LAST4_RE: Final = re.compile(r"^(?:[Xx*•]{4}[\s-]?){2}(\d{4})$")
_TWELVE_DIGITS_RE: Final = re.compile(r"^\d{4}[\s-]?\d{4}[\s-]?\d{4}$")
# "K. Ravi S/o K. Rao", "(D/o. Suresh)", "Ravi son of K. Rao"; C/o is somebody else.
_CHILD_OF: Final = r"(?:[sd]\s*/\s*o\b|(?:son|daughter)\s+of\b)[\s.:,-]*"
_WITH_FATHER_RE: Final = re.compile(
    rf"^(?P<name>.*?\S)[\s(,-]+{_CHILD_OF}(?P<father>\S.*?)[\s)]*$", re.IGNORECASE
)
_FATHER_OF_RE: Final = re.compile(rf"^{_CHILD_OF}", re.IGNORECASE)
_DIGITS12_RE: Final = re.compile(r"[0-9]{4}[ -]?[0-9]{4}[ -]?[0-9]{4}")

RowStatus = Literal["valid", "error", "skipped"]
Action = Literal["create", "update"]
MatchBasis = Literal["admission_no", "picked", "pen_verified", "pen", "name_dob_class", "skipped"]
SKIP: Final = "skip"
UNMATCHED_CODE: Final = "udise_unmatched"
AMBIGUOUS_CODE: Final = "udise_match_ambiguous"
PICK_GONE_CODE: Final = "picked_student_unavailable"
TC_UNKNOWN_CODE: Final = "tc_student_unknown"
TC_NO_MATCH_CODE: Final = "tc_no_matching_student"
REVIEW_CODES: Final = frozenset({UNMATCHED_CODE, AMBIGUOUS_CODE, PICK_GONE_CODE})
Issue = dict[str, str]


def issue(
    field_name: str, code: str, message_key: str | None = None, ref: int | None = None
) -> Issue:
    out = {"field": field_name, "code": code, "message_key": message_key or f"errors.{code}"}
    if ref is not None:
        out["ref"] = str(ref)
    return out


def is_full_aadhaar(text: str) -> bool:
    """Same rule as the student service: 12 digits passing Verhoeff, except an explicit
    ``+91`` mobile number."""
    if _EXPLICIT_PHONE_RE.fullmatch(text.strip()):
        return False
    return contains_full_aadhaar(text)


@dataclass(frozen=True, slots=True)
class AttributeSpec:
    key: str
    data_type: str
    classification: str
    is_identity: bool
    allowed_sources: tuple[str, ...] | None
    allowed_values: tuple[str, ...] | None
    # From the student catalog (students.attribute_rules); None = the import's own limits only.
    max_length: int | None = None
    pattern: str | None = None
    not_future: bool = True
    compact: bool = False  # remove spaces and hyphens first (udise_pen)
    format_code: str = "invalid_format"  # error code when the pattern does not match

    @property
    def sensitive(self) -> bool:
        return self.classification == "C3"

    def allows(self, source: str) -> bool:
        return self.allowed_sources is None or source in self.allowed_sources


@dataclass(frozen=True, slots=True)
class SectionInfo:
    id: str
    class_id: str
    name: str
    label: str  # e.g. "IX-A"


@dataclass(frozen=True, slots=True)
class ExistingStudent:
    id: str
    section_id: str | None
    anchor_values: Mapping[str, str]  # identity attribute -> current admission-register value
    roll_no: str | None = None  # in the current year
    # The admission number recorded from the import's own source, as it was written.
    recorded_admission_no: str | None = None


@dataclass(frozen=True, slots=True)
class ValidationContext:
    source: str
    specs: Mapping[str, AttributeSpec]
    classes: ClassResolver
    sections: Sequence[SectionInfo]
    has_current_year: bool
    allowed_sections: frozenset[str] | None  # None = whole school
    can_create: bool
    existing: Mapping[str, ExistingStudent]  # key: admission_key(admission number)
    config: ImportConfig
    today: dt.date
    # A-10: writing a C3 value to an EXISTING student needs student.read_sensitive (import.commit
    # includes updates of non-sensitive values; docs/07 §6.2). Fails closed when not given.
    can_update_sensitive: bool = False
    # FR-IAM-038: held for some classes only, it covers the existing students of those classes.
    sensitive_students: frozenset[str] = frozenset()
    # FR-IMP-010 / FR-STU-018: PEN and APAAR ID values of the file already held by an active
    # student of the school: attribute key -> value -> student id.
    national_ids: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    # SEC-042: the holders the importer may read (``student.read_basic`` scope). A clash with a
    # holder outside it is still a row error, but does not name that record (as
    # ``students.create_student`` does). Fails closed when not given.
    visible_holders: frozenset[str] = frozenset()
    # Admission keys held by students of the school OUTSIDE the importer's reach (``existing``
    # holds only those in reach): such a row is ``student_out_of_scope``, never a new student
    # (the admission number is unique per school, so its commit would fail).
    unreachable_admission_keys: frozenset[str] = frozenset()
    # FR-QA5-029: numbers of the school that are digits only, without the zeros at the front.
    digit_numbers: frozenset[str] = frozenset()
    # FO-04 (FR-UDI-011): match rows without an admission number (``pen_match_sources``).
    match_by_pen: bool = False
    # Students in the importer's reach by id (for PEN, name + DOB + class and picked matches).
    reachable: Mapping[str, ExistingStudent] = field(default_factory=dict)
    # PEN values of the file that are verified on the student holding them (``pen_verified``).
    verified_pens: frozenset[str] = frozenset()
    # (name key, ISO date of birth, class id) -> student ids in reach (current-year class).
    identity_index: Mapping[tuple[str, str, str], tuple[str, ...]] = field(default_factory=dict)
    # The office's decisions for rows it could not match: row number -> student id or "skip".
    row_matches: Mapping[int, str] = field(default_factory=dict)
    # FR-IMP-043: parents on record in the importer's reach; None when the importer cannot add
    # parents (``student.update_nonidentity``) or the source adds none.
    parents: ParentBook | None = None

    @property
    def other_school_number(self) -> bool:
        """The file's admission number is another school's (FR-IMP-040)."""
        return self.source in self.config.other_school_number_sources

    @property
    def records_admission_no(self) -> bool:
        spec = self.specs.get("admission_no")
        return spec is not None and spec.allows(self.source)

    @property
    def creates(self) -> bool:
        return self.source in self.config.creating_sources and self.records_admission_no


def admission_key(value: str) -> str:
    return clean_text(value).casefold()


def name_key(value: str) -> str:
    """A name for the exact name + DOB + class match (FR-UDI-013): NFC, capitals and repeated
    spaces ignored; every letter and mark must otherwise be the same."""
    return " ".join(clean_text(value).casefold().split())


def allowed_targets(specs: Mapping[str, AttributeSpec], source: str) -> set[str]:
    """Attributes the source may record, the structure columns, and always the admission
    number (the match key, even when this source cannot record it). A source whose number is
    another school's has this school's number as a column of its own (FR-IMP-040)."""
    targets = {k for k, s in specs.items() if s.allows(source)} | set(SPECIAL_TARGETS)
    if "admission_no" in specs:
        targets.add("admission_no")
    if source in import_config().other_school_number_sources:
        targets.add(OWN_ADMISSION_NO)
    if source in import_config().parents.sources:
        targets.update(PARENT_TARGETS)
    return targets


def is_sensitive(target: object, specs: Mapping[str, AttributeSpec]) -> bool:
    """A restricted (C3) field: never shown or edited in the sheet, never in a staged row. The
    numbers and addresses of parents are C3 like the restricted attributes (docs/05 §5.2)."""
    if target in SENSITIVE_TARGETS:
        return True
    spec = specs.get(target) if isinstance(target, str) else None
    return spec is not None and spec.sensitive


def mapping_problems(
    mapping: Mapping[str, str], columns: int, specs: Mapping[str, AttributeSpec], source: str
) -> list[Issue]:
    """Field errors for a column mapping (index -> target); empty when it is usable."""
    problems: list[Issue] = []
    allowed = allowed_targets(specs, source)
    seen: dict[str, str] = {}
    for key, target in mapping.items():
        where = f"columns.{key}"
        if not key.isdigit() or not 0 <= int(key) < columns:
            problems.append(issue(where, "unknown_column"))
            continue
        if target == IGNORE:
            continue
        if target not in allowed:
            known = target in specs or target in PARENT_TARGETS
            code = "source_not_allowed" if known else "unknown_target"
            problems.append(issue(where, code))
            continue
        if target in seen:
            problems.append(issue(where, "duplicate_target", ref=None))
            continue
        seen[target] = key
    if "class_section" in seen and ({"class", "section"} & seen.keys()):
        problems.append(issue(f"columns.{seen['class_section']}", "class_section_conflict"))
    return problems


@dataclass(slots=True)
class RowResult:
    row_no: int
    status: RowStatus = "valid"
    action: Action | None = None
    student_id: str | None = None
    admission_no: str | None = None
    values: dict[str, str] = field(default_factory=dict)  # every clean value, C3 included
    section_id: str | None = None
    class_label: str | None = None
    roll_no: str | None = None
    errors: list[Issue] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    match_basis: MatchBasis | None = None  # FO-04: how the row found its student
    skipped: bool = False  # FO-04: the office chose to skip this row
    parent_cells: RowParents = field(default_factory=RowParents)  # FR-IMP-043
    parents: list[ParentPlan] = field(default_factory=list)

    def parsed(self, specs: Mapping[str, AttributeSpec]) -> dict[str, Any]:
        """What is stored in ``sis.import_rows.parsed``: no C3 value ever (docs/05 §5.2)."""
        visible = {k: v for k, v in self.values.items() if k in specs and not specs[k].sensitive}
        sensitive = sorted(k for k in self.values if k in specs and specs[k].sensitive)
        return {
            "admission_no": self.admission_no,
            "values": visible,
            "sensitive": sensitive,
            "section_id": self.section_id,
            "class_label": self.class_label,
            "roll_no": self.roll_no,
            # FO-04: only rows of a PEN-matching import carry how they found their student.
            **({"match_basis": self.match_basis} if self.match_basis else {}),
            **({"parents": [p.staged() for p in self.parents]} if self.parents else {}),
        }


@dataclass(frozen=True, slots=True)
class ValidationResult:
    rows: list[RowResult]
    stats: dict[str, int]

    @property
    def error_rows(self) -> int:
        return sum(1 for r in self.rows if r.status == "error")


def _field_name(index: int, targets: Mapping[int, str]) -> str:
    target = targets.get(index)
    return target if target and target != IGNORE else f"column_{index + 1}"


class _RowValidator:
    def __init__(self, sheet: Sheet, mapping: Mapping[str, str], ctx: ValidationContext) -> None:
        self.ctx = ctx
        self.cfg = ctx.config
        self.targets: dict[int, str] = {int(k): v for k, v in mapping.items() if v != IGNORE}
        self.by_target: dict[str, int] = {v: k for k, v in self.targets.items()}
        self.sections_by_class: dict[str, dict[str, SectionInfo]] = {}
        self.class_of_section: dict[str, str] = {s.id: s.class_id for s in ctx.sections}
        for section in ctx.sections:
            self.sections_by_class.setdefault(section.class_id, {})[section.name.casefold()] = (
                section
            )
        self.day_first: dict[str, bool] = {
            key: day_first_proven(row.cell(index).value for row in sheet.rows)
            for key, index in self.by_target.items()
            if key in ctx.specs and ctx.specs[key].data_type == "date"
        }
        self.swapped: dict[str, bool] = {
            key: swapped_by_excel(row.cell(self.by_target[key]).value for row in sheet.rows)
            for key in self.day_first
        }
        self.enums: dict[str, dict[str, str]] = {
            key: enum_lookup(spec.allowed_values or (), self.cfg.enum_synonyms.get(key))
            for key, spec in ctx.specs.items()
            if spec.data_type == "enum"
        }
        self.patterns: dict[str, re.Pattern[str]] = {
            key: re.compile(spec.pattern) for key, spec in ctx.specs.items() if spec.pattern
        }

    # -- cells --------------------------------------------------------------------------------

    def _scan(self, row: SheetRow, result: RowResult) -> set[int]:
        """Aadhaar and formula checks on every cell; returns the columns that must be skipped."""
        poisoned: set[int] = set()
        for index, cell in enumerate(row.cells):
            text = cell_text(cell.value)
            name = _field_name(index, self.targets)
            if text is not None and is_full_aadhaar(text):
                result.errors.append(issue(name, AADHAAR_CODE, AADHAAR_MESSAGE_KEY))
                poisoned.add(index)
                continue
            if cell.formula:
                poisoned.add(index)
                if index in self.targets:
                    result.errors.append(issue(name, FORMULA_CODE))
                else:
                    result.warnings.append(issue(name, FORMULA_CODE))
                continue
            if text is not None and text.casefold() in ERROR_VALUES and index in self.targets:
                poisoned.add(index)
                result.errors.append(issue(name, ERROR_VALUE_CODE))
        return poisoned

    def _cell(self, row: SheetRow, target: str, poisoned: set[int]) -> Cell | None:
        index = self.by_target.get(target)
        if index is None or index in poisoned:
            return None
        cell = row.cell(index)
        return None if cell.empty or self._nothing(target, cell) else cell

    def _nothing(self, target: str, cell: Cell) -> bool:
        """What an office writes for "nothing" ("-", "NA", "Nil"; FR-QA5-025)."""
        text = cell_text(cell.value)
        if text is None:
            return True
        key = re.sub(r"[\s.]", "", text).casefold()
        if not key.strip("-\u2010\u2011\u2012\u2013\u2014\u2015_"):
            return True
        return key in self.cfg.blank_words and target not in self.cfg.blank_name_targets

    # -- values -------------------------------------------------------------------------------

    def _text(
        self, key: str, cell: Cell, result: RowResult, max_length: int | None = None
    ) -> str | None:
        """Cleaned cell text; ``max_length`` is the attribute's own limit (student catalog),
        else the import's limit for ``key`` (``text_max_length`` in config.yaml)."""
        text = cell_text(cell.value)
        if text is None:
            return None
        if has_control_chars(text):
            result.errors.append(issue(key, "invalid"))
            return None
        if len(text) > (max_length if max_length is not None else self.cfg.max_length(key)):
            result.errors.append(issue(key, "too_long"))
            return None
        return text

    def _value(  # noqa: PLR0911, PLR0912  - one early return per input shape keeps the table-driven rules readable
        self, spec: AttributeSpec, cell: Cell, result: RowResult
    ) -> str | None:
        key = spec.key
        if spec.data_type == "date":
            parsed = parse_date(
                cell.value,
                day_first_proven=self.day_first.get(key, False),
                today=self.ctx.today,
                maybe_swapped=self.swapped.get(key, False),
            )
            if parsed.value is None:
                result.errors.append(issue(key, parsed.error or "invalid_date"))
                return None
            if parsed.value < MIN_DATE:
                result.errors.append(issue(key, "date_too_early"))
                return None
            if spec.not_future and parsed.value > self.ctx.today:
                result.errors.append(issue(key, "date_in_future"))
                return None
            if parsed.ambiguous:
                result.warnings.append(issue(key, "ambiguous_date"))
            if parsed.swapped:
                result.warnings.append(issue(key, "date_maybe_swapped"))
            if parsed.short_year:
                result.warnings.append(issue(key, "short_year"))
            return parsed.value.isoformat()
        text = self._text(key, cell, result, spec.max_length)
        if text is None:
            return None
        if spec.data_type == "enum":
            value = enum_value(self.enums.get(key, {}), text)
            if value is None:
                result.errors.append(issue(key, "not_allowed"))
            return value
        if spec.data_type == "digits4":
            masked = _MASKED_LAST4_RE.match(text)
            if masked is not None:
                return masked.group(1)
            if _TWELVE_DIGITS_RE.match(text):
                result.errors.append(issue(key, AADHAAR_CODE, AADHAAR_MESSAGE_KEY))
                return None
            if re.fullmatch(r"[0-9]{4}", text) is None:
                result.errors.append(issue(key, "digits4_required", AADHAAR_MESSAGE_KEY))
                return None
        if spec.data_type == "digits12":
            # APAAR ID (ADR-0037, FR-STU-015): 12 ASCII digits, groups of 4 allowed. A number
            # passing Verhoeff never gets here: the row scan refused the cell (invariant 4).
            if _DIGITS12_RE.fullmatch(text) is None:
                result.errors.append(issue(key, "digits12_required"))
                return None
            return re.sub(r"[ -]", "", text)
        if spec.compact:
            text = re.sub(r"[ -]", "", text)
        pattern = self.patterns.get(key)
        if pattern is not None and pattern.fullmatch(text) is None:
            result.errors.append(issue(key, spec.format_code))
            return None
        return text

    def _names(self, row: SheetRow, poisoned: set[int], result: RowResult) -> None:
        """FR-FIT-012: the child's name without the father's, and with the surname before it."""
        values = result.values
        father = values.get("father_name")
        if father is not None:
            values["father_name"] = _FATHER_OF_RE.sub("", father) or father
        name = values.get("full_name")
        if name is None:
            return
        both = _WITH_FATHER_RE.match(name)
        if both is not None:
            name = values["full_name"] = both["name"].rstrip(" ,(-")
            result.warnings.append(issue("full_name", "father_in_name"))
            spec = self.ctx.specs.get("father_name")
            if "father_name" not in values and spec is not None and spec.allows(self.ctx.source):
                values["father_name"] = both["father"]
        cell = self._cell(row, SURNAME, poisoned)
        surname = self._text(SURNAME, cell, result) if cell is not None else None
        if surname is None or is_blank(surname, self.cfg.parents):
            return
        words = name_key(name).replace(".", " ").split()
        if name_key(surname).replace(".", " ").split() not in (words[:1], words[-1:]):
            values["full_name"] = f"{surname} {name}"
            limit = self.ctx.specs["full_name"].max_length
            if limit is not None and len(values["full_name"]) > limit:
                result.errors.append(issue("full_name", "too_long"))

    def _community(self, row: SheetRow, poisoned: set[int], result: RowResult) -> None:
        """FR-FIT-002: "BC-B" in the category column is OBC for UDISE+ and BC-B for the register."""
        spec = self.ctx.specs.get("community")
        if spec is None or "community" in self.by_target or not spec.allows(self.ctx.source):
            return
        cell = self._cell(row, "category", poisoned)
        text = cell_text(cell.value) if cell is not None else None
        value = enum_value(self.enums.get("community", {}), text) if text else None
        if value is not None and "category" in result.values:
            result.values["community"] = value

    # -- structure ----------------------------------------------------------------------------

    def _section(  # noqa: PLR0911  - one early return per input shape keeps the table-driven rules readable
        self, row: SheetRow, poisoned: set[int], result: RowResult
    ) -> None:
        combined = self._cell(row, "class_section", poisoned)
        class_cell = self._cell(row, "class", poisoned)
        section_cell = self._cell(row, "section", poisoned)
        if combined is None and class_cell is None and section_cell is None:
            return
        if not self.ctx.has_current_year:
            result.errors.append(issue("class", "no_current_academic_year"))
            return
        class_text = cell_text((combined or class_cell or Cell(None)).value)
        field_name = "class_section" if combined is not None else "class"
        if class_text is None:
            result.errors.append(issue("class", "missing"))
            return
        section_text = cell_text(section_cell.value) if section_cell is not None else None
        # A column headed "Class" often holds "9-A", and one for both just "IX" (FR-QA5-026).
        class_id = self.ctx.classes.resolve_class(class_text)
        if class_id is None:
            pair = self.ctx.classes.resolve_class_section(class_text)
            own = self.ctx.classes.section_name(section_text) if section_text else None
            if pair is None or (own and own != pair[1].casefold()):
                result.errors.append(issue(field_name, "class_not_found"))
                return
            class_id, section_text = pair
            if section_text.casefold() not in self.sections_by_class.get(class_id, {}) and (
                re.fullmatch(r"[IVXivx]+", class_text.strip())
            ):
                # "VII" in a school without it is no section I of Class VI.
                result.errors.append(issue(field_name, "class_not_found"))
                return
        sections = self.sections_by_class.get(class_id, {})
        if section_text is None and len(sections) != 1:
            result.errors.append(issue("section" if combined is None else field_name, "missing"))
            return
        # FR-FIT-014: a class with one section is written without it.
        section = next(iter(sections.values())) if section_text is None else None
        if section_text is not None:
            section = sections.get(section_text.casefold()) or sections.get(
                self.ctx.classes.section_name(section_text)
            )
        if section is None:
            result.errors.append(
                issue("section" if combined is None else field_name, "section_not_found")
            )
            return
        result.section_id = section.id
        result.class_label = section.label

    # -- row ----------------------------------------------------------------------------------

    def _find_student(self, row: SheetRow, poisoned: set[int], result: RowResult) -> None:
        """The row's student by admission number, else (a UDISE+ list) by PEN, name or pick."""
        ctx = self.ctx
        admission = result.values.get("admission_no")
        adm_index = self.by_target.get("admission_no")
        adm_poisoned = adm_index is not None and adm_index in poisoned
        unmatched = (
            admission is None
            and not adm_poisoned
            and not any(e["field"] == "admission_no" for e in result.errors)
        )
        if unmatched and ctx.match_by_pen:
            self._match(row.row_no, result)
            if result.skipped:
                return
        elif unmatched:
            result.errors.append(issue("admission_no", "missing"))
        result.admission_no = admission
        if admission is not None:
            self._by_admission(admission, result)

    def row(self, row: SheetRow) -> RowResult:
        ctx = self.ctx
        result = RowResult(row_no=row.row_no)
        poisoned = self._scan(row, result)
        for key, spec in ctx.specs.items():
            if key not in self.by_target:
                continue
            cell = self._cell(row, key, poisoned)
            if cell is None:
                continue
            value = self._value(spec, cell, result)
            if value is not None:
                result.values[key] = value
        self._names(row, poisoned, result)
        self._community(row, poisoned, result)
        roll = self._cell(row, "roll_no", poisoned)
        if roll is not None:
            result.roll_no = self._text("roll_no", roll, result)
        self._section(row, poisoned, result)
        if ctx.source in self.cfg.parents.sources:
            self._parents(row, poisoned, result)

        if ctx.other_school_number:
            self._by_own_number(row, poisoned, result)
        else:
            self._find_student(row, poisoned, result)
        if result.skipped:
            # Skipped by a person: nothing of it is added, so only a full Aadhaar number in the
            # file still counts against the row (invariant 4).
            result.errors = [e for e in result.errors if e["code"] == AADHAAR_CODE]
            result.warnings = []
            return result
        self._national_ids(result)
        if not ctx.records_admission_no and "admission_no" in result.values:
            # Match key only: the admission number cannot be recorded from this source.
            result.values.pop("admission_no")
        for key in self.cfg.required_always:
            if key != "admission_no" and key not in result.values and not _has_error(result, key):
                result.errors.append(issue(key, "missing"))
        return result

    def _parent_text(
        self, row: SheetRow, target: str, poisoned: set[int], result: RowResult
    ) -> str | None:
        cell = self._cell(row, target, poisoned)
        if cell is None or is_blank(cell_text(cell.value), self.cfg.parents):
            return None
        return self._text(target, cell, result)

    def _parent_phone(
        self, row: SheetRow, target: str, poisoned: set[int], result: RowResult
    ) -> str | None:
        cell = self._cell(row, target, poisoned)
        if cell is None:
            return None
        number, problem = parse_phone(cell.value, self.cfg.parents)
        if problem is not None:
            key = AADHAAR_MESSAGE_KEY if problem == AADHAAR_CODE else None
            result.errors.append(issue(target, problem, key))
        return number

    def _parents(self, row: SheetRow, poisoned: set[int], result: RowResult) -> None:
        """FR-IMP-043: what the row says about the father, the mother and another guardian. The
        register name columns are read once, as the attribute's own checks left them."""
        cells = result.parent_cells
        for relationship in RELATIONSHIPS:
            if relationship == "guardian":
                name = self._parent_text(row, NAME_TARGETS[relationship], poisoned, result)
            else:
                name = result.values.get(NAME_TARGETS[relationship])
                name = None if is_blank(name, self.cfg.parents) else name
            phone = self._parent_phone(row, PHONE_TARGETS[relationship], poisoned, result)
            address = self._parent_text(row, ADDRESS_TARGETS[relationship], poisoned, result)
            if name is None and phone is None and address is None:
                continue
            cells.people.append(
                ParentCells(
                    relationship=relationship,
                    name=name,
                    phone=phone,
                    phone_field=PHONE_TARGETS[relationship],
                    address=address,
                    explicit=relationship == "guardian" or phone is not None or address is not None,
                )
            )
        cells.contact_phone = self._parent_phone(row, CONTACT_PHONE, poisoned, result)
        primary = self._parent_text(row, PRIMARY_CONTACT, poisoned, result)
        if primary is not None:
            cells.primary = parse_relationship(primary, self.cfg.parents)
            if cells.primary is None:
                result.errors.append(issue(PRIMARY_CONTACT, "not_a_parent"))

    def _by_own_number(self, row: SheetRow, poisoned: set[int], result: RowResult) -> None:
        """FR-IMP-040: the file's admission number is another school's, so the student is found by
        this school's number in its own column, else by a PEN held here; never by a guess and
        never as a new record."""
        ctx = self.ctx
        index = self.by_target.get(OWN_ADMISSION_NO)
        if index is not None and index in poisoned:
            return  # the cell already has its error (a formula or a full Aadhaar number)
        cell = self._cell(row, OWN_ADMISSION_NO, poisoned)
        if cell is not None:
            spec = ctx.specs.get("admission_no")
            own = self._text(OWN_ADMISSION_NO, cell, result, spec.max_length if spec else None)
            if own is None:
                return
            result.admission_no = own
            existing = ctx.existing.get(admission_key(own))
            if existing is not None:
                result.match_basis = "admission_no"
                self._update_row(existing, result)
            elif admission_key(own) in ctx.unreachable_admission_keys:
                result.errors.append(issue(OWN_ADMISSION_NO, "student_out_of_scope"))
            else:
                result.errors.append(issue(OWN_ADMISSION_NO, TC_NO_MATCH_CODE))
            return
        if not self._by_pen(result):
            result.errors.append(issue(OWN_ADMISSION_NO, TC_UNKNOWN_CODE))

    def _by_admission(self, admission: str, result: RowResult) -> None:
        ctx = self.ctx
        existing = ctx.existing.get(admission_key(admission))
        if existing is not None:
            result.match_basis = "admission_no" if ctx.match_by_pen else None
            self._update_row(existing, result)
        elif admission_key(admission) in ctx.unreachable_admission_keys:
            result.errors.append(issue("admission_no", "student_out_of_scope"))
        elif admission.isdecimal() and admission.lstrip("0") in ctx.digit_numbers:
            # Excel dropped the zeros (0457 -> 457): a second record of the same child otherwise.
            result.errors.append(issue("admission_no", "admission_no_zeros"))
        else:
            self._create_row(result)

    def _match(self, row_no: int, result: RowResult) -> None:
        """FO-04 (FR-UDI-011..FR-UDI-014): find the student of a row without an admission
        number. Never creates a student; a row with no single match waits for a person."""
        ctx = self.ctx
        pick = ctx.row_matches.get(row_no)
        if pick == SKIP:
            result.match_basis = "skipped"
            result.skipped = True
            return
        if pick is not None:
            picked = ctx.reachable.get(pick)
            if picked is None:
                result.errors.append(issue("student", PICK_GONE_CODE, "errors.udise_pick_gone"))
                return
            result.match_basis = "picked"
            self._update_row(picked, result)
            return
        if self._by_pen(result):
            return
        name, dob = result.values.get("full_name"), result.values.get("dob")
        class_id = self.class_of_section.get(result.section_id or "")
        found: tuple[str, ...] = ()
        if name and dob and class_id:
            found = ctx.identity_index.get((name_key(name), dob, class_id), ())
        if len(found) == 1 and found[0] in ctx.reachable:
            result.match_basis = "name_dob_class"
            self._update_row(ctx.reachable[found[0]], result)
        elif len(found) > 1:
            result.errors.append(issue("student", AMBIGUOUS_CODE, "errors.udise_match_ambiguous"))
        else:
            result.errors.append(issue("student", UNMATCHED_CODE, "errors.udise_unmatched"))

    def _by_pen(self, result: RowResult) -> bool:
        """Match the row to the current student holding its PEN; False when nobody here does."""
        ctx = self.ctx
        pen = result.values.get("udise_pen")
        holder = ctx.national_ids.get("udise_pen", {}).get(pen) if pen else None
        if holder is None:
            return False
        existing = ctx.reachable.get(holder)
        if existing is None:
            result.errors.append(issue("udise_pen", "student_out_of_scope"))
            return True
        result.match_basis = "pen_verified" if pen in ctx.verified_pens else "pen"
        self._update_row(existing, result)
        return True

    def _national_ids(self, result: RowResult) -> None:
        """FR-IMP-010: a PEN or APAAR ID already on another active record of the school is a row
        error naming that record (``student_id``) when the importer may read it (SEC-042): open
        it, or import the child into UDISE+ by PEN, instead of creating a second record
        (FR-STU-018)."""
        for key in NATIONAL_ID_KEYS:
            value = result.values.get(key)
            holder = self.ctx.national_ids.get(key, {}).get(value) if value else None
            if holder is not None and holder != result.student_id:
                problem = issue(key, NATIONAL_ID_CODE, f"errors.{key}_in_use")
                if holder in self.ctx.visible_holders:
                    problem["student_id"] = holder
                result.errors.append(problem)

    def _create_row(self, result: RowResult) -> None:
        ctx = self.ctx
        result.action = "create"
        if not ctx.creates:
            result.errors.append(issue("admission_no", "no_matching_student"))
            return
        if not ctx.can_create:
            result.errors.append(issue("admission_no", "student_create_not_permitted"))
        required = (
            *self.cfg.required_create,
            *self.cfg.required_create_by_source.get(ctx.source, ()),
        )
        for key in required:
            if key not in result.values and not _has_error(result, key):
                result.errors.append(issue(key, "missing"))
        if result.section_id is None:
            if ctx.allowed_sections is not None and not _has_error(
                result, "class", "section", "class_section"
            ):
                result.errors.append(issue("section", "section_required"))
            elif not _has_error(result, "class", "section", "class_section"):
                result.warnings.append(issue("section", "no_section"))
        elif ctx.allowed_sections is not None and result.section_id not in ctx.allowed_sections:
            result.errors.append(issue("section", "section_out_of_scope"))

    def _update_row(self, existing: ExistingStudent, result: RowResult) -> None:
        result.action = "update"
        result.student_id = existing.id
        if not self.ctx.can_update_sensitive and existing.id not in self.ctx.sensitive_students:
            for key in result.values:
                spec = self.ctx.specs.get(key)
                if spec is not None and spec.sensitive:
                    result.errors.append(issue(key, "sensitive_update_not_permitted"))
            # A parent's number and address are C3 too (docs/05 §8): the whole row waits, its
            # names included, as for any other restricted value (FR-IMP-049).
            for key in result.parent_cells.drop_sensitive():
                result.errors.append(issue(key, "sensitive_update_not_permitted"))
        admission, recorded_no = result.values.get("admission_no"), existing.recorded_admission_no
        if admission and recorded_no and admission_key(admission) == admission_key(recorded_no):
            # One number whatever its case (D53): capitals typed another way are no change, and
            # the recorded form stays (BR-01).
            result.values["admission_no"] = recorded_no
        if self.ctx.source == ANCHOR_SOURCE:
            for key, value in result.values.items():
                spec = self.ctx.specs[key]
                recorded = existing.anchor_values.get(key)
                if spec.is_identity and recorded is not None and recorded != value:
                    result.errors.append(issue(key, "identity_change_required"))
        if result.section_id is not None and result.section_id != existing.section_id:
            result.warnings.append(issue("section", "enrolment_unchanged"))
        elif result.roll_no is not None and result.roll_no != existing.roll_no:
            result.warnings.append(issue("roll_no", "roll_no_unchanged"))
        if self.ctx.allowed_sections is not None and (
            existing.section_id is None or existing.section_id not in self.ctx.allowed_sections
        ):
            result.errors.append(issue("admission_no", "student_out_of_scope"))


def _has_error(result: RowResult, *fields: str) -> bool:
    return any(e["field"] in fields for e in result.errors)


def validate_sheet(
    sheet: Sheet, mapping: Mapping[str, str], ctx: ValidationContext
) -> ValidationResult:
    validator = _RowValidator(sheet, mapping, ctx)
    rows = [validator.row(r) for r in sheet.rows]
    _duplicate_admission_numbers(
        rows, OWN_ADMISSION_NO if ctx.other_school_number else "admission_no"
    )
    _same_student_twice(rows)
    # FR-IMP-010: one PEN or APAAR ID on two rows is one child entered twice.
    for key in NATIONAL_ID_KEYS:
        by_value: dict[str, list[RowResult]] = {}
        for result in rows:
            value = result.values.get(key)
            if value:
                by_value.setdefault(value, []).append(result)
        for members in by_value.values():
            for result in members if len(members) > 1 else ():
                other = next(m.row_no for m in members if m.row_no != result.row_no)
                result.errors.append(issue(key, "duplicate_in_file", ref=other))
    if ctx.source in ctx.config.parents.sources:
        _plan_parents(rows, ctx)
    stats = {
        "rows": len(rows),
        "valid": 0,
        "errors": 0,
        "warnings": 0,
        "create": 0,
        "update": 0,
        "formula_cells": sheet.formula_cells,
        "aadhaar_cells": 0,
        "ambiguous_dates": 0,
    }
    for result in rows:
        result.status = _status(result)
        if result.status == "skipped":
            continue
        stats["valid" if result.status == "valid" else "errors"] += 1
        stats["warnings"] += 1 if result.warnings else 0
        if result.status == "valid" and result.action is not None:
            stats[result.action] += 1
        stats["aadhaar_cells"] += sum(1 for e in result.errors if e["code"] == AADHAAR_CODE)
        stats["ambiguous_dates"] += sum(1 for w in result.warnings if w["code"] == "ambiguous_date")
    stats.update(_match_stats(rows) if ctx.match_by_pen else {})
    if any(r.parents for r in rows):
        stats.update(plan_stats([p for r in rows if r.status == "valid" for p in r.parents]))
    return ValidationResult(rows, stats)


def _plan_parents(rows: Sequence[RowResult], ctx: ValidationContext) -> None:
    planned: list[tuple[RowResult, PlannedRow]] = []
    for r in rows:
        if not r.skipped:
            row = PlannedRow(r.parent_cells, r.student_id, r.section_id, r.errors, r.warnings)
            planned.append((r, row))
    plan_rows([row for _, row in planned], ctx.parents, ctx.config.parents)
    for result, row in planned:
        result.parents = row.plans


def _status(result: RowResult) -> RowStatus:
    if result.errors:
        return "error"
    return "skipped" if result.skipped else "valid"


def _duplicate_admission_numbers(rows: Sequence[RowResult], field_name: str) -> None:
    groups: dict[str, list[RowResult]] = {}
    for result in rows:
        if result.admission_no:
            groups.setdefault(admission_key(result.admission_no), []).append(result)
    for members in groups.values():
        if len(members) < 2:
            continue
        for result in members:
            other = next(m.row_no for m in members if m.row_no != result.row_no)
            result.errors.append(issue(field_name, "duplicate_in_file", ref=other))


def _same_student_twice(rows: Sequence[RowResult]) -> None:
    """FO-04 (FR-UDI-014): two rows matched to one student without an admission number (by
    PEN, name or a person's pick) are one child listed twice; neither row is added. A row that
    matched by admission number counts too when another row reached the same student another
    way; rows sharing one admission number are already ``duplicate_in_file``."""
    by_student: dict[str, list[RowResult]] = {}
    for result in rows:
        if result.student_id and result.match_basis is not None:
            by_student.setdefault(result.student_id, []).append(result)
    for members in by_student.values():
        if len(members) < 2 or all(m.match_basis == "admission_no" for m in members):
            continue
        for result in members:
            other = next(m.row_no for m in members if m.row_no != result.row_no)
            result.errors.append(issue("student", "duplicate_student_in_file", ref=other))


def _match_stats(rows: Sequence[RowResult]) -> dict[str, int]:
    """FO-04 (FR-UDI-012): how many valid rows matched on each basis, how many a person
    skipped, and how many wait for a person's decision."""
    stats = {f"matched_{b}": 0 for b in ("admission_no", "picked", "pen_verified", "pen")}
    stats.update(matched_name_dob_class=0, skipped=0, to_review=0)
    for result in rows:
        if result.status == "skipped":
            stats["skipped"] += 1
        elif result.status == "valid" and result.match_basis:
            stats[f"matched_{result.match_basis}"] += 1
        elif any(e["code"] in REVIEW_CODES for e in result.errors):
            stats["to_review"] += 1
    return stats


__all__ = [
    "AADHAAR_CODE",
    "AMBIGUOUS_CODE",
    "ANCHOR_SOURCE",
    "ERROR_VALUE_CODE",
    "FORMULA_CODE",
    "NATIONAL_ID_CODE",
    "NATIONAL_ID_KEYS",
    "PICK_GONE_CODE",
    "REVIEW_CODES",
    "SKIP",
    "TC_NO_MATCH_CODE",
    "TC_UNKNOWN_CODE",
    "UNMATCHED_CODE",
    "AttributeSpec",
    "ExistingStudent",
    "MatchBasis",
    "RowResult",
    "SectionInfo",
    "ValidationContext",
    "ValidationResult",
    "admission_key",
    "allowed_targets",
    "is_full_aadhaar",
    "is_sensitive",
    "issue",
    "mapping_problems",
    "name_key",
    "validate_sheet",
]
