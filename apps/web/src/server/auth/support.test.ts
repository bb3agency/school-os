// @vitest-environment node
import { createHash } from "node:crypto";
import { beforeEach, describe, expect, it } from "vitest";
import { proxyToApi } from "@/server/bff/proxy";
import { createHarness, defaultApi, type Harness } from "@/test/bff-harness";
import { handleLogin, handleLogout, handleSessionInfo, handleSessions } from "./handlers";
import { handleSupportRedeem, handleSupportStart, handleSupportStepUp } from "./support";

/**
 * Break-glass on the school's host (ADR-0080 decision 11; FR-ACC-086..091; SEC-021): the secret of
 * this browser, the hand-over in one POST, and the API's support session before any school page.
 * Synthetic IDs only.
 */

const REQUEST = "0192f3a4-0000-7000-8000-00000000bb01";
const TENANT = "0192f3a4-0000-7000-8000-000000000001";
const OTHER = "0192f3a4-0000-7000-8000-00000000bb02";
const COOKIE = "__Host-sos_support_start";
const SESSION = "__Host-sos_support_session";
let h: Harness;

beforeEach(async () => {
  h = await createHarness();
});

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

/** Default API plus a scripted answer for the support-session call. */
function apiWithSupport(status: number) {
  h.setApi((request) =>
    new URL(request.url).pathname === "/api/v1/breakglass/support-session"
      ? json(status === 200 ? { grant_id: OTHER } : { code: "refused", status }, status)
      : defaultApi(request),
  );
}

async function start(query = `request=${REQUEST}&tenant=${TENANT}`): Promise<URL> {
  const response = h.absorb(
    await handleSupportStart(h.request(`/bff/auth/support/start?${query}`), h.runtime),
  );
  expect(response.status).toBe(303);
  return new URL(response.headers.get("location") ?? "about:blank");
}

async function redeem(assertion: string, headers: Record<string, string> = {}) {
  const response = h.absorb(
    await handleSupportRedeem(
      h.post("/bff/auth/support/redeem", { assertion }, headers),
      h.runtime,
    ),
  );
  return { status: response.status, body: (await response.json()) as Record<string, string> };
}

/** The whole way: start, the console signs for the challenge, redeem. */
async function open(grant: { request?: string; tenant?: string } = {}) {
  const url = await start();
  const assertion = h.auth.addHandover({
    challenge: url.searchParams.get("challenge") ?? "",
    request_id: grant.request ?? REQUEST,
    tenant_id: grant.tenant ?? TENANT,
  });
  return { assertion, ...(await redeem(assertion)) };
}

const loadSession = () => h.runtime.store.load(h.jar.get(SESSION), { touch: false });

describe("GET /bff/auth/support/start", () => {
  it("keeps a secret in a sealed cookie and sends only its SHA-256 to the console", async () => {
    const url = await start(`request=${REQUEST.toUpperCase()}&tenant=${TENANT}&next=/students`);
    expect(url.origin + url.pathname).toBe(
      "https://office.school.example/platform/break-glass/open",
    );
    expect(url.searchParams.get("request")).toBe(REQUEST);
    const step = h.runtime.steps.openSupport(h.jar.get(COOKIE));
    expect(step).toMatchObject({ requestId: REQUEST, tenantId: TENANT, next: "/students" });
    expect(step?.verifier).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(url.searchParams.get("challenge")).toBe(
      createHash("sha256")
        .update(step?.verifier ?? "")
        .digest("base64url"),
    );
    expect(url.href).not.toContain(step?.verifier);
    expect(h.jar.get(COOKIE)).not.toContain(REQUEST);
  });

  it("goes to the control plane from a school's own server, and is off without its address", async () => {
    const dedicated = { SOS_DEPLOYMENT_MODE: "dedicated" };
    h = await createHarness({
      ...dedicated,
      SOS_CONTROL_PLANE_URL: "https://app.schoolos.example",
    });
    expect((await start()).origin).toBe("https://app.schoolos.example");
    h = await createHarness(dedicated);
    const off = await handleSupportStart(
      h.request(`/bff/auth/support/start?request=${REQUEST}&tenant=${TENANT}`),
      h.runtime,
    );
    expect(off.status).toBe(404);
    expect((await redeem("x")).status).toBe(404);
  });

  it.each(["", "request=nope&tenant=x", `request=${REQUEST}`])(
    "without both ids goes to the list of requests (%s)",
    async (query) => {
      expect((await start(query)).pathname).toBe("/platform/break-glass");
      expect(h.jar.has(COOKIE)).toBe(false);
    },
  );
});

describe("POST /bff/auth/support/redeem", () => {
  it("starts the support session, pinned to the grant's school, and spends the secret", async () => {
    apiWithSupport(200);
    const done = await open();
    expect([done.status, done.body.next]).toEqual([200, "/"]);
    const session = await loadSession();
    expect(session).toMatchObject({
      kind: "support",
      activeTenantId: TENANT,
      supportRequestId: REQUEST,
      displayName: "SchoolOS support",
    });
    expect(h.jar.has(COOKIE)).toBe(false);
    const paths = h.apiCalls.map((call) => new URL(call.url).pathname);
    expect(paths).toEqual(["/api/v1/breakglass/support-session", "/api/v1/me/login-event"]);
    expect(await h.apiCalls[0]?.json()).toEqual({ platform_request_id: REQUEST });
    expect(h.apiCalls[0]?.headers.get("x-active-tenant")).toBe(TENANT);
    expect(JSON.stringify(done.body)).not.toContain("eyJ-access");
    // The same hand-over again, even with the cookie put back: the API spent it.
    await start();
    expect((await redeem(done.assertion)).body.code).toBe("support_handover_invalid");
  });

  it("refuses a hand-over copied into another browser", async () => {
    apiWithSupport(200);
    const url = await start();
    const assertion = h.auth.addHandover({
      challenge: url.searchParams.get("challenge") ?? "",
      request_id: REQUEST,
      tenant_id: TENANT,
    });
    h.jar.clear();
    const noSecret = await redeem(assertion);
    expect([noSecret.status, noSecret.body.code]).toEqual([403, "signin_expired"]);
    expect(h.auth.calls).toHaveLength(0);
    await start(); // the thief's own secret
    const wrong = await redeem(assertion);
    expect(wrong.body.code).toBe("support_handover_invalid");
    expect(wrong.body.next).toBe("/signed-out?kind=support&error=support_handover_invalid");
    expect(h.jar.has(SESSION)).toBe(false);
  });

  it("refuses another grant than the one this browser asked for", async () => {
    apiWithSupport(200);
    for (const grant of [{ request: OTHER }, { tenant: OTHER }]) {
      const done = await open(grant);
      expect([done.status, done.body.code]).toEqual([403, "support_not_allowed"]);
      expect(h.jar.has(SESSION)).toBe(false);
    }
    expect(h.apiCalls).toHaveLength(0);
    expect(h.auth.revoked).toHaveLength(2);
  });

  it.each([
    [403, "support_not_allowed"],
    [404, "support_not_allowed"],
    [409, "support_ended"],
    [428, "step_up_failed"],
    [500, "signin_unavailable"],
  ])("ends the session when the API refuses the grant (%s)", async (status, code) => {
    apiWithSupport(status);
    const done = await open();
    expect(done.body.code).toBe(code);
    expect(h.jar.has(SESSION)).toBe(false);
    expect(h.auth.revoked).toHaveLength(1);
  });

  it("says so when the school's server has no support keys", async () => {
    await start();
    h.auth.script("support/redeem", () => h.auth.problem(404, "not_found"));
    expect((await redeem("x")).body.code).toBe("support_off");
  });

  it("only from our own page", async () => {
    await start();
    for (const headers of [
      { origin: "https://evil.example" },
      { "sec-fetch-site": "cross-site" },
    ]) {
      expect((await redeem("x", headers)).status).toBe(403);
    }
    expect(h.auth.calls).toHaveLength(0);
  });

  it("counts wrong hand-overs against the address", async () => {
    let last = { status: 0, body: {} as Record<string, string> };
    for (let i = 0; i < 12 && last.status !== 429; i += 1) {
      await start();
      last = await redeem("wrong");
    }
    expect([last.status, last.body.code]).toEqual([429, "too_many_attempts"]);
    expect(last.body.next).toMatch(/error=too_many_attempts&retry=\d+$/);
  });
});

describe("a support session", () => {
  it("confirms it's you with a new hand-over for the same grant, which replaces it", async () => {
    apiWithSupport(200);
    await open();
    const before = await loadSession();
    const response = h.absorb(
      await handleSupportStepUp(h.request("/bff/auth/support/step-up?next=/students"), h.runtime),
    );
    const url = new URL(response.headers.get("location") ?? "about:blank");
    expect([url.pathname, url.searchParams.get("request")]).toEqual([
      "/platform/break-glass/open",
      REQUEST,
    ]);
    const done = await redeem(
      h.auth.addHandover({
        challenge: url.searchParams.get("challenge") ?? "",
        request_id: REQUEST,
        tenant_id: TENANT,
      }),
    );
    expect(done.body.next).toBe("/students");
    const after = await loadSession();
    expect(after?.id).not.toBe(before?.id);
    expect(await h.runtime.store.get(before?.id ?? "")).toBeNull();
  });

  it("without a session a step-up says that support access ended", async () => {
    const response = await handleSupportStepUp(h.request("/bff/auth/support/step-up"), h.runtime);
    expect(response.headers.get("location")).toContain("/signed-out?kind=support");
  });

  it("a 428 points at its own step-up route, never at a password", async () => {
    apiWithSupport(200);
    await open();
    h.setApi(() => json({ code: "step_up_required" }, 428));
    const response = await proxyToApi(h.request("/bff/api/v1/me"), h.runtime);
    expect(response.status).toBe(428);
    const body = (await response.json()) as { step_up_url: string };
    expect(body.step_up_url.startsWith("/bff/auth/support/step-up?next=")).toBe(true);
  });

  it("serves the school console and signs out at the API", async () => {
    apiWithSupport(200);
    await open();
    const info = await handleSessionInfo(h.request("/bff/auth/session?kind=staff"), h.runtime);
    expect(((await info.json()) as { kind: string }).kind).toBe("support");
    const csrf = await h.csrf("staff");
    const out = h.absorb(
      await handleLogout(
        h.post("/bff/auth/logout?kind=staff", {}, { "x-csrf-token": csrf }),
        h.runtime,
      ),
    );
    expect(await out.json()).toEqual({ redirect_to: "/signed-out?kind=support" });
    expect(h.auth.revoked).toHaveLength(1);
    const login = await handleLogin(h.request("/bff/auth/login"), h.runtime, "support");
    expect(login.status).toBe(404);
  });
});

describe("FR-DDA-556: a browser with a staff session and a support session (SEC-004, ADR-0023)", () => {
  const clerk = { sub: "staff-sub-1", name: "Office Clerk", mfa: true };

  async function both() {
    apiWithSupport(200);
    await h.signIn("staff", clerk);
    await open();
    expect(await who()).toMatchObject({ authenticated: true, kind: "staff" });
    return { staff: h.jar.get("__Host-sos_session") ?? "", support: h.jar.get(SESSION) ?? "" };
  }

  const who = async () =>
    (await (
      await handleSessionInfo(h.request("/bff/auth/session?kind=staff"), h.runtime)
    ).json()) as { authenticated: boolean; kind: string };

  async function nothingIsLeft(cookies: { staff: string; support: string }) {
    expect(await who()).toMatchObject({ authenticated: false });
    expect((await proxyToApi(h.request("/bff/api/v1/me"), h.runtime)).status).toBe(401);
    expect(h.jar.has("__Host-sos_session")).toBe(false);
    expect(h.jar.has(SESSION)).toBe(false);
    expect(await h.runtime.store.load(cookies.staff, { touch: false })).toBeNull();
    expect(await h.runtime.store.load(cookies.support, { touch: false })).toBeNull();
  }

  it("'Lock now' ends both: the console does not stay open as the support session", async () => {
    const cookies = await both();
    const csrf = await h.csrf("staff");
    const out = h.absorb(
      await handleLogout(
        h.post("/bff/auth/logout?kind=staff", {}, { "x-csrf-token": csrf }),
        h.runtime,
      ),
    );
    expect(await out.json()).toEqual({ redirect_to: "/signed-out" });
    await nothingIsLeft(cookies);
    // Both sign-ins end at the API too, not only the cookies.
    expect(h.auth.revoked).toHaveLength(2);
  });

  it.each(["all=1", "current"])(
    "so does ending the staff session from the list (%s)",
    async (how) => {
      const cookies = await both();
      const csrf = await h.csrf("staff");
      let query = how;
      if (how === "current") {
        const list = (await (
          await handleSessions(h.request("/bff/auth/sessions?kind=staff"), h.runtime)
        ).json()) as { data: { id: string; current: boolean }[] };
        query = `id=${list.data.find((session) => session.current)?.id ?? ""}`;
      }
      const out = h.absorb(
        await handleSessions(
          h.request(`/bff/auth/sessions?kind=staff&${query}`, {
            method: "DELETE",
            headers: { "x-csrf-token": csrf },
          }),
          h.runtime,
        ),
      );
      expect(out.status).toBeLessThan(300);
      await nothingIsLeft(cookies);
    },
  );

  it("a forged sign-out ends neither", async () => {
    const cookies = await both();
    const forged = await handleLogout(
      h.post("/bff/auth/logout?kind=staff", {}, { "x-csrf-token": "x" }),
      h.runtime,
    );
    expect(forged.status).toBe(403);
    expect(forged.headers.getSetCookie()).toEqual([]);
    expect(await h.runtime.store.load(cookies.support, { touch: false })).not.toBeNull();
  });
});
