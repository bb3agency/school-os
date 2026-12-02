"""Guard of a person's own account routes (ADR-0080; FR-ACC-015; CLAUDE.md invariant 2).

``/api/v1/me/security``, ``/me/password``, ``/me/mfa*``, ``/me/email/verify``,
``/me/sign-out-everywhere`` and ``/auth/step-up`` serve staff and operators alike and no school, so
they take either realm's access token: the unverified ``iss`` only picks the verifier, which checks
signature, issuer and audience. SchoolOS support tokens (break-glass) are refused: whoever holds one
has an operator account of their own.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.authz.catalog import AUTHENTICATED
from app.authz.dependencies import limit
from app.core.errors import Forbidden, Unauthenticated
from app.identity.principal import (
    Principal,
    _checked_bearer,
    _failed,
    _principal,
)
from app.identity.service_token import ServiceTokenVerifier, get_service_token_verifier
from app.identity.tokens import (
    TokenVerifier,
    get_platform_token_verifier,
    get_tenant_token_verifier,
    unverified_issuer,
)

AccountPrincipal = Principal


def get_account_principal(
    request: Request,
    staff: Annotated[TokenVerifier, Depends(get_tenant_token_verifier)],
    operator: Annotated[TokenVerifier, Depends(get_platform_token_verifier)],
    service: Annotated[ServiceTokenVerifier, Depends(get_service_token_verifier)],
) -> Principal:
    try:
        token = _checked_bearer(request, service)
        if unverified_issuer(token) == operator.issuer:
            return _principal(operator.verify(token), "operator")
        return _principal(staff.verify(token), "user")
    except Unauthenticated as refused:
        _failed(request, refused)
        raise


class RequireOwnAccount:
    """Any signed-in person, for their own account. Like ``require_principal()`` it needs no school
    and carries every member's implicit grant; the service checks the step-up (a person without
    two-step confirms with the password alone, so that they can switch it on)."""

    sos_permission = AUTHENTICATED
    sos_scope = None
    sos_step_up = False
    sos_tenantless = True
    sos_own_account = True

    def __repr__(self) -> str:
        return "require_own_account()"

    def __call__(
        self, request: Request, principal: Annotated[Principal, Depends(get_account_principal)]
    ) -> Principal:
        if principal.kind == "support":
            raise Forbidden()
        limit(request, principal, None)
        return principal


def require_own_account() -> RequireOwnAccount:
    return RequireOwnAccount()


__all__ = ["AccountPrincipal", "RequireOwnAccount", "get_account_principal", "require_own_account"]
