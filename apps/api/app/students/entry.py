"""Typing a child into the records at the counter (FR-FIT-005..FR-FIT-008).

What the office asks while it fills the admission form: which number is next in the register, is
this child already here, are the parents on record with a brother or sister. And filling several
columns of the register at once for a child who is already in SchoolOS.

Everything here suggests; nothing is merged, linked or corrected by itself (invariant 6). Phone
numbers come in the request body, are compared by blind index and are never answered, logged or
audited. Every child named in an answer is one the caller may read.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from typing import Final

from sqlalchemy.orm import Session

from app.authz.context import UserContext
from app.core.errors import ValidationFailed
from app.core.phones import mobile_digits
from app.core.textnorm import comparison_key, phonetic_key
from app.students import repository as repo
from app.students import service as students
from app.students.definitions import error, reject_full_aadhaar
from app.students.entry_schemas import (
    ChildRef,
    DetailsIn,
    DetailsRecorded,
    EntryCheckIn,
    EntryCheckOut,
    FamilyOut,
    FamilyParentOut,
    NextNumberOut,
    SameChildOut,
)
from app.students.schemas import StudentSummary
from app.students.search import search_config

MAX_SHOWN: Final = 5


def next_admission_number(session: Session) -> NextNumberOut:
    """The number after the last one of the register's latest series, or ``None``. Only a proposal:
    the office checks it against the paper register and may type another one (BR-01)."""
    return NextNumberOut(admission_no=students.suggest_admission_number(session))


def check_entry(session: Session, ctx: UserContext, data: EntryCheckIn) -> EntryCheckOut:
    """Children who look like the one being typed, and families it may belong to (FR-FIT-006,
    FR-FIT-007). Read-only."""
    reject_full_aadhaar({"full_name": data.full_name, "father_name": data.father_name})
    return EntryCheckOut(
        same_child=_same_child(session, ctx, data), families=_families(session, ctx, data)
    )


def _same_child(session: Session, ctx: UserContext, data: EntryCheckIn) -> list[SameChildOut]:
    name = comparison_key(data.full_name) if data.full_name else ""
    if not name or (data.dob is None and data.father_name is None):
        return []
    found = repo.look_alike_students(
        session,
        name_key=name,
        name_phonetic=phonetic_key(data.full_name or ""),
        dob=data.dob,
        father_key=comparison_key(data.father_name) if data.father_name else None,
        threshold=search_config().part_threshold,
        limit=MAX_SHOWN + 1,
    )
    ids = [r.student_id for r in found if r.student_id != data.student_id]
    visible = students.summaries(session, ctx, ids)
    same_dob = {r.student_id for r in found if data.dob is not None and r.dob == data.dob}
    return [
        SameChildOut(
            **_child(visible[i]).model_dump(), reason="birth_date" if i in same_dob else "father"
        )
        for i in ids
        if i in visible
    ][:MAX_SHOWN]


def _child(row: StudentSummary) -> ChildRef:
    return ChildRef(
        student_id=row.id,
        display_name=row.display_name,
        admission_no=row.admission_no,
        status=row.status,
        class_section=row.class_section,
    )


def _families(session: Session, ctx: UserContext, data: EntryCheckIn) -> list[FamilyOut]:
    """Parents of children here with one of these numbers, or with both parents' names the same.
    Offered with every parent on those children's records, so one click links them all."""
    by_phone: set[uuid.UUID] = set()
    for phone in data.phones:
        digits = mobile_digits(phone)
        if digits is not None:
            by_phone.update(students.guardian_ids_by_phone(session, digits))
    children = {link.student_id for link in repo.guardian_links(session, by_phone)}
    by_names: set[uuid.UUID] = set()
    if data.father_name and data.mother_name:
        by_names = set(
            repo.students_with_parents(
                session, comparison_key(data.father_name), comparison_key(data.mother_name)
            )
        )
    wanted = (children | by_names) - {data.student_id}
    families = _group(session, ctx, wanted, by_phone)
    if data.student_id is None:
        return families
    # Parents this child has already are nothing to link: the first one refused the whole press.
    own = {g.id for g, _ in repo.guardian_links_of(session, [data.student_id])}
    left = [
        f.model_copy(update={"parents": [p for p in f.parents if p.guardian_id not in own]})
        for f in families
    ]
    return [f for f in left if f.parents]


def _group(
    session: Session,
    ctx: UserContext,
    child_ids: Collection[uuid.UUID],
    by_phone: Collection[uuid.UUID],
) -> list[FamilyOut]:
    """One entry per set of children who share a parent record."""
    visible = students.summaries(session, ctx, child_ids)
    parents: dict[uuid.UUID, dict[uuid.UUID, FamilyParentOut]] = {}
    for guardian, link in repo.guardian_links_of(session, list(visible)):
        parents.setdefault(link.student_id, {})[guardian.id] = FamilyParentOut(
            guardian_id=guardian.id,
            full_name=guardian.full_name,
            relationship=link.relationship,
            relation_detail=link.relation_detail,
            is_primary=link.is_primary,
        )
    groups: list[tuple[set[uuid.UUID], dict[uuid.UUID, FamilyParentOut]]] = []
    for child_id, own in parents.items():
        members, shared = {child_id}, dict(own)
        for group in [g for g in groups if g[1].keys() & own.keys()]:
            members |= group[0]
            shared = {**group[1], **shared}
            groups.remove(group)
        groups.append((members, shared))
    out = [
        FamilyOut(
            reason="phone" if shared.keys() & set(by_phone) else "parents_names",
            children=[
                _child(visible[i])
                for i in sorted(members, key=lambda i: (visible[i].display_name or "", str(i)))
            ],
            parents=sorted(shared.values(), key=lambda p: (not p.is_primary, p.full_name)),
        )
        for members, shared in groups
    ]
    out.sort(key=lambda f: (f.reason != "phone", f.children[0].display_name or ""))
    return out[:MAX_SHOWN]


def record_details(
    session: Session,
    ctx: UserContext,
    student_id: uuid.UUID,
    data: DetailsIn,
    *,
    expected_version: int,
) -> DetailsRecorded:
    """Record several details of one child in one transaction (FR-FIT-008): all or none. Each is
    recorded exactly as ``students.record_value`` would (source, history, audit, restricted values
    encrypted), under ``student.update_nonidentity`` and its scope."""
    seen: set[tuple[str, str]] = set()
    recorded = 0
    version: int | None = expected_version
    for i, item in enumerate(data.values):
        if (item.attribute_key, item.source) in seen:
            raise ValidationFailed([error(f"values.{i}", "duplicate_value")])
        seen.add((item.attribute_key, item.source))
        try:
            result = students.record_value_in(
                session, ctx, student_id, item, expected_version=version
            )
        except ValidationFailed as exc:
            raise ValidationFailed(
                [{**e, "field": f"values.{i}.{e.get('field', 'value')}"} for e in exc.errors],
                str(exc),
            ) from None
        recorded += int(result.student_version != version)
        version = result.student_version
    return DetailsRecorded(
        student_id=student_id, student_version=version or expected_version, recorded=recorded
    )
