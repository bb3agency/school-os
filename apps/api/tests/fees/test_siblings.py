"""Sibling concessions (US-4301..US-4305; FR-FEE-226..245; invariants 1, 2, 3, 5, 6, 7).

Synthetic data only (invariant 11): made-up families. The school's rule only SUGGESTS: every
suggestion becomes an ordinary pending ``sibling`` concession request approved by another person
with step-up; ending one is an ordinary ``concession_reversal`` adjustment request. The ledger
model does not change (ADR-0042).

Setup (tests/fees/support.py): TUI 3000 + EXM 500 + BUS 1000 per term; term 1 overdue, term 2
due in 30 days. The fee ``school`` is shared by the fee tests, so every check filters on the
students made here.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import threading
import time
import uuid
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, Table, inspect, text

from app.core.db import tenant_session
from app.core.errors import Forbidden, PreconditionFailed, ValidationFailed
from app.fees import ledger, siblings
from app.fees import service as fees
from app.fees.schemas import ConcessionCreate, ConcessionTarget, DecisionIn, ReceiptCreate
from app.fees.sibling_models import SIBLING_MODELS
from app.fees.sibling_schemas import (
    SiblingEndsIn,
    SiblingRequestsIn,
    SiblingRuleIn,
    SiblingTierIn,
)
from app.fees.sponsor_schemas import SponsorIn, SponsorshipCreate
from app.students import service as students
from app.students.schemas import StudentCreate

F: Any = __import__("sys").modules["sos_test_fees_support"]
SW = F.SW
D = Decimal


# --- pure: tiers, order, amounts (FR-FEE-229, FR-FEE-230, FR-FEE-231) ---------------------------


def _tier(pos: int, basis: str, value: str) -> siblings.Tier:
    return siblings.Tier(pos, basis, D(value))


def test_FR_FEE_230_the_highest_tier_not_above_the_position_applies() -> None:
    tiers = [_tier(2, "percent", "10.00"), _tier(3, "percent", "15.00")]
    assert siblings.tier_for(tiers, 1) is None
    assert siblings.tier_for(tiers, None) is None
    assert siblings.tier_for(tiers, 2) == tiers[0]
    assert siblings.tier_for(tiers, 3) == tiers[1]
    assert siblings.tier_for(tiers, 7) == tiers[1]
    assert siblings.tier_for([_tier(3, "amount", "500.00")], 2) is None


def test_FR_FEE_229_family_order_uses_the_first_date_then_the_second_then_the_id() -> None:
    a, b, c = sorted((uuid.uuid4(), uuid.uuid4(), uuid.uuid4()))
    day = dt.date(2014, 5, 1)
    dates = {
        a: (dt.date(2016, 1, 1), None),
        b: (day, dt.date(2020, 6, 1)),
        c: (day, dt.date(2019, 6, 1)),
    }
    # Twins b and c share a date of birth: the other date decides, then the id.
    assert siblings.order_family([a, b, c], dates) == {c: 1, b: 2, a: 3}
    assert siblings.order_family([a, b], {a: (None, None), b: (day, None)}) is None


def _line(no: int, charged: str, room: str | None = None, due: str | None = None) -> Any:
    head = uuid.UUID(int=no)
    return siblings.Line(
        key=(no, head),
        charged=D(charged),
        room=D(room or charged),
        family_due=D(due if due is not None else (room or charged)),
    )


def test_FR_FEE_230_percent_amount_and_cap() -> None:
    lines = [_line(1, "3000.00"), _line(2, "3000.00")]
    plan = siblings.plan_concession(lines, _tier(2, "percent", "10.00"), None)
    assert plan is not None
    assert (plan.basis, plan.value, plan.estimated) == ("percent", D("10.00"), D("600.00"))
    capped = siblings.plan_concession(lines, _tier(2, "percent", "20.00"), D("1000.00"))
    assert capped is not None
    assert (capped.basis, capped.value) == ("amount", D("1000.00"))
    assert [a for _, a in capped.targets] == [D("1000.00")]
    fixed = siblings.plan_concession(lines, _tier(2, "amount", "4000.00"), None)
    assert fixed is not None
    assert [a for _, a in fixed.targets] == [D("3000.00"), D("1000.00")]
    assert siblings.plan_concession([], _tier(2, "amount", "10.00"), None) is None


def test_FR_FEE_231_sponsored_or_paid_lines_keep_the_sponsor_share() -> None:
    # Line 1 is half sponsored (family owes 1500 of 3000), line 2 fully sponsored.
    lines = [_line(1, "3000.00", due="1500.00"), _line(2, "3000.00", due="0.00")]
    plan = siblings.plan_concession(lines, _tier(2, "percent", "10.00"), None)
    assert plan is not None
    assert [(k[0], a) for k, a in plan.targets] == [(1, D("300.00"))]
    assert plan.skipped == 1
    # A fixed amount only uses lines nothing is paid or sponsored on.
    assert siblings.plan_concession(lines, _tier(2, "amount", "500.00"), None) is None


def test_FR_FEE_227_examples_are_versioned_and_marked_examples() -> None:
    cfg = siblings.load_config()
    assert cfg.examples
    assert all(e.example is True for e in cfg.examples)
    assert set(cfg.family.counted_statuses) == {"active", "provisional"}


# --- database shape (invariants 1, 12) ----------------------------------------------------------


@pytest.mark.db
@pytest.mark.parametrize("model", SIBLING_MODELS, ids=lambda m: m.__tablename__)
def test_FR_FEE_226_models_match_database(model: Any, admin_engine: Engine) -> None:
    table = model.__table__
    assert isinstance(table, Table)
    db_cols = {
        c["name"]: c for c in inspect(admin_engine).get_columns(table.name, schema=table.schema)
    }
    assert set(db_cols) == {c.name for c in table.columns}
    for col in table.columns:
        assert db_cols[col.name]["nullable"] == col.nullable, f"{table.name}.{col.name}"


@pytest.mark.db
def test_INV_1_sibling_tables_have_forced_rls_and_narrow_grants(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        for model in SIBLING_MODELS:
            name = f"fin.{model.__tablename__}"
            forced: Any = c.execute(
                text(
                    "SELECT relrowsecurity AND relforcerowsecurity FROM pg_class k JOIN "
                    "pg_namespace n ON n.oid = k.relnamespace WHERE n.nspname = 'fin' "
                    "AND k.relname = :t"
                ),
                {"t": model.__tablename__},
            ).scalar_one()
            assert forced is True, name
            for priv, role in (("DELETE", "sos_app"), ("SELECT", "sos_platform")):
                held: Any = c.execute(
                    text("SELECT has_table_privilege(:r, :n, :p)"),
                    {"r": role, "n": name, "p": priv},
                ).scalar_one()
                assert held is False, (name, role, priv)
        for name in ("fin.sibling_concession_links", "fin.sibling_concession_ends"):
            updates: Any = c.execute(
                text("SELECT has_any_column_privilege('sos_app', :n, 'UPDATE')"), {"n": name}
            ).scalar_one()
            assert updates is False, name


# --- helpers -------------------------------------------------------------------------------------


def _child(school: Any, dob: str, guardian: uuid.UUID | None = None) -> tuple[uuid.UUID, Any]:
    """A 9A student born on ``dob`` linked to ``guardian`` (a new guardian when None)."""
    SW.configure_keyring()
    name = f"Synthetica Sibling {uuid.uuid4().hex[:6]}"
    values = SW.identity_values(name, dob, "Kommineni Ramana", "Kommineni Sarada")
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        sid = students.create_student(
            db,
            SW.admin_ctx(school),
            StudentCreate(values=values, section_id=school.ids["section_9a"]),
        ).id
    if guardian is None:
        guardian = SW.add_guardian(school, sid, full_name="Synthetica Sibling Guardian")
    else:
        SW.add_guardian(school, sid, guardian_id=guardian)
    return sid, guardian


def _family(school: Any, *dobs: str) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """(student, account) of a new family of children born on ``dobs`` (one shared guardian)."""
    kids: list[uuid.UUID] = []
    guardian = None
    for dob in dobs:
        sid, guardian = _child(school, dob, guardian)
        kids.append(sid)
    return [(k, F.account(school, k)) for k in kids]


def _rule(school: Any, **extra: Any) -> Any:
    setup = F.ensure_setup(school)
    current = F.call(school, "accountant", fees.get_sibling_rule)
    body = SiblingRuleIn(
        enabled=extra.pop("enabled", True),
        order_by=extra.pop("order_by", "date_of_birth"),
        head_ids=extra.pop("head_ids", [setup.tui]),
        tiers=extra.pop(
            "tiers",
            [
                SiblingTierIn(from_position=2, basis="percent", value=D("10.00")),
                SiblingTierIn(from_position=3, basis="percent", value=D("15.00")),
            ],
        ),
        cap=extra.pop("cap", None),
    )
    return F.call(
        school, "accountant", fees.save_sibling_rule, body, expected_version=current.version
    )


def _suggestions(school: Any, role: str = "office_admin") -> Any:
    return F.call(school, role, fees.sibling_suggestions, school.ids["year"])


def _row(out: Any, student_id: uuid.UUID) -> Any:
    return next((r for r in out.suggestions if r.student_id == student_id), None)


def _request(school: Any, accounts: list[uuid.UUID], role: str = "office_admin") -> Any:
    return F.call(
        school,
        role,
        fees.request_sibling_concessions,
        SiblingRequestsIn(academic_year_id=school.ids["year"], account_ids=accounts),
    )


def _approve(school: Any, concession_id: uuid.UUID, role: str = "accountant") -> Any:
    return F.call(
        school, role, fees.approve_concession, concession_id, DecisionIn(), expected_version=None
    )


def _audits(admin: Engine, tenant_id: uuid.UUID, action: str) -> list[dict[str, Any]]:
    with admin.connect() as c:
        rows = c.execute(
            text(
                "SELECT summary FROM audit.events WHERE tenant_id = :t AND action = :a "
                "ORDER BY occurred_at"
            ),
            {"t": tenant_id, "a": action},
        ).all()
    return [dict(r[0]) for r in rows]


# --- the rule (FR-FEE-226, FR-FEE-227) -----------------------------------------------------------


@pytest.mark.db
def test_FR_FEE_226_rule_is_set_by_fee_manage_only_and_checked(
    school: Any, admin_engine: Engine
) -> None:
    setup = F.ensure_setup(school)
    seen = F.call(school, "office_admin", fees.get_sibling_rule)
    assert seen.examples, "the versioned examples are offered"
    assert all(setup.tui in e.head_ids for e in seen.examples), "examples map to tuition heads"
    body = SiblingRuleIn(
        enabled=True,
        order_by="date_of_birth",
        head_ids=[setup.tui],
        tiers=[SiblingTierIn(from_position=2, basis="percent", value=D("10.00"))],
    )
    with pytest.raises(Forbidden):
        F.call(school, "office_admin", fees.save_sibling_rule, body, expected_version=None)
    bad = body.model_copy(
        update={"tiers": [SiblingTierIn(from_position=2, basis="percent", value=D("120.00"))]}
    )
    with pytest.raises(ValidationFailed) as exc:
        F.call(school, "accountant", fees.save_sibling_rule, bad, expected_version=None)
    assert exc.value.errors[0]["code"] == "above_100_percent"
    unknown = body.model_copy(update={"head_ids": [uuid.uuid4()]})
    with pytest.raises(ValidationFailed) as exc:
        F.call(school, "accountant", fees.save_sibling_rule, unknown, expected_version=None)
    assert exc.value.errors[0]["field"] == "head_ids.0"
    out = _rule(school)
    assert out.configured
    assert [t.from_position for t in out.tiers] == [2, 3]
    with pytest.raises(PreconditionFailed):
        F.call(school, "accountant", fees.save_sibling_rule, body, expected_version=out.version - 1)
    events = _audits(admin_engine, school.tenant_id, "fee.sibling_rule.saved")
    assert events
    assert set(events[-1]) == {"enabled", "order_by", "heads", "tiers", "cap", "version"}


# --- suggestions and requests (FR-FEE-228..234) --------------------------------------------------


@pytest.mark.db
def test_FR_FEE_228_second_and_third_children_are_suggested_by_date_of_birth(school: Any) -> None:
    _rule(school)
    family = _family(school, "2012-03-14", "2016-08-01", "2014-01-20")
    eldest, youngest, middle = (s for s, _ in family)
    alone = F.student(school)
    F.account(school, alone)
    out = _suggestions(school)
    assert _row(out, eldest) is None, "the first child gets nothing"
    assert _row(out, alone) is None, "a child without a sibling is not listed"
    second = _row(out, middle)
    third = _row(out, youngest)
    assert (second.position, second.family_size, second.status) == (2, 3, "suggested")
    assert (second.basis, second.value, second.estimated_amount) == (
        "percent",
        D("10.00"),
        D("600.00"),
    )
    assert (third.position, third.estimated_amount) == (3, D("900.00"))
    assert "dob" not in second.model_dump()
    assert "date_of_birth" not in second.model_dump()


@pytest.mark.db
def test_FR_FEE_232_requests_are_pending_maker_checker_and_change_nothing_until_approved(
    school: Any, admin_engine: Engine
) -> None:
    _rule(school)
    (_, _), (kid, account) = _family(school, "2011-02-02", "2015-05-05")
    before = F.call(school, "accountant", fees.get_account, account).totals
    out = _request(school, [account])
    assert len(out.requested) == 1
    row = out.requested[0]
    assert (row.status, row.concession_type, row.basis) == ("pending", "sibling", "percent")
    assert F.call(school, "accountant", fees.get_account, account).totals == before
    again = _request(school, [account])
    assert again.requested == []
    assert [(s.id, s.code) for s in again.skipped] == [(account, "requested")]
    inbox = [i for i in F.call(school, "accountant", fees.approvals_inbox) if i.id == row.id]
    assert inbox
    assert (inbox[0].kind, inbox[0].summary_code, inbox[0].can_decide) == (
        "concession",
        "sibling:percent",
        True,
    )
    with pytest.raises(Forbidden) as exc:
        _approve(school, row.id, role="office_admin")
    approved = _approve(school, row.id)
    assert approved.total_amount == D("600.00")
    after = F.call(school, "accountant", fees.get_account, account).totals
    assert after.concessions == before.concessions + D("600.00")
    assert _row(_suggestions(school), kid).status == "approved"
    summary = _audits(admin_engine, school.tenant_id, "fee.sibling_concession.requested")[-1]
    assert set(summary) == {
        "academic_year_id",
        "requested",
        "skipped",
        "concession_ids",
        "rule_version",
    }
    assert exc.value is not None


@pytest.mark.db
def test_FR_FEE_282_bulk_requests_lock_every_account_before_the_first_audit_event(
    school: Any, admin_engine: Engine
) -> None:
    """The first request wrote its audit event and then waited for the next child's account,
    which a counter receipt held while it waited for the audit chain."""
    _rule(school)
    family = _family(school, "2012-01-01", "2014-01-01", "2016-01-01")
    accounts = [a for _, a in family[1:]]
    holds_account, go = threading.Event(), threading.Event()
    results: dict[str, Any] = {}
    person = school.people["office_staff"]

    def counter() -> Any:
        with tenant_session(school.tenant_id, person.user_id) as s:
            results["pid"] = s.execute(text("SELECT pg_backend_pid()")).scalar_one()
            ledger.load_account(s, accounts[1], lock=True)
            holds_account.set()
            assert go.wait(20)
            body = ReceiptCreate(account_id=accounts[1], amount=D("10.00"), mode="cash")
            return fees.issue_receipt(s, F.ctx(school, person, "office_staff"), body)

    def run(name: str, work: Any) -> threading.Thread:
        def body() -> None:
            try:
                results[name] = work()
            except Exception as exc:
                results[name] = exc

        thread = threading.Thread(target=body, daemon=True)
        thread.start()
        return thread

    first = run("counter", counter)
    assert holds_account.wait(20)
    bulk = run("bulk", lambda: _request(school, accounts))
    end = time.monotonic() + 20
    while not F.scalar(
        admin_engine,
        "SELECT count(*) FROM pg_stat_activity WHERE :p = ANY (pg_blocking_pids(pid))",
        p=results["pid"],
    ):
        assert time.monotonic() < end, "the bulk request never waited for the account"
        time.sleep(0.02)
    go.set()
    first.join(20)
    bulk.join(20)
    assert getattr(results["counter"], "status", results["counter"]) == "issued"
    assert len(getattr(results["bulk"], "requested", [results["bulk"]])) == 2, results["bulk"]


def test_FR_FEE_233_step_up_is_required_to_approve(school: Any) -> None:
    _rule(school)
    (_, _), (_, account) = _family(school, "2010-01-01", "2013-01-01")
    row = _request(school, [account]).requested[0]
    stale = dataclasses.replace(
        F.ctx(school, school.people["accountant"], "accountant"),
        auth_time=dt.datetime.now(dt.UTC) - dt.timedelta(hours=2),
    )
    from app.core.errors import StepUpRequired

    with pytest.raises(StepUpRequired):
        F.call(
            school,
            "accountant",
            fees.approve_concession,
            row.id,
            DecisionIn(),
            expected_version=None,
            as_ctx=stale,
        )


@pytest.mark.db
def test_FR_FEE_234_requests_need_the_request_permission_and_a_rule_switched_on(
    school: Any,
) -> None:
    _rule(school)
    (_, _), (_, account) = _family(school, "2010-03-03", "2012-03-03")
    with pytest.raises(Forbidden):
        _request(school, [account], role="office_staff")
    with pytest.raises(Forbidden):
        _suggestions(school, role="office_staff")
    _rule(school, enabled=False)
    try:
        with pytest.raises(ValidationFailed) as exc:
            _request(school, [account])
        assert exc.value.errors[0]["code"] == "no_sibling_rule"
        assert _suggestions(school).suggestions == []
    finally:
        _rule(school)


@pytest.mark.db
def test_FR_FEE_229_order_by_admission_date_without_dates_is_order_unknown(school: Any) -> None:
    _rule(school, order_by="admission_date")
    try:
        (a, _), (b, _) = _family(school, "2010-04-04", "2012-04-04")
        out = _suggestions(school)
        rows = [_row(out, a), _row(out, b)]
        assert all(r is not None and r.status == "order_unknown" for r in rows)
        assert all(r.position is None for r in rows)
    finally:
        _rule(school)


@pytest.mark.db
def test_FR_FEE_231_a_sponsored_line_keeps_the_sponsor_share(school: Any) -> None:
    _rule(school)
    setup = F.ensure_setup(school)
    (_, _), (kid, account) = _family(school, "2009-09-09", "2011-09-09")
    sponsor = F.call(
        school,
        "accountant",
        fees.create_sponsor,
        SponsorIn(name=f"Synthetic Trust {uuid.uuid4().hex[:6]}", sponsor_type="trust"),
    ).id
    ship = F.call(
        school,
        "office_admin",
        fees.request_sponsorship,
        account,
        SponsorshipCreate(
            sponsor_id=sponsor,
            basis="percent",
            value=D("100"),
            head_ids=[setup.tui],
            reason="Synthetic full tuition scholarship",
        ),
    )
    F.call(
        school, "accountant", fees.approve_sponsorship, ship.id, DecisionIn(), expected_version=None
    )
    row = _row(_suggestions(school), kid)
    assert row.status == "nothing_to_concede"
    assert row.estimated_amount == D("0.00")


# --- ending when a sibling leaves (FR-FEE-235..237) and the report (FR-FEE-238..240) -----------


@pytest.mark.db
def test_FR_FEE_235_sibling_leaving_suggests_ending_never_ends_by_itself(
    school: Any, admin_engine: Engine
) -> None:
    _rule(school)
    (elder, _), (_, account) = _family(school, "2008-07-07", "2012-07-07")
    concession = _request(school, [account]).requested[0]
    _approve(school, concession.id)
    before = F.call(school, "accountant", fees.get_account, account).totals
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        version = students.get_profile(db, SW.admin_ctx(school), elder).version
        students.update_student_status(
            db, SW.admin_ctx(school), elder, "left", expected_version=version
        )
    out = _suggestions(school, role="accountant")
    end = next(e for e in out.ends if e.concession_id == concession.id)
    assert (end.reason_code, end.position_then, end.position_now, end.status) == (
        "no_longer_qualifies",
        2,
        None,
        "suggested",
    )
    assert end.approved_amount == D("600.00")
    assert end.reversible_amount == D("300.00"), "only the instalment not yet due"
    assert F.call(school, "accountant", fees.get_account, account).totals == before
    with pytest.raises(Forbidden):
        F.call(
            school,
            "office_admin",
            fees.request_sibling_concession_ends,
            SiblingEndsIn(academic_year_id=school.ids["year"], concession_ids=[concession.id]),
        )
    made = F.call(
        school,
        "accountant",
        fees.request_sibling_concession_ends,
        SiblingEndsIn(academic_year_id=school.ids["year"], concession_ids=[concession.id]),
    )
    assert [(a.reason_code, a.amount, a.status) for a in made.adjustments] == [
        ("concession_reversal", D("300.00"), "pending")
    ]
    again = F.call(
        school,
        "accountant",
        fees.request_sibling_concession_ends,
        SiblingEndsIn(academic_year_id=school.ids["year"], concession_ids=[concession.id]),
    )
    assert [s.code for s in again.skipped] == ["end_requested"]
    with pytest.raises(Forbidden):
        F.call(
            school,
            "accountant",
            fees.approve_adjustment,
            made.adjustments[0].id,
            DecisionIn(),
            expected_version=None,
        )
    F.call(
        school,
        "accountant",
        fees.approve_adjustment,
        made.adjustments[0].id,
        DecisionIn(),
        expected_version=None,
        person=school.people["accountant2"],
    )
    report = F.call(school, "auditor_readonly", fees.sibling_concession_report, school.ids["year"])
    second = next(r for r in report.rows if r.position == 2)
    assert second.reversed_amount >= D("300.00")
    assert report.total_net_cost == report.total_approved - report.total_reversed
    assert _audits(admin_engine, school.tenant_id, "fee.sibling_concession.end_requested")
    assert _audits(admin_engine, school.tenant_id, "fee.sibling_concession.report_viewed")


@pytest.mark.db
def test_FR_FEE_238_report_counts_rule_concessions_by_position(school: Any) -> None:
    _rule(school)
    before = F.call(school, "accountant", fees.sibling_concession_report, school.ids["year"])
    family = _family(school, "2007-01-01", "2009-01-01", "2011-01-01")
    out = _request(school, [a for _, a in family[1:]])
    for row in out.requested:
        _approve(school, row.id)
    after = F.call(school, "accountant", fees.sibling_concession_report, school.ids["year"])

    def at(rep: Any, pos: int) -> Any:
        return next(r for r in rep.rows if r.position == pos)

    assert at(after, 2).approved == at(before, 2).approved + 1
    assert at(after, 3).approved_amount == at(before, 3).approved_amount + D("900.00")
    assert after.total_approved == before.total_approved + D("1500.00")
    with pytest.raises(Forbidden):
        F.call(school, "office_staff", fees.sibling_concession_report, school.ids["year"])


@pytest.mark.db
def test_FR_FEE_236_a_tier_change_is_suggested_and_hand_concessions_block_suggestions(
    school: Any,
) -> None:
    _rule(school)
    setup = F.ensure_setup(school)
    (_, _), (middle, _), (_, account) = _family(school, "2006-02-02", "2008-02-02", "2010-02-02")
    third = _request(school, [account]).requested[0]
    _approve(school, third.id)
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        version = students.get_profile(db, SW.admin_ctx(school), middle).version
        students.update_student_status(
            db, SW.admin_ctx(school), middle, "left", expected_version=version
        )
    out = _suggestions(school, role="accountant")
    end = next(e for e in out.ends if e.concession_id == third.id)
    assert (end.reason_code, end.position_then, end.position_now) == ("tier_changed", 3, 2)
    # A sibling concession entered by hand on the account is never suggested twice.
    (_, _), (kid, other) = _family(school, "2006-03-03", "2008-03-03")
    F.call(
        school,
        "office_admin",
        fees.request_concession,
        other,
        ConcessionCreate(
            concession_type="sibling",
            basis="amount",
            value=D("100.00"),
            targets=[ConcessionTarget(instalment_no=1, head_id=setup.tui)],
            reason="Synthetic hand-entered sibling concession",
        ),
    )
    assert _row(_suggestions(school), kid).status == "requested"


@pytest.mark.db
def test_SEC_001_another_schools_accounts_and_concessions_are_skipped(
    school: Any, other_school: Any
) -> None:
    _rule(school)
    theirs = F.account(other_school)
    out = _request(school, [theirs])
    assert out.requested == []
    assert [(s.id, s.code) for s in out.skipped] == [(theirs, "not_suggested")]
    ends = F.call(
        school,
        "accountant",
        fees.request_sibling_concession_ends,
        SiblingEndsIn(academic_year_id=school.ids["year"], concession_ids=[uuid.uuid4()]),
    )
    assert ends.adjustments == []
    assert [s.code for s in ends.skipped] == ["not_suggested"]


# --- access report (F14; FR-DPDP-009; lead decision D101) -----------------------------------------


@pytest.mark.db
def test_FR_DPDP_009_sibling_concession_in_the_childs_report_without_naming_siblings(
    school: Any,
) -> None:
    """The child's access report shows the position the rule gave them, the number of children
    counted and whether the concession was ended, never a sibling's name or id."""
    from app.core.subjects import Subject

    _rule(school)
    (elder, _), (kid, account) = _family(school, "2009-04-04", "2013-04-04")
    concession = _request(school, [account]).requested[0]
    _approve(school, concession.id)
    with tenant_session(school.tenant_id, school.people["owner"].user_id) as db:
        sections = fees.subject_report(db, Subject("student", kid))
        elder_sections = fees.subject_report(db, Subject("student", elder))
    (found,) = [s for s in sections if s.title == "Sibling concessions"]
    assert found.class_key == "financial_records"
    assert found.columns == (
        "Requested on",
        "Position among the children",
        "Children counted",
        "Ended",
    )
    assert [r[1:] for r in found.rows] == [("2", "2", "No")]
    assert str(elder) not in repr(sections)
    assert "Synthetica Sibling" not in repr(sections)
    assert not [s for s in elder_sections if s.title == "Sibling concessions"]
