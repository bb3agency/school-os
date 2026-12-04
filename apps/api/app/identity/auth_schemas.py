"""Request and response bodies of accounts and sign-in (ADR-0080). Secrets in requests are
``SecretStr``: their ``repr`` is empty, so no log line, error or traceback shows them."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

Realm = Literal["staff", "operator"]
# Longer than any password the screen accepts (password_screen.yaml max_length: 256), so a refused
# one still gets its reason; far below the body limit.
Password = Annotated[SecretStr, Field(min_length=1, max_length=512)]
Identifier = Annotated[str, Field(min_length=1, max_length=254)]
Opaque = Annotated[SecretStr, Field(min_length=1, max_length=100)]
Code = Annotated[SecretStr, Field(min_length=1, max_length=40)]
Email = Annotated[str, Field(min_length=3, max_length=254, pattern=r"^[^@\s]{1,64}@[^@\s]{1,189}$")]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Out(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)


class SignInIn(_In):
    realm: Realm
    identifier: Identifier = Field(description="Sign-in name, or a confirmed e-mail address.")
    password: Password
    address_wait_s: int = Field(
        default=0,
        ge=0,
        le=86_400,
        description="Seconds the web server still makes this address wait because of wrong "
        "sign-ins there. Only a person known at this address passes (FR-ACC-076); anybody else "
        "gets `429 too_many_attempts` with no shorter wait.",
    )


class TicketIn(_In):
    ticket: Opaque


class TicketCodeIn(_In):
    ticket: Opaque
    code: Code = Field(description="Six digits from the authenticator app, or a recovery code.")


class FirstPasswordIn(_In):
    ticket: Opaque
    new_password: Password


class ForgotPasswordIn(_In):
    realm: Realm
    identifier: Identifier


class LinkTokenIn(_In):
    token: Opaque


class LinkRedeemIn(_In):
    token: Opaque
    new_password: Password | None = Field(
        default=None, description="Needed for set-up and reset links."
    )


class RefreshTokenIn(_In):
    refresh_token: Opaque


class SupportRedeemIn(_In):
    """Break-glass hand-over (ADR-0080 decision 11)."""

    assertion: Annotated[SecretStr, Field(min_length=1, max_length=2000)] = Field(
        description="What the operator console signed for this school's host (60 seconds, once)."
    )
    verifier: Annotated[SecretStr, Field(min_length=43, max_length=128)] = Field(
        description="The secret whose SHA-256 is the assertion's challenge (the same browser)."
    )


class StepUpIn(_In):
    password: Password
    code: Code | None = None


class PasswordChangeIn(_In):
    current_password: Password
    new_password: Password


class CodeIn(_In):
    code: Code


class EmailVerifyIn(_In):
    email: Email


class TokensOut(_Out):
    access_token: str
    access_expires_at: dt.datetime
    refresh_token: str
    subject: str = Field(description="The account id (`core.users.idp_subject`).")
    display_name: str
    auth_time: dt.datetime
    mfa: bool


class SupportTokensOut(TokensOut):
    """Tokens of a support session, and the grant they are for (from the signed assertion)."""

    request_id: uuid.UUID
    tenant_id: uuid.UUID


class SignInResult(_Out):
    """`signed_in` has `tokens`; other steps have a `ticket` (10 minutes, one step, for the route
    of that step); `email_verified` has neither."""

    status: Literal[
        "signed_in",
        "mfa_required",
        "mfa_setup_required",
        "password_change_required",
        "email_verified",
    ]
    tokens: TokensOut | None = None
    ticket: str | None = None


class MfaSetupOut(_Out):
    secret: str = Field(description="For typing into the app when the QR code can't be scanned.")
    otpauth_uri: str
    qr_svg: str = Field(description="Inline SVG of the QR code.")


class RecoveryCodesOut(_Out):
    recovery_codes: list[str] = Field(description="Shown once; each works once.")


class MfaSetupDoneOut(RecoveryCodesOut):
    next: SignInResult


class LinkInfoOut(_Out):
    purpose: Literal["setup", "reset", "verify_email"]
    realm: Realm
    sign_in_name: str | None


class AcceptedOut(_Out):
    status: Literal["accepted"] = "accepted"


class ForgotPasswordOut(AcceptedOut):
    email_enabled: bool = Field(
        description="Whether e-mail is switched on here at all. It says nothing about the name."
    )


class SecurityOut(_Out):
    realm: Realm
    sign_in_name: str | None
    email: str | None
    email_verified: bool
    mfa_enabled: bool
    mfa_required: bool = Field(description="One of your roles needs two-step sign-in.")
    recovery_codes_left: int
    password_changed_at: dt.datetime | None
