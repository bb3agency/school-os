"""The message purpose CHECK at head allows every purpose the code can queue (FR-FEE-152,
FR-ENQ-020; INV-12). Guards against a later migration rebuilding the CHECK from a stale list
and dropping an earlier purpose (0117 once dropped ``exam_fee_reminder``)."""

from __future__ import annotations

import re
from typing import Any, get_args

from sqlalchemy import text

from app.messaging.catalogue import Purpose


def test_INV_12_message_purpose_check_allows_every_code_purpose(admin_engine: Any) -> None:
    with admin_engine.connect() as c:
        definition: str = c.execute(
            text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
                "WHERE conname = 'messages_purpose_check'"
            )
        ).scalar_one()
    allowed = set(re.findall(r"'([a-z_]+)'", definition))
    assert set(get_args(Purpose)) <= allowed
