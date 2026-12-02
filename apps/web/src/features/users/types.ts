/**
 * Staff account types from the generated API client (apps/api/openapi.json; docs/09 Identity,
 * US-102, FR-IAM-010..014). Runtime lists carry `satisfies` checks so they fail to compile if
 * the API adds a value. Plain module (no "use client"): server pages may import from it.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];

export type StaffUser = Schemas["UserOut"];
export type StaffRole = Schemas["RoleOut"];
export type StaffScope = Schemas["ScopeOut"];
export type ScopeInput = Schemas["ScopeIn"];
export type AddedPerson = Schemas["PersonOut"];
export type SignInStatus = Schemas["SignInStatusOut"];
export type MemberStatus = StaffUser["status"];
export type StatusChange = NonNullable<Schemas["UserUpdateIn"]["status"]>;
export type UserLanguage = Schemas["PersonIn"]["preferred_language"] & string;

type Exhaustive<T extends string, L extends readonly T[]> = [T] extends [L[number]] ? L : never;

const languages = ["en", "te"] as const satisfies readonly UserLanguage[];
export const USER_LANGUAGES: Exhaustive<UserLanguage, typeof languages> = languages;

/** Permission keys (apps/api/app/authz/permissions.yaml). */
export const USER_PERM = {
  manage: "user.manage",
  assign: "role.assign",
  breakGlass: "breakglass.approve",
  /** People of the staff register (who gets a sign-in from there). */
  staffManage: "staff.manage",
} as const;

/**
 * Status changes the API allows (apps/api/app/identity/service.py `_TRANSITIONS`), offered as
 * buttons. `invited → active` is left out on purpose: an invitation becomes active when the
 * person signs in (ADR-0019), not when someone else presses a button.
 */
export const STATUS_ACTIONS: Record<MemberStatus, readonly StatusChange[]> = {
  invited: ["removed"],
  active: ["suspended", "removed"],
  suspended: ["active", "removed"],
  removed: [],
};

/** The temporary SchoolOS support role: changed only on the Support access page (07 §6.4). */
export const BREAKGLASS_ROLE = "platform_support";

export const MAX_SCOPES = 200;
export const NAME_MAX = 200;
export const EMAIL_MAX = 254;
export const SIGN_IN_NAME_MAX = 64;
/** The part of a sign-in name before the school's ending (`SIGN_IN_NAME`, identity/accounts.py). */
export const NAME_PART_PATTERN = /^[a-z0-9][a-z0-9.-]*$/;

/** `W/"3"` for If-Match from a resource's `version` (the API's ETag format). */
export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export function isBreakGlass(user: Pick<StaffUser, "roles">): boolean {
  return user.roles.includes(BREAKGLASS_ROLE);
}
