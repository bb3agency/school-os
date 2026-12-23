"""A 401 from Razorpay on a call a person made revokes the connection and stays revoked, although
the request itself fails (FR-PAY-012, FR-DDA-461). The fake provider; no network."""

from __future__ import annotations

import sys
from typing import Any

import pytest
from sqlalchemy import Engine

from app.core.errors import DomainError
from app.fees.providers.base import ProviderError
from app.fees.providers.fake import STATE

pytestmark = pytest.mark.db

F: Any = sys.modules["sos_test_fees_support"]
P: Any = sys.modules["sos_test_fees_online_support"]


def test_FR_DDA_461_a_401_on_a_new_link_keeps_the_connection_revoked(
    school: Any, admin_engine: Engine
) -> None:
    conn = P.connect(school)
    account_id = F.account(school)
    STATE.fail_next["create_link"] = ProviderError("auth_failed", status=401)
    try:
        with pytest.raises(DomainError) as caught:
            P.link(school, account_id, [1])
        assert caught.value.code == "payments_auth_failed"
        row = P.rows(
            admin_engine,
            "SELECT status, last_error_code FROM fin.payment_connections WHERE id = :i",
            i=conn.connection_id,
        )[0]
        assert row == {"status": "revoked", "last_error_code": "auth_failed"}
        events = F.W.audit_events(admin_engine, school.tenant_id, "payments.revoked")
        assert [e for e in events if e["resource_id"] == conn.connection_id]
    finally:
        P.disconnect_if_connected(school)
