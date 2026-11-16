"""Committees register routes (docs/09 "Committees"; FC-05; FR-CMT-001..FR-CMT-030; ADR-0068).

Reads declare ``require(committees.read)``, writes ``require(committees.manage)``, school-wide.
Writes to an existing row take ``If-Match``; creating one accepts ``Idempotency-Key``. Another
school's row is 404 (RLS). Members' phones are returned only to ``committees.manage``.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import IdempotencyDep, IfMatch, etag
from app.compliance import committees
from app.compliance.committees_schemas import (
    CommitteeCreate,
    CommitteeDetailOut,
    CommitteeMeetingDetailOut,
    CommitteeMeetingIn,
    CommitteeMemberCreate,
    CommitteeMemberRemove,
    CommitteeMemberUpdate,
    CommitteesOverviewOut,
    CommitteeUpdate,
)

router = APIRouter(prefix="/api/v1/compliance", tags=["compliance"])

Reader = Annotated[UserContext, Depends(require("committees.read", scope="school"))]
Manager = Annotated[UserContext, Depends(require("committees.manage", scope="school"))]


def _etag[M: (CommitteeDetailOut, CommitteeMeetingDetailOut)](response: Response, item: M) -> M:
    response.headers["ETag"] = etag(item.version)
    return item


@router.get("/committees", response_model=CommitteesOverviewOut)
def list_committees(ctx: Reader, db: TenantDB) -> CommitteesOverviewOut:
    """The school's committees with their status (composition, next meeting, term), counts, the
    kinds that apply with no committee yet and the catalogue (``verified: false``). Permission
    ``committees.read``."""
    return committees.overview(db, ctx)


@router.post("/committees", response_model=CommitteeDetailOut, status_code=201)
def create_committee(
    ctx: Manager, db: TenantDB, body: CommitteeCreate, idem: IdempotencyDep
) -> Response:
    """Set up a committee. Permission ``committees.manage``. Errors (422):
    ``unknown_committee_kind``, ``committee_name_required``, ``committee_name_too_short``,
    ``term_end_before_start``, ``document_not_found``, ``aadhaar_full_number_rejected``; 409
    ``committee_exists``. Accepts ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: committees.create(db, ctx, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get("/committees/{committee_id}", response_model=CommitteeDetailOut)
def get_committee(
    ctx: Reader, db: TenantDB, committee_id: uuid.UUID, response: Response
) -> CommitteeDetailOut:
    """One committee: members (current and past), meetings, composition gaps and its kind.
    Permission ``committees.read``."""
    return _etag(response, committees.detail(db, ctx, committee_id))


@router.put("/committees/{committee_id}", response_model=CommitteeDetailOut)
def update_committee(
    *,
    ctx: Manager,
    db: TenantDB,
    committee_id: uuid.UUID,
    body: CommitteeUpdate,
    version: IfMatch,
    response: Response,
) -> CommitteeDetailOut:
    """Change the name, term or list document (``If-Match``). Permission
    ``committees.manage``. Errors as creating; 409 ``committee_dissolved``; 412 stale."""
    return _etag(response, committees.update(db, ctx, committee_id, body, expected_version=version))


@router.post("/committees/{committee_id}:dissolve", response_model=CommitteeDetailOut)
def dissolve_committee(
    ctx: Manager, db: TenantDB, committee_id: uuid.UUID, version: IfMatch, response: Response
) -> CommitteeDetailOut:
    """Dissolve a committee (kept, read-only; its members are marked as left and typed phones
    erased; ``If-Match``). Permission ``committees.manage``. 409 ``committee_dissolved``."""
    return _etag(response, committees.dissolve(db, ctx, committee_id, expected_version=version))


@router.post(
    "/committees/{committee_id}/members", response_model=CommitteeDetailOut, status_code=201
)
def add_committee_member(
    ctx: Manager,
    db: TenantDB,
    committee_id: uuid.UUID,
    body: CommitteeMemberCreate,
    idem: IdempotencyDep,
) -> Response:
    """Add a staff member or a typed parent or external member (adults only). Permission
    ``committees.manage``. Errors (422): ``unknown_committee_role``, ``membership_required``,
    ``member_not_active``, ``membership_not_allowed``, ``member_name_required``,
    ``name_not_for_staff``, ``phone_not_for_staff``, ``invalid_phone``, ``gender_not_asked``,
    ``joined_in_future``, ``aadhaar_full_number_rejected``; 409 ``committee_dissolved``,
    ``already_on_committee``. Accepts ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: committees.add_member(db, ctx, committee_id, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.put("/committee-members/{member_id}", response_model=CommitteeDetailOut)
def update_committee_member(
    ctx: Manager,
    db: TenantDB,
    member_id: uuid.UUID,
    body: CommitteeMemberUpdate,
    version: IfMatch,
) -> CommitteeDetailOut:
    """Change a member's role, typed name, phone or start date (``If-Match``: the member's
    ``version``; the answer is the whole committee, without an ETag). Permission
    ``committees.manage``. 409 ``member_left``."""
    return committees.update_member(db, ctx, member_id, body, expected_version=version)


@router.post("/committee-members/{member_id}:remove", response_model=CommitteeDetailOut)
def remove_committee_member(
    ctx: Manager,
    db: TenantDB,
    member_id: uuid.UUID,
    body: CommitteeMemberRemove,
    version: IfMatch,
) -> CommitteeDetailOut:
    """Record that a member left (kept as a past member; a typed phone is erased;
    ``If-Match``: the member's ``version``). Permission ``committees.manage``. Errors: 422
    ``left_before_joined``, ``left_in_future``; 409 ``member_left``."""
    return committees.remove_member(db, ctx, member_id, body, expected_version=version)


@router.post(
    "/committees/{committee_id}/meetings",
    response_model=CommitteeMeetingDetailOut,
    status_code=201,
)
def record_committee_meeting(
    ctx: Manager,
    db: TenantDB,
    committee_id: uuid.UUID,
    body: CommitteeMeetingIn,
    idem: IdempotencyDep,
) -> Response:
    """Record a meeting: date, attendees, minutes (typed, or a document; confidential
    committees: a document only) and action points. A full Aadhaar number typed by mistake is
    masked before it is stored. Permission ``committees.manage``. Errors (422):
    ``held_in_future``, ``held_before_term``, ``attendee_repeated``, ``attendee_not_member``,
    ``minutes_text_confidential``, ``action_points_confidential``, ``action_owner_not_member``,
    ``document_not_found``; 409 ``committee_dissolved``. Accepts ``Idempotency-Key``."""
    return idem.run(
        db,
        body,
        lambda: committees.record_meeting(db, ctx, committee_id, body),
        headers=lambda item: {"ETag": etag(item.version)},
    )


@router.get("/committee-meetings/{meeting_id}", response_model=CommitteeMeetingDetailOut)
def get_committee_meeting(
    ctx: Reader, db: TenantDB, meeting_id: uuid.UUID, response: Response
) -> CommitteeMeetingDetailOut:
    """One meeting with its minutes, attendees and action points. Permission
    ``committees.read``."""
    return _etag(response, committees.meeting(db, ctx, meeting_id))


@router.put("/committee-meetings/{meeting_id}", response_model=CommitteeMeetingDetailOut)
def update_committee_meeting(
    *,
    ctx: Manager,
    db: TenantDB,
    meeting_id: uuid.UUID,
    body: CommitteeMeetingIn,
    version: IfMatch,
    response: Response,
) -> CommitteeMeetingDetailOut:
    """Replace a meeting's date, attendees, minutes and action points (e.g. tick an action
    done; ``If-Match``). Permission ``committees.manage``. Errors as recording; 409
    ``meeting_removed``."""
    return _etag(
        response, committees.update_meeting(db, ctx, meeting_id, body, expected_version=version)
    )


@router.post("/committee-meetings/{meeting_id}:remove", response_model=CommitteeMeetingDetailOut)
def remove_committee_meeting(
    ctx: Manager, db: TenantDB, meeting_id: uuid.UUID, version: IfMatch, response: Response
) -> CommitteeMeetingDetailOut:
    """Remove a meeting recorded by mistake (kept as removed; ``If-Match``). Permission
    ``committees.manage``. 409 ``meeting_removed``."""
    return _etag(response, committees.remove_meeting(db, ctx, meeting_id, expected_version=version))
