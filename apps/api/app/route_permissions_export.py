"""Print the route permission map the web shells are checked against (FR-UX-NAV-001, D99).

``make route-permissions`` writes it to ``apps/web/src/components/shell/route-permissions.json``;
the vitest suite ``nav-access.test.tsx`` checks that every sidebar entry a system role sees lands
on API routes that role may call, and that a role allowed to call them sees the entry. A
freshness test (``tests/core/test_route_permissions_fresh.py``) fails when the file is stale,
like ``openapi.json``.

Contents (stable, sorted):

- ``routes``: ``"METHOD /path"`` -> ``{"any_of": [...], "school_wide": bool}`` for every route
  guarded by ``require``/``require_any``/``require_platform``/``require_principal``
  (``any_of``: the caller needs one of them; ``school_wide``: a class/section-scoped grant does
  not pass). Public, machine and health routes are left out.
- ``roles``: each system role (``app/authz/roles.yaml``) -> permission -> ``"school"`` or
  ``"scoped"``, plus the implicit permissions every member holds.
- ``operator_roles``: each operator role (``app/platform/roles.yaml``) -> its permissions.

Only permission keys, role keys and route templates: no school data.
"""

from __future__ import annotations

import json
import sys
from typing import Any

from fastapi.routing import APIRoute, iter_route_contexts

from app.authz.catalog import implicit_permissions, system_roles
from app.core.config import DeploymentMode, Settings, get_settings
from app.main import create_app
from app.platform.permissions import catalog as platform_catalog


def _guard(route: APIRoute) -> Any | None:
    found = [d.call for d in route.dependant.dependencies if hasattr(d.call, "sos_permission")]
    return found[0] if len(found) == 1 else None


def _member_guard(guard: Any) -> bool:
    """A guard a signed-in member or operator passes by holding a permission."""
    if getattr(guard, "sos_fleet_signature", False) or hasattr(guard, "sos_edge_agent"):
        return False
    return not isinstance(getattr(guard, "sos_public_guard", None), str)


def routes() -> dict[str, dict[str, Any]]:
    settings = Settings(**{**get_settings().model_dump(), "deployment_mode": DeploymentMode.SHARED})
    out: dict[str, dict[str, Any]] = {}
    for rc in iter_route_contexts(create_app(settings).routes):
        route = rc.original_route
        if not isinstance(route, APIRoute):
            continue
        guard = _guard(route)
        if guard is None or not _member_guard(guard):
            continue
        any_of = [guard.sos_permission, *getattr(guard, "sos_any_of", ())]
        for method in sorted(rc.methods or ()):
            out[f"{method} {rc.path}"] = {
                "any_of": any_of,
                "school_wide": guard.sos_scope == "school",
            }
    return dict(sorted(out.items()))


def document() -> str:
    implicit = dict.fromkeys(sorted(implicit_permissions()), "school")
    roles = {
        key: {
            **implicit,
            **{g.permission: ("scoped" if g.scoped else "school") for g in role.grants},
        }
        for key, role in system_roles().items()
    }
    operators = {key: sorted(perms) for key, perms in platform_catalog().roles.items()}
    body = {"routes": routes(), "roles": roles, "operator_roles": operators}
    return json.dumps(body, indent=2, sort_keys=True) + "\n"


if __name__ == "__main__":
    sys.stdout.write(document())
