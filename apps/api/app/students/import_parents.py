"""Parents added by a spreadsheet import, many at once (FR-IMP-043..FR-IMP-054; D109).

The rules are those of ``students.service.add_guardian`` and ``update_guardian``: the same
permission and reach, numbers and addresses encrypted with the same cells and blind index, the
same audit events per parent. Only the number of statements differs: a school's 2,500 students
with two parents each are read and written in chunks (NFR-PERF-004).
``app.imports`` decides who is new, shared or filled in; this module writes exactly that, says
what it wrote (:class:`ParentOutcome`, kept with the import row) and takes exactly that back.

Called only through the wrappers in ``students.service``, which pass ``reach``: the students the
caller may read AND change among the given ones. Numbers and addresses stay in memory; they are
never logged, never audited and never in an error.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import batched
from typing import Any, Final, Literal

from sqlalchemy.orm import Session

from app.audit import service as audit
from app.core.errors import Conflict, NotFound, PreconditionFailed
from app.core.ids import new_id
from app.core.logging import get_context
from app.core.textnorm import comparison_key
from app.students import crypto
from app.students import repository as repo
from app.students.definitions import normalize_phone, reject_full_aadhaar
from app.students.models import Guardian, StudentGuardian

Reach = Callable[[Collection[uuid.UUID]], Collection[uuid.UUID]]

TABLE: Final = "sis.guardians"
PHONE: Final = "phone_ciphertext"
ADDRESS: Final = "address_ciphertext"
PHONE_INDEX_PURPOSE: Final = "guardian_phone"
CHUNK: Final = 1000


# --- what is on record ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParentFact:
    """A parent linked to a student, for comparing with a file. ``phone`` and ``address`` are
    decrypted in memory for the comparison only: never show, store or log them."""

    guardian_id: uuid.UUID
    student_id: uuid.UUID
    relationship: str
    full_name: str
    phone: str | None
    address: str | None
    is_primary: bool
    in_reach: bool  # every child of this parent is in the caller's reach


@dataclass(frozen=True, slots=True)
class ContactFact:
    """A parent of a current student in reach whose number is in the file."""

    guardian_id: uuid.UUID
    full_name: str
    phone: str
    relationships: frozenset[str]


@dataclass(frozen=True, slots=True)
class ParentFacts:
    of_students: tuple[ParentFact, ...]
    contacts: tuple[ContactFact, ...]


def _plain(session: Session, tenant_id: uuid.UUID, g: Guardian, column: str) -> str | None:
    blob: bytes | None = getattr(g, column)
    if blob is None:
        return None
    return crypto.decrypt_value(
        session, blob, table=TABLE, column=column, row_id=g.id, tenant_id=tenant_id
    )


def facts(
    session: Session,
    reach: Reach,
    *,
    student_ids: Collection[uuid.UUID],
    phones: Collection[str],
    addresses: bool,
) -> ParentFacts:
    """Parents of ``student_ids`` (only those in reach) and, for the sibling link, parents of
    current students in reach whose number is one of ``phones``."""
    tenant_id = crypto.current_tenant(session)
    reachable = set(reach(student_ids))
    linked = [p for ids in batched(sorted(reachable, key=str), CHUNK) for p in _links(session, ids)]
    children: dict[uuid.UUID, set[uuid.UUID]] = {}
    for link in repo.guardian_links(session, {g.id for g, _ in linked}):
        children.setdefault(link.guardian_id, set()).add(link.student_id)
    others = set().union(*children.values()) - reachable if children else set()
    others_reached = set(reach(others)) if others else set()
    of_students = tuple(
        ParentFact(
            guardian_id=g.id,
            student_id=link.student_id,
            relationship=link.relationship,
            full_name=g.full_name,
            phone=_plain(session, tenant_id, g, PHONE) if phones else None,
            address=_plain(session, tenant_id, g, ADDRESS) if addresses else None,
            is_primary=link.is_primary,
            in_reach=children.get(g.id, set()) <= (reachable | others_reached),
        )
        for g, link in linked
    )
    return ParentFacts(of_students, tuple(_contacts(session, reach, tenant_id, phones)))


def _links(
    session: Session, student_ids: Sequence[uuid.UUID]
) -> list[tuple[Guardian, StudentGuardian]]:
    return repo.guardian_links_of(session, student_ids)


def _contacts(
    session: Session, reach: Reach, tenant_id: uuid.UUID, phones: Collection[str]
) -> list[ContactFact]:
    found: dict[uuid.UUID, tuple[Guardian, str]] = {}
    versions = repo.guardian_phone_key_versions(session) if phones else []
    for version in versions:  # more than one only while keys are being changed
        for chunk in batched(sorted(phones), CHUNK):
            digests = {
                crypto.blind_index(
                    session,
                    phone,
                    purpose=PHONE_INDEX_PURPOSE,
                    key_version=version,
                    tenant_id=tenant_id,
                )[0]: phone
                for phone in chunk
            }
            for g in repo.guardians_with_phone_index(session, version, digests):
                found[g.id] = (g, digests[bytes(g.phone_blind_index or b"")])
    links = repo.guardian_links(session, found)
    current = repo.live_students_among(session, {link.student_id for link in links})
    reachable = set(reach(current))
    relationships: dict[uuid.UUID, set[str]] = {}
    for link in links:
        if link.student_id in reachable:
            relationships.setdefault(link.guardian_id, set()).add(link.relationship)
    return [
        ContactFact(gid, g.full_name, phone, frozenset(relationships[gid]))
        for gid, (g, phone) in found.items()
        if gid in relationships
    ]


# --- adding ---------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParentItem:
    """One parent of one import row. ``new`` people carry a ``key``; a ``share`` item names the
    same key (a brother or sister in the file) or an existing ``guardian_id``."""

    student_id: uuid.UUID
    relationship: str
    action: Literal["new", "share", "fill", "same"]
    guardian_id: uuid.UUID | None = None
    key: int | None = None
    full_name: str | None = None
    phone: str | None = None
    address: str | None = None
    is_primary: bool = False


@dataclass(frozen=True, slots=True)
class ParentOutcome:
    """What an import did for one parent of one student: ids and flags only. ``version``: the
    parent's version the import left it at (a later edit is seen by it)."""

    student_id: uuid.UUID
    guardian_id: uuid.UUID
    relationship: str
    created: bool = False
    linked: bool = False
    filled: tuple[str, ...] = ()
    is_primary: bool = False
    version: int | None = None


@dataclass(frozen=True, slots=True)
class ParentsAdded:
    outcomes: tuple[ParentOutcome, ...]  # one per item, in order
    student_versions: Mapping[uuid.UUID, int]


def _secrets(
    session: Session,
    tenant_id: uuid.UUID,
    guardian_id: uuid.UUID,
    phone: str | None,
    address: str | None,
) -> dict[str, Any]:
    """Encrypted columns, every key always present (rows are inserted together)."""
    out: dict[str, Any] = {
        "phone_ciphertext": None,
        "phone_blind_index": None,
        "address_ciphertext": None,
        "key_version": None,
    }
    if phone is not None:
        blob, version = crypto.encrypt_value(
            session, phone, table=TABLE, column=PHONE, row_id=guardian_id, tenant_id=tenant_id
        )
        digest, _ = crypto.blind_index(
            session,
            phone,
            purpose=PHONE_INDEX_PURPOSE,
            key_version=version,
            tenant_id=tenant_id,
        )
        out.update(phone_ciphertext=blob, phone_blind_index=digest, key_version=version)
    if address is not None:
        blob, version = crypto.encrypt_value(
            session, address, table=TABLE, column=ADDRESS, row_id=guardian_id, tenant_id=tenant_id
        )
        out.update(address_ciphertext=blob, key_version=version)
    return out


def _event(
    action: str, guardian_id: uuid.UUID, summary: Mapping[str, Any]
) -> audit.AuditEventInput:
    request_id = get_context().get("request_id")
    return audit.AuditEventInput(
        action=action,
        resource_type="guardian",
        resource_id=guardian_id,
        summary=dict(summary),
        actor_type="user",
        request_id=request_id if isinstance(request_id, str) else None,
    )


def _check_reach(session: Session, reach: Reach, items: Sequence[ParentItem]) -> None:
    """The import already checked; nothing is written for a student or a parent outside it."""
    student_ids = {i.student_id for i in items}
    if set(reach(student_ids)) != student_ids:
        raise NotFound("Student not found")
    existing = {i.guardian_id for i in items if i.guardian_id is not None}
    links = repo.guardian_links(session, existing)
    reachable = set(reach({link.student_id for link in links}))
    shared = {link.guardian_id for link in links if link.student_id in reachable}
    closed = {link.guardian_id for link in links if link.student_id not in reachable}
    fills = {i.guardian_id for i in items if i.action == "fill"}
    if existing - shared or fills & closed:
        raise NotFound("Guardian not found")


def add(session: Session, reach: Reach, items: Sequence[ParentItem]) -> ParentsAdded:
    """Write the planned parents in the caller's transaction. Audit per parent, as by hand:
    ``guardian.created`` and ``guardian.linked`` (field names only), ``guardian.updated`` for a
    number or address filled in. No opt-in and no consent is recorded anywhere."""
    if not items:
        return ParentsAdded((), {})
    _check_reach(session, reach, items)
    tenant_id = crypto.current_tenant(session)
    changed = {i.student_id for i in items if i.action != "same"}
    repo.student_versions(session, changed, lock=True)
    people, rows, events = _new_people(session, tenant_id, items)
    for chunk in batched(rows, CHUNK):
        repo.insert_guardians(session, chunk)
    filled = _fill(session, tenant_id, [i for i in items if i.action == "fill"], events)
    links: list[dict[str, Any]] = []
    outcomes: list[ParentOutcome] = []
    for item in items:
        guardian_id = people[item.key] if item.key is not None else item.guardian_id
        if guardian_id is None:
            raise ValueError("a parent of an import needs an id or a key")
        linked = item.action in ("new", "share")
        if linked:
            links.append(
                {
                    "tenant_id": tenant_id,
                    "student_id": item.student_id,
                    "guardian_id": guardian_id,
                    "relationship": item.relationship,
                    "is_primary": item.is_primary,
                }
            )
            events.append(
                _event(
                    "guardian.linked",
                    guardian_id,
                    {
                        "student_id": item.student_id,
                        "relationship": item.relationship,
                        "is_primary": item.is_primary,
                    },
                )
            )
        fields, version = (
            filled.get(guardian_id, ((), None)) if item.action == "fill" else ((), None)
        )
        outcomes.append(
            ParentOutcome(
                student_id=item.student_id,
                guardian_id=guardian_id,
                relationship=item.relationship,
                created=item.action == "new",
                linked=linked,
                filled=fields,
                is_primary=item.is_primary,
                version=1 if item.action == "new" else version,
            )
        )
    for link_rows in batched(links, CHUNK):
        repo.link_guardians(session, link_rows)
    audit.record_many(session, events)
    return ParentsAdded(tuple(outcomes), repo.bump_students(session, changed))


def _new_people(
    session: Session, tenant_id: uuid.UUID, items: Sequence[ParentItem]
) -> tuple[dict[int, uuid.UUID], list[dict[str, Any]], list[audit.AuditEventInput]]:
    people: dict[int, uuid.UUID] = {}
    rows: list[dict[str, Any]] = []
    events: list[audit.AuditEventInput] = []
    for item in items:
        if item.action != "new" or item.key is None or item.full_name is None:
            continue
        reject_full_aadhaar({"full_name": item.full_name, "address": item.address})
        guardian_id = people[item.key] = new_id()
        phone = normalize_phone(item.phone) if item.phone is not None else None
        rows.append(
            {
                "id": guardian_id,
                "tenant_id": tenant_id,
                "full_name": item.full_name,
                "full_name_norm": comparison_key(item.full_name),
                **_secrets(session, tenant_id, guardian_id, phone, item.address),
            }
        )
        present = (("full_name", True), ("phone", phone), ("address", item.address))
        fields = sorted(name for name, value in present if value)
        summary = {"student_id": item.student_id, "fields": fields}
        events.append(_event("guardian.created", guardian_id, summary))
    return people, rows, events


def _fill(
    session: Session,
    tenant_id: uuid.UUID,
    items: Sequence[ParentItem],
    events: list[audit.AuditEventInput],
) -> dict[uuid.UUID, tuple[tuple[str, ...], int]]:
    """A number or address the record does not have yet. Never replaces one: a value saved by
    somebody else meanwhile stops the import, which is then checked again."""
    out: dict[uuid.UUID, tuple[tuple[str, ...], int]] = {}
    locked = repo.guardians_by_id(
        session, {i.guardian_id for i in items if i.guardian_id}, lock=True
    )
    for item in items:
        guardian = locked.get(item.guardian_id) if item.guardian_id is not None else None
        if guardian is None:
            raise NotFound("Guardian not found")
        wanted = {"phone": item.phone, "address": item.address}
        fields = tuple(name for name, value in wanted.items() if value is not None)
        if (item.phone is not None and guardian.phone_ciphertext is not None) or (
            item.address is not None and guardian.address_ciphertext is not None
        ):
            raise PreconditionFailed("A parent's details were changed meanwhile.")
        reject_full_aadhaar({"address": item.address})
        phone = normalize_phone(item.phone) if item.phone is not None else None
        secrets = {
            k: v
            for k, v in _secrets(session, tenant_id, guardian.id, phone, item.address).items()
            if v is not None
        }
        updated = repo.update_guardian(
            session, guardian.id, expected_version=guardian.version, values=secrets
        )
        if updated is None:  # pragma: no cover - locked above
            raise PreconditionFailed("A parent's details were changed meanwhile.")
        out[guardian.id] = (fields, updated.version)
        summary = {"student_id": item.student_id, "fields": sorted(fields), "source": "import"}
        events.append(_event("guardian.updated", guardian.id, summary))
    return out


# --- taking back (FR-IMP-005, FR-IMP-051) ---------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ParentsRevertPlan:
    """What undoing the import changes, checked by :func:`plan_revert`."""

    links: tuple[tuple[uuid.UUID, uuid.UUID, str], ...] = ()  # student, guardian, relationship
    remove: tuple[uuid.UUID, ...] = ()  # people the import added
    clear: Mapping[uuid.UUID, tuple[str, ...]] = field(default_factory=dict)  # filled fields


# A number filled in by the import is in use once a message, an opt-in, a join slip or a parent
# link names the parent; other records of that person do not depend on the number.
def _used_number(ref: repo.GuardianReference) -> bool:
    return ref.schema == "msg" or ref.table.endswith(".public_handles")


def plan_revert(
    session: Session, outcomes: Sequence[ParentOutcome], *, refused: Callable[[], Conflict]
) -> ParentsRevertPlan:
    """Check that everything the import did for parents still stands as it left it, and that
    nothing depends on it; otherwise ``refused()`` is raised and nothing changes. Dependents: a
    changed or removed parent, another child linked since, and any record naming the parent (a
    join slip, an opt-in, a message, a parent link, a consent, a privacy request ...)."""
    if not any(o.created or o.linked or o.filled for o in outcomes):
        return ParentsRevertPlan()
    created = {o.guardian_id for o in outcomes if o.created}
    ours = {(o.student_id, o.guardian_id): o for o in outcomes if o.linked}
    clear = {o.guardian_id: o.filled for o in outcomes if o.filled}
    touched = created | set(clear) | {g for _, g in ours}
    guardians = repo.guardians_by_id(session, touched, lock=True)
    versions = {o.guardian_id: o.version for o in outcomes if o.version is not None}
    if any(
        gid not in guardians or guardians[gid].version != version
        for gid, version in versions.items()
    ):
        raise refused()
    links = {(k.student_id, k.guardian_id): k for k in repo.guardian_links(session, touched)}
    for key, outcome in ours.items():
        link = links.get(key)
        if (
            link is None
            or link.relationship != outcome.relationship
            or link.is_primary != outcome.is_primary
        ):
            raise refused()
    if any(gid in created and key not in ours for key in links for gid in (key[1],)):
        raise refused()
    for ref in repo.guardian_references(session, touched):
        if (
            ref.guardian_id in created
            or (ref.student_id, ref.guardian_id) in ours
            or (ref.guardian_id in clear and _used_number(ref))
        ):
            raise refused()
    return ParentsRevertPlan(
        links=tuple((s, g, o.relationship) for (s, g), o in ours.items()),
        remove=tuple(sorted(created, key=str)),
        clear=clear,
    )


def revert(
    session: Session,
    batch_id: uuid.UUID,
    plan: ParentsRevertPlan,
    *,
    removed: Collection[uuid.UUID],
) -> int:
    """Take back what :func:`plan_revert` checked: the links, then the people nobody else has,
    then the numbers and addresses filled in. ``removed``: students the same undo deletes, whose
    version no longer matters. Audit: ``guardian.deleted`` with the children for a person who goes
    with their links, ``guardian.unlinked`` for one who stays, ``guardian.updated`` for a value
    taken back. Returns how many parents were removed."""
    why = {"import_batch_id": batch_id, "reason": "import_reverted"}
    events: list[audit.AuditEventInput] = []
    gone: dict[uuid.UUID, list[uuid.UUID]] = {guardian_id: [] for guardian_id in plan.remove}
    for student_id, guardian_id, relationship in plan.links:
        if guardian_id in gone:
            gone[guardian_id].append(student_id)
            continue
        summary = {"student_id": student_id, "relationship": relationship, **why}
        events.append(_event("guardian.unlinked", guardian_id, summary))
    for pairs in batched([(s, g) for s, g, _ in plan.links], CHUNK):
        repo.unlink_guardians(session, pairs)
    for ids in batched(plan.remove, CHUNK):
        repo.delete_guardians(session, ids)
    events.extend(
        _event("guardian.deleted", gid, {"student_ids": children[:100], **why})
        for gid, children in gone.items()
    )
    current = repo.guardians_by_id(session, plan.clear)
    for guardian_id, fields in plan.clear.items():
        values: dict[str, Any] = {}
        if "phone" in fields:
            values.update(phone_ciphertext=None, phone_blind_index=None)
        if "address" in fields:
            values["address_ciphertext"] = None
        repo.update_guardian(
            session,
            guardian_id,
            expected_version=current[guardian_id].version,
            values=values,
        )
        summary = {"fields": sorted(fields), **why}
        events.append(_event("guardian.updated", guardian_id, summary))
    audit.record_many(session, events)
    repo.bump_students(session, {s for s, _, _ in plan.links} - set(removed))
    return len(plan.remove)
