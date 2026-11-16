"""Fee follow-up log routes (docs/09 "Fees"; FM-09; ADR-0073; FR-FEE-246..265; US-4601..).

What the office did about a fee account's dues (calls, visits), promises to pay and pauses of fee
reminders, as coded entries with an optional short note. Append-only: corrections are new
entries. Only for collecting the school's own fees (invariant 14).

Every route declares its guard; fee permissions are school-wide only (FR-FEE-024). While fees are
off for the school every route answers 404 ``module_hidden``. Ids only in URLs; another school's
account is 404 like a random id.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.authz.http import RequiredIdempotencyDep
from app.fees import service
from app.fees.followup_schemas import (
    FeeFollowupEntryOut,
    FeeFollowupIn,
    FeeFollowupLogOut,
    FeePromisesOut,
    PromiseFilter,
)

router = APIRouter(prefix="/api/v1", tags=["fees"])

Reader = Annotated[UserContext, Depends(require(service.READ, scope="school"))]
Recorder = Annotated[UserContext, Depends(require(service.FOLLOWUP, scope="school"))]


@router.get("/fees/accounts/{account_id}/followups", response_model=FeeFollowupLogOut)
def get_fee_account_followups(
    account_id: uuid.UUID, ctx: Reader, db: TenantDB
) -> FeeFollowupLogOut:
    """The account's follow-up state (pause in force, latest promise and its status, last
    contact) and its entries, newest first (``finance.read``). The note text is returned only to
    holders of ``fee.followup.record``. 404 for an account that is not this school's."""
    return service.followup_log(db, ctx, account_id)


@router.post(
    "/fees/accounts/{account_id}/followups", response_model=FeeFollowupEntryOut, status_code=201
)
def record_fee_account_followup(
    account_id: uuid.UUID,
    ctx: Recorder,
    db: TenantDB,
    body: FeeFollowupIn,
    idem: RequiredIdempotencyDep,
) -> Response:
    """Add one follow-up entry (``fee.followup.record`` and ``finance.read``; send
    ``Idempotency-Key``): what staff did, an optional coded outcome, a promise to pay, a pause of
    fee reminders until a day with a coded reason (or ``lift_pause``), an optional short note.
    A correction names the entry it replaces in ``corrects_id``. Errors (422): see the field
    codes in docs/09; 409 ``already_corrected``. Audited without the note."""
    return idem.run(db, body, lambda: service.record_followup(db, ctx, account_id, body))


@router.get("/fees/followups/promises", response_model=FeePromisesOut)
def list_fee_promises(
    ctx: Reader,
    db: TenantDB,
    status: PromiseFilter = "open",
    section_id: uuid.UUID | None = None,
    class_id: uuid.UUID | None = None,
) -> FeePromisesOut:
    """Promises to pay of the dues list's accounts, the latest per account (``finance.read``):
    ``due`` (soonest first), ``broken`` (highest overdue first), ``kept`` or ``open`` (due and
    broken, the default), with the count of each. Nothing is written."""
    return service.fee_promises(db, ctx, status=status, section_id=section_id, class_id=class_id)
