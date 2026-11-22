"""Every permission added after ``0004_authz_seed`` is written by a migration (FR-DEMO-033).

``0004_authz_seed`` reads ``permissions.yaml`` at migration time, so a database created fresh
always has the whole catalog and the migration tests cannot see a missing row. A database that
was already past 0004 only gets a new permission from the migration that adds it: 0106 forgot
three, and every new school then failed on that database (``role_permissions_permission_fk``).
This static check fails when a key is in the YAML but in no migration other than 0004, unless it
was in the catalog when 0004 first ran (frozen below; never add to that list).
"""

from __future__ import annotations

from pathlib import Path

import yaml

API = Path(__file__).resolve().parents[2]
VERSIONS = API / "migrations" / "versions"

# The catalog 0004_authz_seed seeded on the databases that existed before later migrations
# started writing their own rows (wave R1, 2026-09-26). Frozen: new keys need a migration.
SEEDED_BY_0004 = frozenset(
    {
        "session.authenticated",
        "tenant.settings.manage",
        "tenant.structure.manage",
        "tenant.billing.read",
        "tenant.export_all",
        "user.manage",
        "role.assign",
        "support.ticket.create",
        "breakglass.approve",
        "student.read_basic",
        "student.read_sensitive",
        "student.create",
        "student.update_nonidentity",
        "student.identity_change.request",
        "student.identity_change.approve",
        "student.export",
        "import.run",
        "import.commit",
        "dq.findings.read",
        "dq.findings.resolve",
        "dq.findings.waive",
        "document.upload",
        "document.read",
        "document.manage_acl",
        "kb.ask",
        "kb.verified_answer.manage",
        "audit.read",
        "finance.read",
        "insights.read",
        "platform.tenants.read",
        "platform.tenants.provision",
        "platform.tenants.suspend",
        "platform.tenants.offboard",
        "platform.plans.manage",
        "platform.subscriptions.read",
        "platform.subscriptions.manage",
        "platform.invoices.read",
        "platform.invoices.manage",
        "platform.flags.read",
        "platform.flags.manage",
        "platform.usage.read",
        "platform.fleet.read",
        "platform.fleet.manage",
        "platform.announcements.manage",
        "platform.support.read",
        "platform.support.manage",
        "platform.breakglass.request",
        "platform.breakglass.emergency",
        "platform.operators.manage",
        "platform.audit.read",
    }
)


def _catalog_keys() -> set[str]:
    raw = yaml.safe_load((API / "app" / "authz" / "permissions.yaml").read_text("utf-8"))
    return set(raw["permissions"])


def _migration_text() -> str:
    return "\n".join(
        p.read_text("utf-8") for p in sorted(VERSIONS.glob("*.py")) if "0004_" not in p.name
    )


def test_FR_DEMO_033_every_new_permission_has_a_migration() -> None:
    text = _migration_text()
    missing = sorted(
        key
        for key in _catalog_keys() - SEEDED_BY_0004
        if f'"{key}"' not in text and f"'{key}'" not in text
    )
    assert not missing, f"permissions.yaml keys no migration writes: {missing}"


def test_FR_DEMO_033_frozen_list_is_still_in_the_catalog() -> None:
    assert _catalog_keys() >= SEEDED_BY_0004
