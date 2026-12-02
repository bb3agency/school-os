"""Journey Q4-5: documents, Ask and notices (wave Q4, D103). Synthetic data only.

One school of its own (WhatsApp connected through the FAKE Meta provider, every template
approved), the knowledge runtime on the OFFLINE fake model and the fake embeddings provider.
Every route is called as the right role in sequence and every worker step runs eagerly through
the Celery task the outbox would have sent it to (``ops.OUTBOX_ROUTES``) or the beat task that
sweeps it:

1. The office admin uploads a circular (FR-DOC-001..004): the malware scan, a second version
   (FR-DOC-006), the ACL (FR-DOC-008) and a restricted (C3) file only sensitive readers open and
   that is never indexed (docs/06 §4).
2. The scan hands the version to ingestion (``kb.document.ready`` → ``knowledge.ingest_version``):
   chunks, fake embeddings and the index (docs/06 §4).
3. Indexing a circular queues its reading (``circulars.read.requested``, FR-CIR-001..003); a
   suggested deadline is confirmed into a task (FR-CIR-004, FR-TASK-001); the daily reminder
   (beat ``circulars.send_task_reminders``) reaches the owner's bell (FR-TASK-007); "What's due
   this week?" in Ask lists it with a task citation (D74).
4. Ask the school (US-801..US-803, FR-KB-001..012): a grounded answer whose citations validate
   and whose source chip resolves to the cited page; a question about a document the caller may
   not see is "not found"; the attendance and compliance tools (FR-KB-070, FR-KB-077); a
   verified answer (FR-KB-030) and a knowledge gap answered from the gap screen (FR-KB-081..087);
   the AI answer usage (FR-KB-011) counted by the control plane's collector and the quota alert
   pulled into the owner's and principal's bells (ADR-0038 follow-up, D57).
5. A parent notice drafted by AI from the circular (FR-NOTICE-003, a draft only) is edited and
   approved by a person (FR-NOTICE-004), then sent on WhatsApp (US-2204, FR-MSG-011/012): the
   fake Meta provider, the delivery log (delivered and failed from signed webhooks,
   FR-MSG-016/018), STOP (FR-MSG-010) and the class teacher's not-reached list (FR-MSG-041/044).
6. An urgent closure message (FR-MSG-048/049) and the school-reopens message (FR-MSG-060/061).
"""

from __future__ import annotations

import datetime as dt
import importlib.util
import sys
import uuid
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.circulars import service as circulars
from app.core import pdf
from app.core.config import get_settings
from app.core.db import platform_session, tenant_session
from app.knowledge import composition, gaps
from app.knowledge.ingestion import hooks
from app.messaging.providers.fake import STATE
from app.messaging.sends import service as sends
from app.notifications import quota_sync
from app.ops import service as ops
from app.platform import repository as platform_repo
from app.platform import usage

pytestmark = pytest.mark.db

_HERE = Path(__file__).resolve()
TESTS = _HERE.parents[1]


def _load(name: str, path: Path) -> ModuleType:
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, path)
        assert spec is not None
        assert spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


W = _load("sos_test_api_world", _HERE.with_name("world.py"))
KB = _load("sos_test_ask_support", TESTS / "knowledge" / "ask_support.py")
C = _load("sos_test_circulars_support", TESTS / "circulars" / "support.py")
M = _load("sos_test_messaging_support", TESTS / "messaging" / "support.py")
S = _load("sos_test_messaging_sends_support", TESTS / "messaging" / "sends_support.py")
R = _load("sos_test_record_tools_db", TESTS / "knowledge" / "test_record_tools_db.py")
D = KB.D
ING = KB.S

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# A circular with one deadline inside this week and one later (the fake model's deterministic
# circular reading finds DD/MM/YYYY dates after "on or before" / "on").
TODAY = S.today()
DUE = TODAY + dt.timedelta(days=3)
LATER = TODAY + dt.timedelta(days=20)
CIRCULAR = (
    "Office of the District Educational Officer, Guntur.\n"
    f"Rc.No.789/Q4/2026 Date: {TODAY:%d/%m/%Y}.\n"
    "Sub: Synthetic library audit for 2026-27.\n"
    f"All Headmasters are requested to submit the library stock register on or before "
    f"{DUE:%d/%m/%Y}.\n"
    f"A review meeting will be conducted on {LATER:%d/%m/%Y} at the district office."
)
PRIVATE = (
    "Synthetic staff appraisal schedule.\n"
    "The quindecagon appraisal panel meets in the principal's office on Thursday."
)
QUESTION = "When must the library stock register be submitted?"
HIDDEN_QUESTION = "Quindecagon appraisal panel?"


@pytest.fixture
def school(admin_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    """A sending school of its own (tests/messaging/sends_support.py) with Ask switched on, the
    offline model, a fake PDF renderer; everything patched is put back afterwards.
    ``SOS_KB_ENABLED`` on for the documents → ingestion hooks as the worker reads it."""
    on = get_settings().model_copy(update={"kb_enabled": True})
    monkeypatch.setattr(hooks, "get_settings", lambda: on)
    with S.public_origin():
        s = S._make_school(admin_engine)
        C.install()
        KB.enable_ai(admin_engine, s.tenant_id)
        STATE.sent.clear()
        STATE.failing.clear()
        STATE.forced.clear()
        try:
            yield s
        finally:
            STATE.sent.clear()
            STATE.failing.clear()
            STATE.forced.clear()
            pdf.set_renderer(None)
            pdf.set_image_renderer(None)
            composition.set_runtime(None)


def drain(admin: Engine, tenant_id: uuid.UUID) -> list[str]:
    """Relay this school's pending outbox events to their consumers eagerly until none is left
    (recipe 53bc44b0); returns the event types in the order they ran."""
    import sos_worker.celery_app as worker

    worker.celery_app.loader.import_default_modules()
    ran: list[str] = []
    for _ in range(12):
        with admin.begin() as c:
            rows = list(
                c.execute(
                    text(
                        "UPDATE ops.outbox SET dispatched_at = now() WHERE id IN ("
                        "SELECT id FROM ops.outbox WHERE tenant_id = :t AND dispatched_at IS NULL "
                        "ORDER BY created_at) RETURNING id, event_type, payload, created_at"
                    ),
                    {"t": tenant_id},
                ).mappings()
            )
        if not rows:
            return ran
        for row in sorted(rows, key=lambda r: r["created_at"]):
            task = ops.OUTBOX_ROUTES.get(row["event_type"])
            assert task is not None, f"no consumer for {row['event_type']}"
            result = worker.celery_app.tasks[task].apply(
                kwargs={
                    "tenant_id": str(tenant_id),
                    "event_id": str(row["id"]),
                    "payload": dict(row["payload"]),
                }
            )
            assert result.successful(), (row["event_type"], result.traceback)
            ran.append(row["event_type"])
    raise AssertionError(f"the outbox kept growing: {ran}")


def upload(api: Any, who: Any, data: bytes, ct: str, name: str, **extra: Any) -> dict[str, Any]:
    body = {"filename": name, "content_type": ct, "size_bytes": len(data)}
    res = api.call(who, "POST", "/api/v1/documents/uploads", json={**body, **extra})
    assert res.status_code == 201, res.text
    out: dict[str, Any] = res.json()
    assert D.memory_store().browser_post(out["fields"], data, ct) == 204
    return out


def docx(body: str) -> bytes:
    data: bytes = ING.docx("".join(ING.p(line) for line in body.splitlines()))
    return data


def register(api: Any, who: Any, upload_id: str, title: str, **extra: Any) -> dict[str, Any]:
    res = api.call(
        who,
        "POST",
        "/api/v1/documents",
        json={"upload_id": upload_id, "title": title, **extra},
    )
    assert res.status_code == 202, res.text
    out: dict[str, Any] = res.json()
    return out


def ask(api: Any, who: Any, question: str) -> tuple[str, list[str], dict[str, Any]]:
    res, events = KB.ask(api, who, question)
    assert res.status_code == 200, res.text
    words = " ".join(d["text"] for e, d in events if e == "token")
    cited = [d["source"] for e, d in events if e == "citation"]
    done = next(d for e, d in events if e == "done")
    return words, cited, done


def bell(api: Any, who: Any) -> list[dict[str, Any]]:
    res = api.call(who, "GET", "/api/v1/notifications", params={"limit": 100})
    assert res.status_code == 200, res.text
    data: list[dict[str, Any]] = res.json()["data"]
    return data


def chunk_count(admin: Engine, document_id: str) -> int:
    with admin.connect() as c:
        return int(
            c.execute(
                text("SELECT count(*) FROM kb.document_chunks WHERE document_id = :d"),
                {"d": document_id},
            ).scalar_one()
        )


def test_Q4_5_documents_ask_and_notices(  # noqa: PLR0915 - one journey
    school: Any, api: Any, admin_engine: Engine
) -> None:
    tid = school.tenant_id
    office, principal = school.people["office_admin"], school.people["principal"]
    class_teacher, owner = school.people["class_teacher"], school.people["owner"]
    all_roles = [{"principal_type": "role", "principal_ref": r} for _kind, r in KB.ALL_ROLES_ACL]

    # --- 1. Upload, scan, versions, ACL and a restricted file ----------------------------------
    # A principal-only paper first (ACL: the principal role), in two versions (FR-DOC-006).
    up_p = upload(api, office, docx("Draft only."), DOCX, "appraisal.docx", purpose="policy")
    private = register(
        api,
        office,
        up_p["upload_id"],
        "Synthetic appraisal schedule",
        doc_type="policy",
        acl=[{"principal_type": "role", "principal_ref": "principal"}],
    )
    drain(admin_engine, tid)
    up_v2 = upload(
        api, office, docx(PRIVATE), DOCX, "appraisal.docx", purpose="policy",
        document_id=private["id"],
    )  # fmt: skip
    v2 = api.call(
        office,
        "POST",
        f"/api/v1/documents/{private['id']}/versions",
        json={"upload_id": up_v2["upload_id"]},
    )
    assert v2.status_code == 202, v2.text
    assert "kb.version.ready" in drain(admin_engine, tid)
    detail = api.call(office, "GET", f"/api/v1/documents/{private['id']}").json()
    assert [v["version_no"] for v in detail["versions"]] == [2, 1]
    assert detail["current_version"]["status"] == "ready"
    assert api.call(class_teacher, "GET", f"/api/v1/documents/{private['id']}").status_code == 404

    # A question about it: "not found" for the class teacher (nothing of it reaches them or the
    # model, invariant 8), answered from version 2 for the principal.
    _store, transport, _pdf = C.install()
    KB.enable_ai(admin_engine, tid)
    words, cited, done = ask(api, class_teacher, HIDDEN_QUESTION)
    assert done["status"] == "not_found", (done, words, cited)
    assert cited == []
    assert "office on Thursday" not in words
    assert all("office on Thursday" not in str(body) for body in transport.sent)
    hidden_chip = f"sos://doc/{private['id']}/v2#p1"
    assert (
        api.call(
            class_teacher, "GET", "/api/v1/knowledge/resolve", params={"source": hidden_chip}
        ).status_code
        == 404
    )
    words, cited, done = ask(api, principal, HIDDEN_QUESTION)
    assert done["status"] == "answered", (done, words)
    assert cited, words
    assert all(c.startswith(f"sos://doc/{private['id']}/v2#p") for c in cited), cited

    # The circular, for everyone.
    up = upload(api, office, docx(CIRCULAR), DOCX, "library-audit.docx", purpose="circular")
    doc = register(
        api,
        office,
        up["upload_id"],
        "Synthetic library audit circular",
        doc_type="circular",
        acl=all_roles,
    )
    doc_id = doc["id"]
    ran = drain(admin_engine, tid)
    # The scan hands over to ingestion, ingestion to the circular reading (docs/06 §4.9).
    assert "document.version.registered" in ran, ran  # the malware scan
    assert "kb.version.ready" in ran, ran  # the clean version → ingestion
    assert "circulars.read.requested" in ran, ran
    got = api.call(office, "GET", f"/api/v1/documents/{doc_id}")
    assert got.status_code == 200, got.text
    assert got.json()["current_version"]["status"] == "ready", got.json()
    assert chunk_count(admin_engine, doc_id) >= 1  # chunked, embedded (fake) and indexed

    # The class teacher reads it too (all-roles ACL).
    assert api.call(class_teacher, "GET", f"/api/v1/documents/{doc_id}").status_code == 200

    # A restricted (C3) scan: ready after the scan, never indexed, closed to office staff (no
    # student.read_sensitive; the class teacher holds it for their section).
    up3 = upload(api, office, D.pdf("q4-c3"), "application/pdf", "staff-file.pdf", purpose="other")
    c3 = register(
        api, office, up3["upload_id"], "Synthetic restricted file", sensitivity="C3", acl=all_roles
    )
    drain(admin_engine, tid)
    assert (
        api.call(office, "GET", f"/api/v1/documents/{c3['id']}").json()["current_version"]["status"]
        == "ready"
    )
    assert chunk_count(admin_engine, c3["id"]) == 0
    staff = school.people["office_staff"]
    c3_url = api.call(staff, "GET", f"/api/v1/documents/{c3['id']}/download-url")
    assert c3_url.status_code == 403, c3_url.text
    assert (
        api.call(principal, "GET", f"/api/v1/documents/{c3['id']}/download-url").status_code == 200
    )

    # --- 3. The circular's reading → a task → its reminder → "What's due this week?" ----------
    circ = api.call(office, "GET", f"/api/v1/circulars/{doc_id}")
    assert circ.status_code == 200, circ.text
    reading = circ.json()
    assert reading["reading"]["status"] == "ready", reading
    suggestions = reading["reading"]["suggestions"]
    first = next(s for s in suggestions if s["due_on"] == DUE.isoformat())
    confirmed = api.call(
        office,
        "POST",
        f"/api/v1/circular-suggestions/{first['id']}/confirm",
        json={"owner_membership_id": str(office.membership_id),
              "title": "Submit the library stock register"},
        headers={"If-Match": f'W/"{first["version"]}"'},
    )  # fmt: skip
    assert confirmed.status_code == 201, confirmed.text
    task = confirmed.json()
    week = api.call(office, "GET", "/api/v1/tasks", params={"due": "week"})
    assert week.status_code == 200, week.text
    assert task["id"] in {t["id"] for t in week.json()["data"]}
    with tenant_session(tid) as db:
        assert circulars.send_reminders(db, today=DUE - dt.timedelta(days=1)) >= 1
    reminders = [n for n in bell(api, office) if n["resource_type"] == "task"]
    assert any(n["resource_id"] == task["id"] for n in reminders), reminders

    transport, events = R.ask_with(api, office, "list_due_tasks", {})
    C.install()  # ask_with installs its own scripted model and clears the runtime after
    due_text = " ".join(r["content"][0]["text"] for r in transport.results)
    assert "Submit the library stock register" in due_text
    assert f"sos://task/{task['id']}" in [d["source"] for e, d in events if e == "citation"]

    # --- 4. Ask the school ---------------------------------------------------------------------
    # A grounded answer: every citation is a passage of the circular that the caller can see.
    # (The office admin manages ACLs school-wide, so retrieval lets them see every document.)
    words, cited, done = ask(api, office, QUESTION)
    assert done["status"] == "answered", done
    assert done["cited_sources"] == len(cited), done
    assert any(c.startswith(f"sos://doc/{doc_id}/v1#p") for c in cited), (cited, words)
    # The source chip resolves to the cited page of the document (US-2503, FR-KB-042).
    chip = api.call(office, "GET", "/api/v1/knowledge/resolve", params={"source": cited[0]})
    assert chip.status_code == 200, chip.text
    assert chip.json()["href"].startswith(f"/documents/{doc_id}"), chip.json()

    # Attendance counts and the compliance register through their read-only tools.
    for tool, kind, href in (
        ("get_attendance_summary", "attendance", "/attendance"),
        ("list_compliance_status", "compliance", "/compliance"),
    ):
        _transport, events = R.ask_with(api, principal, tool, {})
        tool_cited = [d["source"] for e, d in events if e == "citation"]
        assert tool_cited, (tool, events)
        assert all(c.startswith(f"sos://{kind}") for c in tool_cited), tool_cited
        res = api.call(
            principal, "GET", "/api/v1/knowledge/resolve", params={"source": tool_cited[0]}
        )
        assert res.status_code == 200, res.text
        assert res.json()["href"] == href
    C.install()
    KB.enable_ai(admin_engine, tid)

    # A verified answer quoting the circular is found first by the next asker (FR-KB-030).
    due_quote = f"on or before {DUE:%d/%m/%Y}"
    verified = api.call(
        principal,
        "POST",
        "/api/v1/knowledge/verified-answers",
        json={
            "question": QUESTION,
            "language": "en",
            "answer_text": f"The library stock register is due on {DUE:%d/%m/%Y}.",
            "citations": [{"source": f"sos://doc/{doc_id}/v1#p1", "cited_text": due_quote}],
        },
    )
    assert verified.status_code == 201, verified.text
    vid = verified.json()["id"]
    _words, cited, _done = ask(api, school.people["office_staff"], QUESTION)
    assert f"sos://verified/{vid}" in cited, cited

    # The unanswered question becomes a knowledge gap (the knowledge.collect_gaps job); a
    # verified answer written from the gap screen closes it.
    with tenant_session(tid) as db:
        assert gaps.collect(db).questions >= 1
    listed = api.call(principal, "GET", "/api/v1/knowledge/gaps", params={"limit": 200})
    assert listed.status_code == 200, listed.text
    gap = next(g for g in listed.json()["data"] if "quindecagon" in g["question"].lower())
    closed = api.call(
        principal,
        "POST",
        f"/api/v1/knowledge/gaps/{gap['id']}/verified-answer",
        json={
            "question": gap["question"],
            "language": "en",
            "answer_text": "The appraisal panel meets on Thursday.",
            "citations": [{"source": f"sos://doc/{private['id']}/v2#p1",
                           "cited_text": "meets in the principal's office on Thursday"}],
        },
        headers={"If-Match": f'"{gap["version"]}"'},
    )  # fmt: skip
    assert closed.status_code == 200, closed.text
    assert closed.json()["resolution"] == "verified_answer"

    # Usage: this month's answers for the school, counted by the control plane's collector,
    # and the quota alert pulled into the owner's and principal's bells.
    used = api.call(principal, "GET", "/api/v1/knowledge/usage")
    assert used.status_code == 200, used.text
    assert used.json()["state"] == "ok", used.json()
    answers = used.json()["answers_used"]
    assert answers is not None, used.json()
    assert answers >= 3, used.json()
    collected = usage.collect_tenant(tid, TODAY)
    assert collected["ai_answers"] >= answers, collected
    with platform_session() as pdb:
        # What usage.check_ai_quota records once a bundle's included answers are crossed (the
        # bundle set-up is the control plane's journey: tests/platform/test_ai_quota_alerts.py).
        assert platform_repo.record_threshold(
            pdb,
            {
                "tenant_id": tid,
                "metric": usage.AI_QUOTA_METRIC,
                "threshold": 80,
                "period_start": TODAY.replace(day=1),
                "usage_value": Decimal(answers),
                "limit_value": Decimal(answers + 1),
            },
        )
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(quota_sync, "control_plane_here", lambda settings=None: True)
        assert quota_sync.sync_school(tid) == 2
    for who in (owner, principal):
        assert any(n["resource_type"] == "plan_billing" for n in bell(api, who))

    # --- 5. A parent notice: AI draft, a person edits and approves, WhatsApp send ---------------
    started = api.call(
        office, "POST", "/api/v1/notices", json={"source": "circular", "document_id": doc_id}
    )
    assert started.status_code == 202, started.text
    notice_id = started.json()["id"]
    assert "circulars.notice.draft_requested" in drain(admin_engine, tid)
    notice = api.call(office, "GET", f"/api/v1/notices/{notice_id}")
    assert notice.status_code == 200, notice.text
    assert (notice.json()["status"], notice.json()["ai_drafted"]) == ("draft", True)
    # "Draft with AI" in the editor fills it again from the circular; nothing is saved by it.
    redraft = api.call(
        office,
        "POST",
        f"/api/v1/notices/{notice_id}/ai-draft",
        json={"source": "circular", "document_id": doc_id},
    )
    assert redraft.status_code == 200, redraft.text
    assert redraft.json()["body_en"], redraft.json()
    # A draft is never sent: the broadcast preview refuses it until a person approves.
    section = {"section_ids": [str(school.ids["section_9a"])]}
    early = api.call(
        office, "POST", f"/api/v1/notices/{notice_id}/broadcasts/preview", json=section
    )
    assert early.status_code == 409, early.text
    edited = api.call(
        office,
        "PATCH",
        f"/api/v1/notices/{notice_id}",
        json={"title_en": "Library audit",
              "body_en": f"Please return all library books by {DUE:%d/%m/%Y}."},
        headers={"If-Match": notice.headers["ETag"]},
    )  # fmt: skip
    assert edited.status_code == 200, edited.text
    approved = api.call(
        principal,
        "POST",
        f"/api/v1/notices/{notice_id}/approve",
        json={},
        headers={"If-Match": edited.headers["ETag"]},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    drain(admin_engine, tid)  # the A4 PDF and image (fake renderer)

    # Families of IX-A: two opted in, one who never opted in.
    _s1, delivered_g, delivered_mobile = S.opted_guardian(api, school, "notices")
    _s2, failed_g, failed_mobile = S.opted_guardian(api, school, "notices")
    never_student, never_g, _never_mobile = M.guardian(school)
    preview = api.call(
        office, "POST", f"/api/v1/notices/{notice_id}/broadcasts/preview", json=section
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["recipients"] >= 2, preview.json()
    assert preview.json()["skipped"].get("no_optin", 0) >= 1, preview.json()
    sent = api.call(
        office,
        "POST",
        f"/api/v1/notices/{notice_id}/broadcasts",
        json={**section, "preview_token": preview.json()["preview_token"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert sent.status_code == 202, sent.text
    broadcast_id = sent.json()["id"]
    assert "messaging.send" in drain(admin_engine, tid)
    sends.send_due(tid, now=S.at(12, days=1))  # the send sweep at a time inside the sending window
    to = {m["to"]: m for m in STATE.sent}
    assert {"91" + delivered_mobile, "91" + failed_mobile} <= set(to), list(to)
    assert all(m.get("name", "").startswith("sos_school_notice") for m in STATE.sent)

    # Meta's signed delivery statuses: one delivered, one failed (the inbox job applies them).
    waba = M.rows(admin_engine, "SELECT waba_id FROM msg.accounts WHERE tenant_id = :t", t=tid)[0][
        "waba_id"
    ]
    for mobile, state, code in ((delivered_mobile, "delivered", None),
                                (failed_mobile, "failed", 131026)):  # fmt: skip
        res = M.post(api.client, M.status(waba, to["91" + mobile]["id"], state, code=code))
        assert res.status_code == 200, res.text
    assert "messaging.inbox" in drain(admin_engine, tid)  # the webhook queues the inbox job
    log = {
        r["guardian_id"]: r["status"]
        for r in S.message_rows(admin_engine, broadcast_id=uuid.UUID(broadcast_id))
    }
    assert (log[delivered_g], log[failed_g]) == ("delivered", "failed"), log
    report = api.call(office, "GET", f"/api/v1/messaging/broadcasts/{broadcast_id}")
    assert report.status_code == 200, report.text
    counts = report.json()["broadcast"]["counts"]
    assert counts.get("delivered", 0) >= 1, counts
    assert counts.get("failed", 0) >= 1, counts
    assert delivered_mobile not in report.text

    # The parent of the delivered message replies STOP: no more notices for that number.
    res = M.post(api.client, M.inbound(waba, "91" + delivered_mobile, text_body="STOP"))
    assert res.status_code == 200, res.text
    drain(admin_engine, tid)
    optins = api.call(office, "GET", f"/api/v1/guardians/{delivered_g}/optins").json()
    assert {c["category"]: c for c in optins["categories"]}["notices"]["stopped_by_parent"]

    # The class teacher's not-reached list (IX-A): the family that never opted in and the one
    # that stopped; the broadcast follow-up names the failed message. No phone numbers.
    path = f"/api/v1/sections/{school.ids['section_9a']}/optins/not-reached"
    reach = api.call(class_teacher, "GET", path)
    assert reach.status_code == 200, reach.text
    listed = {g["guardian_id"]: g["reason"] for i in reach.json()["items"] for g in i["guardians"]}
    assert listed.get(str(never_g)) == "no_optin", listed
    assert str(delivered_g) in listed, listed
    assert str(never_student) in {i["student_id"] for i in reach.json()["items"]}
    follow = api.call(
        class_teacher, "GET", f"/api/v1/messaging/broadcasts/{broadcast_id}/follow-up"
    )
    assert follow.status_code == 200, follow.text
    outcomes = {
        g["guardian_id"]: i["outcome"] for i in follow.json()["items"] for g in i["guardians"]
    }
    assert outcomes.get(str(failed_g)) == "failed", outcomes
    for mobile in (delivered_mobile, failed_mobile):
        assert mobile not in reach.text
        assert mobile not in follow.text

    # --- 6. The urgent closure message, then the school-reopens message -------------------------
    closure_body = {
        "whole_school": True,
        "closed_from": (TODAY + dt.timedelta(days=1)).isoformat(),
        "reason": "weather",
    }
    p = api.call(principal, "POST", "/api/v1/messaging/closures/preview", json=closure_body)
    assert p.status_code == 200, p.text
    assert p.json()["blocked_reason"] is None, p.json()
    assert p.json()["recipients"] >= 1, p.json()
    closure = api.call(
        principal,
        "POST",
        "/api/v1/messaging/closures",
        json={**closure_body, "preview_token": p.json()["preview_token"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert closure.status_code == 202, closure.text
    closure_id = closure.json()["id"]
    assert "messaging.send" in drain(admin_engine, tid)
    sends.send_due(tid, now=S.at(12, days=1))
    closures = [m for m in STATE.sent if m.get("name", "").startswith("sos_school_closure")]
    assert {m["to"] for m in closures} >= {"91" + failed_mobile}, closures
    # The parent who said STOP gets no closure message either (notices opt-in).
    assert "91" + delivered_mobile not in {m["to"] for m in closures}

    reopen_body = {"reopens_on": (TODAY + dt.timedelta(days=2)).isoformat()}
    rp = api.call(
        principal,
        "POST",
        f"/api/v1/messaging/closures/{closure_id}/reopening/preview",
        json=reopen_body,
    )
    assert rp.status_code == 200, rp.text
    reopening = api.call(
        principal,
        "POST",
        f"/api/v1/messaging/closures/{closure_id}/reopening",
        json={**reopen_body, "preview_token": rp.json()["preview_token"]},
        headers={"Idempotency-Key": str(uuid.uuid4())},
    )
    assert reopening.status_code == 202, reopening.text
    assert "messaging.send" in drain(admin_engine, tid)
    sends.send_due(tid, now=S.at(12, days=1))
    reopens = [m for m in STATE.sent if m.get("name", "").startswith("sos_school_reopening")]
    assert {m["to"] for m in reopens} >= {"91" + failed_mobile}, STATE.sent
    listing = api.call(principal, "GET", "/api/v1/messaging/closures")
    assert listing.status_code == 200, listing.text
    row = next(c for c in listing.json()["items"] if c["id"] == closure_id)
    assert row["counts"].get("sent", 0) >= 1, row
    assert row.get("reopening") is not None, row


def test_Q4_5_the_journeys_sweeps_are_on_the_beat() -> None:
    """The steps above ran the per-school jobs by hand; in a deployment the beat runs them:
    the outbox relay, task reminders, the WhatsApp send and inbox sweeps, knowledge gaps and the
    AI answer quota pull (FR-OPS-004, FR-TASK-007, FR-MSG-016, FR-KB-081, D57)."""
    import sos_worker.celery_app as worker

    worker.celery_app.loader.import_default_modules()
    scheduled = {entry["task"] for entry in worker.celery_app.conf.beat_schedule.values()}
    needed = {
        "ops.dispatch_outbox",
        "circulars.send_task_reminders",
        "messaging.send_sweep",
        "messaging.sweep_inbox",
        "knowledge.collect_gaps",
        quota_sync.TASK,
    }
    assert needed <= scheduled, needed - scheduled
    assert needed <= set(worker.celery_app.tasks), needed - set(worker.celery_app.tasks)
