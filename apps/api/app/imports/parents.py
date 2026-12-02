"""Parents in a student spreadsheet (FR-IMP-043..FR-IMP-054; lead decision D109). Pure.

A row may name the student's father, mother and another guardian, each with a mobile number and
an address. Names of the father and mother come from the register columns (``father_name``,
``mother_name``): one column then feeds both the register value (its own rules, BR-01) and the
parent on the student's record. What this module decides, and never does:

- :func:`heading_target` reads a column heading word by word ("Father's Mobile No.", "Parent Ph",
  "WhatsApp No"): every word must be known, so "Emergency contact" is never taken for a parent's.
- :func:`parse_phone` accepts what typing by hand accepts. Excel's ``9876543210.0`` and
  ``9.876543210E+09`` are recovered because every digit is there; ``9.87E+09`` is refused.
- :func:`plan_rows` compares the rows with the parents on record. It adds people, links one
  person to brothers and sisters (same name AND same number) and fills a missing number or
  address. It never changes or merges anybody: another number is a warning and the recorded one
  stays, another name for the same relationship waits for a person (invariant 6).
- A number is contact details only: nothing here knows about opt-ins or consents.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, cast

from app.core.phones import mobile_digits
from app.core.redaction import contains_full_aadhaar
from app.core.textnorm import comparison_key
from app.imports.config import ParentWords
from app.imports.sheet import CellValue
from app.imports.values import cell_text

Relationship = Literal["father", "mother", "guardian"]
RELATIONSHIPS: Final[tuple[Relationship, ...]] = ("father", "mother", "guardian")
NAME_TARGETS: Final[Mapping[Relationship, str]] = {
    "father": "father_name",  # the register attribute feeds both
    "mother": "mother_name",
    "guardian": "guardian_name",
}
PHONE_TARGETS: Final[Mapping[Relationship, str]] = {
    "father": "father_phone",
    "mother": "mother_phone",
    "guardian": "guardian_phone",
}
ADDRESS_TARGETS: Final[Mapping[Relationship, str]] = {
    "father": "father_address",
    "mother": "mother_address",
    "guardian": "guardian_address",
}
CONTACT_PHONE: Final = "contact_phone"  # one number for the family, whose is not said
PRIMARY_CONTACT: Final = "primary_contact"
# Columns of their own (the two register names are ordinary attributes).
PARENT_TARGETS: Final[tuple[str, ...]] = (
    "father_phone",
    "father_address",
    "mother_phone",
    "mother_address",
    "guardian_name",
    "guardian_phone",
    "guardian_address",
    CONTACT_PHONE,
    PRIMARY_CONTACT,
)
# C3 (docs/05 §5.2, §8): never in a staged row, in the sheet view or in a log.
SENSITIVE_TARGETS: Final[frozenset[str]] = frozenset(
    (*PHONE_TARGETS.values(), *ADDRESS_TARGETS.values(), CONTACT_PHONE)
)
PHONE_COLUMNS: Final[tuple[str, ...]] = (*PHONE_TARGETS.values(), CONTACT_PHONE)
NAME_MAX: Final = 120
ADDRESS_MAX: Final = 500
NOT_PERMITTED: Final = "parents_not_permitted"

Issue = dict[str, str]


def _issue(field_name: str, code: str) -> Issue:
    return {"field": field_name, "code": code, "message_key": f"errors.{code}"}


def _kinds(tokens: Sequence[str], words: ParentWords) -> tuple[set[str], set[str]] | None:
    """(kinds of word, people named); ``None`` when a word is not known."""
    kinds: set[str] = set()
    people: set[str] = set()
    for token in tokens:
        if token in words.who:
            people.add(words.who[token])
            continue
        kind = next(
            (
                k
                for k in ("phone", "contact", "number", "name", "address", "main")
                if token in getattr(words, k)
            ),
            None,
        )
        if kind is None:
            return None
        kinds.add(kind)
    return kinds, people


def heading_target(heading: str, words: ParentWords) -> str | None:
    """The parent column a normalised heading names, or ``None``. Every word must be known."""
    read = _kinds([t for t in heading.split() if t not in words.filler], words)
    if read is None:
        return None
    kinds, people = read
    one = next(iter(people)) if len(people) == 1 else None
    person = one if one in RELATIONSHIPS else None
    other = bool(people) and people <= {"guardian", "parent"}
    if "address" in kinds:
        return ADDRESS_TARGETS[person] if person and kinds <= {"address", "contact"} else None
    if "name" in kinds:
        # The father's and mother's names are register columns.
        return "guardian_name" if other and kinds == {"name"} else None
    if "main" in kinds and not kinds & {"phone", "number"}:
        return PRIMARY_CONTACT if people or "contact" in kinds else None
    if kinds & {"phone", "contact"}:
        return PHONE_TARGETS[person] if person and "main" not in kinds else CONTACT_PHONE
    return "guardian_name" if other and not kinds else None


# --- cells ----------------------------------------------------------------------------------------

_SCIENTIFIC: Final = re.compile(r"([0-9])(?:\.([0-9]+))?[eE]\+?0*([0-9]{1,2})")
_TRAILING_ZERO: Final = re.compile(r"(\+?[0-9][0-9 ()-]*)\.0+")
_SEVERAL: Final = re.compile(r"[/,;|&]|\bor\b|\band\b", re.IGNORECASE)
_SEPARATORS: Final = re.compile(r"[\s().-]")
# What is left of a number Excel shortened to 9.87654E+09 and somebody saved again.
_ROUNDED_NUMBER: Final = re.compile(r"[1-9][0-9]*0{4}")
_ROUNDED_TEXT: Final = re.compile(r"[1-9][0-9]*0{5}")
_TWO_NUMBERS: Final = 20  # digits: two mobile numbers side by side


def is_blank(text: str | None, words: ParentWords) -> bool:
    """Nothing, or what an office writes for nothing ("NA", "-", "Nil")."""
    if text is None:
        return True
    return re.sub(r"[\s.]", "", text).casefold() in words.blank


def _exact_digits(text: str) -> str | None:
    """The number as digits; ``None`` when Excel dropped some of them (``9.87E+09``)."""
    match = _SCIENTIFIC.fullmatch(text)
    if match is not None:
        digits = match.group(1) + (match.group(2) or "")
        return digits if len(digits) == int(match.group(3)) + 1 else None
    trailing = _TRAILING_ZERO.fullmatch(text)
    return trailing.group(1) if trailing is not None else text


def parse_phone(value: CellValue, words: ParentWords) -> tuple[str | None, str | None]:  # noqa: PLR0911  - one early return per input shape
    """``(10 digits, None)``, ``(None, None)`` for an empty cell, else ``(None, error code)``."""
    shown = cell_text(value)
    if shown is None or is_blank(shown, words):
        return None, None
    text = _exact_digits(shown.lstrip("'"))
    if text is None:
        return None, "phone_rounded"
    if contains_full_aadhaar(text) and mobile_digits(text) is None:
        return None, "aadhaar_full_number_rejected"
    compact = _SEPARATORS.sub("", text)
    typed_as_number = isinstance(value, int | float)
    rounded = _ROUNDED_NUMBER if typed_as_number else _ROUNDED_TEXT
    if rounded.fullmatch(compact) and mobile_digits(text) is not None:
        return None, "phone_rounded"
    parts = [p for p in (p.strip() for p in _SEVERAL.split(text)) if p]
    if len(parts) > 1:
        numbers = {mobile_digits(p) for p in parts}
        if None in numbers:
            return None, "invalid_phone"
        return (numbers.pop(), None) if len(numbers) == 1 else (None, "phone_several")
    if len(compact.lstrip("+")) >= _TWO_NUMBERS:
        return None, "phone_several"
    number = mobile_digits(text)
    return (number, None) if number is not None else (None, "invalid_phone")


def parse_relationship(text: str, words: ParentWords) -> Relationship | None:
    found = words.relationships.get(re.sub(r"[\s.]", "", text).casefold())
    return cast("Relationship | None", found)


# --- what is on record ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParentOnRecord:
    """A parent of a student of the file, for comparing only (values are never shown)."""

    guardian_id: str
    relationship: str
    name_key: str
    phone: str | None = None
    address: str | None = None
    is_primary: bool = False
    # Every child of this parent is in the importer's reach (else the details cannot change).
    in_reach: bool = True


@dataclass(frozen=True, slots=True)
class ParentBook:
    """What the importer may know and change about parents; ``None`` in the validation context
    when the importer cannot add parents at all."""

    of_student: Mapping[str, Sequence[ParentOnRecord]] = field(default_factory=dict)
    # (name key, number) -> parents of current students in reach: guardian id, relationships.
    by_contact: Mapping[tuple[str, str], Sequence[tuple[str, frozenset[str]]]] = field(
        default_factory=dict
    )
    # Existing students whose details the importer may change (``student.update_nonidentity``).
    students: Collection[str] = frozenset()
    # Sections of new students likewise; ``None`` = the whole school.
    sections: Collection[str] | None = None


# --- one row --------------------------------------------------------------------------------------


@dataclass(slots=True)
class ParentCells:
    """What one row says about one parent. ``explicit``: more than the register name column."""

    relationship: Relationship
    name: str | None = None
    phone: str | None = None
    phone_field: str = ""
    address: str | None = None
    explicit: bool = False


@dataclass(slots=True)
class RowParents:
    people: list[ParentCells] = field(default_factory=list)
    contact_phone: str | None = None
    primary: Relationship | None = None

    def explicit_fields(self) -> list[str]:
        """The parent columns this row fills (not the two register name columns)."""
        out = [p.phone_field for p in self.people if p.phone is not None]
        out += [ADDRESS_TARGETS[p.relationship] for p in self.people if p.address is not None]
        out += ["guardian_name" for p in self.people if p.relationship == "guardian" and p.name]
        if self.contact_phone is not None:
            out.append(CONTACT_PHONE)
        if self.primary is not None:
            out.append(PRIMARY_CONTACT)
        return out

    def drop_sensitive(self) -> list[str]:
        """Take the numbers and addresses out of the row (A-10: the importer may not write them to
        this student) and return the columns they came from, for the row's errors. Nothing is
        compared with the record then, so no warning tells what is recorded."""
        out = [p.phone_field for p in self.people if p.phone is not None]
        out += [ADDRESS_TARGETS[p.relationship] for p in self.people if p.address is not None]
        out += [CONTACT_PHONE] if self.contact_phone is not None else []
        for person in self.people:
            person.phone = person.address = None
        self.contact_phone = None
        return out


ParentAction = Literal["new", "share", "fill", "same"]


@dataclass(slots=True)
class ParentPlan:
    """What adding the row does for one parent."""

    relationship: Relationship
    name: str | None
    phone: str | None
    address: str | None
    action: ParentAction
    guardian_id: str | None = None
    key: int | None = None  # a new person: the same key on several rows is one person
    primary: bool = False

    def staged(self) -> dict[str, Any]:
        """For ``sis.import_rows.parsed``: never a number or an address (C3)."""
        return {
            "relationship": self.relationship,
            "name": self.name,
            "has_phone": self.phone is not None,
            "action": self.action,
            "primary": self.primary,
        }


@dataclass(slots=True)
class _Known:
    plan: ParentPlan | None  # a person this file adds
    guardian_id: str | None
    relationships: set[str]


def same_person_allowed(one: str, other: str) -> bool:
    """A father and a mother are always two people (FR-ENQ-044)."""
    return {one, other} != {"father", "mother"}


def _deceased(name: str, words: ParentWords) -> bool:
    return comparison_key(name).split(" ", 1)[0].casefold() in words.deceased


class _RowPlanner:
    """Compares one row with the parents on record; appends its errors and warnings."""

    def __init__(
        self, row: PlannedRow, on_record: Sequence[ParentOnRecord], words: ParentWords
    ) -> None:
        self.cells = row.cells
        self.errors = row.errors
        self.warnings = row.warnings
        self.on_record = on_record
        self.words = words
        self.plans: list[ParentPlan] = []

    def _recorded(self, who: ParentCells) -> ParentOnRecord | None:
        """The recorded parent the cells are about: the same name, else the only one of that
        relationship when the row gives no name."""
        if who.name is None:
            found = [p for p in self.on_record if p.relationship == who.relationship]
            return found[0] if len(found) == 1 else None
        key = comparison_key(who.name)
        same = [
            p
            for p in self.on_record
            if p.name_key == key and same_person_allowed(p.relationship, who.relationship)
        ]
        same.sort(key=lambda p: p.relationship != who.relationship)
        return same[0] if same else None

    def _give_contact_phone(self) -> None:
        """One number without an owner belongs to the main contact: the one the row names, else
        the first of father, mother and guardian the row names, else the recorded one."""
        phone = self.cells.contact_phone
        if phone is None:
            return
        people = self.cells.people
        chosen = self.cells.primary
        owner = next(
            (p for p in people if (p.relationship == chosen if chosen else p.name is not None)),
            None,
        )
        if owner is None and chosen is not None:
            owner = ParentCells(chosen)
            people.append(owner)
        if owner is None:
            main = next((p for p in self.on_record if p.is_primary), None)
            if main is None and len(self.on_record) == 1:
                main = self.on_record[0]
            if main is None:
                self.errors.append(_issue(CONTACT_PHONE, "parent_name_missing"))
                return
            relationship = cast("Relationship", main.relationship)
            self._compare(ParentCells(relationship, None, phone, CONTACT_PHONE), main)
            return
        if owner.phone is None:
            owner.phone, owner.phone_field = phone, CONTACT_PHONE
        elif owner.phone != phone:
            self.warnings.append(_issue(CONTACT_PHONE, "contact_phone_not_used"))
        owner.explicit = True

    def _compare(self, who: ParentCells, recorded: ParentOnRecord) -> None:
        """A parent on record: a missing number or address is filled in, nothing is changed."""
        plan = next((p for p in self.plans if p.guardian_id == recorded.guardian_id), None)
        if plan is None:
            plan = ParentPlan(
                cast("Relationship", recorded.relationship),
                who.name,
                None,
                None,
                "same",
                guardian_id=recorded.guardian_id,
            )
            self.plans.append(plan)
        if who.phone is not None and who.phone != (recorded.phone or plan.phone):
            if recorded.phone or plan.phone:
                self.warnings.append(_issue(who.phone_field, "parent_phone_kept"))
            elif not recorded.in_reach:
                self.errors.append(_issue(who.phone_field, "parent_shared_out_of_reach"))
            else:
                plan.phone, plan.action = who.phone, "fill"
        if who.address is not None and who.address != (recorded.address or plan.address):
            where = ADDRESS_TARGETS[who.relationship]
            if recorded.address or plan.address:
                self.warnings.append(_issue(where, "parent_address_kept"))
            elif not recorded.in_reach:
                self.errors.append(_issue(where, "parent_shared_out_of_reach"))
            else:
                plan.address, plan.action = who.address, "fill"

    def _add(self, who: ParentCells, name: str) -> None:
        if len(name) > NAME_MAX:
            self.errors.append(_issue(NAME_TARGETS[who.relationship], "too_long"))
            return
        key = comparison_key(name)
        for plan in self.plans:
            if (
                plan.action == "new"
                and comparison_key(plan.name or "") == key
                and same_person_allowed(plan.relationship, who.relationship)
            ):
                # "Guardian: the father" again in the same row is one person (FR-ENQ-044).
                if plan.phone is None:
                    plan.phone = who.phone
                elif who.phone is not None and who.phone != plan.phone:
                    self.warnings.append(_issue(who.phone_field, "parent_phone_kept"))
                plan.address = plan.address or who.address
                return
        self.plans.append(ParentPlan(who.relationship, name, who.phone, who.address, "new"))

    def _person(self, who: ParentCells) -> None:
        recorded = self._recorded(who)
        if recorded is not None:
            self._compare(who, recorded)
            return
        name_field = NAME_TARGETS[who.relationship]
        if who.name is None:
            if who.phone is not None or who.address is not None:
                where = who.phone_field or ADDRESS_TARGETS[who.relationship]
                self.errors.append(_issue(where, "parent_name_missing"))
        elif any(p.relationship == who.relationship for p in self.on_record):
            # Another name for the same relationship is for a person to decide. The register
            # name alone never blocks the row: its own value is recorded as before.
            if who.explicit:
                self.errors.append(_issue(name_field, "parent_name_differs"))
            else:
                self.warnings.append(_issue(name_field, "parent_name_kept"))
        elif not who.explicit and _deceased(who.name, self.words):
            self.warnings.append(_issue(name_field, "parent_late_not_added"))
        else:
            self._add(who, who.name)

    def _choose_primary(self) -> None:
        chosen = self.cells.primary
        new = [p for p in self.plans if p.action == "new"]
        main = next((p for p in self.on_record if p.is_primary), None)
        if main is not None:
            if chosen is not None and chosen != main.relationship:
                self.warnings.append(_issue(PRIMARY_CONTACT, "primary_contact_kept"))
        elif chosen is not None:
            plan = next((p for p in self.plans if p.relationship == chosen), None)
            if plan is not None and plan.action == "new":
                plan.primary = True
            elif plan is not None:
                self.warnings.append(_issue(PRIMARY_CONTACT, "primary_contact_kept"))
            elif not self.errors:
                self.errors.append(_issue(PRIMARY_CONTACT, "primary_contact_missing"))
        elif new and not self.on_record:
            next((p for p in new if p.phone), new[0]).primary = True

    def plan(self) -> list[ParentPlan]:
        self._give_contact_phone()
        for who in sorted(self.cells.people, key=lambda p: RELATIONSHIPS.index(p.relationship)):
            self._person(who)
        self._choose_primary()
        return self.plans


# --- the whole file -------------------------------------------------------------------------------


@dataclass(slots=True)
class PlannedRow:
    """One row as :func:`plan_rows` needs it; ``errors`` and ``warnings`` are the row's own
    lists, ``plans`` is the result."""

    cells: RowParents
    student_id: str | None
    section_id: str | None
    errors: list[Issue]
    warnings: list[Issue]
    plans: list[ParentPlan] = field(default_factory=list)


class _Families:
    """Same name and same number as another child's parent: one person linked to both."""

    def __init__(self, book: ParentBook) -> None:
        self.book = book
        self.known: dict[tuple[str, str], list[_Known]] = {}
        self.filled: dict[str, ParentPlan] = {}
        self.next_key = 0

    def _people(self, contact: tuple[str, str]) -> list[_Known]:
        if contact not in self.known:
            self.known[contact] = [
                _Known(None, gid, set(relations))
                for gid, relations in self.book.by_contact.get(contact, ())
            ]
        return self.known[contact]

    def _fill(self, row: PlannedRow, plan: ParentPlan, guardian_id: str) -> None:
        """Two children's rows may fill in one shared parent: the first value counts."""
        first = self.filled.setdefault(guardian_id, plan)
        if first is plan:
            return
        if first.phone is None:
            first.phone = plan.phone
        elif plan.phone is not None and plan.phone != first.phone:
            where = PHONE_TARGETS[plan.relationship]
            row.warnings.append(_issue(where, "parent_phone_kept"))
        if first.address is None:
            first.address = plan.address
        elif plan.address is not None and plan.address != first.address:
            where = ADDRESS_TARGETS[plan.relationship]
            row.warnings.append(_issue(where, "parent_address_kept"))
        plan.phone = plan.address = None
        plan.action = "same"

    def _link(self, plan: ParentPlan, used_ids: set[str | None], used_keys: set[int]) -> None:
        """A new person: an already known one with this name and number, else a new key."""
        people: list[_Known] = []
        if plan.phone is not None and plan.name is not None:
            people = self._people((comparison_key(plan.name), plan.phone))
            for known in people:
                if not all(same_person_allowed(r, plan.relationship) for r in known.relationships):
                    continue
                if known.plan is None and known.guardian_id not in used_ids:
                    plan.action, plan.guardian_id = "share", known.guardian_id
                elif known.plan is not None and known.plan.key not in used_keys:
                    known.plan.address = known.plan.address or plan.address
                    plan.action, plan.key = "share", known.plan.key
                else:
                    continue
                known.relationships.add(plan.relationship)
                return
        self.next_key += 1
        plan.key = self.next_key
        people.append(_Known(plan, None, {plan.relationship}))

    def add(self, row: PlannedRow) -> None:
        on_record = self.book.of_student.get(row.student_id or "", ())
        used_ids: set[str | None] = {p.guardian_id for p in on_record}
        used_keys: set[int] = set()
        for plan in row.plans:
            if plan.action == "fill" and plan.guardian_id is not None:
                name_key = next(
                    (p.name_key for p in on_record if p.guardian_id == plan.guardian_id), ""
                )
                if plan.phone is not None:
                    self._people((name_key, plan.phone)).append(
                        _Known(None, plan.guardian_id, {plan.relationship})
                    )
                self._fill(row, plan, plan.guardian_id)
            elif plan.action == "new":
                self._link(plan, used_ids, used_keys)
                used_ids.add(plan.guardian_id)
                if plan.key is not None:
                    used_keys.add(plan.key)


def _in_reach(row: PlannedRow, book: ParentBook) -> bool:
    if row.student_id is not None:
        return row.student_id in book.students
    return book.sections is None or row.section_id in book.sections


def plan_rows(rows: Sequence[PlannedRow], book: ParentBook | None, words: ParentWords) -> None:
    """Plan every row's parents, then link brothers and sisters across the rows that can be
    added. Errors and warnings go on the rows."""
    for row in rows:
        fields = row.cells.explicit_fields()
        if book is None or not _in_reach(row, book):
            # The register names are recorded as before; parent columns are all or nothing.
            if fields:
                row.errors.append(_issue(fields[0], NOT_PERMITTED))
        elif row.cells.people or fields:
            on_record = book.of_student.get(row.student_id or "", ())
            row.plans = _RowPlanner(row, on_record, words).plan()
    if book is None:
        return
    families = _Families(book)
    for row in rows:
        if not row.errors:
            families.add(row)


def plan_stats(plans: Collection[ParentPlan]) -> dict[str, int]:
    """Counts for the summary: new people, links to a brother's or sister's parent, numbers."""
    return {
        "parents_new": sum(1 for p in plans if p.action == "new"),
        "parents_shared": sum(1 for p in plans if p.action == "share"),
        "parent_numbers": sum(1 for p in plans if p.phone and p.action in ("new", "fill")),
    }


__all__ = [
    "ADDRESS_MAX",
    "ADDRESS_TARGETS",
    "CONTACT_PHONE",
    "NAME_MAX",
    "NAME_TARGETS",
    "NOT_PERMITTED",
    "PARENT_TARGETS",
    "PHONE_COLUMNS",
    "PHONE_TARGETS",
    "PRIMARY_CONTACT",
    "SENSITIVE_TARGETS",
    "ParentBook",
    "ParentCells",
    "ParentOnRecord",
    "ParentPlan",
    "PlannedRow",
    "RowParents",
    "heading_target",
    "is_blank",
    "parse_phone",
    "parse_relationship",
    "plan_rows",
    "plan_stats",
]
