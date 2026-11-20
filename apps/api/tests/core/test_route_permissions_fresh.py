"""The committed route permission map matches the code (FR-UX-NAV-001, wave F13 D99).

``apps/web/src/components/shell/route-permissions.json`` is what the web shells' navigation is
checked against (``nav-access.test.ts``): every sidebar entry a role sees must land on API routes
that role may call. Regenerate it with ``make route-permissions``.
"""

from __future__ import annotations

import json
from pathlib import Path

from app.route_permissions_export import document

COMMITTED = (
    Path(__file__).resolve().parents[3]
    / "web"
    / "src"
    / "components"
    / "shell"
    / "route-permissions.json"
)


def test_FR_UX_NAV_001_route_permission_map_is_up_to_date() -> None:
    assert COMMITTED.exists(), "run `make route-permissions` and commit the file"
    assert COMMITTED.read_text(encoding="utf-8") == document(), (
        "route-permissions.json is stale: run `make route-permissions` and commit the result"
    )


def test_FR_UX_NAV_001_map_carries_routes_and_roles_only() -> None:
    body = json.loads(document())
    assert set(body) == {"routes", "roles", "operator_roles"}
    assert body["routes"]["GET /api/v1/admissions/reports"] == {
        "any_of": ["admissions.reports"],
        "school_wide": True,
    }
    assert "owner" in body["roles"]
    assert "platform_owner" in body["operator_roles"]
    # Implicit permissions every member holds are part of each role.
    assert body["roles"]["teacher"]["session.authenticated"] == "school"
    # No public, machine or health routes.
    assert not [r for r in body["routes"] if "/public/" in r or "/webhooks/" in r]
    assert "POST /api/v1/fleet/heartbeat" not in body["routes"]
