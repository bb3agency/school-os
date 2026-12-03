"""Route enumeration (SEC-003, CLAUDE.md invariant 2, docs/12 §4.1).

Every API route (except the public health checks) declares exactly one guard from ``require()``
or ``require_principal()`` whose permission exists in the catalog (``permissions.yaml`` and
``core.permissions``); step-up flags agree with the catalog; platform permissions never guard
tenant routes; dedicated deployments mount no control-plane routes. Machine routes carry their
own guard instead: the fleet heartbeat ``require_fleet_signature()`` and the Tally edge agent
``require_edge_agent_enrolment()`` / ``require_edge_agent_signature()`` (ADR-0032, Proposed).
Routes without a member (R2, ADR-0047; FR-PUB-003) carry exactly one public guard,
``require_public_handle(kind...)``, ``require_webhook_signature(provider)`` or
``require_meta_verify_token()``, and only on the paths listed in ``app/public/public_routes.yaml``
with the same guard, kinds and provider; every route under ``/api/v1/public/`` and
``/api/v1/webhooks/`` must carry one. Synthetic apps prove the check fails for unlisted,
wrongly guarded and unguarded public routes.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import Engine, text

from app.authz.catalog import AUTHENTICATED, CatalogError, permission_catalog
from app.authz.dependencies import require
from app.core.config import DeploymentMode, Settings
from app.core.health import PUBLIC_PATHS
from app.identity.auth_guards import RequireOwnAccount
from app.main import create_app
from app.public import allowlist
from app.public.guards import (
    PSEUDO_HANDLE,
    PSEUDO_META_VERIFY,
    PSEUDO_SIGN_IN,
    PSEUDO_WEBHOOK,
    require_meta_verify_token,
    require_public_handle,
    require_sign_in_surface,
    require_webhook_signature,
)

# Routes that authenticate the caller but do not need a resolved school.
TENANTLESS = {
    ("GET", "/api/v1/me/schools"),
    ("POST", "/api/v1/me/accept-invitations"),
    ("GET", "/api/v1/me/invitations"),
    ("POST", "/api/v1/me/invitations/{membership_id}/accept"),
    ("POST", "/api/v1/me/invitations/{membership_id}/decline"),
    ("POST", "/api/v1/me/active-tenant"),
    ("POST", "/api/v1/me/login-event"),
}
# I1 (ADR-0080, FR-ACC-015): a person's own account, staff or operator, no school. Exactly these
# routes declare require_own_account(); it is nowhere else.
OWN_ACCOUNT = {
    ("POST", "/api/v1/auth/step-up"),
    ("GET", "/api/v1/me/security"),
    ("POST", "/api/v1/me/password"),
    ("POST", "/api/v1/me/mfa/setup"),
    ("POST", "/api/v1/me/mfa/setup/confirm"),
    ("DELETE", "/api/v1/me/mfa"),
    ("POST", "/api/v1/me/mfa/recovery-codes"),
    ("POST", "/api/v1/me/email/verify"),
    ("POST", "/api/v1/me/sign-out-everywhere"),
}
# Machine-authenticated route (HMAC, require_fleet_signature(); CLAUDE.md §6.2, docs/16 §12).
FLEET_HEARTBEAT = ("POST", "/api/v1/fleet/heartbeat")
# FP-12 (ADR-0070): the dedicated host's signed WhatsApp relay pull, the same key with its own
# direction labels (require_relay_signature()). Machine route -> its pseudo-permission.
FLEET_SIGNED = {
    FLEET_HEARTBEAT: "fleet.heartbeat",
    ("POST", "/api/v1/fleet/whatsapp-relay/pull"): "fleet.whatsapp_relay",
}
# Machine-authenticated Tally edge-agent routes (ADR-0032 §3, Proposed; behind the per-school
# flag tally.connector.enabled): the enrolment guard on /enrol, the device-signature guard on the
# other four. Neither guard may appear anywhere else, and no other guard may appear here.
EDGE_AGENT = {
    ("POST", "/api/v1/edge/tally/enrol"): "enrolment",
    ("GET", "/api/v1/edge/tally/config"): "signature",
    ("PUT", "/api/v1/edge/tally/catalog"): "signature",
    ("POST", "/api/v1/edge/tally/syncs"): "signature",
    ("POST", "/api/v1/edge/tally/key-rotation"): "signature",
    ("GET", "/api/v1/edge/tally/release"): "signature",  # ADR-0079
}
EDGE_AGENT_PSEUDO_PERMISSION = "tally.agent"
MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


def api_routes(app: FastAPI) -> list[tuple[str, str, APIRoute]]:
    out: list[tuple[str, str, APIRoute]] = []
    for rc in iter_route_contexts(app.routes):
        route = rc.original_route
        if isinstance(route, APIRoute):
            for method in sorted(rc.methods or ()):
                out.append((method, str(rc.path), route))
    return out


def guards(route: APIRoute) -> list[Any]:
    return [d.call for d in route.dependant.dependencies if hasattr(d.call, "sos_permission")]


def mounted(app: FastAPI) -> list[allowlist.MountedRoute]:
    return [
        allowlist.MountedRoute(method, path, tuple(guards(route)))
        for method, path, route in api_routes(app)
    ]


def _machine_or_public(guard: Any) -> bool:
    return (
        getattr(guard, "sos_fleet_signature", False)
        or hasattr(guard, "sos_edge_agent")
        or allowlist.is_public_guard(guard)
    )


@pytest.fixture(scope="module")
def app() -> FastAPI:
    return create_app()


def test_SEC_003_every_route_has_exactly_one_known_guard(app: FastAPI) -> None:  # noqa: PLR0912
    routes = api_routes(app)
    assert len(routes) > 30, "the tenant routers are mounted"
    catalog = permission_catalog()
    problems: list[str] = []
    for method, path, route in routes:
        if path in PUBLIC_PATHS:
            assert guards(route) == [], path
            continue
        found = guards(route)
        if len(found) != 1:
            problems.append(f"{method} {path}: {len(found)} guards")
            continue
        if getattr(found[0], "sos_fleet_signature", False) != ((method, path) in FLEET_SIGNED):
            problems.append(
                f"{method} {path}: fleet signature guard only on the signed fleet routes"
            )
        if (method, path) in FLEET_SIGNED:
            expected = FLEET_SIGNED[(method, path)]
            problems += (
                [] if found[0].sos_permission == expected else [f"{method} {path}: {expected}"]
            )
            continue
        if allowlist.is_public_guard(found[0]):
            continue  # pinned to public_routes.yaml by test_FR_PUB_003_* below
        if getattr(found[0], "sos_edge_agent", None) != EDGE_AGENT.get((method, path)):
            problems.append(f"{method} {path}: edge-agent guards only on the edge-agent routes")
            continue
        if (method, path) in EDGE_AGENT:
            if found[0].sos_permission != EDGE_AGENT_PSEUDO_PERMISSION:
                problems.append(f"{method} {path}: unexpected edge-agent pseudo-permission")
            continue
        perm = found[0].sos_permission
        pdef = catalog.get(perm)
        if pdef is None:
            problems.append(f"{method} {path}: unknown permission {perm}")
            continue
        if pdef.is_platform != path.startswith("/api/v1/platform/"):
            problems.append(f"{method} {path}: platform/tenant permission mismatch ({perm})")
        own = (method, path) in OWN_ACCOUNT
        if isinstance(found[0], RequireOwnAccount) != own:
            problems.append(f"{method} {path}: require_own_account() only on the listed routes")
        if getattr(found[0], "sos_tenantless", False) != (own or (method, path) in TENANTLESS):
            problems.append(f"{method} {path}: unexpected tenantless guard")
    assert problems == []


# Stricter than the catalog on purpose: asking for support access does not need step-up, opening the
# school does (ADR-0080 decision 11; FR-ACC-086).
EXTRA_STEP_UP = {("POST", "/api/v1/platform/break-glass-requests/{request_id}/handover")}
# Reads sent as POST so that a name is not in an address (docs/07): they change nothing, so a person
# is not asked to confirm who they are while typing. Each entry says what it answers.
READS_BY_POST = {
    # FR-ACC-060: a free sign-in name for a typed name, and whether the school has that name.
    ("POST", "/api/v1/users/sign-in-name-suggestion"),
}


def test_SEC_005_step_up_flags_match_catalog(app: FastAPI) -> None:
    catalog = permission_catalog()
    problems: list[str] = []
    for method, path, route in api_routes(app):
        for guard in guards(route):
            if _machine_or_public(guard):
                continue
            pdef = catalog[guard.sos_permission]
            if (method, path) in EXTRA_STEP_UP:
                assert guard.sos_step_up
                assert not pdef.step_up, "the catalog asks for it now: drop the entry"
                continue
            if guard.sos_step_up and not pdef.step_up:
                problems.append(f"{method} {path}: step-up on a non-step-up permission")
            if (method, path) in READS_BY_POST:
                continue
            if method in MUTATING and pdef.step_up and not guard.sos_step_up:
                problems.append(f"{method} {path}: {pdef.key} changes need step-up")
    assert problems == []


def test_SEC_003_only_docs_and_health_are_not_api_routes(app: FastAPI) -> None:
    allowed = {app.openapi_url, app.docs_url, app.swagger_ui_oauth2_redirect_url} | PUBLIC_PATHS
    others = [
        str(rc.path)
        for rc in iter_route_contexts(app.routes)
        if not isinstance(rc.original_route, APIRoute)
    ]
    assert set(others) <= allowed


@pytest.mark.db
def test_SEC_003_route_permissions_exist_in_core_permissions(
    app: FastAPI, app_engine: Engine
) -> None:
    with app_engine.connect() as conn:
        keys: set[str] = set(conn.execute(text("SELECT key FROM core.permissions")).scalars())
    used = {
        g.sos_permission
        for _, _, r in api_routes(app)
        for g in guards(r)
        if not _machine_or_public(g)
    }
    assert used
    assert used <= keys


def test_ADR_0032_edge_agent_routes_are_exactly_the_listed_ones(app: FastAPI) -> None:
    edge = {(m, p) for m, p, _ in api_routes(app) if p.startswith("/api/v1/edge/")}
    assert edge == set(EDGE_AGENT)


def test_ADR_0032_edge_agent_pseudo_permission_is_not_grantable() -> None:
    """The edge-agent guards carry a pseudo-permission no role can hold: it is not in the
    catalog, so require() refuses it and no role grant can name it."""
    assert EDGE_AGENT_PSEUDO_PERMISSION not in permission_catalog()
    with pytest.raises(CatalogError):
        require(EDGE_AGENT_PSEUDO_PERMISSION)


def test_SEC_003_require_rejects_unknown_platform_and_bad_step_up() -> None:
    with pytest.raises(CatalogError):
        require("student.teleport")
    with pytest.raises(CatalogError):
        require("platform.tenants.read")
    with pytest.raises(CatalogError):
        require("audit.read", step_up=True)
    with pytest.raises(CatalogError):
        require("audit.read", scope="galaxy")  # type: ignore[arg-type]
    guard = require("user.manage", step_up=True)
    assert (guard.sos_permission, guard.sos_step_up) == ("user.manage", True)
    assert require(AUTHENTICATED).sos_permission == AUTHENTICATED


def test_SEC_026_dedicated_mode_mounts_no_control_plane_routes() -> None:
    app = create_app(Settings(deployment_mode=DeploymentMode.DEDICATED))
    paths = [path for _, path, _ in api_routes(app)]
    assert not [p for p in paths if p.startswith(("/api/v1/platform/", "/api/v1/fleet/"))]
    assert "/api/v1/me" in paths, "school routes stay on in dedicated mode"


# --- R2 public surface (ADR-0047 decision 4; FR-PUB-003) ---------------------------------------


def test_FR_PUB_003_public_routes_match_the_allowlist(app: FastAPI) -> None:
    assert allowlist.problems(mounted(app)) == []
    listed = set(allowlist.public_routes().routes)
    assert "POST /api/v1/public/links/exchange" in listed
    public = {
        f"{m} {p}"
        for m, p, r in api_routes(app)
        if any(allowlist.is_public_guard(g) for g in guards(r))
    }
    assert public == listed


def test_FR_PUB_003_public_pseudo_permissions_are_not_grantable() -> None:
    for pseudo in (PSEUDO_HANDLE, PSEUDO_WEBHOOK, PSEUDO_META_VERIFY, PSEUDO_SIGN_IN):
        assert pseudo not in permission_catalog()
        with pytest.raises(CatalogError):
            require(pseudo)


def test_FR_ACC_006_sign_in_routes_are_exactly_the_listed_ones(app: FastAPI) -> None:
    """Under /api/v1/auth/ a route either needs a signed-in person (step-up) or is one of the
    eleven pinned sign-in routes; the two the web server calls on its own have no per-address
    budget."""
    surface = {
        (m, p): guards(r)[0]
        for m, p, r in api_routes(app)
        if getattr(guards(r)[0] if guards(r) else None, "sos_public_guard", "") == "sign_in_surface"
    }
    assert {p.removeprefix("/api/v1/auth/") for _, p in surface} == {
        "sign-in", "mfa", "mfa/setup", "mfa/setup/confirm", "password/first", "password/forgot",
        "links/inspect", "links/redeem", "refresh", "revoke", "support/redeem",
    }  # fmt: skip
    under = {(m, p) for m, p, _ in api_routes(app) if p.startswith("/api/v1/auth/")}
    assert under - set(surface) == {("POST", "/api/v1/auth/step-up")}
    server_only = {p for (_, p), g in surface.items() if not g.sos_per_address}
    assert server_only == {"/api/v1/auth/refresh", "/api/v1/auth/revoke"}


def _synthetic(build: Any) -> FastAPI:
    app = FastAPI()
    build(app)
    return app


def test_FR_PUB_003_check_fails_for_unlisted_and_misplaced_public_guards() -> None:
    """Self-test with synthetic apps: the allowlist check is not vacuous."""

    def unlisted_webhook(app: FastAPI) -> None:
        # POST /api/v1/webhooks/razorpay/{route} is listed since R2-2D: an unlisted twin fails.
        @app.post(
            "/api/v1/webhooks/razorpay/{route}/again",
            dependencies=[Depends(require_webhook_signature("razorpay"))],
        )
        def razorpay() -> None: ...

    def handle_guard_on_a_tenant_path(app: FastAPI) -> None:
        @app.get(
            "/api/v1/students/lookup",
            dependencies=[Depends(require_public_handle("parent_dues"))],
        )
        def lookup() -> None: ...

    def unguarded_public_path(app: FastAPI) -> None:
        @app.get("/api/v1/public/anything")
        def anything() -> None: ...

    def member_guard_on_a_public_path(app: FastAPI) -> None:
        @app.get("/api/v1/public/links/current", dependencies=[Depends(require("audit.read"))])
        def current() -> None: ...

    def wrong_kinds(app: FastAPI) -> None:
        @app.post(
            "/api/v1/public/links/exchange",
            dependencies=[Depends(require_public_handle("cert_verify"))],
        )
        def exchange() -> None: ...

    def verify_token_unlisted(app: FastAPI) -> None:
        # GET /api/v1/webhooks/meta is listed since R2-1C: an unlisted twin path must fail.
        @app.get("/api/v1/webhooks/meta/again", dependencies=[Depends(require_meta_verify_token())])
        def challenge() -> None: ...

    def unlisted_sign_in(app: FastAPI) -> None:
        @app.post("/api/v1/auth/magic", dependencies=[Depends(require_sign_in_surface())])
        def magic() -> None: ...

    def sign_in_guard_on_a_tenant_path(app: FastAPI) -> None:
        @app.get("/api/v1/students/all", dependencies=[Depends(require_sign_in_surface())])
        def everyone() -> None: ...

    cases = {
        unlisted_sign_in: "missing from public_routes.yaml",
        sign_in_guard_on_a_tenant_path: "missing from public_routes.yaml",
        unlisted_webhook: "missing from public_routes.yaml",
        handle_guard_on_a_tenant_path: "missing from public_routes.yaml",
        unguarded_public_path: "without a public guard",
        member_guard_on_a_public_path: "without a public guard",
        wrong_kinds: "handle kinds differ",
        verify_token_unlisted: "missing from public_routes.yaml",
    }
    for build, expected in cases.items():
        found = allowlist.problems(mounted(_synthetic(build)))
        assert any(expected in p for p in found), (build.__name__, found)
    # Every listed route that a synthetic app does not mount is reported as stale.
    empty = allowlist.problems(mounted(_synthetic(lambda app: None)))
    assert any("not mounted" in p for p in empty)


def test_FR_PUB_003_listed_guard_kinds_match_the_yaml_shape() -> None:
    raw = {
        "version": 1,
        "routes": {"GET /api/v1/students/x": {"guard": "public_handle", "kinds": ["parent_dues"]}},
    }
    with pytest.raises(ValueError, match="must be under /api/v1/public/"):
        allowlist.PublicRoutes.model_validate(raw)
    raw = {"version": 1, "routes": {"POST /api/v1/webhooks/x": {"guard": "webhook_signature"}}}
    with pytest.raises(ValueError, match="provider is listed exactly"):
        allowlist.PublicRoutes.model_validate(raw)
