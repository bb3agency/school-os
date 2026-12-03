// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHarness, defaultApi, type Harness } from "@/test/bff-harness";
import {
  handleActiveTenant,
  handleLogin,
  handleLogout,
  handleSessionInfo,
  handleSessions,
  handleStepUpPage,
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

const locationOf = (response: Response) => response.headers.get("location");

describe("GET /bff/auth/login (FR-IAM-001, FR-ACC-032)", () => {
  it.each([
    ["staff", "/bff/auth/login?next=/settings/users", "/sign-in?next=%2Fsettings%2Fusers"],
    ["staff", "/bff/auth/login", "/sign-in"],
    [
      "operator",
      "/bff/auth/platform/login?next=/platform/schools",
      "/platform/sign-in?next=%2Fplatform%2Fschools",
    ],
    ["operator", "/bff/auth/platform/login?next=/platform", "/platform/sign-in"],
  ] as const)("%s: %s leads to our own sign-in page %s", async (kind, path, expected) => {
    const response = await handleLogin(h.request(path), h.runtime, kind);
    expect(response.status).toBe(303);
    expect(locationOf(response)).toBe(`https://office.school.example${expected}`);
    expect(response.headers.getSetCookie()).toEqual([]);
  });

  it.each([
    "https://evil.example/phish",
    "//evil.example",
    "/\\evil.example",
    "/platform",
    "/en/platform",
    "/sign-in?next=/students",
    "/signed-out",
  ])("never sends a signed-in person to %s", async (next) => {
    await h.signIn("staff", clerk);
    const response = await handleLogin(
      h.request(`/bff/auth/login?next=${encodeURIComponent(next)}`),
      h.runtime,
      "staff",
    );
    expect(locationOf(response)).toBe("https://office.school.example/");
  });

  it("returns 404 for the platform login on a dedicated host", async () => {
    const dedicated = await createHarness({ SOS_DEPLOYMENT_MODE: "dedicated" });
    const request = dedicated.request("/bff/auth/platform/login");
    expect((await handleLogin(request, dedicated.runtime, "operator")).status).toBe(404);
  });
});

describe("GET /bff/auth/step-up: the whole page, for a page without the dialog (FR-ACC-036)", () => {
  it("leads to the confirm page when signed in, and to sign-in otherwise", async () => {
    const ask = () =>
      handleStepUpPage(h.request("/bff/auth/step-up?next=/students"), h.runtime, "staff");
    expect(locationOf(await ask())).toBe("https://office.school.example/sign-in?next=%2Fstudents");
    await h.signIn("staff", clerk);
    expect(locationOf(await ask())).toBe(
      "https://office.school.example/sign-in/confirm?next=%2Fstudents",
    );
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
    expect(text).not.toMatch(/eyJ-access-/);
    expect(text).not.toMatch(/rt-[0-9a-f]+/);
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
        "person",
      ].sort(),
    );
  });

  it("FR-ACC-048: says which person it is by a key that names nobody", async () => {
    const personNow = async () => {
      const response = await handleSessionInfo(h.request("/bff/auth/session"), h.runtime);
      return ((await response.json()) as { person: string }).person;
    };
    await h.signIn("staff", clerk);
    const first = await personNow();
    expect(first).toMatch(/^[0-9a-f]{32}$/);
    expect(first).not.toContain(clerk.sub);
    await h.signIn("staff", clerk);
    expect(await personNow()).toBe(first);
    // The same name on the screen, another person.
    await h.signIn("staff", { ...clerk, sub: `${clerk.sub}-2` });
    expect(await personNow()).not.toBe(first);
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
  it("NFR-PRD-007: requires CSRF, ends the session here and its tokens at the API", async () => {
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
    expect(body.redirect_to).toBe("/signed-out");
    expect(h.auth.revoked).toHaveLength(1);
    expect(h.jar.has("__Host-sos_session")).toBe(false);
    expect(await h.runtime.store.load(cookieValue, { touch: false })).toBeNull();
  });

  it("FR-ACC-047: another site's form can't sign anybody out: its post has no cookie, and clears none", async () => {
    await h.signIn("staff", clerk);
    for (const headers of [
      { origin: "https://evil.example", "sec-fetch-site": "cross-site" },
      { origin: "null" },
      { origin: h.base, "sec-fetch-site": "same-site" },
      {},
    ]) {
      const response = h.absorb(
        await handleLogout(
          h.request("/bff/auth/logout?kind=staff", { method: "POST", headers, cookies: false }),
          h.runtime,
        ),
      );
      expect(response.status).toBe(403);
      expect(response.headers.getSetCookie()).toEqual([]);
    }
    expect(h.jar.has("__Host-sos_session")).toBe(true);
    // Our own page, whose session has ended meanwhile, still leaves tidily.
    const own = h.request("/bff/auth/logout?kind=staff", {
      method: "POST",
      headers: { origin: h.base, "sec-fetch-site": "same-origin" },
      cookies: false,
    });
    expect((await handleLogout(own, h.runtime)).status).toBe(200);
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

  it("signs out everywhere: every session of the person, at the API too, CSRF required (audit 2026-10-05)", async () => {
    await h.signIn("staff", clerk);
    const firstCookie = h.jar.get("__Host-sos_session") ?? "";
    h.jar.clear();
    await h.signIn("staff", { sub: "staff-sub-2", name: "Another Clerk" });
    const otherPerson = h.jar.get("__Host-sos_session") ?? "";
    h.jar.clear();
    await h.signIn("staff", clerk);
    const current = h.jar.get("__Host-sos_session") ?? "";
    const csrf = await h.csrf();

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
    expect(body.redirect_to).toBe("/signed-out");
    // One call ends them all at the API, also those this web server does not know.
    const call = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/sign-out-everywhere"));
    expect(call?.headers.get("authorization")).toMatch(/^Bearer ey/);
    expect(h.auth.revoked).toEqual([]);
    expect(await h.runtime.store.load(firstCookie, { touch: false })).toBeNull();
    expect(await h.runtime.store.load(current, { touch: false })).toBeNull();
    expect(h.jar.has("__Host-sos_session")).toBe(false);
    // Another person's session is untouched.
    expect(await h.runtime.store.load(otherPerson, { touch: false })).not.toBeNull();
  });

  it("still ends each known session when the API cannot end them all (FR-ACC-042)", async () => {
    await h.signIn("staff", clerk);
    h.jar.clear();
    await h.signIn("staff", clerk);
    const csrf = await h.csrf();
    h.setApi(() => new Response(null, { status: 503 }));
    const response = await handleSessions(
      h.request("/bff/auth/sessions?all=1", {
        method: "DELETE",
        headers: { "x-csrf-token": csrf },
      }),
      h.runtime,
    );
    await expect(response.json()).resolves.toMatchObject({ revoked: 2 });
    expect(h.auth.revoked).toHaveLength(2);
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

  it("FR-ACC-048: a tab still showing the other school can't write into this one", async () => {
    await h.signIn("staff", clerk);
    const before = await h.csrf();
    const same = await switchTo(TENANT, () => meIn(TENANT, 15));
    expect(same.status).toBe(200);
    expect(await h.csrf()).toBe(before);
    const other = "0192f3a4-0000-7000-8000-0000000000aa";
    expect((await switchTo(other, () => meIn(other, 15))).status).toBe(200);
    expect(await h.csrf()).not.toBe(before);
  });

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
    const tokenCallsBefore = h.auth.refreshes();
    const response = await switchTo(OTHER_TENANT, () => {
      if (first) {
        first = false;
        return Response.json({ status: 401, code: "token_expired" }, { status: 401 });
      }
      return new Response(null, { status: 204 });
    });
    expect(response.status).toBe(200);
    await expect(response.json()).resolves.toMatchObject({ active_tenant_id: OTHER_TENANT });
    expect(h.auth.refreshes() - tokenCallsBefore).toBe(1);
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
      "https://office.school.example/sign-in?error=mfa_required",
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
});
