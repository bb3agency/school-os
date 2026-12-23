"""Pydantic v2 IO models for identity: me, users (memberships), roles, scopes, permissions.

Inputs forbid unknown fields and NFC-normalise text (docs/05 §1). Outputs never include the IdP
subject (an opaque ID, but not needed by the UI).
"""

from __future__ import annotations

import datetime as dt
import unicodedata
import uuid
from dataclasses import dataclass
from typing import Annotated, Any, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from app.core.redaction import contains_full_aadhaar


def _nfc(value: Any) -> Any:
    if isinstance(value, str):
        return unicodedata.normalize("NFC", value).strip()
    return value


def _no_full_aadhaar(value: str) -> str:
    """Staff names and emails are shown on every audit line, assignment and notification: never
    a full Aadhaar number (invariant 4; web audit 2026-11-08 XS-04, SEC-013). 422 with the field
    and code ``aadhaar_full_number_rejected``; the value is never echoed."""
    if contains_full_aadhaar(value):
        raise PydanticCustomError("aadhaar_full_number_rejected", "Don't enter Aadhaar numbers.")
    return value


_NO_CONTROL = r"^[^\x00-\x1f\x7f]+$"
DisplayName = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=1, max_length=200, pattern=_NO_CONTROL),
    AfterValidator(_no_full_aadhaar),
]
Email = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(
        max_length=254, pattern=r"^[^@\s\x00-\x1f]+@[^@\s\x00-\x1f]+\.[^@\s\x00-\x1f]+$"
    ),
    AfterValidator(_no_full_aadhaar),
]
Subject = Annotated[
    str, StringConstraints(min_length=1, max_length=255, pattern=r"^[A-Za-z0-9._:@|+=-]+$")
]
RoleKey = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{1,63}$")]
Language = Literal["en", "te"]
MembershipStatus = Literal["invited", "active", "suspended", "removed"]
ScopeType = Literal["school", "class", "section"]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True, frozen=True)


# --- scopes ---------------------------------------------------------------------------------


class ScopeIn(_In):
    """``school`` (no ref), ``class`` (class id) or ``section`` (section id)."""

    type: ScopeType
    ref: uuid.UUID | None = None

    @model_validator(mode="after")
    def _ref_matches_type(self) -> Self:
        if (self.type == "school") != (self.ref is None):
            raise ValueError("ref is required for class/section scopes and forbidden for school")
        return self


def _unique(items: list[Any]) -> list[Any]:
    if len(set(items)) != len(items):
        raise ValueError("items must be unique")
    return items


class ScopesIn(_In):
    scopes: list[ScopeIn] = Field(default_factory=list, max_length=200)

    @field_validator("scopes")
    @classmethod
    def _unique_scopes(cls, v: list[ScopeIn]) -> list[ScopeIn]:
        _unique([(s.type, s.ref) for s in v])
        return v


class ScopeOut(_Out):
    type: ScopeType
    ref: uuid.UUID | None


# --- users ----------------------------------------------------------------------------------


SignInName = Annotated[
    str,
    BeforeValidator(_nfc),
    StringConstraints(min_length=3, max_length=64, to_lower=True),
]
Delivery = Literal["one_time_password", "email_link"]
BATCH_MAX = 10
"""People in one ``POST /users/batch``: each costs one Argon2 computation, so a request stays well
under a second of work and the page shows progress between requests."""


class CredentialOut(BaseModel):
    """How somebody signs in for the first time. Answered once and kept nowhere (ADR-0080 decision
    7): a lost answer is solved by a new password."""

    sign_in_name: str = Field(repr=False)
    one_time_password: str | None = Field(
        default=None,
        repr=False,
        description="Null when the person gets a link by e-mail to choose their password.",
    )
    expires_at: dt.datetime = Field(description="Until when the password or the link works.")
    sign_in_url: str = Field(description="The school's sign-in page, for the slip.")


class InviteIn(_In):
    """A membership for a known account (``idp_subject``: the account's id). Not a request body:
    ``POST /users`` takes :class:`PersonIn` and makes or finds the account."""

    idp_subject: Subject
    display_name: DisplayName
    email: Email | None = None
    preferred_language: Language = "en"
    roles: list[RoleKey] = Field(min_length=1, max_length=20)
    scopes: list[ScopeIn] = Field(default_factory=list, max_length=200)

    @field_validator("roles")
    @classmethod
    def _unique_roles(cls, v: list[str]) -> list[str]:
        return _unique(v)

    @field_validator("scopes")
    @classmethod
    def _unique_scopes(cls, v: list[ScopeIn]) -> list[ScopeIn]:
        _unique([(s.type, s.ref) for s in v])
        return v


class NewPersonIn(_In):
    """A new person with a new sign-in: one row of ``POST /users/batch``."""

    display_name: DisplayName
    sign_in_name: SignInName | None = Field(
        default=None,
        repr=False,
        description="Ends in a dot and the school's code. Left out: SchoolOS chooses a free one.",
    )
    roles: list[RoleKey] = Field(min_length=1, max_length=20)
    scopes: list[ScopeIn] = Field(default_factory=list, max_length=200)
    staff_id: uuid.UUID | None = Field(
        default=None,
        description="The person's row in the staff register, which then shows this sign-in "
        "(needs ``staff.manage``).",
    )

    @field_validator("roles")
    @classmethod
    def _unique_roles(cls, v: list[str]) -> list[str]:
        return _unique(v)

    @field_validator("scopes")
    @classmethod
    def _unique_scopes(cls, v: list[ScopeIn]) -> list[ScopeIn]:
        _unique([(s.type, s.ref) for s in v])
        return v


class PersonIn(NewPersonIn):
    """Add a person (``POST /users``; FR-ACC-060, FR-ACC-061). Either a new sign-in is made for
    them, or ``existing_sign_in_name`` names the one they already use in another school."""

    existing_sign_in_name: SignInName | None = Field(default=None, repr=False)
    email: Email | None = None
    preferred_language: Language = "en"
    delivery: Delivery = Field(
        default="one_time_password",
        description="Not used with ``existing_sign_in_name``: they keep their own password.",
    )

    @model_validator(mode="after")
    def _one_way(self) -> Self:
        if self.existing_sign_in_name is not None and (
            self.sign_in_name is not None or self.email is not None
        ):
            raise ValueError("somebody who already has a sign-in keeps their own name and e-mail")
        return self


class PeopleBatchIn(_In):
    people: list[NewPersonIn] = Field(min_length=1, max_length=BATCH_MAX)


class SignInNameIn(_In):
    """A name in a body, never in an address: staff names stay out of access logs."""

    display_name: DisplayName


class SignInNameOut(_Out):
    sign_in_name: str
    suffix: str = Field(description="How every sign-in name of this school ends.")
    same_name: bool = Field(
        description="Somebody with this name already has access to this school."
    )
    email_enabled: bool = Field(description="Whether SchoolOS can send a link by e-mail here.")


class PasswordResetIn(_In):
    delivery: Delivery = "one_time_password"


class TwoStepResetOut(_Out):
    was_on: bool


class SignedOutOut(_Out):
    sessions_ended: int


class UserUpdateIn(_In):
    """Change a staff member (``PATCH /users/{id}``): send only what changes, at least one field.

    ``status`` activates, suspends or removes their access to this school. ``display_name``,
    ``email`` (``null`` clears it) and ``preferred_language`` edit the person's profile; the
    sign-in account (IdP subject) never changes here.
    """

    status: Literal["active", "suspended", "removed"] | None = None
    display_name: DisplayName | None = None
    email: Email | None = None
    preferred_language: Language | None = None

    @model_validator(mode="after")
    def _something_to_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        for name in ("status", "display_name", "preferred_language"):
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} cannot be null")
        return self


class RolesIn(_In):
    roles: list[RoleKey] = Field(
        max_length=20,
        description="The complete new set of roles. An empty list is refused (422 "
        "``roles_required``): suspend or remove the member instead.",
    )

    @field_validator("roles")
    @classmethod
    def _unique_roles(cls, v: list[str]) -> list[str]:
        return _unique(v)


class UserOut(_Out):
    id: uuid.UUID
    membership_id: uuid.UUID
    display_name: str
    sign_in_name: str | None = Field(
        default=None,
        repr=False,
        description="The name the person signs in with, when this school made it (it ends in the "
        "school's code). Never one made by another school.",
    )
    email: str | None
    preferred_language: Language
    status: MembershipStatus
    expires_at: dt.datetime | None
    roles: list[str]
    scopes: list[ScopeOut]
    last_login_at: dt.datetime | None
    created_at: dt.datetime
    version: int
    profile_shared: bool = Field(
        default=False,
        description="The person also belongs to another school on SchoolOS, so their name, "
        "email and language are shared and cannot be edited here (PATCH answers 409 "
        "``profile_shared``, ADR-0028). The other schools are never named.",
    )
    contact_hidden: bool = Field(
        default=False,
        description="The person also belongs to another school and has not accepted this "
        "school's invitation (or declined it, or was removed), so their email and last sign-in "
        "time are not shown (``email`` and ``last_login_at`` are null; audit DL-09). They "
        "appear once they accept.",
    )
    invitation_withdrawn: bool = Field(
        default=False,
        description="The invitation ended before the person answered it (``status`` is "
        "``removed``). The school can invite them again with their sign-in name (FR-ACC-074).",
    )


class PersonOut(UserOut):
    """The answer of ``POST /users``."""

    credential: CredentialOut | None = Field(
        default=None,
        description="Only in the first answer. Null for somebody who already has a sign-in, and "
        "when the same request is sent again.",
    )


class BatchRowOut(_Out):
    display_name: str
    user: UserOut | None = Field(description="Null when this person was not added.")
    credential: CredentialOut | None = None
    code: str | None = Field(
        default=None,
        description="Why not: e.g. ``name_in_use``, ``sign_in_name_taken``, "
        "``role_not_grantable``.",
    )


class PeopleBatchOut(_Out):
    """One entry per person, in the order sent."""

    results: list[BatchRowOut]


class SignInStatusOut(_Out):
    """How a person of this school signs in, and whether the caller may change it."""

    password: Literal["own", "one_time", "none"] | None = Field(
        description="``own``: one they chose; ``one_time``: the one-time password waits to be "
        "used; ``none``: they have a link or nothing yet. Null when ``can_change`` is false."
    )
    one_time_until: dt.datetime | None
    two_step: bool | None
    can_change: bool
    reason: str | None = Field(
        description="Why not: ``own_account``, ``role_not_grantable``, ``works_elsewhere``, "
        "``invitation_needs_consent``, ``invalid_state``, ``breakglass_membership``, "
        "``no_sign_in`` or ``account_disabled``."
    )
    email_link: bool = Field(description="A link by e-mail is possible (address known, e-mail on).")
    email_shown: bool = Field(
        default=True,
        description="Such a link goes to the e-mail on the person's page. False: they confirmed "
        "another one for signing in themselves, which the school does not see.",
    )


# --- roles and permissions ------------------------------------------------------------------


class RoleOut(_Out):
    id: uuid.UUID
    key: str
    name_en: str
    name_te: str
    is_system: bool
    permissions: list[str]
    grantable: bool = Field(
        description="Whether you may give (or take away) this role, by the rule the server "
        "enforces: with ``role.assign``, when its permissions are within your own (owners may "
        "give every role); without ``role.assign``, only non-privileged system roles and only "
        "when inviting."
    )
    scoped: bool = Field(
        description="Whether some of its permissions reach only the member's classes/sections "
        "(set scopes for them); false when every permission is school-wide."
    )
    needs_mfa: bool = Field(
        default=False,
        description="Members holding this role must sign in with two-step verification "
        "(roles.yaml ``mfa_required``; FR-IAM-002, ADR-0018).",
    )


class StaffMemberOut(_Out):
    """One entry of the staff directory (e.g. choosing a class teacher): no contact details."""

    membership_id: uuid.UUID
    display_name: str
    roles: list[str]
    status: Literal["active", "invited"] = Field(
        description="``invited`` until the person first signs in (ADR-0019)."
    )


class PermissionOut(_Out):
    key: str
    description: str
    sensitivity: str
    step_up: bool


# --- me -------------------------------------------------------------------------------------


class ActiveTenantIn(_In):
    tenant_id: uuid.UUID


class AcceptedInvitationsOut(_Out):
    """Schools whose invitation was accepted by this sign-in (ADR-0019)."""

    accepted: list[uuid.UUID]


class InvitationOut(_Out):
    """One of the signed-in person's own open invitations (audit DL-09)."""

    membership_id: uuid.UUID
    tenant_id: uuid.UUID
    school_name: str
    roles: list[str]
    invited_at: dt.datetime
    expires_at: dt.datetime = Field(description="The invitation can be answered until then.")


class InvitationsOut(_Out):
    data: list[InvitationOut]


class InvitationAnswerOut(_Out):
    """The answer to an invitation: ``active`` (accepted) or ``removed`` (declined)."""

    tenant_id: uuid.UUID
    membership_id: uuid.UUID
    status: Literal["active", "removed"]


class SchoolChoiceOut(_Out):
    """A school the signed-in user may work in (school picker; no personal data)."""

    tenant_id: uuid.UUID
    code: str
    name: str
    status: str


class SchoolChoicesOut(_Out):
    data: list[SchoolChoiceOut]


class SessionSettingsOut(_Out):
    """School settings the web applies to the signed-in session (FR-TEN-012, FR-IAM-003)."""

    idle_timeout_minutes: int = Field(description="Sign out after this many idle minutes (5-30).")
    date_format: Literal["DD/MM/YYYY", "DD-MM-YYYY", "YYYY-MM-DD"]
    languages: list[Language] = Field(description="Languages the school uses, first is default.")
    privacy_contact: PrivacyContactOut | None = Field(
        default=None,
        description="The school's privacy and grievance contact for the staff footer "
        "(FR-DPDP-004); null until the school sets it.",
    )


class PrivacyContactOut(_Out):
    """The school's privacy contact as shown in the staff footer (R3-1A; PRV-011)."""

    name: str
    phone: str | None = None
    email: str | None = None


class MeOut(_Out):
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    membership_id: uuid.UUID
    display_name: str
    preferred_language: Language
    roles: list[str]
    permissions: list[str]
    scoped_permissions: list[str] = Field(
        default_factory=list,
        description="The permissions among `permissions` held only for the classes and "
        "sections in `scopes`; screens offer only those there (FR-IAM-040).",
    )
    scopes: list[ScopeOut]
    mfa: bool
    tenant_ids: list[uuid.UUID] = Field(
        description="Schools this user can switch to (active memberships)."
    )
    tenant_status: Literal["active", "suspended", "offboarding"] = Field(
        default="active",
        description="Status of the active school. While it is suspended or offboarding only "
        "the owner and principal can use SchoolOS, for Plan & billing (BR-08).",
    )
    settings: SessionSettingsOut


class LoginEventOut(_Out):
    recorded: bool
    tenant_id: uuid.UUID


class SignInUnlockOut(_Out):
    """``POST /users/{user_id}/sign-in-unlock`` (FR-IAM-017): whether a lockout was active."""

    user_id: uuid.UUID
    was_locked: bool


# --- internal transfer objects (authz resolver) ---------------------------------------------


@dataclass(frozen=True, slots=True)
class LoginChoice:
    """An active, unexpired membership of an active user (``core.resolve_login``)."""

    user_id: uuid.UUID
    tenant_id: uuid.UUID
    membership_id: uuid.UUID
    tenant_status: str


@dataclass(frozen=True, slots=True)
class RoleAccess:
    key: str
    is_system: bool
    permissions: frozenset[str]


@dataclass(frozen=True, slots=True)
class MembershipAccess:
    """What a membership may do (loaded inside the tenant; cached by authz)."""

    roles: tuple[RoleAccess, ...]
    scopes: tuple[tuple[str, uuid.UUID | None], ...]
    mfa_required: bool
