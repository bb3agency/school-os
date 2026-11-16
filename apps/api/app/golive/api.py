"""Go-live checklist route (docs/09 "Go-live checklist"; FA-11 school side; FR-ONB-001..020).

The route declares ``require(tenant.structure.manage, scope="school")`` (owner, principal and
office admin: the people who set the school up). Counts only, from the caller's own school
(RLS); each step is still ``restricted`` without the permission of the screen behind it.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.authz.context import UserContext
from app.authz.dependencies import TenantDB, require
from app.golive import service
from app.golive.schemas import GoLiveOut

router = APIRouter(prefix="/api/v1/go-live", tags=["go-live"])

Reader = Annotated[UserContext, Depends(require(service.READ, scope="school"))]


@router.get("", response_model=GoLiveOut)
def go_live_checklist(ctx: Reader, db: TenantDB) -> GoLiveOut:
    """The school's go-live checklist (permission ``tenant.structure.manage``): one line per
    step with ``done`` / ``todo`` / ``not_applicable`` (the module is switched off) /
    ``restricted`` (the reader cannot open the screen behind it), the counts behind it and the
    screen that fixes it. Derived live from the school's records; nothing is stored."""
    return service.checklist(db, ctx)
