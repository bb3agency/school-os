"""Sibling concession routes (docs/09 "Fees"; FR-FEE-226..245; US-4301..US-4305).

The school's rule suggests a concession for the second and later child of a family (children
sharing a guardian, FM-07). A suggestion becomes an ordinary pending ``sibling`` concession
request, approved by another person with step-up in the fee approvals inbox (the existing
``/fees/concessions/{id}/approve`` route); ending one is an ordinary ``concession_reversal``
adjustment request. Nothing is applied or ended automatically.

Every route declares its guard; fee permissions are school-wide only (FR-FEE-024): single-
permission routes use ``scope="school"`` and :func:`require_any` reads are re-checked school-wide
by the service. While fees are off for the school every route answers 404 ``module_hidden``. No
personal data in URLs: ids only.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require, require_any
from app.authz.http import OptionalIfMatch, RequiredIdempotencyDep, etag
from app.fees import service
from app.fees.sibling_schemas import (
    SiblingEndsIn,
    SiblingEndsOut,
    SiblingReportOut,
    SiblingRequestsIn,
    SiblingRequestsOut,
    SiblingRuleIn,
    SiblingRuleOut,
    SiblingSuggestionsOut,
)

router = APIRouter(prefix="/api/v1", tags=["fees"])

R = service
RuleReader = Annotated[
    UserContext,
    Depends(require_any(R.MANAGE, R.CONCESSION_REQUEST, R.CONCESSION_APPROVE, R.READ)),
]
Manager = Annotated[UserContext, Depends(require(R.MANAGE, scope="school"))]
SuggestionReader = Annotated[
    UserContext, Depends(require_any(R.CONCESSION_REQUEST, R.CONCESSION_APPROVE, R.MANAGE))
]
Requester = Annotated[UserContext, Depends(require(R.CONCESSION_REQUEST, scope="school"))]
ReportReader = Annotated[UserContext, Depends(require_any(R.READ, R.MANAGE))]


@router.get("/fees/sibling-rule", response_model=SiblingRuleOut)
def get_fee_sibling_rule(ctx: RuleReader, db: TenantDB, response: Response) -> SiblingRuleOut:
    """The school's sibling concession rule (``configured = false``: none, the default) and the
    versioned examples (``fee.manage``, ``fee.concession.request``, ``fee.concession.approve``
    or ``finance.read``). ``ETag`` carries the rule's version."""
    out = service.get_sibling_rule(db, ctx)
    if out.version is not None:
        response.headers["ETag"] = etag(out.version)
    return out


@router.put("/fees/sibling-rule", response_model=SiblingRuleOut)
def save_fee_sibling_rule(
    ctx: Manager,
    db: TenantDB,
    body: SiblingRuleIn,
    expected: OptionalIfMatch,
    response: Response,
) -> SiblingRuleOut:
    """Set or change the rule (``fee.manage``; ``If-Match`` once it exists). It only changes
    what is suggested next; requests already made stay as they are. Errors (422): ``head_ids``
    ``invalid``; ``tiers`` ``too_many``; ``tiers.N.from_position`` ``invalid`` (repeated or
    beyond the 10th child); ``tiers.N.value`` ``above_100_percent`` / ``too_large``; ``cap``
    ``too_large``. 412 when someone else changed it."""
    out = service.save_sibling_rule(db, ctx, body, expected_version=expected)
    if out.version is not None:
        response.headers["ETag"] = etag(out.version)
    return out


@router.get("/fees/sibling-concessions", response_model=SiblingSuggestionsOut)
def list_fee_sibling_suggestions(
    ctx: SuggestionReader, db: TenantDB, academic_year_id: uuid.UUID | None = None
) -> SiblingSuggestionsOut:
    """Children who qualify under the rule for the year (default: current) with the concession
    each would get, and approved rule concessions to consider ending because a sibling left
    (``fee.concession.request``, ``fee.concession.approve`` or ``fee.manage``). Only students
    the caller may see are listed. Nothing is written."""
    return service.sibling_suggestions(db, ctx, academic_year_id)


@router.post(
    "/fees/sibling-concessions/requests", response_model=SiblingRequestsOut, status_code=201
)
def request_fee_sibling_concessions(
    ctx: Requester, db: TenantDB, body: SiblingRequestsIn, idem: RequiredIdempotencyDep
) -> Response:
    """Turn the chosen suggestions into pending ``sibling`` concession requests
    (``fee.concession.request``; send ``Idempotency-Key``). Each is recomputed on the server and
    approved one by one by another person with step-up. Rows no longer suggested come back in
    ``skipped`` with their status. Errors (422): ``account_ids`` ``too_many``, ``duplicate``,
    ``no_sibling_rule``."""
    return idem.run(db, body, lambda: service.request_sibling_concessions(db, ctx, body))


@router.post(
    "/fees/sibling-concessions/end-requests", response_model=SiblingEndsOut, status_code=201
)
def request_fee_sibling_concession_ends(
    ctx: Manager, db: TenantDB, body: SiblingEndsIn, idem: RequiredIdempotencyDep
) -> Response:
    """Ask to end rule concessions whose child no longer qualifies (``fee.manage``; send
    ``Idempotency-Key``): one ``concession_reversal`` adjustment request per instalment not yet
    due, each approved by another person. Errors (422): ``concession_ids`` ``too_many``,
    ``duplicate``."""
    return idem.run(db, body, lambda: service.request_sibling_concession_ends(db, ctx, body))


@router.get("/fees/reports/sibling-concessions", response_model=SiblingReportOut)
def fee_sibling_concession_report(
    ctx: ReportReader, db: TenantDB, academic_year_id: uuid.UUID | None = None
) -> SiblingReportOut:
    """Sibling concessions given by rule in the year (default: current) by the child's position,
    and their net cost to the school; hand-entered sibling concessions for comparison
    (``finance.read`` or ``fee.manage``). Audited."""
    return service.sibling_concession_report(db, ctx, academic_year_id)
