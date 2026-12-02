// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHarness, defaultApi, type Harness } from "@/test/bff-harness";
import {
  handleActiveTenant,
  handleCallback,
  handleLogin,
  handleLogout,
  handleSessionInfo,
  handleSessions,
  handleStepUp,
} from "./handlers";
import { MAX_SESSIONS_PER_PERSON } from "@/server/session/store";

const TENANT = "0192f3a4-0000-7000-8000-000000000001";
const OTHER_TENANT = "0192f3a4-0000-7000-8000-000000000002";
const clerk = { sub: "staff-sub-1", name: "Office Clerk", mfa: true };
let h: Harness;

beforeEach(async () => {
  h = await createHarness();
});

afterEach(() => {
  vi.unstubAllEnvs();
});

function locationOf(response: Response): URL {
  return new URL(response.headers.get("location") ?? "about:blank");
}

describe("GET /bff/auth/login (FR-IAM-001)", () => {
  it("redirects to the IdP with PKCE S256, state and nonce, and a sealed transaction cookie", async () => {
    const response = h.absorb(
      await handleLogin(h.request("/bff/auth/login?next=/settings/users"), h.runtime, "staff"),
    );
    expect(response.status).toBe(303);
    const url = locationOf(response);
    expect(url.origin + url.pathname).toBe("https://idp.example/staff/authorize");
    expect(url.searchParams.get("client_id")).toBe("staff-client");
    expect(url.searchParams.get("response_type")).toBe("code");
    expect(url.searchParams.get("code_challenge_method")).toBe("S256");
    expect(url.searchParams.get("code_challenge")).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(url.searchParams.get("state")).toBeTruthy();
    expect(url.searchParams.get("nonce")).toBeTruthy();
    expect(url.searchParams.get("redirect_uri")).toBe(
      "https://office.school.example/bff/auth/callback",
    );
    expect(url.searchParams.has("prompt")).toBe(false);

    const [cookie] = response.headers.getSetCookie();
    expect(cookie).toMatch(/^__Host-sos_auth_tx=v1\./);
    expect(cookie).toContain("HttpOnly");
    expect(cookie).toContain("Secure");
    expect(cookie).toContain("SameSite=Lax");
    expect(cookie).toContain("Path=/");
    expect(cookie).toContain("Max-Age=600");
    expect(cookie).not.toContain("Domain");
    // The verifier and nonce are sealed, not readable in the cookie.
    expect(cookie).not.toContain(url.searchParams.get("nonce") ?? "-");
  });

  it("uses the separate operator client for the platform login", async () => {
    const response = await handleLogin(
      h.request("/bff/auth/platform/login?next=/platform/schools"),
      h.runtime,
      "operator",
    );
    const url = locationOf(response);
    expect(url.origin + url.pathname).toBe("https://idp.example/operators/authorize");
    expect(url.searchParams.get("client_id")).toBe("operator-client");
    expect(response.headers.getSetCookie()[0]).toMatch(/^__Host-sos_platform_auth_tx=/);
  });

  it("returns 404 for the platform login on a dedicated host", async () => {
    const dedicated = await createHarness({ SOS_DEPLOYMENT_MODE: "dedicated" });
    const response = await handleLogin(
      dedicated.request("/bff/auth/platform/login"),
      dedicated.runtime,
      "operator",
    );
    expect(response.status).toBe(404);
  });
});

describe("GET /bff/auth/callback", () => {
  it("creates a server-side session with a __Host- cookie and redirects to next", async () => {
    const response = await h.signIn("staff", clerk, "/settings/users");
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe("https://office.school.example/settings/users");
    const cookies = response.headers.getSetCookie();
    const session = cookies.find((c) => c.startsWith("__Host-sos_session="));
    expect(session).toMatch(
      /^__Host-sos_session=[A-Za-z0-9_-]{43}; Path=\/; HttpOnly; SameSite=Lax; Secure$/,
    );
    expect(
      cookies.some((c) => c.startsWith("__Host-sos_auth_tx=;") && c.includes("Max-Age=0")),
    ).toBe(true);
    expect(h.jar.has("__Host-sos_auth_tx")).toBe(false);
  });

  it("records the login with the API (best effort) with both tokens", async () => {
    h.setApi(() => new Response(null, { status: 404 }));
    const response = await h.signIn("staff", clerk);
    expect(response.status).toBe(303);
    const call = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/login-event"));
    expect(call?.method).toBe("POST");
    expect(call?.headers.get("authorization")).toMatch(/^Bearer ey/);
    expect(call?.headers.get("x-service-token")).toMatch(/^ey/);
  });

  it("still signs in when the login-event call fails", async () => {
    h.setApi(() => {
      throw new TypeError("fetch failed");
    });
    const response = await h.signIn("staff", clerk);
    expect(response.headers.get("location")).toBe("https://office.school.example/");
    expect(h.jar.has("__Host-sos_session")).toBe(true);
  });

  it("rejects a state mismatch", async () => {
    const login = h.absorb(await handleLogin(h.request("/bff/auth/login"), h.runtime, "staff"));
    const back = h.idp.staff.authorize(login.headers.get("location") ?? "", clerk, {
      state: "forged-state",
    });
    const response = h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    expect(response.status).toBe(303);
    expect(response.headers.get("location")).toBe(
      "https://office.school.example/signed-out?error=signin_failed",
    );
    expect(h.jar.has("__Host-sos_session")).toBe(false);
  });

  it("rejects a nonce mismatch in the ID token", async () => {
    const login = h.absorb(await handleLogin(h.request("/bff/auth/login"), h.runtime, "staff"));
    const back = h.idp.staff.authorize(login.headers.get("location") ?? "", clerk, {
      nonce: "replayed-nonce",
    });
    const response = h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    expect(response.headers.get("location")).toContain("error=signin_failed");
    expect(h.jar.has("__Host-sos_session")).toBe(false);
  });

  it("rejects a PKCE verifier mismatch (code injected from another sign-in)", async () => {
    // Attacker starts their own sign-in and injects the resulting code into the victim's callback.
    const attacker = await createHarness();
    const attackerLogin = await handleLogin(
      attacker.request("/bff/auth/login"),
      attacker.runtime,
      "staff",
    );
    const victimLogin = h.absorb(
      await handleLogin(h.request("/bff/auth/login"), h.runtime, "staff"),
    );
    const victimState = locationOf(victimLogin).searchParams.get("state") ?? "";
    // Same IdP: register the attacker's code at the victim harness's IdP.
    const attackerAuthorize = new URL(attackerLogin.headers.get("location") ?? "");
    attackerAuthorize.searchParams.set(
      "nonce",
      locationOf(victimLogin).searchParams.get("nonce") ?? "",
    );
    const back = h.idp.staff.authorize(attackerAuthorize, clerk, { state: victimState });
    const response = h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    expect(response.headers.get("location")).toContain("error=signin_failed");
    expect(h.jar.has("__Host-sos_session")).toBe(false);
  });

  it("rejects a missing or tampered transaction cookie", async () => {
    const login = h.absorb(await handleLogin(h.request("/bff/auth/login"), h.runtime, "staff"));
    const back = h.idp.staff.authorize(login.headers.get("location") ?? "", clerk);
    const tx = h.jar.get("__Host-sos_auth_tx") ?? "";
    h.jar.set("__Host-sos_auth_tx", `${tx.slice(0, -4)}AAAA`);
    const tampered = await handleCallback(h.request(back.href), h.runtime, "staff");
    expect(tampered.headers.get("location")).toContain("error=signin_expired");

    h.jar.clear();
    const missing = await handleCallback(h.request(back.href), h.runtime, "staff");
    expect(missing.headers.get("location")).toContain("error=signin_expired");
  });

  it("refuses an operator sign-in without MFA", async () => {
    const response = await h.signIn("operator", { sub: "op-1", mfa: false });
    expect(response.headers.get("location")).toContain("error=mfa_required");
    expect(h.jar.has("__Host-sos_platform_session")).toBe(false);
  });

  it("signs an operator in with a separate cookie", async () => {
    const response = await h.signIn("operator", { sub: "op-1", mfa: true }, "/platform/schools");
    expect(response.headers.get("location")).toBe("https://office.school.example/platform/schools");
    expect(h.jar.has("__Host-sos_platform_session")).toBe(true);
    expect(h.jar.has("__Host-sos_session")).toBe(false);
  });

  it("drops an old locale prefix from the return address: no URL carries a locale (ADR-0036 note)", async () => {
    const operator = await h.signIn("operator", { sub: "op-1", mfa: true }, "/te/platform/schools");
    expect(operator.headers.get("location")).toBe("https://office.school.example/platform/schools");
    const staff = await h.signIn("staff", clerk, "/en/settings/users?page=2");
    expect(staff.headers.get("location")).toBe(
      "https://office.school.example/settings/users?page=2",
    );
  });

  it.each([
    ["https://evil.example/phish", "https://office.school.example/"],
    ["//evil.example", "https://office.school.example/"],
    ["/\\evil.example", "https://office.school.example/"],
    ["/platform", "https://office.school.example/"],
    ["/en/platform", "https://office.school.example/"],
    ["/en//evil.example", "https://office.school.example/evil.example"],
  ])("never redirects to %s after sign-in", async (next, expected) => {
    const response = await h.signIn("staff", clerk, next);
    expect(response.headers.get("location")).toBe(expected);
  });
});

describe("local http mode (loopback only)", () => {
  it("drops Secure and the __Host- prefix only for http://localhost", async () => {
    const local = await createHarness({
      APP_BASE_URL: "http://localhost:3000",
      OIDC_ISSUER: "http://localhost:8080/schoolos",
      PLATFORM_OIDC_ISSUER: "http://localhost:8080/platform",
    });
    const response = await local.signIn("staff", clerk);
    const session = response.headers.getSetCookie().find((c) => c.startsWith("sos_session="));
    expect(session).toBeDefined();
    expect(session).not.toContain("Secure");
    expect(session).toContain("HttpOnly");
  });
});

describe("GET /bff/auth/session", () => {
  it("returns session facts but never tokens", async () => {
    await h.signIn("staff", clerk);
    const response = await handleSessionInfo(h.request("/bff/auth/session"), h.runtime);
    expect(response.headers.get("cache-control")).toBe("no-store");
    const text = await response.text();
    const body = JSON.parse(text) as Record<string, unknown>;
    expect(body).toMatchObject({
      authenticated: true,
      kind: "staff",
      display_name: "Office Clerk",
      active_tenant_id: TENANT,
      idle_timeout_ms: 15 * 60_000,
    });
    expect(body.csrf_token).toMatch(/^[A-Za-z0-9_-]{43}$/);
    // No JWTs, no refresh tokens, no session id.
    expect(text).not.toMatch(/eyJ[A-Za-z0-9_-]+\./);
    expect(text).not.toMatch(/rt-[0-9a-f]{32}/);
    expect(text).not.toContain(h.jar.get("__Host-sos_session") ?? "-");
    expect(Object.keys(body).sort()).toEqual(
      [
        "absolute_expires_at",
        "active_tenant_id",
        "authenticated",
        "csrf_token",
        "display_name",
        "expires_in_ms",
        "idle_expires_at",
        "idle_timeout_ms",
        "kind",
        "mfa",
      ].sort(),
    );
  });

  it("says signed out without a session", async () => {
    const response = await handleSessionInfo(h.request("/bff/auth/session"), h.runtime);
    await expect(response.json()).resolves.toEqual({ authenticated: false, kind: "staff" });
  });

  it("stay-signed-in (POST) needs the CSRF token", async () => {
    await h.signIn("staff", clerk);
    const denied = await handleSessionInfo(
      h.request("/bff/auth/session", { method: "POST" }),
      h.runtime,
    );
    expect(denied.status).toBe(403);
    const ok = await handleSessionInfo(
      h.request("/bff/auth/session", {
        method: "POST",
        headers: { "x-csrf-token": await h.csrf() },
      }),
      h.runtime,
    );
    expect(ok.status).toBe(200);
  });
});

describe("POST /bff/auth/logout", () => {
  it("requires CSRF, revokes server-side and ends the IdP session without an ID token", async () => {
    await h.signIn("staff", clerk);
    const csrf = await h.csrf();
    const forged = await handleLogout(h.request("/bff/auth/logout", { method: "POST" }), h.runtime);
    expect(forged.status).toBe(403);
    await expect(forged.json()).resolves.toMatchObject({ code: "csrf_failed" });

    const wrong = await handleLogout(
      h.request("/bff/auth/logout", { method: "POST", headers: { "x-csrf-token": `${csrf}x` } }),
      h.runtime,
    );
    expect(wrong.status).toBe(403);

    const cookieValue = h.jar.get("__Host-sos_session");
    const response = h.absorb(
      await handleLogout(
        h.request("/bff/auth/logout", { method: "POST", headers: { "x-csrf-token": csrf } }),
        h.runtime,
      ),
    );
    expect(response.status).toBe(200);
    const body = (await response.json()) as { redirect_to: string };
    const endSession = new URL(body.redirect_to);
    expect(endSession.origin + endSession.pathname).toBe("https://idp.example/staff/endsession");
    expect(endSession.searchParams.get("client_id")).toBe("staff-client");
    expect(endSession.searchParams.get("post_logout_redirect_uri")).toBe(
      "https://office.school.example/signed-out",
    );
    expect(endSession.searchParams.has("id_token_hint")).toBe(false);
    expect(h.jar.has("__Host-sos_session")).toBe(false);
    expect(await h.runtime.store.load(cookieValue, { touch: false })).toBeNull();
  });

  it("rejects a cross-origin logout even with the token", async () => {
    await h.signIn("staff", clerk);
    const response = await handleLogout(
      h.request("/bff/auth/logout", {
        method: "POST",
        headers: { "x-csrf-token": await h.csrf(), origin: "https://evil.example" },
      }),
      h.runtime,
    );
    expect(response.status).toBe(403);
  });
});

describe("GET /bff/auth/step-up (SEC-005)", () => {
  it("re-authenticates with prompt=login and max_age=0 and keeps the session family", async () => {
    await h.signIn("staff", clerk);
    const before = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    const response = h.absorb(
      await handleStepUp(h.request("/bff/auth/step-up?next=/settings/users"), h.runtime, "staff"),
    );
    const url = locationOf(response);
    expect(url.searchParams.get("prompt")).toBe("login");
    expect(url.searchParams.get("max_age")).toBe("0");

    const back = h.idp.staff.authorize(url, clerk);
    const done = h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    expect(done.headers.get("location")).toBe("https://office.school.example/settings/users");
    const after = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    expect(after?.id).not.toBe(before?.id);
    expect(after?.familyId).toBe(before?.familyId);
    expect(after?.csrfToken).toBe(before?.csrfToken);
    expect(await h.runtime.store.get(before?.id ?? "")).toBeNull();
  });

  it("keeps the school's idle timeout across step-up (FR-IAM-003)", async () => {
    await h.signIn("staff", clerk);
    const before = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    await h.runtime.store.applySchoolIdleTimeout({ id: before?.id ?? "" }, TENANT, 30);
    const response = h.absorb(
      await handleStepUp(h.request("/bff/auth/step-up"), h.runtime, "staff"),
    );
    const back = h.idp.staff.authorize(locationOf(response), clerk);
    h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    const after = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    expect(after?.id).not.toBe(before?.id);
    expect(after?.idleTimeoutMs).toBe(30 * 60_000);
  });

  it("refuses a stale auth_time on step-up", async () => {
    await h.signIn("staff", clerk);
    const response = h.absorb(
      await handleStepUp(h.request("/bff/auth/step-up"), h.runtime, "staff"),
    );
    const back = h.idp.staff.authorize(locationOf(response), {
      ...clerk,
      authTime: Math.floor(Date.now() / 1000) - 3600,
    });
    const done = await handleCallback(h.request(back.href), h.runtime, "staff");
    expect(done.headers.get("location")).toContain("error=step_up_failed");
  });

  // FR-IAM-036: the API judges the access token, and refuses these again (428) however often the
  // user confirms, so the callback says so instead of sending them round the loop.
  it.each([
    ["no auth_time at all", { authTime: null }],
    ["auth_time only in the ID token", { noAccessAuthTime: true }],
    ["an auth_time in the future", { authTime: Math.floor(Date.now() / 1000) + 3600 }],
  ])("FR-IAM-036: a step-up with %s is not fresh", async (_case, claims) => {
    for (const kind of ["staff", "operator"] as const) {
      const person = clerk;
      await h.signIn(kind, person);
      const path = kind === "staff" ? "/bff/auth/step-up" : "/bff/auth/platform/step-up";
      const stepUp = h.absorb(await handleStepUp(h.request(path), h.runtime, kind));
      const back = h.idp[kind].authorize(locationOf(stepUp), {
        ...person,
        ...claims,
      });
      const done = await handleCallback(h.request(back.href), h.runtime, kind);
      expect(done.headers.get("location")).toContain("error=step_up_failed");
      expect(done.headers.getSetCookie().some((c) => c.includes("_session="))).toBe(false);
    }
  });

  it("FR-IAM-036: a step-up without two-step verification says to set it up", async () => {
    await h.signIn("staff", clerk);
    const stepUp = h.absorb(await handleStepUp(h.request("/bff/auth/step-up"), h.runtime, "staff"));
    const back = h.idp.staff.authorize(locationOf(stepUp), { ...clerk, mfa: false });
    const done = await handleCallback(h.request(back.href), h.runtime, "staff");
    expect(done.headers.get("location")).toContain("error=mfa_required");
  });

  it("FR-IAM-036: an ordinary sign-in without auth_time still works", async () => {
    const response = await h.signIn("staff", { ...clerk, authTime: null });
    expect(response.headers.get("location")).toBe("https://office.school.example/");
  });
});

describe("/bff/auth/sessions", () => {
  it("lists and revokes only the caller's own sessions", async () => {
    await h.signIn("staff", clerk);
    const firstCookie = h.jar.get("__Host-sos_session") ?? "";
    h.jar.clear();
    await h.signIn("staff", clerk);
    const csrf = await h.csrf();

    const list = await handleSessions(h.request("/bff/auth/sessions"), h.runtime);
    const { data } = (await list.json()) as { data: Array<{ id: string; current: boolean }> };
    expect(data).toHaveLength(2);
    expect(data.filter((s) => s.current)).toHaveLength(1);
    const other = data.find((s) => !s.current);

    const denied = await handleSessions(
      h.request(`/bff/auth/sessions?id=${other?.id}`, { method: "DELETE" }),
      h.runtime,
    );
    expect(denied.status).toBe(403);
    const revoked = await handleSessions(
      h.request(`/bff/auth/sessions?id=${other?.id}`, {
        method: "DELETE",
        headers: { "x-csrf-token": csrf },
      }),
      h.runtime,
    );
    expect(revoked.status).toBe(204);
    expect(await h.runtime.store.load(firstCookie, { touch: false })).toBeNull();

    const missing = await handleSessions(
      h.request("/bff/auth/sessions?id=AAAAAAAAAAAAAAAAAAAAAA", {
        method: "DELETE",
        headers: { "x-csrf-token": csrf },
      }),
      h.runtime,
    );
    expect(missing.status).toBe(404);
  });

  it("signs out everywhere: every session of the person, at the IdP too, CSRF required (audit 2026-10-05)", async () => {
    await h.signIn("staff", clerk);
    const firstCookie = h.jar.get("__Host-sos_session") ?? "";
    h.jar.clear();
    await h.signIn("staff", { sub: "staff-sub-2", name: "Another Clerk" });
    const otherPerson = h.jar.get("__Host-sos_session") ?? "";
    h.jar.clear();
    await h.signIn("staff", clerk);
    const current = h.jar.get("__Host-sos_session") ?? "";
    const csrf = await h.csrf();
    const revoke = vi.spyOn(h.runtime.oidc.staff, "revoke");

    const forged = await handleSessions(
      h.request("/bff/auth/sessions?all=1", { method: "DELETE" }),
      h.runtime,
    );
    expect(forged.status).toBe(403);
    expect(await h.runtime.store.load(firstCookie, { touch: false })).not.toBeNull();

    const response = h.absorb(
      await handleSessions(
        h.request("/bff/auth/sessions?all=1", {
          method: "DELETE",
          headers: { "x-csrf-token": csrf },
        }),
        h.runtime,
      ),
    );
    expect(response.status).toBe(200);
    const body = (await response.json()) as { redirect_to: string; revoked: number };
    expect(body.revoked).toBe(2);
    // Like "Sign out": the IdP session in this browser ends too.
    expect(new URL(body.redirect_to).pathname).toBe("/staff/endsession");
    expect(revoke).toHaveBeenCalledTimes(2);
    expect(await h.runtime.store.load(firstCookie, { touch: false })).toBeNull();
    expect(await h.runtime.store.load(current, { touch: false })).toBeNull();
    expect(h.jar.has("__Host-sos_session")).toBe(false);
    // Another person's session is untouched.
    expect(await h.runtime.store.load(otherPerson, { touch: false })).not.toBeNull();
  });

  it("keeps at most MAX_SESSIONS_PER_PERSON sessions: a new sign-in ends the least recently used", async () => {
    const cookies: string[] = [];
    for (let i = 0; i <= MAX_SESSIONS_PER_PERSON; i += 1) {
      h.jar.clear();
      await h.signIn("staff", clerk);
      cookies.push(h.jar.get("__Host-sos_session") ?? "");
    }
    const owner = await h.runtime.store.load(cookies.at(-1), { touch: false });
    expect(owner).not.toBeNull();
    expect(await h.runtime.store.listFor(owner!)).toHaveLength(MAX_SESSIONS_PER_PERSON);
    const live = await Promise.all(
      cookies.map(
        async (cookie) => (await h.runtime.store.load(cookie, { touch: false })) !== null,
      ),
    );
    // The new sign-in is kept; exactly one earlier session (the least recently used) ended.
    expect(live.at(-1)).toBe(true);
    expect(live.filter((alive) => !alive)).toHaveLength(1);
  });

  it("needs a session", async () => {
    const response = await handleSessions(h.request("/bff/auth/sessions"), h.runtime);
    expect(response.status).toBe(401);
    expect(response.headers.get("content-type")).toContain("application/problem+json");
  });
});

describe("POST /bff/auth/active-tenant", () => {
  it("switches the tenant after the API accepts it, and requires CSRF", async () => {
    await h.signIn("staff", clerk);
    const body = JSON.stringify({ tenant_id: TENANT });
    const denied = await handleActiveTenant(
      h.request("/bff/auth/active-tenant", { method: "POST", body }),
      h.runtime,
    );
    expect(denied.status).toBe(403);

    h.setApi(() => new Response(null, { status: 204 }));
    const response = await handleActiveTenant(
      h.request("/bff/auth/active-tenant", {
        method: "POST",
        body,
        headers: { "x-csrf-token": await h.csrf(), "content-type": "application/json" },
      }),
      h.runtime,
    );
    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toMatchObject({ active_tenant_id: TENANT });
    const call = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/active-tenant"));
    expect(call?.headers.get("x-active-tenant")).toBe(TENANT);
  });

  async function switchTo(tenantId: string, answer: () => Response) {
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/active-tenant") ? answer() : defaultApi(request),
    );
    return handleActiveTenant(
      h.request("/bff/auth/active-tenant", {
        method: "POST",
        body: JSON.stringify({ tenant_id: tenantId }),
        headers: { "x-csrf-token": await h.csrf(), "content-type": "application/json" },
      }),
      h.runtime,
    );
  }

  function meIn(tenantId: string, idleTimeoutMinutes: unknown): Response {
    return Response.json({
      tenant_id: tenantId,
      settings: {
        idle_timeout_minutes: idleTimeoutMinutes,
        date_format: "DD/MM/YYYY",
        languages: ["en"],
      },
    });
  }

  it("applies the new school's idle timeout from the API's answer (FR-IAM-003, FR-TEN-012)", async () => {
    await h.signIn("staff", clerk);
    const response = await switchTo(OTHER_TENANT, () => meIn(OTHER_TENANT, 30));
    expect(response.status).toBe(200);
    const info = (await response.json()) as { idle_timeout_ms: number; expires_in_ms: number };
    expect(info.idle_timeout_ms).toBe(30 * 60_000);
    expect(info.expires_in_ms).toBeLessThanOrEqual(30 * 60_000);
    expect(info.expires_in_ms).toBeGreaterThan(29 * 60_000);

    const back = await switchTo(TENANT, () => meIn(TENANT, 5));
    await expect(back.json()).resolves.toMatchObject({ idle_timeout_ms: 5 * 60_000 });
  });

  it("clamps an out-of-range value and falls back to 15 minutes when settings are missing", async () => {
    await h.signIn("staff", clerk);
    const long = await switchTo(OTHER_TENANT, () => meIn(OTHER_TENANT, 240));
    await expect(long.json()).resolves.toMatchObject({ idle_timeout_ms: 30 * 60_000 });
    // No settings in the answer: never keep the previous school's longer timeout.
    const bare = await switchTo(TENANT, () => new Response(null, { status: 204 }));
    await expect(bare.json()).resolves.toMatchObject({ idle_timeout_ms: 15 * 60_000 });
    // Settings for a different school than the one chosen are ignored.
    const mismatch = await switchTo(OTHER_TENANT, () => meIn(TENANT, 30));
    await expect(mismatch.json()).resolves.toMatchObject({ idle_timeout_ms: 15 * 60_000 });
  });

  it("XB-05 (FR-IAM-004): an API 401 ends the session and asks for sign-in, not 'can't open this school'", async () => {
    await h.signIn("staff", clerk);
    const before = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    const response = await switchTo(OTHER_TENANT, () =>
      Response.json({ status: 401, code: "unauthenticated" }, { status: 401 }),
    );
    expect(response.status).toBe(401);
    await expect(response.json()).resolves.toMatchObject({
      code: "unauthenticated",
      login_url: "/bff/auth/login",
    });
    expect(response.headers.get("set-cookie")).toContain("__Host-sos_session=;");
    expect(await h.runtime.store.get(before!.id)).toBeNull();
  });

  it("XB-05 (FR-IAM-004): token_expired is refreshed and retried once, then the school is set", async () => {
    await h.signIn("staff", clerk);
    let first = true;
    const tokenCallsBefore = h.idp.staff.tokenRequests.length;
    const response = await switchTo(OTHER_TENANT, () => {
      if (first) {
        first = false;
        return Response.json({ status: 401, code: "token_expired" }, { status: 401 });
      }
      return new Response(null, { status: 204 });
    });
    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toMatchObject({ active_tenant_id: OTHER_TENANT });
    expect(h.idp.staff.tokenRequests.length - tokenCallsBefore).toBe(1);
  });

  it("refuses a school the API says the user cannot open", async () => {
    await h.signIn("staff", clerk);
    h.setApi(() => new Response(null, { status: 403 }));
    const response = await handleActiveTenant(
      h.request("/bff/auth/active-tenant", {
        method: "POST",
        body: JSON.stringify({ tenant_id: OTHER_TENANT }),
        headers: { "x-csrf-token": await h.csrf() },
      }),
      h.runtime,
    );
    expect(response.status).toBe(403);
    const session = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    // Still the school chosen at sign-in.
    expect(session?.activeTenantId).toBe(TENANT);
  });

  it.each([
    [404, 403],
    [409, 403],
    [422, 403],
    [429, 429],
    [501, 503],
    [503, 503],
  ])(
    "stores the school only on a 2xx: an API %i keeps the school chosen before (audit W3 hardening)",
    async (status, expected) => {
      await h.signIn("staff", clerk);
      const response = await switchTo(OTHER_TENANT, () => new Response(null, { status }));
      expect(response.status).toBe(expected);
      expect(response.headers.get("content-type")).toContain("application/problem+json");
      const session = await h.runtime.store.load(h.jar.get("__Host-sos_session"), {
        touch: false,
      });
      expect(session?.activeTenantId).toBe(TENANT);
    },
  );

  it("validates the tenant id", async () => {
    await h.signIn("staff", clerk);
    const response = await handleActiveTenant(
      h.request("/bff/auth/active-tenant", {
        method: "POST",
        body: JSON.stringify({ tenant_id: "../../etc" }),
        headers: { "x-csrf-token": await h.csrf() },
      }),
      h.runtime,
    );
    expect(response.status).toBe(422);
  });
});

describe("staff sign-in: invitations and school choice (ADR-0019, FR-IAM-013)", () => {
  const json = (body: unknown, status = 200) =>
    new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  const school = (tenant_id: string, status = "active") => ({
    tenant_id,
    name: "Synthetic School",
    code: tenant_id.slice(-4),
    status,
  });
  const paths = () => h.apiCalls.map((request) => new URL(request.url).pathname);
  const activeTenant = async () =>
    (await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false }))?.activeTenantId;

  it("accepts invitations first, then lists schools; one school becomes active and the login is audited there", async () => {
    const response = await h.signIn("staff", clerk, "/settings/users");
    expect(response.headers.get("location")).toBe("https://office.school.example/settings/users");
    expect(paths()).toEqual([
      "/api/v1/me/accept-invitations",
      "/api/v1/me/schools",
      "/api/v1/me/login-event",
    ]);
    const login = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/login-event"));
    expect(login?.headers.get("x-active-tenant")).toBe(TENANT);
    expect(login?.headers.get("x-service-token")).toMatch(/^ey/);
    const accept = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/accept-invitations"));
    expect(accept?.method).toBe("POST");
    expect(accept?.headers.has("x-active-tenant")).toBe(false);
    expect(await activeTenant()).toBe(TENANT);
  });

  it("MFA required at invitation acceptance: no session, the MFA message page", async () => {
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/accept-invitations")
        ? json({ code: "mfa_required", status: 403 }, 403)
        : defaultApi(request),
    );
    const response = await h.signIn("staff", clerk);
    expect(response.headers.get("location")).toBe(
      "https://office.school.example/signed-out?error=mfa_required",
    );
    expect(h.jar.has("__Host-sos_session")).toBe(false);
    expect(paths()).not.toContain("/api/v1/me/login-event");
  });

  it("several schools: go to the picker; the login is audited once the school is chosen", async () => {
    // Telugu switched on explicitly (ADR-0036): the language stays in the NEXT_LOCALE cookie,
    // so even an old /te return address leads to prefix-less pages.
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/schools")
        ? json({ data: [school(TENANT), school(OTHER_TENANT, "suspended")] })
        : defaultApi(request),
    );
    const response = await h.signIn("staff", clerk, "/te/audit");
    expect(response.headers.get("location")).toBe(
      "https://office.school.example/choose-school?next=%2Faudit",
    );
    expect(paths()).not.toContain("/api/v1/me/login-event");
    expect(await activeTenant()).toBeNull();

    const choose = async (tenant: string) =>
      handleActiveTenant(
        h.request("/bff/auth/active-tenant", {
          method: "POST",
          body: JSON.stringify({ tenant_id: tenant }),
          headers: { "x-csrf-token": await h.csrf(), "content-type": "application/json" },
        }),
        h.runtime,
      );
    expect((await choose(TENANT)).status).toBe(200);
    const logins = () => h.apiCalls.filter((r) => r.url.endsWith("/api/v1/me/login-event"));
    expect(logins()).toHaveLength(1);
    expect(logins()[0]?.headers.get("x-active-tenant")).toBe(TENANT);

    // Switching school later is not a new login.
    expect((await choose(TENANT)).status).toBe(200);
    expect(logins()).toHaveLength(1);
  });

  it("no school at all: the 'no access yet' page, prefix-less (language from the cookie)", async () => {
    // Telugu switched on explicitly (ADR-0036).
    vi.stubEnv("SOS_TELUGU_ENABLED", "true");
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/schools") ? json({ data: [] }) : defaultApi(request),
    );
    const response = await h.signIn("staff", clerk, "/te/settings/structure");
    expect(response.headers.get("location")).toBe("https://office.school.example/no-access");
    expect(h.jar.has("__Host-sos_session")).toBe(true);
  });

  it("with Telugu switched off, a /te return path lands on the prefix-less pages (ADR-0036)", async () => {
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/schools") ? json({ data: [] }) : defaultApi(request),
    );
    const response = await h.signIn("staff", clerk, "/te/settings/structure");
    expect(response.headers.get("location")).toBe("https://office.school.example/no-access");
  });

  it("one suspended school: the picker explains it; the denial is audited", async () => {
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/schools")
        ? json({ data: [school(TENANT, "suspended")] })
        : defaultApi(request),
    );
    const response = await h.signIn("staff", clerk);
    expect(response.headers.get("location")).toBe(
      "https://office.school.example/choose-school?next=%2F",
    );
    const login = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/login-event"));
    expect(login?.headers.get("x-active-tenant")).toBe(TENANT);
    expect(await activeTenant()).toBeNull();
  });

  it("FR-IAM-001 WS-01: someone else signing in at the step-up prompt is a new sign-in (invitations, school, login audited)", async () => {
    await h.signIn("staff", clerk);
    const before = h.apiCalls.length;
    const stepUp = h.absorb(
      await handleStepUp(h.request("/bff/auth/step-up?next=/settings/users"), h.runtime, "staff"),
    );
    const other = { sub: "staff-sub-2", name: "Another Clerk" };
    const back = h.idp.staff.authorize(stepUp.headers.get("location") ?? "", other);
    const done = h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    // Not the first person's return address.
    expect(done.headers.get("location")).toBe("https://office.school.example/");
    const after = h.apiCalls.slice(before).map((request) => new URL(request.url).pathname);
    expect(after).toEqual([
      "/api/v1/me/accept-invitations",
      "/api/v1/me/schools",
      "/api/v1/me/login-event",
    ]);
    const session = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    expect(session?.subject).toBe(other.sub);
    expect(session?.activeTenantId).toBe(TENANT);
  });

  it("FR-IAM-002 WS-01: someone else without MFA at the step-up prompt gets no session", async () => {
    await h.signIn("staff", clerk);
    h.setApi((request) =>
      request.url.endsWith("/api/v1/me/accept-invitations")
        ? json({ code: "mfa_required", status: 403 }, 403)
        : defaultApi(request),
    );
    const stepUp = h.absorb(await handleStepUp(h.request("/bff/auth/step-up"), h.runtime, "staff"));
    const other = { sub: "staff-sub-2", name: "Another Clerk" };
    const back = h.idp.staff.authorize(stepUp.headers.get("location") ?? "", other);
    const done = h.absorb(await handleCallback(h.request(back.href), h.runtime, "staff"));
    expect(done.headers.get("location")).toContain("error=mfa_required");
    const session = await h.runtime.store.load(h.jar.get("__Host-sos_session"), { touch: false });
    expect(session).toBeNull();
  });

  it("step-up does not repeat invitations or the login event", async () => {
    await h.signIn("staff", clerk);
    const before = h.apiCalls.length;
    const stepUp = h.absorb(
      await handleStepUp(h.request("/bff/auth/step-up?next=/settings/users"), h.runtime, "staff"),
    );
    const back = h.idp.staff.authorize(stepUp.headers.get("location") ?? "", clerk);
    await handleCallback(h.request(back.href), h.runtime, "staff");
    expect(h.apiCalls.length).toBe(before);
  });
});
