"""On a school's own server a ticket reaches nobody (FR-DDA-373; docs/16 §19 Q7, FR-WALK-006).

The dedicated tier has no call to SchoolOS for tickets yet: they are e-mail and phone. A ticket
written on that host would sit in the host's own control-plane tables while the screen said "We
will reply here", so the API refuses it and says what to do instead.
"""

from __future__ import annotations

from typing import Any

import pytest

from app.core.config import DeploymentMode, get_settings
from app.platform import support

pytestmark = pytest.mark.db

TICKETS = "/api/v1/support/tickets"
BODY = {"category": "other", "subject": "Printer question", "body": "Synthetic question"}


def test_FR_DDA_373_a_schools_own_server_takes_no_ticket_that_nobody_will_read(
    world: Any, api: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    raiser = world.a.people["principal"]
    opened = api.call(raiser, "POST", TICKETS, json=BODY)
    assert opened.status_code == 201, opened.text
    here = get_settings().model_copy(update={"deployment_mode": DeploymentMode.DEDICATED})
    monkeypatch.setattr(support, "get_settings", lambda: here)

    res = api.call(raiser, "POST", TICKETS, json=BODY)
    assert (res.status_code, res.json()["code"]) == (409, "support_by_phone"), res.text
    assert "Phone or e-mail SchoolOS support" in res.json()["detail"]
    reply = api.call(
        raiser, "POST", f"{TICKETS}/{opened.json()['id']}/messages", json={"body": "Hello?"}
    )
    assert (reply.status_code, reply.json()["code"]) == (409, "support_by_phone"), reply.text
    # What was written before can still be read.
    assert api.call(raiser, "GET", TICKETS).status_code == 200
