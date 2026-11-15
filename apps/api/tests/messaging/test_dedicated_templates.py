"""URL-button templates and the parent origin (ADR-0072; FR-DED-018..FR-DED-021).

A dedicated host gets its parent host (``SOS_PUBLIC_BASE_URL``) possibly after the school
connected WhatsApp, and a school may move between origins (shared tier to its own host). Meta
keeps a template's URL button as created, so each URL-button template records the origin it was
created with; the hourly sync creates the waiting ones once the origin is set, and a template
made for another origin is not used. Synthetic school, fake provider (invariant 11).
"""

from __future__ import annotations

import sys
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.core.db import tenant_session
from app.messaging import repository as repo
from app.messaging import runtime
from app.messaging import service as messaging

M = sys.modules["sos_test_messaging_support"]
W = sys.modules["sos_test_api_world"]

pytestmark = pytest.mark.db

PARENT = "https://parents.dedicated-school.example.test"
OTHER = "https://my.example.test"


@pytest.fixture
def origin(world: Any) -> Iterator[Any]:
    """Set the messaging view of ``SOS_PUBLIC_BASE_URL`` for one test, then restore it (``world``
    sets up the database the services use)."""
    del world
    saved = runtime.current_patch()

    def set_origin(value: str | None) -> None:
        runtime.patch_for_tests({**(saved or {}), "public_base_url": value})

    yield set_origin
    runtime.patch_for_tests(saved)


def _school(admin: Engine) -> Any:
    school = W.School(W.provision_school())
    school.people["owner"] = W.add_member(admin, school.tenant_id, ["owner"])
    return school


def _templates(school: Any) -> dict[tuple[str, str], Any]:
    with tenant_session(school.tenant_id) as db:
        account = repo.live_account(db)
        assert account is not None
        return {(r.template_key, r.language): r for r in repo.templates_of(db, account.id)}


def _outbox_provisions(admin: Engine, school: Any) -> int:
    with admin.connect() as c:
        return int(
            c.execute(
                text(
                    "SELECT count(*) FROM ops.outbox WHERE tenant_id = :t "
                    "AND event_type = 'messaging.provision_templates'"
                ),
                {"t": school.tenant_id},
            ).scalar_one()
        )


def test_FR_DED_019_waiting_url_templates_are_created_once_the_parent_origin_is_set(
    admin_engine: Engine, origin: Any
) -> None:
    origin(None)
    school = _school(admin_engine)
    M.connect(school)
    rows = _templates(school)
    notice = rows[("school_notice", "en")]
    assert (notice.status, notice.error_code) == ("not_created", "public_base_url_unset")
    assert notice.url_origin is None
    before = _outbox_provisions(admin_engine, school)

    # Still no origin: the sync queues nothing.
    assert "provisioning" not in messaging.sync_templates(school.tenant_id)
    assert _outbox_provisions(admin_engine, school) == before

    # The host got its parent host: the next sync queues the creation.
    origin(PARENT)
    assert messaging.sync_templates(school.tenant_id)["provisioning"] == 1
    assert _outbox_provisions(admin_engine, school) == before + 1

    account = M.live_account(school)
    assert messaging.provision_templates(school.tenant_id, account.id)["created"] >= 1
    rows = _templates(school)
    assert rows[("school_notice", "en")].status != "not_created"
    assert rows[("school_notice", "en")].url_origin == PARENT
    # A template without a URL button records no origin.
    assert rows[("optin_confirm", "en")].url_origin is None

    # Nothing left waiting: later syncs queue nothing.
    assert "provisioning" not in messaging.sync_templates(school.tenant_id)


def test_FR_DED_020_a_template_made_for_another_origin_is_not_used(
    admin_engine: Engine, origin: Any
) -> None:
    origin(PARENT)
    school = _school(admin_engine)
    M.connect(school)
    notice = _templates(school)[("school_notice", "en")]
    assert notice.url_origin == PARENT
    out = messaging._template_out(notice)
    assert out.origin_changed is False

    # Same origin written differently (case, trailing slash) is the same origin.
    origin(PARENT.upper().replace("HTTPS", "https") + "/")
    assert messaging._stale_url_origin(notice, "school_notice", notice.template_version) is False

    origin(OTHER)
    assert messaging._stale_url_origin(notice, "school_notice", notice.template_version) is True
    out = messaging._template_out(notice)
    assert out.origin_changed is True
    assert out.usable is False

    # A template without a URL button never depends on the origin.
    optin = _templates(school)[("optin_confirm", "en")]
    assert messaging._stale_url_origin(optin, "optin_confirm", optin.template_version) is False


def test_FR_DED_021_rows_from_before_0128_are_accepted(admin_engine: Engine, origin: Any) -> None:
    """Origin unknown (created before the column existed): used as before."""
    origin(PARENT)
    school = _school(admin_engine)
    M.connect(school)
    notice = _templates(school)[("school_notice", "en")]
    with tenant_session(school.tenant_id) as db:
        repo.update_template(db, notice.id, {"url_origin": None})
    notice = _templates(school)[("school_notice", "en")]
    origin(OTHER)
    assert messaging._stale_url_origin(notice, "school_notice", notice.template_version) is False


def test_FR_DED_018_url_origin_shape_is_checked_by_the_database(
    admin_engine: Engine, origin: Any
) -> None:
    origin(PARENT)
    school = _school(admin_engine)
    M.connect(school)
    notice = _templates(school)[("school_notice", "en")]
    with (
        pytest.raises(DBAPIError, match="templates_url_origin_format"),
        tenant_session(school.tenant_id) as db,
    ):
        repo.update_template(db, notice.id, {"url_origin": "https://Parents.example/p"})
