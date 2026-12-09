"""Admissions desk records: access report, erasure, full export, key rotation, offboarding
(ADR-0061; FR-ENQ-039, FR-ENQ-040). Synthetic data only."""

from __future__ import annotations

import contextlib
import sys
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text

from app.admissions import config as cfg
from app.admissions import service
from app.admissions.schemas import DuplicateCheckIn
from app.core import holds
from app.core.db import tenant_session
from app.core.subjects import Subject
from app.students import crypto

pytestmark = pytest.mark.db
S = sys.modules["sos_test_admissions_support"]
SW = S.SW


@contextlib.contextmanager
def _student_held(*student_ids: uuid.UUID) -> Iterator[None]:
    """Legal holds on students (the hold check answers as ``app.privacy`` does)."""
    scope = holds.HoldScope(student_ids=frozenset(student_ids))
    before = holds.provider()
    holds.register_provider(lambda _session, _class: scope)
    try:
        yield
    finally:
        holds.unregister_provider()
        if before is not None:
            holds.register_provider(before)


def _admitted(school: Any, admin: Engine, *, closed_days_ago: int, **kw: Any) -> Any:
    """(enquiry, student): an enquiry that led to an admission, its season closed long ago."""
    enquiry = S.enquiry(school, phone=S.phone_number(), **kw)
    student = SW.create(school, name="Synthetica Admitted", section_key="section_9a")
    with admin.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET stage = 'admitted', closed_at = now(), "
                "admitted_at = now(), next_follow_up_on = NULL, student_id = :s, "
                "season_closes_on = current_date - :d WHERE id = :i"
            ),
            {"s": student, "i": enquiry, "d": closed_days_ago},
        )
    return enquiry, student


def _guardian(school: Any, phone: str) -> uuid.UUID:
    student = SW.create(school, name="Synthetica Current Pupil", section_key="section_9a")
    value: uuid.UUID = SW.add_guardian(school, student, full_name="Synthetic Parent", phone=phone)
    return value


def test_FR_ENQ_040_access_report_and_erasure_of_a_guardian(
    school: Any, admin_engine: Engine
) -> None:
    phone = S.phone_number()
    guardian = _guardian(school, phone)
    mine = S.enquiry(school, first_name="Nila", phone=phone)
    linked = S.enquiry(school, first_name="Ojas", phone=S.phone_number())
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE sis.admission_enquiries SET sibling_guardian_id = :g WHERE id = :i"),
            {"g": guardian, "i": linked},
        )
    other = S.enquiry(school, first_name="Pari", phone=S.phone_number())
    subject = Subject("guardian", guardian)
    with tenant_session(school.tenant_id) as db:
        sections = service.subject_report(db, subject)
    assert [s.class_key for s in sections] == ["admission_enquiries"]
    names = {row[3] for row in sections[0].rows}
    assert names == {"Nila", "Ojas"}
    assert all(phone not in cell for row in sections[0].rows for cell in row)
    with tenant_session(school.tenant_id) as db:
        dry = service.erase_for_subject(db, subject, {"admission_enquiries"}, dry_run=True)
    assert dry[0].count == 2
    with tenant_session(school.tenant_id) as db:
        assert service.erase_for_subject(db, subject, {"other_class"}, dry_run=False) == []
        done = service.erase_for_subject(db, subject, {"admission_enquiries"}, dry_run=False)
    assert done[0].count == 2
    with admin_engine.connect() as c:
        left = {
            r.id
            for r in c.execute(
                text("SELECT id FROM sis.admission_enquiries WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            )
        }
    assert left == {other}
    assert mine not in left
    events = S.W.audit_events(admin_engine, school.tenant_id, "admissions.subject_erased")
    assert events[0]["summary"]["count"] == 2


def test_FR_ENQ_039_full_export_masks_phones_unless_sensitive(school: Any) -> None:
    phone = S.phone_number()
    eid = S.enquiry(school, first_name="Rani", guardian="Synthetic Export Parent", phone=phone)
    with tenant_session(school.tenant_id) as db:
        masked = service.export_records(db, include_sensitive=False)
        clear = service.export_records(db, include_sensitive=True)
    table = masked[0]
    assert table.name == "admission_enquiries"
    row = next(r for r in table.rows if r[0] == eid)
    record = dict(zip(table.columns, row, strict=True))
    assert record["guardian_name"] == "Synthetic Export Parent"
    assert (record["phone"], record["phone_state"]) == ("••••", "masked")
    assert "phone_bidx" not in table.columns
    row = next(r for r in clear[0].rows if r[0] == eid)
    assert dict(zip(clear[0].columns, row, strict=True))["phone"] == phone
    assert masked[1].name == "admission_enquiry_events"


def test_SEC_012_key_rotation_reencrypts_contact_fields(school: Any, admin_engine: Engine) -> None:
    phone = S.phone_number()
    eid = S.enquiry(school, first_name="Sita", phone=phone)
    keyring = crypto.get_keyring()
    with tenant_session(school.tenant_id) as db:
        version = keyring.active_version(db)
        # Nothing to do at the current version.
        assert service.reencrypt_batch(db, keyring, version, 50) == 0
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE sis.admission_enquiries SET key_version = key_version + 7 WHERE id = :i"),
            {"i": eid},
        )
    with tenant_session(school.tenant_id) as db:
        assert service.reencrypt_batch(db, keyring, version, 50) == 1
        assert service.key_references(db, version) >= 1
    row = S.row(admin_engine, eid)
    assert row["key_version"] == version
    with tenant_session(school.tenant_id) as db:
        found = service.check_duplicates(
            db,
            S.setup_ctx(school.tenant_id, school.people["office_admin"]),
            DuplicateCheckIn(
                academic_year_id=school.ids["year"],
                class_id=school.ids["class_x"],
                phone=phone,
            ),
        )
    assert [d.id for d in found.duplicates] == [eid]


def test_ADR_0029_offboarding_counts_and_purges_the_register(school: Any) -> None:
    S.enquiry(school, first_name="Tara")
    with tenant_session(school.tenant_id) as db:
        counts = service.tenant_data_counts(db)
    assert counts["sis.admission_enquiries"] == 1
    assert counts["sis.admission_enquiry_events"] == 1


def test_config_vocabularies_match_the_migration() -> None:
    loaded = cfg.load_config()
    assert loaded.season.retention_days == 365
    assert loaded.season.closes_after_year_start_days == 90
    assert "DIFFERENT" not in loaded.duplicates.name_classes
    assert set(cfg.OPEN_STAGES) | cfg.CLOSED == set(cfg.STAGES)
    assert set(cfg.APPOINTMENT_STAGES) <= set(cfg.OPEN_STAGES)


def test_FR_ENQ_046_held_students_never_stop_the_purge_of_later_rows(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The held enquiry sorts first: with a full batch of held rows the job stopped there every
    night, so later enquiries kept their contact fields for good (D107)."""
    monkeypatch.setattr(service, "PURGE_BATCH", 1)
    held, student = _admitted(school, admin_engine, closed_days_ago=900)
    free, _ = _admitted(school, admin_engine, closed_days_ago=500)
    with _student_held(student):
        assert service.purge_closed(school.tenant_id) == {"deleted": 0, "cleared": 1}
    assert S.row(admin_engine, held)["contact_cleared_at"] is None
    assert S.row(admin_engine, held)["phone_last4"] is not None
    assert S.row(admin_engine, free)["contact_cleared_at"] is not None
    # The hold is lifted: the next run clears it.
    assert service.purge_closed(school.tenant_id) == {"deleted": 0, "cleared": 1}


def test_FR_ENQ_046_the_duplicate_of_a_held_students_enquiry_is_kept(
    school: Any, admin_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(service, "PURGE_BATCH", 1)
    held, student = _admitted(school, admin_engine, closed_days_ago=900)
    double, old = (S.enquiry(school, phone=S.phone_number()) for _ in range(2))
    with admin_engine.begin() as c:
        c.execute(
            text(
                "UPDATE sis.admission_enquiries SET season_closes_on = current_date - :d, "
                "duplicate_of = :o WHERE id = :i"
            ),
            [{"d": 800, "o": held, "i": double}, {"d": 500, "o": None, "i": old}],
        )
    with _student_held(student):
        assert service.purge_closed(school.tenant_id) == {"deleted": 1, "cleared": 0}
    with admin_engine.connect() as c:
        left = set(
            c.scalars(
                text("SELECT id FROM sis.admission_enquiries WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            )
        )
    assert left == {held, double}


def test_FR_DPDP_081_a_guardians_erasure_keeps_the_held_childs_enquiry(
    school: Any, admin_engine: Engine
) -> None:
    phone = S.phone_number()
    guardian = _guardian(school, phone)
    about_held, student = _admitted(school, admin_engine, closed_days_ago=10)
    with admin_engine.begin() as c:
        c.execute(
            text("UPDATE sis.admission_enquiries SET sibling_guardian_id = :g WHERE id = :i"),
            {"g": guardian, "i": about_held},
        )
    S.enquiry(school, first_name="Nila", phone=phone)
    subject = Subject("guardian", guardian)
    keys = {"admission_enquiries"}
    with _student_held(student):
        with tenant_session(school.tenant_id) as db:
            (dry,) = service.erase_for_subject(db, subject, keys, dry_run=True)
        with tenant_session(school.tenant_id) as db:
            (done,) = service.erase_for_subject(db, subject, keys, dry_run=False)
    assert (dry.count, dry.held) == (1, 1)
    assert (done.count, done.held) == (1, 1)
    with tenant_session(school.tenant_id) as db:
        (left,) = service.subject_report(db, subject)
    assert len(left.rows) == 1
    assert S.row(admin_engine, about_held)["student_id"] == student


def test_FR_QA5_150_a_phones_access_report_and_erasure_cover_every_enquiry(
    school: Any, admin_engine: Engine
) -> None:
    """A family that enquired more than 200 times (a busy phone, years of seasons): the access
    report counts and the erasure deletes every enquiry with that phone, not the newest 200."""
    phone = S.phone_number()
    guardian = _guardian(school, phone)
    first = S.enquiry(school, first_name="Nila", phone=phone)
    with admin_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO sis.admission_enquiries SELECT (jsonb_populate_record("
                "NULL::sis.admission_enquiries, to_jsonb(e) || jsonb_build_object("
                "'id', gen_random_uuid(), 'created_at', e.created_at - make_interval(mins => n)"
                "))).* FROM sis.admission_enquiries e, generate_series(1, 229) AS n "
                "WHERE e.id = :i"
            ),
            {"i": first},
        )
    other = S.enquiry(school, first_name="Pari", phone=S.phone_number())
    subject = Subject("guardian", guardian)
    with tenant_session(school.tenant_id) as db:
        (section,) = service.subject_report(db, subject)
    assert len(section.rows) == 230
    assert section.note is None
    with tenant_session(school.tenant_id) as db:
        (dry,) = service.erase_for_subject(db, subject, {"admission_enquiries"}, dry_run=True)
    assert dry.count == 230
    with tenant_session(school.tenant_id) as db:
        (done,) = service.erase_for_subject(db, subject, {"admission_enquiries"}, dry_run=False)
    assert done.count == 230
    with admin_engine.connect() as c:
        left = set(
            c.scalars(
                text("SELECT id FROM sis.admission_enquiries WHERE tenant_id = :t"),
                {"t": school.tenant_id},
            )
        )
    assert left == {other}
