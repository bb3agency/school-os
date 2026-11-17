"""Which fee accounts a batched read covers: a list of ids, or a SELECT of ids that the database
joins as a subquery (NFR-PERF-022, FR-FEE-277).

The whole-school dues list covers thousands of accounts. Sending their ids back to the database
as one bind parameter each costs more than the query; passing the SELECT that chose the accounts
(the years, the open status and, for a class or section, the students) keeps the statement
short and lets the planner join. Both forms run in the caller's ``tenant_session`` (RLS) and
bind every value.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from typing import Any, Protocol

from sqlalchemy import ColumnElement, Select

AccountIds = Collection[uuid.UUID] | Select[uuid.UUID]


class AccountRef(Protocol):
    """What the dues list needs of a fee account: a ``StudentFeeAccount`` or the four columns
    of ``arrears_repository.AccountRow`` (loading thousands of ORM objects costs more than the
    figures; FR-FEE-278)."""

    @property
    def id(self) -> uuid.UUID: ...

    @property
    def student_id(self) -> uuid.UUID: ...

    @property
    def academic_year_id(self) -> uuid.UUID: ...

    @property
    def plan_id(self) -> uuid.UUID: ...


def is_empty(ids: AccountIds) -> bool:
    """True for an empty id list (a SELECT is never known to be empty in advance)."""
    return not isinstance(ids, Select) and not ids


def matches(column: Any, ids: AccountIds) -> ColumnElement[bool]:
    """``column IN (ids)``: the subquery itself, or the listed ids."""
    if isinstance(ids, Select):
        result: ColumnElement[bool] = column.in_(ids)
        return result
    result = column.in_(list(ids))
    return result
