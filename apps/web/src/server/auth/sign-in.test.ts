// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHarness, type Harness } from "@/test/bff-harness";
import { TEST_CODE, TEST_PASSWORD, type FakePerson } from "@/test/fake-auth";
import {
  handleFirstPassword,
  handleForgotPassword,
  handleLinkInspect,
  handleLinkRedeem,
  handleMfa,
  handleMfaSetup,
  handleMfaSetupConfirm,
  handleSignIn,
  handleStepUp,
} from "./sign-in";

/**
 * Signing in with SchoolOS's own accounts (ADR-0080; FR-ACC-030..038, SEC-004, SEC-005, SEC-056).
 * Synthetic people only.
 */

const clerk: FakePerson = { sub: "lakshmi.sample", name: "Office Clerk", mfa: true };
const SESSION = "__Host-sos_session";
const STEP = "__Host-sos_sign_in";
const LINK = "__Host-sos_link";
const APP = "https://office.school.example";
let h: Harness;

beforeEach(async () => {
  h = await createHarness();
});

afterEach(() => {
  vi.unstubAllEnvs();
});

type Handler = typeof handleSignIn;

async function send(handler: Handler, path: string, payload: object, headers = {}) {
  const response = h.absorb(
    await handler(h.post(`/bff/auth/${path}`, payload, headers), h.runtime),
  );
  return { response, body: (await response.clone().json()) as Record<string, unknown> };
}

function signIn(person: FakePerson, extra: object = {}, realm: "staff" | "operator" = "staff") {
  const identifier = h.auth.addPerson(realm, person);
  return send(handleSignIn, "sign-in", { realm, identifier, password: TEST_PASSWORD, ...extra });
}

const session = () => h.runtime.store.load(h.jar.get(SESSION), { touch: false });

describe("POST /bff/auth/sign-in (FR-ACC-030)", () => {
  it("FR-ACC-030: gives the browser the next page and an opaque __Host- cookie, never a token", async () => {
    const { response, body } = await signIn(clerk, { next: "/settings/users" });
    expect(response.status).toBe(200);
    expect(body).toEqual({ next: "/settings/users" });
    expect(response.headers.get("cache-control")).toBe("no-store");
    const cookie = response.headers.getSetCookie().find((c) => c.startsWith(`${SESSION}=`));
    expect(cookie).toMatch(
      /^__Host-sos_session=[A-Za-z0-9_-]{43}; Path=\/; HttpOnly; SameSite=Lax; Secure$/,
    );
    const everything = `${await response.text()}${response.headers.getSetCookie().join()}`;
    expect(everything).not.toMatch(/eyJ-access|rt-[0-9a-f]/);
    expect(JSON.stringify(h.kv.dump())).not.toMatch(/eyJ-access|rt-[0-9a-f]/);
    expect((await session())?.displayName).toBe("Office Clerk");
  });

  it("FR-ACC-030: asks the API with a service token and the address our own proxy vouches for", async () => {
    h.auth.addPerson("staff", clerk);
    await send(
      handleSignIn,
      "sign-in",
      { realm: "staff", identifier: `  ${clerk.sub} `, password: TEST_PASSWORD },
      { "x-forwarded-for": "6.6.6.6, 198.51.100.7" },
    );
    const call = h.auth.calls[0];
    expect(call?.headers.get("x-service-token")).toMatch(/^ey/);
    expect(call?.headers.get("x-forwarded-for")).toBe("198.51.100.7");
    expect(call?.headers.has("authorization")).toBe(false);
    expect(call?.headers.has("cookie")).toBe(false);
    await expect(call?.json()).resolves.toEqual({
      realm: "staff",
      identifier: clerk.sub,
      password: TEST_PASSWORD,
    });
  });

  it("FR-ACC-030: one answer for a wrong name, a wrong password and an empty field", async () => {
    h.auth.addPerson("staff", clerk);
    const answers = [];
    for (const [identifier, password] of [
      ["nobody.sample", TEST_PASSWORD],
      [clerk.sub, "wrong"],
      ["", ""],
      ["x".repeat(400), TEST_PASSWORD],
    ]) {
      const { response, body } = await send(handleSignIn, "sign-in", {
        realm: "staff",
        identifier,
        password,
      });
      answers.push({ ...body, status: response.status, request_id: undefined });
    }
    expect(new Set(answers.map((answer) => JSON.stringify(answer))).size).toBe(1);
    expect(answers[0]).toMatchObject({ status: 401, code: "invalid_credentials" });
    expect(h.jar.has(SESSION)).toBe(false);
  });

  it("FR-ACC-030: an API 422 (a value it finds impossible) is the same wrong name or password", async () => {
    h.auth.script("sign-in", () => h.auth.problem(422, "validation_error"));
    const { response, body } = await signIn(clerk);
    expect(response.status).toBe(401);
    expect(body.code).toBe("invalid_credentials");
  });

  it.each([
    [
      () => h.auth.problem(429, "too_many_attempts", { retry_after_s: 540 }),
      429,
      "too_many_attempts",
      540,
    ],
    [() => h.auth.problem(503, "busy"), 503, "busy", undefined],
    [() => h.auth.problem(500, "internal_error"), 503, "signin_unavailable", undefined],
    [() => h.auth.problem(404, "not_found"), 503, "signin_unavailable", undefined],
    [() => Response.json({ status: "signed_in" }), 503, "signin_unavailable", undefined],
    [
      () => {
        throw new TypeError("fetch failed");
      },
      503,
      "signin_unavailable",
      undefined,
    ],
  ])(
    "FR-ACC-031: says what to do when the API refuses or fails %#",
    async (answer, status, code, wait) => {
      h.auth.script("sign-in", answer as () => Response);
      const { response, body } = await signIn(clerk);
      expect(response.status).toBe(status);
      expect(body.code).toBe(code);
      expect(body.retry_after_s).toBe(wait);
      expect(h.jar.has(SESSION)).toBe(false);
    },
  );

  it.each([
    ["another site's page", { origin: "https://evil.example" }],
    ["a cross-site post", { "sec-fetch-site": "cross-site" }],
    ["a sibling site", { "sec-fetch-site": "same-site" }],
    ["an opaque origin", { origin: "null" }],
    ["the admin host of the same site", { origin: "https://admin.school.example" }],
  ])("FR-ACC-031: login CSRF: refuses %s before asking the API", async (_name, headers) => {
    h.auth.addPerson("staff", clerk);
    const { response, body } = await send(
      handleSignIn,
      "sign-in",
      { realm: "staff", identifier: clerk.sub, password: TEST_PASSWORD },
      headers,
    );
    expect(response.status).toBe(403);
    expect(body.code).toBe("csrf_failed");
    expect(h.auth.calls).toHaveLength(0);
  });

  it("FR-ACC-031: login CSRF: refuses a post that says nothing about where it comes from", async () => {
    for (const handler of [
      handleSignIn,
      handleMfa,
      handleMfaSetup,
      handleFirstPassword,
      handleForgotPassword,
      handleLinkInspect,
      handleLinkRedeem,
    ]) {
      const request = h.request("/bff/auth/x", { method: "POST", body: "{}" });
      expect((await handler(request, h.runtime)).status).toBe(403);
    }
  });

  it.each([
    "https://evil.example/phish",
    "//evil.example",
    "/\\evil.example",
    "/platform",
    "/bff/auth/logout",
    "/sign-in",
  ])("FR-ACC-032: never goes to %s after sign-in", async (next) => {
    expect((await signIn(clerk, { next })).body.next).toBe("/");
  });

  it("FR-ACC-032: drops an old locale prefix from the return address (ADR-0036 note)", async () => {
    expect((await signIn(clerk, { next: "/en/settings/users?page=2" })).body.next).toBe(
      "/settings/users?page=2",
    );
  });

  it("SEC-004: a new session id every time; the one before ends here and at the API", async () => {
    await signIn(clerk);
    const first = h.jar.get(SESSION);
    await signIn(clerk);
    expect(h.jar.get(SESSION)).not.toBe(first);
    expect(await h.runtime.store.load(first, { touch: false })).toBeNull();
    expect(h.auth.revoked).toHaveLength(1);
  });

  it("signs an operator in with a separate cookie, and never without two-step", async () => {
    const { body } = await signIn(
      { ...clerk, sub: "op" },
      { next: "/platform/schools" },
      "operator",
    );
    expect(body.next).toBe("/platform/schools");
    expect(h.jar.has("__Host-sos_platform_session")).toBe(true);
    expect(h.jar.has(SESSION)).toBe(false);
    h.jar.clear();
    const refused = await signIn({ sub: "op-2", mfa: false }, {}, "operator");
    expect(refused.body.code).toBe("mfa_required");
    expect(h.jar.has("__Host-sos_platform_session")).toBe(false);
  });

  it("has no operator sign-in on a dedicated host", async () => {
    h = await createHarness({ SOS_DEPLOYMENT_MODE: "dedicated" });
    expect((await signIn(clerk, {}, "operator")).response.status).toBe(404);
    expect((await signIn(clerk)).response.status).toBe(200);
  });

  it("drops Secure and the __Host- prefix only for http://localhost", async () => {
    h = await createHarness({ APP_BASE_URL: "http://localhost:3000" });
    const { response } = await signIn(clerk);
    const cookie = response.headers.getSetCookie().find((c) => c.startsWith("sos_session="));
    expect(cookie).toContain("HttpOnly");
    expect(cookie).not.toContain("Secure");
  });

  it("FR-ACC-030: works as a plain HTML form: 303 on, or back with a code and nothing typed", async () => {
    const done = await h.signIn("staff", clerk, "/students");
    expect(done.status).toBe(303);
    expect(done.headers.get("location")).toBe(`${APP}/students`);
    h.jar.clear();
    const form = new URLSearchParams({
      realm: "staff",
      identifier: "lakshmi.sample",
      password: "wrong",
      next: "/students",
    });
    const back = await handleSignIn(
      h.request("/bff/auth/sign-in", {
        method: "POST",
        headers: { "content-type": "application/x-www-form-urlencoded", origin: h.base },
        body: form.toString(),
      }),
      h.runtime,
    );
    expect(back.headers.get("location")).toBe(
      `${APP}/sign-in?error=invalid_credentials&next=%2Fstudents`,
    );
  });

  it("SEC-056: nothing personal or secret in the logs of a whole sign-in", async () => {
    vi.stubEnv("SOS_WEB_TEST_LOGS", "1");
    const lines: string[] = [];
    for (const level of ["info", "warn", "error"] as const) {
      vi.spyOn(console, level).mockImplementation((line: string) => void lines.push(line));
    }
    await signIn({ ...clerk, askCode: true });
    await send(handleMfa, "mfa", { realm: "staff", code: "000000" });
    await send(handleMfa, "mfa", { realm: "staff", code: TEST_CODE });
    vi.restoreAllMocks();
    expect(lines.length).toBeGreaterThan(1);
    expect(lines.join()).not.toMatch(
      /lakshmi|Clerk|synthetic words|246810|000000|ticket-|rt-|eyJ-/,
    );
  });
});

describe("the steps of a sign-in", () => {
  it("FR-ACC-033: the ticket stays in a sealed HttpOnly cookie; the code finishes the sign-in", async () => {
    const { response, body } = await signIn({ ...clerk, askCode: true }, { next: "/students" });
    expect(body).toEqual({ next: "/sign-in/two-step" });
    const [cookie] = response.headers.getSetCookie();
    expect(cookie).toMatch(/^__Host-sos_sign_in=v1\./);
    expect(cookie).toContain("HttpOnly");
    expect(cookie).toContain("Max-Age=600");
    expect(cookie).not.toContain("ticket");
    expect(h.jar.has(SESSION)).toBe(false);

    const wrong = await send(handleMfa, "mfa", { realm: "staff", code: "000000" });
    expect(wrong.response.status).toBe(401);
    expect(wrong.body).toMatchObject({
      code: "invalid_code",
      errors: [{ field: "code", message_key: "errors.invalid_code" }],
    });
    // The same ticket again, with the space people copy from their phone.
    const right = await send(handleMfa, "mfa", { realm: "staff", code: "246 810" });
    expect(right.body).toEqual({ next: "/students" });
    expect(h.jar.has(SESSION)).toBe(true);
    expect(h.jar.has(STEP)).toBe(false);
  });

  it("FR-ACC-033: no ticket, a tampered one, another realm's or a dead one: start again", async () => {
    const code = { realm: "staff", code: TEST_CODE };
    expect((await send(handleMfa, "mfa", code)).body.code).toBe("signin_expired");

    await signIn({ ...clerk, askCode: true });
    const value = h.jar.get(STEP) ?? "";
    h.jar.set(STEP, `${value.slice(0, -4)}AAAA`);
    expect((await send(handleMfa, "mfa", code)).body.code).toBe("signin_expired");

    h.jar.set("__Host-sos_platform_sign_in", value);
    const operator = await send(handleMfa, "mfa", { realm: "operator", code: TEST_CODE });
    expect(operator.body.code).toBe("signin_expired");
    expect(h.auth.calls.some((call) => call.url.endsWith("/auth/mfa"))).toBe(false);

    h.jar.set(STEP, value);
    h.auth.script("mfa", () => h.auth.problem(401, "ticket_invalid"));
    expect((await send(handleMfa, "mfa", code)).body.code).toBe("signin_expired");
    expect(h.jar.has(STEP)).toBe(false);
  });

  it("a code, password or link the API cannot even read is a wrong one, not an outage", async () => {
    const unreadable = () => h.auth.problem(422, "validation_error");
    await signIn({ ...clerk, askCode: true });
    h.auth.script("mfa", unreadable);
    const code = await send(handleMfa, "mfa", { realm: "staff", code: "x" });
    expect(code.body.code).toBe("invalid_code");
    h.auth.script("links/inspect", unreadable);
    const link = await send(handleLinkInspect, "links/inspect", { token: "x" });
    expect(link.body.code).toBe("link_invalid");
    expect(link.response.status).toBe(404);
  });

  it("FR-ACC-034: set-up shows the key and the QR, then the recovery codes once, then goes on", async () => {
    const { body } = await signIn({ ...clerk, first: ["mfa_setup_required"] }, { next: "/audit" });
    expect(body.next).toBe("/sign-in/set-up-two-step");
    const setup = await send(handleMfaSetup, "mfa/setup", { realm: "staff" });
    expect(Object.keys(setup.body).sort()).toEqual(["otpauth_uri", "qr_svg", "secret"]);
    const wrong = await send(handleMfaSetupConfirm, "mfa/setup/confirm", {
      realm: "staff",
      code: "1",
    });
    expect(wrong.body.code).toBe("invalid_code");
    const done = await send(handleMfaSetupConfirm, "mfa/setup/confirm", {
      realm: "staff",
      code: TEST_CODE,
    });
    expect(done.body.recovery_codes).toHaveLength(10);
    expect(done.body.next).toBe("/audit");
    expect((await session())?.mfa).toBe(true);
  });

  it("FR-ACC-035: a one-time password is replaced before anything else; steps can follow each other", async () => {
    const person: FakePerson = {
      ...clerk,
      first: ["password_change_required", "mfa_setup_required"],
    };
    expect((await signIn(person)).body.next).toBe("/sign-in/new-password");
    const short = await send(handleFirstPassword, "password/first", {
      realm: "staff",
      new_password: "short",
    });
    expect(short.response.status).toBe(422);
    expect(short.body.errors).toEqual([
      {
        field: "new_password",
        code: "password_too_short",
        message_key: "errors.password_too_short",
      },
    ]);
    const done = await send(handleFirstPassword, "password/first", {
      realm: "staff",
      new_password: "another four word phrase",
    });
    expect(done.body.next).toBe("/sign-in/set-up-two-step");
    expect(h.jar.has(SESSION)).toBe(false);
  });
});

describe("links and forgotten passwords", () => {
  it("FR-ACC-037: forgot password answers the same for every name, and says only 'wait' or 'not now'", async () => {
    for (const identifier of ["lakshmi.sample", "nobody.sample", ""]) {
      const { response, body } = await send(handleForgotPassword, "password/forgot", {
        realm: "staff",
        identifier,
      });
      expect(response.status).toBe(202);
      expect(body).toEqual({ sent: true, email: true });
    }
    // FR-QA5-015: the API says when this SchoolOS sends no e-mail, whatever the name.
    h.auth.script("password/forgot", () =>
      Response.json({ status: "accepted", email_enabled: false }, { status: 202 }),
    );
    const off = await send(handleForgotPassword, "password/forgot", { identifier: "x.sample" });
    expect(off.body).toEqual({ sent: true, email: false });
    h.auth.script("password/forgot", () => h.auth.problem(422, "validation_error"));
    const odd = await send(handleForgotPassword, "password/forgot", { identifier: "a\u0000b" });
    expect(odd.response.status).toBe(202);
    h.auth.script("password/forgot", () => h.auth.problem(429, "too_many_attempts"));
    const wait = await send(handleForgotPassword, "password/forgot", { identifier: "x" });
    expect(wait.response.status).toBe(429);
  });

  it("FR-ACC-038: the link's token is posted once, then lives sealed in a cookie; used once", async () => {
    const token = h.auth.addLink("setup", clerk);
    const { response, body } = await send(handleLinkInspect, "links/inspect", { token });
    expect(body).toEqual({
      purpose: "setup",
      realm: "staff",
      sign_in_name: "lakshmi.sample.sample",
    });
    expect(response.headers.getSetCookie().join()).not.toContain(token);
    // A reload: no token in the request, the cookie has it.
    expect((await send(handleLinkInspect, "links/inspect", {})).body.purpose).toBe("setup");

    const short = await send(handleLinkRedeem, "links/redeem", { new_password: "short" });
    expect(short.body.code).toBe("password_not_allowed");
    const done = await send(handleLinkRedeem, "links/redeem", { new_password: TEST_PASSWORD });
    expect(done.body.next).toBe("/");
    expect(h.jar.has(SESSION)).toBe(true);
    expect(h.jar.has(LINK)).toBe(false);

    const again = await send(handleLinkInspect, "links/inspect", { token });
    expect(again.response.status).toBe(404);
    expect(again.body.code).toBe("link_invalid");
  });

  it("FR-ACC-038: a reset never skips two-step, and an operator's link leads to the operator pages", async () => {
    const token = h.auth.addLink("reset", { ...clerk, askCode: true }, "operator");
    await send(handleLinkInspect, "links/inspect", { token });
    const done = await send(handleLinkRedeem, "links/redeem", { new_password: TEST_PASSWORD });
    expect(done.body.next).toBe("/platform/sign-in/two-step");
    expect(h.jar.has("__Host-sos_platform_session")).toBe(false);
    const coded = await send(handleMfa, "mfa", { realm: "operator", code: TEST_CODE });
    expect(coded.body.next).toBe("/platform");
  });

  it("FR-ACC-038: confirming an e-mail signs nobody in", async () => {
    const token = h.auth.addLink("verify_email", clerk);
    await send(handleLinkInspect, "links/inspect", { token });
    const done = await send(handleLinkRedeem, "links/redeem", {});
    expect(done.body).toEqual({ email_verified: true, next: "/sign-in" });
    expect(h.jar.has(SESSION)).toBe(false);
  });

  it("without a link there is nothing to redeem", async () => {
    const { body } = await send(handleLinkRedeem, "links/redeem", { new_password: TEST_PASSWORD });
    expect(body.code).toBe("link_invalid");
    expect(h.auth.calls).toHaveLength(0);
  });
});

describe("POST /bff/auth/step-up (SEC-005, FR-ACC-036)", () => {
  async function confirm(payload: object, headers: Record<string, string> = {}) {
    const csrf = await h.csrf();
    const request = h.post("/bff/auth/step-up", payload, { "x-csrf-token": csrf, ...headers });
    const response = h.absorb(await handleStepUp(request, h.runtime, "staff"));
    return { response, body: (await response.json()) as Record<string, unknown> };
  }

  it("FR-ACC-036: new tokens and a new session id in the same family; everything else goes on", async () => {
    await signIn(clerk);
    const before = await session();
    await h.runtime.store.applySchoolIdleTimeout(
      { id: before?.id ?? "" },
      before?.activeTenantId ?? "",
      30,
    );
    const calls = h.apiCalls.length;
    const { response, body } = await confirm({ password: TEST_PASSWORD });
    expect(response.status).toBe(200);
    expect(body).toEqual({ confirmed: true });
    const after = await session();
    expect(after?.id).not.toBe(before?.id);
    expect(after).toMatchObject({
      familyId: before?.familyId,
      handle: before?.handle,
      csrfToken: before?.csrfToken,
      activeTenantId: before?.activeTenantId,
      idleTimeoutMs: 30 * 60_000,
      device: before?.device,
    });
    expect(await h.runtime.store.get(before?.id ?? "")).toBeNull();
    // The new refresh token works: it was not spent with the old one.
    await h.runtime.refresher.ensureFresh(after!, { force: true });
    // Not a new sign-in: no invitations, no login event.
    expect(h.apiCalls.length).toBe(calls);
  });

  it("FR-ACC-049: confirming it's you never makes the session live longer than its sign-in", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    try {
      await signIn(clerk);
      const before = await session();
      for (let hour = 1; hour <= 11; hour += 1) {
        vi.setSystemTime(Date.now() + 14 * 60_000);
        expect((await confirm({ password: TEST_PASSWORD })).response.status).toBe(200);
      }
      const after = await session();
      expect(after?.createdAt).toBe(before?.createdAt);
      expect(after?.absoluteExpiresAt).toBe(before?.absoluteExpiresAt);
    } finally {
      vi.useRealTimers();
    }
  });

  it("FR-ACC-036: a wrong password is a field error and the session goes on", async () => {
    await signIn(clerk);
    const before = h.jar.get(SESSION);
    const { response, body } = await confirm({ password: "wrong" });
    expect(response.status).toBe(422);
    expect(body.errors).toEqual([
      { field: "password", code: "wrong_password", message_key: "errors.wrong_password" },
    ]);
    expect(h.jar.get(SESSION)).toBe(before);
    expect(await session()).not.toBeNull();
  });

  it("FR-ACC-036: asks for the code when the account has two-step, and does not count that as a guess", async () => {
    await signIn({ ...clerk, askCode: true });
    await send(handleMfa, "mfa", { realm: "staff", code: TEST_CODE });
    const fail = vi.spyOn(h.runtime.authLimiter, "fail");
    const asked = await confirm({ password: TEST_PASSWORD });
    expect(asked.response.status).toBe(422);
    expect(asked.body.code).toBe("code_required");
    expect(fail).not.toHaveBeenCalled();
    const wrong = await confirm({ password: TEST_PASSWORD, code: "000000" });
    expect(wrong.body.code).toBe("invalid_code");
    expect((await confirm({ password: TEST_PASSWORD, code: "246 810" })).response.status).toBe(200);
  });

  it("SEC-005: needs the session's CSRF token and a session", async () => {
    await signIn(clerk);
    const none = await handleStepUp(
      h.post("/bff/auth/step-up", { password: TEST_PASSWORD }),
      h.runtime,
      "staff",
    );
    expect(none.status).toBe(403);
    h.jar.clear();
    const out = await handleStepUp(
      h.post("/bff/auth/step-up", { password: TEST_PASSWORD }),
      h.runtime,
      "staff",
    );
    expect(out.status).toBe(401);
  });

  it("ends the session when the API no longer knows it, or answers for someone else", async () => {
    await signIn(clerk);
    h.auth.script("step-up", () => h.auth.problem(401, "session_ended"));
    expect((await confirm({ password: TEST_PASSWORD })).response.status).toBe(401);
    expect(await session()).toBeNull();

    await signIn(clerk);
    h.auth.script("step-up", () =>
      Response.json({
        access_token: "a",
        refresh_token: "r",
        access_expires_at: new Date(Date.now() + 60_000).toISOString(),
        subject: "someone-else",
        display_name: "Someone Else",
        auth_time: new Date().toISOString(),
        mfa: true,
      }),
    );
    expect((await confirm({ password: TEST_PASSWORD })).response.status).toBe(401);
    expect(await session()).toBeNull();
  });
});
