import type { components } from "@schoolos/api-client";

/**
 * Canned answers for adding people and their sign-in (FR-ACC-060..072). Synthetic people only; the
 * one-time password opens nothing. What was asked is kept for the tests to look at.
 */
type Schemas = components["schemas"];

export const SLIP_PASSWORD = "k7mq-x2wd-9hrt-pb4c";
const SUFFIX = ".sshs";
const UNTIL = "2026-12-31T04:30:00Z";

let added = 0;
export function resetPeopleSignIn(): void {
  added = 0;
}

export function signInNameOf(name: string): string {
  return `${(name.split(/\s+/)[0] ?? "staff").toLowerCase().replace(/[^a-z0-9]/g, "")}${SUFFIX}`;
}

export function credentialFor(name: string): Schemas["CredentialOut"] {
  return {
    sign_in_name: signInNameOf(name),
    one_time_password: SLIP_PASSWORD,
    expires_at: UNTIL,
    sign_in_url: "http://localhost/sign-in",
  };
}

function person(body: Record<string, unknown>): Schemas["UserOut"] {
  added += 1;
  const name = String(body.display_name ?? "");
  return {
    id: `0192f3a4-0000-7000-8000-0000000e${String(added).padStart(4, "0")}`,
    membership_id: `0192f3a4-0000-7000-8000-0000000f${String(added).padStart(4, "0")}`,
    display_name: name,
    sign_in_name: signInNameOf(name),
    email: typeof body.email === "string" && body.email ? body.email : null,
    preferred_language: "en",
    status: "invited",
    expires_at: null,
    roles: Array.isArray(body.roles) ? (body.roles as string[]) : [],
    scopes: Array.isArray(body.scopes) ? (body.scopes as Schemas["UserOut"]["scopes"]) : [],
    last_login_at: null,
    created_at: "2026-12-03T04:30:00Z",
    contact_hidden: false,
    invitation_withdrawn: false,
    profile_shared: false,
    version: 1,
  };
}

export function peopleSignInAnswer(
  method: string,
  path: string,
  body: Record<string, unknown>,
): [number, unknown] | undefined {
  const post = method === "POST";
  if (post && path === "/api/v1/users/sign-in-name-suggestion") {
    const name = String(body.display_name ?? "");
    const out: Schemas["SignInNameOut"] = {
      sign_in_name: signInNameOf(name),
      suffix: SUFFIX,
      same_name: name === "Synthetic Teacher",
      email_enabled: true,
    };
    return [200, out];
  }
  if (post && path === "/api/v1/users") {
    const user = person(body);
    const out: Schemas["PersonOut"] = { ...user, credential: credentialFor(user.display_name) };
    return [201, out];
  }
  if (post && path === "/api/v1/users/batch") {
    const people = Array.isArray(body.people) ? (body.people as Record<string, unknown>[]) : [];
    const results = people.map((row): Schemas["BatchRowOut"] => {
      const name = String(row.display_name ?? "");
      // Somebody the school already has.
      if (name === "Synthetic Teacher") {
        return { display_name: name, user: null, credential: null, code: "name_in_use" };
      }
      return { display_name: name, user: person(row), credential: credentialFor(name), code: null };
    });
    return [200, { results }];
  }
  const one = /^\/api\/v1\/users\/[0-9a-f-]{36}\/(sign-in|password-reset|mfa-reset|sign-out)$/.exec(
    path,
  )?.[1];
  if (one === "sign-in" && method === "GET") {
    const out: Schemas["SignInStatusOut"] = {
      password: "own",
      one_time_until: null,
      two_step: true,
      can_change: true,
      reason: null,
      email_link: true,
      email_shown: true,
    };
    return [200, out];
  }
  if (!post) return undefined;
  if (one === "password-reset") {
    const given = credentialFor("Synthetic Teacher");
    return [200, body.delivery === "email_link" ? { ...given, one_time_password: null } : given];
  }
  if (one === "mfa-reset") return [200, { was_on: true }];
  if (one === "sign-out") return [200, { sessions_ended: 2 }];
  return undefined;
}
