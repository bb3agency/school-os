"""Fee follow-up log (FM-09; ADR-0073; US-4601..US-4605; FR-FEE-246..265; invariants 1, 2, 3, 5,
7, 14).

Synthetic data only (invariant 11): made-up students and notes. Entries are coded, append-only
(corrections are new entries), the note is encrypted and shown only to holders of
``fee.followup.record``; pauses and promises are derived from the entries that still count.

Setup (tests/fees/support.py): TUI 3000 + EXM 500 + BUS 1000 per term; term 1 overdue, term 2
due in 30 days. The fee ``school`` is shared by the fee tests, so every check looks at the
accounts made here.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import typing
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, Table, inspect, text

from app.core import holds as core_holds
from app.core.db import tenant_session
from app.core.errors import Conflict, Forbidden, NotFound, ValidationFailed
from app.fees import followup_schemas as fs
from app.fees import followups
from app.fees import service as fees
from app.fees.followup_models import FOLLOWUP_MODELS, FeeFollowup
from app.fees.followup_schemas import FeeFollowupIn

F: Any = __import__("sys").modules["sos_test_fees_support"]
W = F.W
D = Decimal
NOTE = "Synthetic note: father said salary comes on the 5th"
LOG = "/api/v1/fees/accounts/{}/followups"
PROMISES = "/api/v1/fees/followups/promises"


# --- pure: configuration, state and promise status ----------------------------------------------


def test_FR_FEE_246_codes_in_the_yaml_match_the_api() -> None:
    cfg = followups.load_config()
    assert set(cfg.actions) == set(typing.get_args(fs.FollowupAction))
    assert set(cfg.outcomes) == set(typing.get_args(fs.FollowupOutcome))
    assert set(cfg.pause_reasons) == set(typing.get_args(fs.PauseReason))
    assert cfg.limits.note_max_length <= 400  # the schema's hard cap
    assert cfg.retention.keep_years >= 1


def _entry(account: uuid.UUID, n: int, **values: Any) -> FeeFollowup:
    base: dict[str, Any] = {
        "id": uuid.UUID(int=n),
        "tenant_id": uuid.UUID(int=0),
        "account_id": account,
        "student_id": uuid.UUID(int=99),
        "entry_on": dt.date(2026, 11, 1),
        "action": "call_made",
        "outcome": None,
        "promised_by": None,
        "promised_amount": None,
        "pause_until": None,
        "pause_reason": None,
        "pause_lifted": False,
        "corrects_id": None,
        "note_ciphertext": None,
        "key_version": None,
        "recorded_by": uuid.UUID(int=7),
        "created_at": dt.datetime(2026, 11, 1, tzinfo=dt.UTC) + dt.timedelta(minutes=n),
    }
    base.update(values)
    return FeeFollowup(**base)


def test_FR_FEE_251_latest_pause_counts_lifts_and_corrections() -> None:
    a = uuid.uuid4()
    day = dt.date(2026, 11, 10)
    first = _entry(a, 1, pause_until=dt.date(2026, 11, 20), pause_reason="hardship")
    state = followups.states_of([first])[a]
    assert state.paused_on(day)
    assert state.paused_on(dt.date(2026, 11, 20))
    assert not state.paused_on(dt.date(2026, 11, 21))
    lifted = _entry(a, 2, pause_lifted=True)
    assert not followups.states_of([first, lifted])[a].paused_on(day)
    # A correction of the lift brings the earlier pause back.
    fix = _entry(a, 3, action="record_only", corrects_id=lifted.id)
    assert followups.states_of([first, lifted, fix])[a].paused_on(day)


def test_FR_FEE_254_promise_kept_due_and_broken() -> None:
    a = uuid.uuid4()
    promise = _entry(
        a,
        1,
        outcome="promised_to_pay",
        promised_by=dt.date(2026, 11, 15),
        promised_amount=D("2000.00"),
    )
    before = dt.date(2026, 11, 10)
    after = dt.date(2026, 11, 16)
    assert followups.promise_status(promise, [], D("3500.00"), before) == ("due", D("0.00"))
    assert followups.promise_status(promise, [], D("3500.00"), after)[0] == "broken"
    part = [(dt.date(2026, 11, 5), D("1500.00"))]
    assert followups.promise_status(promise, part, D("2000.00"), after)[0] == "broken"
    paid = [*part, (dt.date(2026, 11, 14), D("500.00"))]
    assert followups.promise_status(promise, paid, D("1500.00"), after) == ("kept", D("2000.00"))
    # A receipt before the promise day or after the promised day does not count.
    outside = [(dt.date(2026, 10, 30), D("5000.00")), (dt.date(2026, 11, 16), D("5000.00"))]
    assert followups.promise_status(promise, outside, D("1.00"), after)[0] == "broken"
    # Nothing overdue any more: kept.
    assert followups.promise_status(promise, [], D("0.00"), after)[0] == "kept"
    no_amount = _entry(
        a, 2, outcome="promised_to_pay", promised_by=dt.date(2026, 11, 15), promised_amount=None
    )
    one = [(dt.date(2026, 11, 3), D("10.00"))]
    assert followups.promise_status(no_amount, one, D("100.00"), after)[0] == "kept"


# --- database shape (invariants 1, 12) ----------------------------------------------------------


@pytest.mark.db
@pytest.mark.parametrize("model", FOLLOWUP_MODELS, ids=lambda m: m.__tablename__)
def test_FR_FEE_246_model_matches_database(model: Any, admin_engine: Engine) -> None:
    table = model.__table__
    assert isinstance(table, Table)
    cols = {
        c["name"]: c for c in inspect(admin_engine).get_columns(table.name, schema=table.schema)
    }
    assert set(cols) == {c.name for c in table.columns}
    for col in table.columns:
        assert cols[col.name]["nullable"] == col.nullable, f"{table.name}.{col.name}"


@pytest.mark.db
def test_INV_1_followups_have_forced_rls_and_append_only_grants(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        forced: Any = c.execute(
            text(
                "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class k JOIN "
                "pg_namespace n ON n.oid = k.relnamespace WHERE n.nspname = 'fin' "
                "AND k.relname = 'fee_followups'"
            )
        ).scalar_one()
        assert forced is True
        updatable: set[str] = set(
            c.execute(
                text(
                    "SELECT column_name FROM information_schema.column_privileges "
                    "WHERE table_schema = 'fin' AND table_name = 'fee_followups' "
                    "AND grantee = 'sos_app' AND privilege_type = 'UPDATE'"
                )
            ).scalars()
        )
        assert updatable == {"note_ciphertext", "key_version"}
        for role, priv, held in (
            ("sos_platform", "SELECT", False),
            ("sos_readonly", "SELECT", False),
            ("sos_app", "TRUNCATE", False),
        ):
            got: Any = c.execute(
                text("SELECT has_table_privilege(:r, 'fin.fee_followups', :p)"),
                {"r": role, "p": priv},
            ).scalar_one()
            assert got is held, (role, priv)


# --- helpers -------------------------------------------------------------------------------------


def _record(school: Any, account: uuid.UUID, role: str = "accountant", **values: Any) -> Any:
    values.setdefault("action", "call_made")
    return F.call(school, role, fees.record_followup, account, FeeFollowupIn(**values))


def _log(school: Any, account: uuid.UUID, role: str = "accountant") -> Any:
    return F.call(school, role, fees.followup_log, account)


def _codes(exc: ValidationFailed) -> set[tuple[str, str]]:
    return {(e["field"], e["code"]) for e in exc.errors}


# --- US-4601: log an entry (FR-FEE-246..250) -----------------------------------------------------


@pytest.mark.db
def test_US_4601_log_a_call_with_a_promise_pause_and_note(
    school: Any, admin_engine: Engine
) -> None:
    account = F.account(school)
    today = F.today()
    entry = _record(
        school,
        account,
        action="spoke_to_guardian",
        outcome="promised_to_pay",
        promised_by=today + dt.timedelta(days=10),
        promised_amount=D("2000.00"),
        pause_until=today + dt.timedelta(days=10),
        pause_reason="promise_agreed",
        note=f"  {NOTE}  ",
    )
    assert entry.note == NOTE
    assert entry.has_note is True
    assert entry.recorded_by_name
    log = _log(school, account)
    assert log.can_record is True
    assert log.total == 1
    assert log.state.paused is not None
    assert log.state.paused.until == today + dt.timedelta(days=10)
    assert log.state.promise is not None
    assert log.state.promise.status == "due"
    assert log.state.last_contact_on == today
    assert log.entries[0].note == NOTE

    # The note is ciphertext at rest (C2) and never in the audit summary (invariants 5, 7).
    with admin_engine.connect() as c:
        raw: Any = c.execute(
            text("SELECT note_ciphertext FROM fin.fee_followups WHERE id = :i"), {"i": entry.id}
        ).scalar_one()
    assert NOTE.encode() not in bytes(raw)
    events = W.audit_events(admin_engine, school.tenant_id, "fee.followup.recorded")
    mine = [e for e in events if e["summary"]["entry_id"] == str(entry.id)]
    assert len(mine) == 1
    assert mine[0]["resource_id"] == account
    assert mine[0]["summary"]["has_note"] is True
    assert "salary" not in str(mine[0]["summary"])


@pytest.mark.db
def test_FR_FEE_250_who_may_read_and_write(school: Any) -> None:
    account = F.account(school)
    _record(school, account, note=NOTE)
    # finance.read without fee.followup.record: the log without the note text.
    audit_view = _log(school, account, "auditor_readonly")
    assert audit_view.can_record is False
    assert audit_view.entries[0].has_note is True
    assert audit_view.entries[0].note is None
    assert _log(school, account, "principal").entries[0].note == NOTE
    for role in ("auditor_readonly", "office_staff", "class_teacher", "teacher"):
        with pytest.raises(Forbidden):
            _record(school, account, role=role)
    for role in ("office_staff", "office_admin", "class_teacher", "teacher"):
        with pytest.raises(Forbidden):
            _log(school, account, role)
    with pytest.raises(NotFound):
        _log(school, uuid.uuid4())


@pytest.mark.db
def test_FR_FEE_247_field_rules(school: Any) -> None:
    account = F.account(school)
    today = F.today()
    cases: list[tuple[dict[str, Any], tuple[str, str]]] = [
        ({"entry_on": today + dt.timedelta(days=1)}, ("entry_on", "in_future")),
        ({"entry_on": today - dt.timedelta(days=15)}, ("entry_on", "too_old")),
        ({"outcome": "promised_to_pay"}, ("promised_by", "missing")),
        ({"promised_by": today}, ("promised_by", "needs_promised_outcome")),
        (
            {
                "outcome": "promised_to_pay",
                "entry_on": today,
                "promised_by": today - dt.timedelta(days=1),
            },
            ("promised_by", "before_entry"),
        ),
        (
            {"outcome": "promised_to_pay", "promised_by": today + dt.timedelta(days=121)},
            ("promised_by", "too_far"),
        ),
        ({"pause_until": today}, ("pause_reason", "missing")),
        ({"pause_reason": "hardship"}, ("pause_until", "missing")),
        (
            {"pause_until": today - dt.timedelta(days=1), "pause_reason": "hardship"},
            ("pause_until", "in_past"),
        ),
        (
            {"pause_until": today + dt.timedelta(days=61), "pause_reason": "hardship"},
            ("pause_until", "too_far"),
        ),
        (
            {"pause_until": today, "pause_reason": "hardship", "lift_pause": True},
            ("lift_pause", "with_pause"),
        ),
        ({"lift_pause": True}, ("lift_pause", "not_paused")),
        ({"corrects_id": uuid.uuid4()}, ("corrects_id", "invalid")),
        ({"action": "record_only"}, ("action", "nothing_to_record")),
        ({"note": "x" * 201}, ("note", "too_long")),
        ({"note": "Aadhaar 2341 2341 2346 given"}, ("note", "aadhaar_full_number_rejected")),
    ]
    for values, code in cases:
        with pytest.raises(ValidationFailed) as err:
            _record(school, account, **values)
        assert code in _codes(err.value), (values, _codes(err.value))
    assert _log(school, account).total == 0


@pytest.mark.db
def test_FR_FEE_248_corrections_are_new_entries(school: Any) -> None:
    account = F.account(school)
    today = F.today()
    wrong = _record(
        school,
        account,
        outcome="promised_to_pay",
        promised_by=today + dt.timedelta(days=3),
        promised_amount=D("9000.00"),
    )
    fixed = _record(
        school,
        account,
        action="record_only",
        outcome="promised_to_pay",
        promised_by=today + dt.timedelta(days=5),
        promised_amount=D("900.00"),
        corrects_id=wrong.id,
    )
    log = _log(school, account)
    assert log.total == 2
    by_id = {e.id: e for e in log.entries}
    assert by_id[wrong.id].corrected is True
    assert by_id[fixed.id].corrected is False
    assert log.state.promise is not None
    assert log.state.promise.entry_id == fixed.id
    assert log.state.promise.amount == D("900.00")
    with pytest.raises(Conflict) as err:
        _record(school, account, action="record_only", corrects_id=wrong.id, outcome="other")
    assert err.value.code == "already_corrected"
    other = F.account(school)
    with pytest.raises(ValidationFailed) as bad:
        _record(school, other, action="record_only", corrects_id=fixed.id, outcome="other")
    assert ("corrects_id", "invalid") in _codes(bad.value)


@pytest.mark.db
def test_FR_FEE_249_append_only_for_the_app(school: Any) -> None:
    account = F.account(school)
    entry = _record(school, account, outcome="call_back_later")
    with (
        tenant_session(school.tenant_id) as s,
        pytest.raises(Exception, match="permission denied"),
    ):
        s.execute(
            text("UPDATE fin.fee_followups SET outcome = 'other' WHERE id = :i"), {"i": entry.id}
        )


@pytest.mark.db
def test_FR_FEE_251_lift_pause_and_paused_on(school: Any) -> None:
    account = F.account(school)
    today = F.today()
    _record(school, account, pause_until=today + dt.timedelta(days=2), pause_reason="hardship")
    with tenant_session(school.tenant_id) as s:
        paused = fees.reminders_paused_on(s, today)
    assert account in paused.account_ids
    _record(school, account, action="record_only", lift_pause=True)
    with tenant_session(school.tenant_id) as s:
        assert account not in fees.reminders_paused_on(s, today).account_ids
    assert _log(school, account).state.paused is None


# --- US-4603: promises list (FR-FEE-254..256) ----------------------------------------------------


@pytest.mark.db
def test_US_4603_promises_due_broken_and_kept(school: Any) -> None:
    today = F.today()
    due = F.account(school)
    broken = F.account(school)
    kept = F.account(school)
    _record(
        school,
        due,
        outcome="promised_to_pay",
        promised_by=today + dt.timedelta(days=2),
    )
    _record(
        school,
        broken,
        entry_on=today - dt.timedelta(days=5),
        outcome="promised_to_pay",
        promised_by=today - dt.timedelta(days=1),
        promised_amount=D("1000.00"),
    )
    _record(
        school,
        kept,
        outcome="promised_to_pay",
        promised_by=today + dt.timedelta(days=2),
        promised_amount=D("500.00"),
    )
    F.issue(school, kept, "500.00")
    out = F.call(school, "accountant", fees.fee_promises, status="open")
    rows = {r.account_id: r for r in out.rows}
    assert rows[due].promise.status == "due"
    assert rows[broken].promise.status == "broken"
    assert kept not in rows
    assert rows[due].display_name  # the accountant reads student names
    assert out.due >= 1
    assert out.broken >= 1
    assert out.kept >= 1
    assert out.due_soon >= 1
    kept_view = F.call(school, "accountant", fees.fee_promises, status="kept")
    assert kept in {r.account_id for r in kept_view.rows}
    assert {r.promise.status for r in kept_view.rows} == {"kept"}
    # Order: due before broken.
    statuses = [r.promise.status for r in out.rows]
    assert statuses == sorted(statuses, key=lambda x: {"due": 0, "broken": 1}[x])
    with pytest.raises(Forbidden):
        F.call(school, "office_staff", fees.fee_promises)


# --- US-4604: dues list counts and the management brief (FR-FEE-257, FR-FEE-258) ----------------


@pytest.mark.db
def test_US_4604_dues_list_rows_and_counts(school: Any) -> None:
    today = F.today()
    account = F.account(school)
    before = F.call(school, "accountant", fees.dues_list, section_id=None, class_id=None).followups
    assert before is not None
    _record(
        school,
        account,
        outcome="promised_to_pay",
        promised_by=today + dt.timedelta(days=3),
        pause_until=today + dt.timedelta(days=3),
        pause_reason="promise_agreed",
    )
    out = F.call(school, "accountant", fees.dues_list, section_id=None, class_id=None)
    row = next(r for r in out.rows if r.account_id == account)
    assert row.paused_until == today + dt.timedelta(days=3)
    assert row.promised_by == today + dt.timedelta(days=3)
    assert row.promise_status == "due"
    assert row.last_contact_on == today
    assert out.followups is not None
    assert out.followups.paused == before.paused + 1
    assert out.followups.promises_due == before.promises_due + 1
    assert out.followups.no_contact == before.no_contact - 1
    with tenant_session(school.tenant_id) as s:
        now = dt.datetime.now(dt.UTC)
        counts = fees.followup_counts_between(s, now - dt.timedelta(days=7), now)
    assert counts["logged"] >= 1
    assert counts["paused"] >= 1
    assert set(counts) == {"logged", "paused", "promises_due_soon", "promises_broken"}


@pytest.mark.db
def test_FR_QA5_166_dues_csv_follows_the_follow_up_filter(
    school: Any, admin_engine: Engine, api: Any
) -> None:
    """The CSV holds the rows the screen lists with the same follow-up filter on."""
    today = F.today()
    paused, plain = F.account(school), F.account(school)
    _record(school, paused, pause_until=today + dt.timedelta(days=5), pause_reason="hardship")
    rows = F.call(school, "accountant", fees.dues_list, section_id=None, class_id=None).rows
    number = {r.account_id: r.admission_no for r in rows}
    assert number[paused]
    assert number[plain]
    who = school.people["accountant"]
    res = api.call(who, "GET", "/api/v1/fees/dues.csv?followup=paused")
    assert res.status_code == 200, res.text
    assert str(number[paused]) in res.text
    assert str(number[plain]) not in res.text
    events = W.audit_events(admin_engine, school.tenant_id, "fee.report.downloaded")
    assert any(e["summary"].get("followup") == "paused" for e in events)
    wrong = api.call(who, "GET", "/api/v1/fees/dues.csv?followup=someone")
    assert wrong.status_code == 422


# --- access report, export, retention (FR-FEE-260..262) ------------------------------------------


@pytest.mark.db
def test_FR_FEE_261_access_report_and_export_never_leak_ciphertext(school: Any) -> None:
    student = F.student(school)
    account = F.account(school, student)
    _record(school, account, outcome="hardship", note=NOTE)
    from app.core.subjects import Subject

    with tenant_session(school.tenant_id) as s:
        sections = fees.subject_report(s, Subject(kind="student", id=student))
        tables = fees.export_records(s)
    mine = [x for x in sections if x.class_key == "fee_followups"]
    assert len(mine) == 1
    assert "salary" not in str(mine[0].rows)  # never the note
    table = next(t for t in tables if t.name == "fees_fee_followups")
    assert "note_ciphertext" not in table.columns
    assert any(NOTE in r for r in table.rows)


@pytest.mark.db
def test_FR_FEE_260_retention_deletes_old_entries_and_keeps_held_students(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    held_student = F.student(school)
    held_account = F.account(school, held_student)
    gone_account = F.account(school)
    _record(school, held_account, outcome="other")
    gone = _record(school, gone_account, outcome="other")
    fix = _record(
        school, gone_account, action="record_only", corrects_id=gone.id, outcome="hardship"
    )
    later = F.today().replace(year=F.today().year + 5)

    @dataclasses.dataclass
    class _Scope:
        keep: set[uuid.UUID]

        def releasable(self, ids: Any) -> list[uuid.UUID]:
            return [i for i in ids if i not in self.keep]

    asked: list[tuple[str, str]] = []

    def check(session: Any, *, job: str, record_class: str) -> _Scope:
        asked.append((job, record_class))
        return _Scope({held_student})

    monkeypatch.setattr(core_holds, "check", check)
    with tenant_session(school.tenant_id) as s:
        deleted = fees.purge_followups(s, today=later)
    assert asked == [("fees.purge_followups", "fee_followups")]
    assert deleted >= 2
    with admin_engine.connect() as c:
        left: set[uuid.UUID] = set(
            c.execute(
                text("SELECT account_id FROM fin.fee_followups WHERE account_id IN (:a, :b)"),
                {"a": held_account, "b": gone_account},
            ).scalars()
        )
        gone_rows: Any = c.execute(
            text("SELECT count(*) FROM fin.fee_followups WHERE id IN (:a, :b)"),
            {"a": gone.id, "b": fix.id},
        ).scalar_one()
    assert left == {held_account}
    assert gone_rows == 0
    events = W.audit_events(admin_engine, school.tenant_id, "fee.followups.retention_purged")
    assert events
    # Nothing old enough today.
    with tenant_session(school.tenant_id) as s:
        assert fees.purge_followups(s) == 0


# --- US-4602 over HTTP: allowed 201, disallowed 403, other school 404 (invariants 2, 3) ----------


@pytest.mark.db
def test_SEC_001_followup_routes_over_http(
    school: Any, other_school: Any, api: Any, admin_engine: Engine
) -> None:
    account = F.account(school)
    theirs = F.account(other_school)
    body = {"action": "call_no_answer"}
    ok = api.call(
        school.people["accountant"],
        "POST",
        LOG.format(account),
        json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["action"] == "call_no_answer"
    denied = api.call(
        school.people["auditor_readonly"],
        "POST",
        LOG.format(account),
        json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert denied.status_code == 403
    read = api.call(school.people["auditor_readonly"], "GET", LOG.format(account))
    assert read.status_code == 200
    assert read.json()["total"] == 1
    assert api.call(school.people["office_staff"], "GET", LOG.format(account)).status_code == 403
    other = api.call(
        school.people["accountant"],
        "POST",
        LOG.format(theirs),
        json=body,
        headers={"Idempotency-Key": uuid.uuid4().hex},
    )
    assert other.status_code == 404
    assert api.call(school.people["accountant"], "GET", LOG.format(theirs)).status_code == 404
    listed = api.call(school.people["accountant"], "GET", PROMISES, params={"status": "due"})
    assert listed.status_code == 200
    assert str(theirs) not in listed.text
    with admin_engine.connect() as c:
        b_rows: Any = c.execute(
            text("SELECT count(*) FROM fin.fee_followups WHERE account_id = :a"), {"a": theirs}
        ).scalar_one()
    assert b_rows == 0
