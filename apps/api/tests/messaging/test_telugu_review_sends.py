"""FP-10 Telugu return plan in messaging (FR-LANG-011, FR-LANG-013, FR-LANG-014; D23).

- Send selection: while ``SOS_TELUGU_ENABLED`` is on, a WhatsApp message whose Telugu text is not
  reviewed goes out in English (``language_fallback``); with the switch off nothing changes.
- Measure: the coverage view's per-language counts (guardians opted in, how many chose the
  language themselves, the category's messages and how many were opened), counts only, any count
  below ``reach.min_count`` suppressed.

Synthetic data only (fresh synthetic schools, synthetic 90xxxxxxxx numbers, the fake provider).
"""

from __future__ import annotations

import sys
import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.core.db import tenant_session
from app.core.languages import telugu_enabled
from app.messaging import service as messaging

pytestmark = pytest.mark.db
M = sys.modules["sos_test_messaging_support"]
S = sys.modules["sos_test_messaging_sends_support"]


def _set_language(admin: Engine, guardian_ids: list[uuid.UUID], language: str | None) -> None:
    with admin.begin() as c:
        c.execute(
            text("UPDATE sis.guardians SET preferred_language = :l WHERE id = ANY(:ids)"),
            {"l": language, "ids": guardian_ids},
        )


def _queue(
    admin: Engine, school: Any, guardian: uuid.UUID, purpose: str = "optin_confirm"
) -> dict[str, Any]:
    variables = {"school_name": "Synthetic School"}
    if purpose == "school_notice":
        variables["notice_title"] = "Synthetic notice"
    with tenant_session(school.tenant_id) as db:
        queued = messaging.queue_message(
            db,
            purpose=purpose,
            guardian_id=guardian,
            student_id=None,
            source_type="inbound",
            source_id=uuid.uuid4(),
            dedupe_key="fp10",
            variables=variables,
        )
    assert queued is not None
    rows: list[dict[str, Any]] = S.message_rows(admin, id=queued.message_id)
    return rows[0]


@pytest.fixture
def te_guardian(send_school: Any, api: Any, admin_engine: Engine) -> uuid.UUID:
    _, guardian, _ = S.opted_guardian(api, send_school, "notices")
    _set_language(admin_engine, [guardian], "te")
    return uuid.UUID(str(guardian))


def test_FR_LANG_011_switch_off_telugu_is_sent_as_before(
    send_school: Any, te_guardian: uuid.UUID, admin_engine: Engine
) -> None:
    assert telugu_enabled() is False
    with tenant_session(send_school.tenant_id) as db:
        assert messaging.telugu_usable(db, "school_notice") is True
    row = _queue(admin_engine, send_school, te_guardian)
    assert (row["language"], row["language_fallback"]) == ("te", False)


@pytest.mark.usefixtures("telugu_on")
def test_FR_LANG_011_unreviewed_telugu_goes_out_in_english(
    send_school: Any, te_guardian: uuid.UUID, admin_engine: Engine
) -> None:
    with tenant_session(send_school.tenant_id) as db:
        assert messaging.telugu_usable(db, "school_notice") is False
    row = _queue(admin_engine, send_school, te_guardian)
    assert (row["language"], row["language_fallback"]) == ("en", True)


@pytest.mark.usefixtures("telugu_on")
def test_FR_LANG_011_reviewed_telugu_is_sent_in_telugu(
    send_school: Any,
    te_guardian: uuid.UUID,
    admin_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.core import telugu_review

    monkeypatch.setattr(telugu_review, "unreviewed_keys", lambda keys=None: [])
    with tenant_session(send_school.tenant_id) as db:
        assert messaging.telugu_usable(db, "school_notice") is True
    row = _queue(admin_engine, send_school, te_guardian)
    assert (row["language"], row["language_fallback"]) == ("te", False)


def test_FR_LANG_013_coverage_counts_per_language_with_small_counts_suppressed(
    api: Any, admin_engine: Engine
) -> None:
    school = S.make_school(admin_engine)
    office = school.people["office_admin"]
    # Telugu nowhere in use: only the English row (the web then shows no language rows).
    _, first, _ = S.opted_guardian(api, school, "notices")
    body = api.call(office, "GET", "/api/v1/messaging/coverage").json()
    assert [row["language"] for row in body["languages"]] == ["en"]
    assert body["languages"][0]["guardians_opted_in"] is None  # 1 < 5: suppressed
    assert (body["window_days"], body["min_count"]) == (90, 5)
    # Five guardians chose Telugu on their own; one follows the school (English).
    chose = [S.opted_guardian(api, school, "notices")[1] for _ in range(5)]
    _set_language(admin_engine, chose, "te")
    for guardian in chose:
        _queue(admin_engine, school, guardian, "school_notice")
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE msg.messages SET status = 'sent', sent_at = now() "
                "WHERE guardian_id = ANY(:ids)"
            ),
            {"ids": chose},
        )
        c.execute(
            text("UPDATE msg.messages SET status = 'read' WHERE guardian_id = ANY(:ids)"),
            {"ids": chose[:4]},
        )
    res = api.call(office, "GET", "/api/v1/messaging/coverage")
    assert res.status_code == 200, res.text
    rows = {row["language"]: row for row in res.json()["languages"]}
    assert rows["te"] == {
        "language": "te",
        "guardians_opted_in": 5,
        "guardians_chose": 5,
        "messages_sent": 5,
        "messages_opened": None,  # 4 opened < 5: suppressed, and so is the rate
        "open_rate_percent": None,
    }
    assert rows["en"]["guardians_opted_in"] is None
    assert str(first) not in res.text  # counts only
    # One more read: the opened count and the rate show.
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE msg.messages SET status = 'read' WHERE guardian_id = :g"),
            {"g": chose[4]},
        )
    te = next(
        r
        for r in api.call(office, "GET", "/api/v1/messaging/coverage").json()["languages"]
        if r["language"] == "te"
    )
    assert (te["messages_opened"], te["open_rate_percent"]) == (5, 100)
    # The fees category counts its own messages only.
    fees = api.call(office, "GET", "/api/v1/messaging/coverage?category=fees").json()
    assert all(r["messages_sent"] is None for r in fees["languages"])
