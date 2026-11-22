"""``make dev-restamp-issuer`` (FR-DEMO-041): synthetic and demo staff follow the current sign-in
address after ``make dev-host`` moved the dev OIDC stub. Synthetic data only (invariant 11).

The session database is shared with other suites, so the write test passes its own synthetic
school to :func:`restamp` and asserts only on the people it inserted.
"""

from __future__ import annotations

import io
import uuid

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, text

from app.core.config import Environment, KeyWrapperKind, Settings
from app.devtools import restamp_issuer as cli

OLD = "http://localhost:8080/schoolos"
NEW = "http://localhost:8180/schoolos"
CI_SETTINGS = Settings(
    env=Environment.CI,
    key_wrapper=KeyWrapperKind.LOCAL_DEV,
    local_dev_master_key=SecretStr("synthetic-ci-master-key-0123456789abcdef"),
    oidc_issuer=NEW,
)


def test_FR_DEMO_041_local_issuers_only() -> None:
    assert cli.local_issuer("http://localhost:8080/schoolos")
    assert cli.local_issuer("http://127.0.0.1:8326/schoolos")
    assert cli.local_issuer("http://oidc.localhost:8080/schoolos")
    assert not cli.local_issuer("http://localhost:8080/platform")
    assert not cli.local_issuer("https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_x")
    assert not cli.local_issuer("http://localhost.evil.test:8080/schoolos")


@pytest.mark.parametrize("env", [Environment.STAGING, Environment.PROD])
def test_FR_DEMO_041_refuses_outside_local_and_ci(env: Environment) -> None:
    err = io.StringIO()
    settings = CI_SETTINGS.model_copy(update={"env": env})
    code = cli.main(["--admin-database-url", "-"], settings=settings, stderr=err)
    assert code == cli.EXIT_REFUSED
    assert "outside local/ci" in err.getvalue()


def test_FR_DEMO_041_refuses_a_real_identity_provider() -> None:
    err = io.StringIO()
    settings = CI_SETTINGS.model_copy(
        update={"oidc_issuer": "https://cognito-idp.ap-south-1.amazonaws.com/ap-south-1_x"}
    )
    code = cli.main(
        ["--admin-database-url", "-"],
        settings=settings,
        stdin=io.StringIO("postgresql+psycopg://u:p@127.0.0.1:1/x\n"),
        stderr=err,
    )
    assert code == cli.EXIT_REFUSED
    assert "nothing was changed" in err.getvalue()


def test_FR_DEMO_041_needs_the_admin_url() -> None:
    err = io.StringIO()
    code = cli.main(
        ["--admin-database-url", "-"], settings=CI_SETTINGS, stdin=io.StringIO(""), stderr=err
    )
    assert code == cli.EXIT_REFUSED
    assert "no admin database URL" in err.getvalue()


def _school(admin: Engine, name: str) -> tuple[uuid.UUID, str]:
    tid = uuid.uuid4()
    code = f"rst-{tid.hex[:10]}"
    with admin.begin() as c:
        c.execute(
            text("INSERT INTO core.tenants (id, code, name, status) VALUES (:i, :c, :n, 'active')"),
            {"i": tid, "c": code, "n": name},
        )
    return tid, code


def _person(admin: Engine, subject: str, issuer: str, *schools: uuid.UUID) -> uuid.UUID:
    uid = uuid.uuid4()
    with admin.begin() as c:
        c.execute(
            text(
                "INSERT INTO core.users (id, idp_issuer, idp_subject, display_name, status) "
                "VALUES (:u, :i, :s, 'Synthetic Person', 'active')"
            ),
            {"u": uid, "i": issuer, "s": subject},
        )
        for tid in schools:
            c.execute(
                text(
                    "INSERT INTO core.memberships (id, tenant_id, user_id, status, mfa_required) "
                    "VALUES (:m, :t, :u, 'active', true)"
                ),
                {"m": uuid.uuid4(), "t": tid, "u": uid},
            )
    return uid


def _issuer(admin: Engine, uid: uuid.UUID) -> str:
    with admin.connect() as c:
        return str(
            c.execute(text("SELECT idp_issuer FROM core.users WHERE id = :u"), {"u": uid}).scalar()
        )


def test_FR_DEMO_041_restamps_only_synthetic_people(
    admin_engine: Engine, app_engine: Engine
) -> None:
    synthetic, code = _school(admin_engine, "Restamp Synthetic School")
    real, _ = _school(admin_engine, "Government High School Restamp")
    tag = uuid.uuid4().hex[:8]
    moved = _person(admin_engine, f"synthetic|{code}|teacher|{tag}", OLD, synthetic)
    already = _person(admin_engine, f"synthetic|{code}|teacher|n{tag}", NEW, synthetic)
    shared = _person(admin_engine, f"synthetic|{code}|clerk|{tag}", OLD, synthetic, real)
    unmarked = _person(admin_engine, f"person-{tag}", OLD, synthetic)
    hosted = _person(
        admin_engine, f"synthetic|{code}|owner|{tag}", "https://idp.example.test/x", synthetic
    )

    found = cli.synthetic_schools(CI_SETTINGS, app_engine)
    assert found.get(synthetic) == code
    assert real not in found

    dry = cli.restamp(admin_engine, issuer=NEW, synthetic={synthetic: code}, dry_run=True)
    assert dry.as_json()["users"] == 1
    assert _issuer(admin_engine, moved) == OLD

    done = cli.restamp(admin_engine, issuer=NEW, synthetic={synthetic: code}, dry_run=False)
    assert done.as_json()["schools"] == [{"tenant_id": str(synthetic), "code": code, "users": 1}]
    assert done.skipped_other_school >= 1
    assert _issuer(admin_engine, moved) == NEW
    assert _issuer(admin_engine, already) == NEW
    assert _issuer(admin_engine, shared) == OLD  # also in a school that is not synthetic
    assert _issuer(admin_engine, unmarked) == OLD  # no generator marker
    assert _issuer(admin_engine, hosted) == "https://idp.example.test/x"  # not the dev stub

    with admin_engine.connect() as c:
        event = c.execute(
            text(
                "SELECT actor_type, summary FROM audit.events WHERE tenant_id = :t AND action = :a"
            ),
            {"t": synthetic, "a": cli.AUDIT_ACTION},
        ).one()
    assert event.actor_type == "system"
    assert event.summary == {"users": 1, "issuer": NEW, "source": cli.AUDIT_SOURCE}

    again = cli.restamp(admin_engine, issuer=NEW, synthetic={synthetic: code}, dry_run=False)
    assert again.as_json()["users"] == 0
