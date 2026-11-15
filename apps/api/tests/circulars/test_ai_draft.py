""" "Draft with AI" in the notice editor (FR-KB-108..FR-KB-117; D89, lead default, PO to
confirm; docs/06 §10.6, docs/09 Circulars, tasks, notices).

``POST /notices/{notice_id}/ai-draft`` drafts a cited English notice (and, when asked, the short
WhatsApp line) from one circular the caller can see or from a brief, and saves nothing: the
draft fills the editor, a person edits, saves, approves and sends through the normal endpoints
(invariant 9). Only the source's passages and the school's name reach the model (invariant 8;
no student field at all). Sentences the passages do not support are dropped (docs/06 §9). The
school's AI switch and monthly budget apply with the Ask problem codes; audited
``kb.notice_drafted`` with counts only. Synthetic data only, offline fake provider.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.knowledge import composition
from app.knowledge.config.circulars import load_circulars_config

from .conftest import C

pytestmark = pytest.mark.db

SPORTS = """Office of the District Educational Officer, Guntur.
Rc.No.789/C/2026 Date: 01/11/2026.
All schools shall conduct the Annual Sports Meet on 15/12/2026 at the district stadium.
Students must report at 8 a.m. in sports uniform.
An entry fee of Rs. 50 per student shall be paid on or before 20/11/2026.
Parents should send signed consent forms by 25/11/2026."""


def _blank(api: Any, who: Any) -> dict[str, Any]:
    res = api.call(who, "POST", "/api/v1/notices", json={"source": "blank"})
    assert res.status_code == 202, res.text
    out: dict[str, Any] = res.json()
    return out


def _draft(api: Any, who: Any, notice_id: str, body: dict[str, Any]) -> Any:
    return api.call(who, "POST", f"/api/v1/notices/{notice_id}/ai-draft", json=body)


def _events(admin: Engine, school: Any, notice_id: str) -> list[dict[str, Any]]:
    return [
        e
        for e in C.W.audit_events(admin, school.tenant_id, "kb.notice_drafted")
        if e["resource_id"] == uuid.UUID(notice_id)
    ]


def _roles(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    with admin.connect() as c:
        return [
            r[0]
            for r in c.execute(
                text(
                    "SELECT role FROM kb.llm_calls WHERE tenant_id = :t AND role = 'notice_draft'"
                ),
                {"t": tenant_id},
            )
        ]


def test_FR_KB_108_a_cited_draft_from_a_circular_fills_the_editor_and_saves_nothing(
    ai_on: Any, api: Any, admin_engine: Engine, installed: Any
) -> None:
    _runtime, transport = C.KB.install_runtime()
    school = ai_on.a
    office = school.people["office_staff"]
    document_id = C.circular(admin_engine, school, SPORTS, title="Annual sports meet")
    notice = _blank(api, office)
    before = len(_roles(admin_engine, school.tenant_id))
    res = _draft(api, office, notice["id"], {"source": "circular", "document_id": str(document_id)})
    assert res.status_code == 200, res.text
    draft = res.json()
    assert draft["notice_id"] == notice["id"]
    assert draft["document_id"] == str(document_id)
    assert draft["prompt"] == "parent_notice_cited.v1"
    # FR-KB-111: every factual sentence names a passage given in this request, with a quote
    # copied from that passage; the greeting states no fact and carries none.
    numbers = {p["number"] for p in draft["passages"]}
    factual = [s for s in draft["sentences"] if s["text"] != "Dear parents,"]
    assert factual
    for sentence in factual:
        assert sentence["citations"], sentence
        for c in sentence["citations"]:
            assert c["passage"] in numbers
            assert c["source"].startswith(f"sos://doc/{document_id}/")
            passage = next(p for p in draft["passages"] if p["number"] == c["passage"])
            assert c["quote"] in passage["text"]
    # FR-KB-112: the stand-in's invented date and amount were dropped by the server.
    assert draft["dropped_sentences"] >= 1
    assert "31/03/2031" not in draft["body_en"]
    assert "9,999" not in draft["body_en"]
    assert "15/12/2026" in draft["body_en"]
    assert draft["whatsapp_title"] is None, "not asked for"
    # Invariant 9: nothing was written to the notice.
    shown = api.call(office, "GET", f"/api/v1/notices/{notice['id']}").json()
    assert (shown["version"], shown["body_en"], shown["ai_drafted"]) == (
        notice["version"],
        "",
        False,
    )
    # FR-KB-110: only the circular's passages and the school's name went to the model.
    sent = str(transport.sent[-1])
    assert "Annual Sports Meet" in sent
    assert "Synthetic Student" not in sent
    assert "admission" not in sent.lower()
    # FR-KB-113, FR-KB-115: metered under the notices feature, audited with counts only.
    assert len(_roles(admin_engine, school.tenant_id)) == before + 1
    events = _events(admin_engine, school, notice["id"])
    assert len(events) == 1
    summary = events[0]["summary"]
    assert summary["outcome"] == "drafted"
    assert summary["sentences"] == len(draft["sentences"])
    assert summary["dropped_sentences"] == draft["dropped_sentences"]
    assert summary["source"] == "circular"
    assert events[0]["actor_id"] == office.user_id
    for value in summary.values():
        assert "Sports" not in str(value), "no text in the audit event"


def test_FR_KB_109_a_brief_drafts_with_paragraph_citations_and_the_whatsapp_line(
    ai_on: Any, api: Any
) -> None:
    office = ai_on.a.people["office_staff"]
    notice = _blank(api, office)
    brief = (
        "School will be closed on 02/12/2026 for the local festival.\n"
        "Classes resume on 03/12/2026 at the usual time."
    )
    res = _draft(api, office, notice["id"], {"source": "brief", "brief": brief, "whatsapp": True})
    assert res.status_code == 200, res.text
    draft = res.json()
    assert draft["document_id"] is None
    cited = [c for s in draft["sentences"] for c in s["citations"]]
    assert cited
    assert all(c["source"] is None and c["page"] is None for c in cited), "a brief opens nowhere"
    assert [p["number"] for p in draft["passages"]] == [1, 2]
    limit = load_circulars_config().cited_notice.whatsapp_title_max_chars
    assert draft["whatsapp_title"]
    assert len(draft["whatsapp_title"]) <= limit
    assert not any(ch.isdigit() for ch in draft["whatsapp_title"]) or "02/12/2026" in brief


def test_FR_KB_110_refused_sources(ai_on: Any, api: Any, admin_engine: Engine) -> None:
    """A brief with phone numbers, emails or Aadhaar-like numbers, a personal (C2) circular,
    a circular the caller cannot see and an empty brief are refused before any model call."""
    school = ai_on.a
    office = school.people["office_staff"]
    notice = _blank(api, office)
    before = len(_roles(admin_engine, school.tenant_id))
    phone = _draft(
        api, office, notice["id"], {"source": "brief", "brief": "Call 9876543210 for details."}
    )
    assert phone.status_code == 422
    assert phone.json()["errors"][0]["code"] == "notice_personal_data"
    personal = C.circular(admin_engine, school, SPORTS, sensitivity="C2")
    c2 = _draft(api, office, notice["id"], {"source": "circular", "document_id": str(personal)})
    assert c2.status_code == 422
    assert c2.json()["errors"][0]["code"] == "notice_source_personal"
    hidden = C.circular(admin_engine, school, SPORTS, acl=[("role", "owner")])
    nope = _draft(api, office, notice["id"], {"source": "circular", "document_id": str(hidden)})
    assert nope.status_code == 422
    assert nope.json()["errors"][0]["code"] == "not_found"
    empty = _draft(api, office, notice["id"], {"source": "brief", "brief": "   "})
    assert empty.status_code == 422
    assert len(_roles(admin_engine, school.tenant_id)) == before, "no model call"


def test_FR_KB_116_only_a_notice_still_being_written(ai_on: Any, api: Any) -> None:
    school = ai_on.a
    owner = school.people["owner"]
    approved = C.notice(school, approved=True)
    res = _draft(
        api, owner, str(approved), {"source": "brief", "brief": "Sports day is on 14/11/2026."}
    )
    assert res.status_code == 409
    assert res.json()["code"] == "notice_approved"
    other = ai_on.b.people["owner"]
    notice = _blank(api, owner)
    cross = _draft(
        api, other, notice["id"], {"source": "brief", "brief": "Sports day is on 14/11/2026."}
    )
    assert cross.status_code == 404


def test_FR_KB_113_ai_switch_and_budget_refuse_with_the_ask_codes(
    ai_on: Any, api: Any, admin_engine: Engine
) -> None:
    school = ai_on.a
    office = school.people["office_staff"]
    notice = _blank(api, office)
    body = {"source": "brief", "brief": "Sports day is on 14/11/2026 at the school ground."}
    policy = composition.runtime().policy
    try:
        C.KB.enable_ai(admin_engine, school.tenant_id, enabled=False)
        off = _draft(api, office, notice["id"], body)
        assert off.status_code == 503, off.text
        assert off.json()["code"] == "ai_disabled"
        C.KB.enable_ai(admin_engine, school.tenant_id)
        with admin_engine.begin() as c:
            c.execute(
                text(
                    "UPDATE core.tenants SET settings = settings || "
                    "'{\"ai_monthly_budget_inr\": 0}'::jsonb WHERE id = :t"
                ),
                {"t": school.tenant_id},
            )
        if policy is not None:
            policy.forget()
        spent = _draft(api, office, notice["id"], body)
        assert spent.status_code == 429, spent.text
        assert spent.json()["code"] == "ai_budget_exhausted"
    finally:
        C.KB.enable_ai(admin_engine, school.tenant_id)
        with admin_engine.begin() as c:
            c.execute(
                text(
                    "UPDATE core.tenants SET settings = settings - 'ai_monthly_budget_inr' "
                    "WHERE id = :t"
                ),
                {"t": school.tenant_id},
            )
        if policy is not None:
            policy.forget()
    assert _events(admin_engine, school, notice["id"]) == [], "nothing drafted, nothing audited"


def test_FR_KB_117_the_model_runs_with_no_database_transaction_open(
    ai_on: Any, api: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.knowledge import service as knowledge

    original = knowledge.draft_cited_notice
    seen: list[int] = []

    def watching(tenant_id: Any, source: Any) -> Any:
        with admin_engine.connect() as c:
            seen.append(
                int(
                    c.execute(
                        text(
                            "SELECT count(*) FROM pg_stat_activity WHERE usename = 'sos_app' "
                            "AND datname = current_database() "
                            "AND state LIKE 'idle in transaction%'"
                        )
                    ).scalar_one()
                )
            )
        return original(tenant_id, source)

    monkeypatch.setattr(knowledge, "draft_cited_notice", watching)
    office = ai_on.a.people["office_staff"]
    notice = _blank(api, office)
    res = _draft(
        api, office, notice["id"], {"source": "brief", "brief": "Sports day is on 14/11/2026."}
    )
    assert res.status_code == 200, res.text
    assert seen == [0]


def test_FR_KB_112_an_unsupported_draft_is_refused_and_audited(
    ai_on: Any, api: Any, admin_engine: Engine
) -> None:
    """A brief with nothing the stand-in can cite (Telugu only, English first) leaves no
    supported sentence: 422 ``notice_draft_unsupported``, audited with the outcome only."""
    school = ai_on.a
    office = school.people["office_staff"]
    notice = _blank(api, office)
    res = _draft(
        api,
        office,
        notice["id"],
        {"source": "brief", "brief": "పాఠశాల 02/12/2026 న మూసివేయబడుతుంది."},
    )
    assert res.status_code == 422, res.text
    assert res.json()["errors"][0]["code"] == "notice_draft_unsupported"
    events = _events(admin_engine, school, notice["id"])
    assert [e["summary"]["outcome"] for e in events] == ["unsupported"]
