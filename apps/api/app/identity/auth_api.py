"""Routes of accounts and sign-in: ``/api/v1/auth/*`` and ``/api/v1/me/*`` (ADR-0080; docs/09 §4).

Only the web server (BFF) calls them, with its service token. Routes without a signed-in person
declare ``require_sign_in_surface()`` and are pinned in ``app/public/public_routes.yaml``; without a
valid service token they answer 404. Routes of a signed-in person declare
``require_own_account()``: a staff or operator access token, no school needed.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response
from starlette.background import BackgroundTask

from app.core import ratelimit
from app.core.config import get_settings
from app.core.errors import problem
from app.identity import accounts, sign_in, support_access, throttle
from app.identity.auth_guards import AccountPrincipal, require_own_account
from app.identity.auth_schemas import (
    AcceptedOut,
    CodeIn,
    EmailVerifyIn,
    FirstPasswordIn,
    ForgotPasswordIn,
    ForgotPasswordOut,
    LinkInfoOut,
    LinkRedeemIn,
    LinkTokenIn,
    MfaSetupDoneOut,
    MfaSetupOut,
    PasswordChangeIn,
    RecoveryCodesOut,
    RefreshTokenIn,
    SecurityOut,
    SignInIn,
    SignInResult,
    StepUpIn,
    SupportRedeemIn,
    SupportTokensOut,
    TicketCodeIn,
    TicketIn,
    TokensOut,
)
from app.public.guards import require_sign_in_surface

router = APIRouter(prefix="/api/v1", tags=["sign-in"])

Surface = Depends(require_sign_in_surface())
# The web server calls these on its own, without a browser's address: no per-address budget, which
# every school would share.
ServerSurface = Depends(require_sign_in_surface(per_address=False))
Own = Annotated[AccountPrincipal, Depends(require_own_account())]

_Responses = dict[int | str, dict[str, Any]]
_401: _Responses = {
    401: {"description": "`invalid_credentials`, `invalid_code` or `ticket_invalid`."}
}
_TOO_MANY: _Responses = {429: {"description": "`too_many_attempts` with `retry_after_s`."}}


def _request_id(request: Request) -> str | None:
    value = getattr(request.state, "request_id", None)
    return value if isinstance(value, str) else None


def _result(outcome: sign_in.Outcome) -> SignInResult:
    if isinstance(outcome, sign_in.SignedIn):
        return SignInResult(status="signed_in", tokens=TokensOut.model_validate(outcome.tokens))
    return SignInResult(status=outcome.status, ticket=outcome.ticket)


@router.post(
    "/auth/sign-in",
    response_model=SignInResult,
    dependencies=[Surface],
    responses={**_401, **_TOO_MANY},
)
def post_sign_in(body: SignInIn, request: Request) -> Response | SignInResult:
    """Check a sign-in name (or confirmed e-mail) and password. One answer,
    `401 invalid_credentials`, for an unknown name, a wrong password, a switched-off account and an
    expired one-time password."""
    try:
        outcome = sign_in.sign_in(
            request,
            realm=body.realm,
            identifier=body.identifier,
            password=body.password.get_secret_value(),
            address_wait_s=body.address_wait_s,
            request_id=_request_id(request),
        )
    except sign_in.InvalidCredentials as refused:
        answer = problem(
            request,
            status=refused.status,
            code=refused.code,
            title=refused.title,
            detail=refused.detail,
        )
        if refused.after is not None:
            answer.background = BackgroundTask(refused.after)
        return answer
    return _result(outcome)


@router.post(
    "/auth/mfa",
    response_model=SignInResult,
    dependencies=[Surface],
    responses={**_401, **_TOO_MANY},
)
def post_mfa(body: TicketCodeIn, request: Request) -> SignInResult:
    """The second step: a code from the authenticator app (each works once) or a recovery code. A
    wrong code leaves the ticket usable (`401 invalid_code`)."""
    return _result(
        sign_in.answer_code(
            request,
            body.ticket.get_secret_value(),
            body.code.get_secret_value(),
            request_id=_request_id(request),
        )
    )


@router.post(
    "/auth/mfa/setup", response_model=MfaSetupOut, dependencies=[Surface], responses={**_401}
)
def post_mfa_setup(body: TicketIn) -> MfaSetupOut:
    """Start setting up an authenticator during sign-in (a role needs two-step). A second call gives
    a new secret and the first one stops working."""
    return MfaSetupOut.model_validate(sign_in.start_required_setup(body.ticket.get_secret_value()))


@router.post(
    "/auth/mfa/setup/confirm",
    response_model=MfaSetupDoneOut,
    dependencies=[Surface],
    responses={**_401, **_TOO_MANY},
)
def post_mfa_setup_confirm(body: TicketCodeIn, request: Request) -> MfaSetupDoneOut:
    """Confirm the authenticator with a code from it: the recovery codes (shown once) and what comes
    next."""
    codes, outcome = sign_in.confirm_required_setup(
        request,
        body.ticket.get_secret_value(),
        body.code.get_secret_value(),
        request_id=_request_id(request),
    )
    return MfaSetupDoneOut(recovery_codes=codes, next=_result(outcome))


@router.post(
    "/auth/password/first",
    response_model=SignInResult,
    dependencies=[Surface],
    responses={**_401, 422: {"description": "`password_not_allowed` with `reasons`."}},
)
def post_first_password(body: FirstPasswordIn, request: Request) -> SignInResult:
    """Choose a password of your own after a one-time password. A refused password leaves the ticket
    usable."""
    return _result(
        sign_in.choose_first_password(
            request,
            body.ticket.get_secret_value(),
            body.new_password.get_secret_value(),
            request_id=_request_id(request),
        )
    )


@router.post(
    "/auth/password/forgot",
    response_model=ForgotPasswordOut,
    status_code=202,
    dependencies=[Surface],
)
def post_forgot_password(
    body: ForgotPasswordIn, request: Request, background: BackgroundTasks
) -> ForgotPasswordOut:
    """Ask for a reset link (30 minutes) by e-mail. Always the same answer: whether there is such an
    account with a confirmed address is looked up after it was sent. `email_enabled: false`: no
    link is ever sent here, so the page must not promise one (FR-QA5-015)."""
    partition = ratelimit.ip_hash(ratelimit.client_ip_of(request))
    ratelimit.charge(request, "account_emails_address", partition)
    if throttle.may_email(accounts.identifier_partition(body.realm, body.identifier)):
        background.add_task(
            sign_in.request_reset, body.realm, body.identifier, request_id=_request_id(request)
        )
    return ForgotPasswordOut(email_enabled=get_settings().email_enabled)


@router.post("/auth/links/inspect", response_model=LinkInfoOut, dependencies=[Surface])
def post_inspect_link(body: LinkTokenIn) -> LinkInfoOut:
    """What a link from an e-mail is for, without using it. `404 link_invalid`: expired, used,
    replaced by a newer one, or never ours."""
    return LinkInfoOut.model_validate(sign_in.inspect_link(body.token.get_secret_value()))


@router.post(
    "/auth/links/redeem",
    response_model=SignInResult,
    dependencies=[Surface],
    responses={
        422: {"description": "`password_not_allowed` with `reasons`; the link still works."}
    },
)
def post_redeem_link(body: LinkRedeemIn, request: Request) -> SignInResult:
    """Use a link, once: set-up and reset links set the password (two-step sign-in still follows);
    a confirmation link answers `email_verified` and signs nobody in."""
    password = body.new_password.get_secret_value() if body.new_password is not None else None
    outcome = sign_in.redeem_link(
        request, body.token.get_secret_value(), password, request_id=_request_id(request)
    )
    return SignInResult(status="email_verified") if outcome is None else _result(outcome)


@router.post(
    "/auth/refresh",
    response_model=TokensOut,
    dependencies=[ServerSurface],
    responses={401: {"description": "`session_ended`."}},
)
def post_refresh(body: RefreshTokenIn, request: Request) -> TokensOut:
    """New tokens for an open session (a support session's too); the refresh token is replaced every
    time. A replaced one that comes back ends the session."""
    token = body.refresh_token.get_secret_value()
    if support_access.is_support_token(token):
        return TokensOut.model_validate(support_access.refresh(token))
    return TokensOut.model_validate(sign_in.refresh(token, request_id=_request_id(request)))


@router.post("/auth/revoke", status_code=204, dependencies=[ServerSurface])
def post_revoke(body: RefreshTokenIn) -> Response:
    """Sign out: end the session of this refresh token. 204 whatever it was."""
    token = body.refresh_token.get_secret_value()
    if support_access.is_support_token(token):
        support_access.revoke(token)
    else:
        sign_in.revoke(token)
    return Response(status_code=204)


@router.post(
    "/auth/support/redeem",
    response_model=SupportTokensOut,
    dependencies=[Surface],
    responses={401: {"description": "`support_handover_invalid`, whatever was wrong."}},
)
def post_support_redeem(body: SupportRedeemIn, request: Request) -> SupportTokensOut:
    """Break-glass: a hand-over signed by the operator console starts a SchoolOS support session on
    this school's host. It opens nothing without the school's active approval. 404 where no
    assertion keys are pinned (break-glass off)."""
    try:
        tokens = support_access.redeem(
            body.assertion.get_secret_value(), body.verifier.get_secret_value()
        )
    except support_access.AssertionRefused:
        ratelimit.record_auth_failure(request, reason="support_handover_invalid")
        raise
    return SupportTokensOut.model_validate(tokens)


@router.post(
    "/auth/step-up",
    response_model=TokensOut,
    responses={
        401: {"description": "`invalid_credentials` (the password) or `invalid_code`."},
        422: {"description": "`code_required`: two-step sign-in is on."},
        **_TOO_MANY,
    },
)
def post_step_up(own: Own, body: StepUpIn, request: Request) -> TokensOut:
    """Confirm it's you: the password, and the code when two-step sign-in is on. The same session
    with a fresh `auth_time` (permission: authenticated, staff or operator)."""
    tokens = sign_in.step_up(
        request,
        own,
        password=body.password.get_secret_value(),
        code=body.code.get_secret_value() if body.code is not None else None,
        request_id=_request_id(request),
    )
    return TokensOut.model_validate(tokens)


# --- your account ---------------------------------------------------------------------------------


@router.get("/me/security", response_model=SecurityOut)
def get_my_security(own: Own) -> SecurityOut:
    """How you sign in: name, e-mail, two-step, recovery codes left (permission: authenticated,
    staff or operator, no school needed)."""
    return SecurityOut.model_validate(sign_in.own_security(own))


@router.post("/me/password", status_code=204)
def post_my_password(own: Own, body: PasswordChangeIn, request: Request) -> Response:
    """Change your password (428 `step_up_required` unless confirmed within 5 minutes). Your other
    sessions end; this one stays. `401 invalid_credentials`, `422 password_not_allowed`."""
    sign_in.change_password(
        request,
        own,
        current=body.current_password.get_secret_value(),
        new=body.new_password.get_secret_value(),
        request_id=_request_id(request),
    )
    return Response(status_code=204)


@router.post("/me/mfa/setup", response_model=MfaSetupOut)
def post_my_mfa_setup(own: Own) -> MfaSetupOut:
    """Start setting up an authenticator, the first or a new one (428 as above). The old one works
    until the new one is confirmed."""
    return MfaSetupOut.model_validate(sign_in.start_own_setup(own))


@router.post("/me/mfa/setup/confirm", response_model=RecoveryCodesOut)
def post_my_mfa_confirm(own: Own, body: CodeIn, request: Request) -> RecoveryCodesOut:
    """Confirm it with a code: two-step sign-in is on; the recovery codes are shown once."""
    codes = sign_in.confirm_own_setup(
        request, own, body.code.get_secret_value(), request_id=_request_id(request)
    )
    return RecoveryCodesOut(recovery_codes=codes)


@router.delete("/me/mfa", status_code=204)
def delete_my_mfa(own: Own, request: Request) -> Response:
    """Switch two-step sign-in off (428 as above). `409 two_step_required` for roles that need it.
    Your other sessions end."""
    sign_in.switch_off_two_step(own, request_id=_request_id(request))
    return Response(status_code=204)


@router.post("/me/mfa/recovery-codes", response_model=RecoveryCodesOut)
def post_my_recovery_codes(own: Own, request: Request) -> RecoveryCodesOut:
    """Ten new recovery codes (428 as above); the old ones stop working. `409 two_step_off`."""
    return RecoveryCodesOut(
        recovery_codes=sign_in.renew_recovery_codes(own, request_id=_request_id(request))
    )


@router.post("/me/email/verify", response_model=AcceptedOut, status_code=202)
def post_my_email(own: Own, body: EmailVerifyIn, request: Request) -> AcceptedOut:
    """Send a confirmation link (24 hours) to an address (428 as above). Your account changes when
    it is opened; then you can sign in and reset your password with it. `409 email_disabled`."""
    ratelimit.charge(request, "account_emails", f"own:{own.subject}")
    sign_in.send_email_confirmation(own, body.email, request_id=_request_id(request))
    return AcceptedOut()


@router.post("/me/sign-out-everywhere", status_code=204)
def post_sign_out_everywhere(own: Own, request: Request) -> Response:
    """End every session of yours, this one too (no step-up: being able to always helps)."""
    sign_in.sign_out_everywhere(own, request_id=_request_id(request))
    return Response(status_code=204)
