// @vitest-environment node
import { beforeEach, describe, expect, it } from "vitest";
import { proxyToApi } from "@/server/bff/proxy";
import { createHarness, defaultApi, type Harness } from "@/test/bff-harness";
import { handleAccount } from "./account";
import { deviceLabel } from "./device";
import { handleSessions } from "./handlers";

/** "Your account" in the BFF (FR-ACC-039..043). Synthetic people only. */

const clerk = { sub: "lakshmi.sample", name: "Office Clerk" };
const SESSION = "__Host-sos_session";
let h: Harness;

beforeEach(async () => {
  h = await createHarness();
});

const problem = (status: number, code: string, extra: object = {}) =>
  Response.json({ status, code, ...extra }, { status });

/** Answer one own-account route of the API; everything else as usual. */
function api(method: string, path: string, answer: () => Response) {
  h.setApi((request) =>
    request.method === method && new URL(request.url).pathname === `/api/v1/me/${path}`
      ? answer()
      : defaultApi(request),
  );
}

async function act(method: string, path: string, payload?: object, headers = {}) {
  const request = h.request(`/bff/auth/account${path}`, {
    method,
    headers: {
      "content-type": "application/json",
      ...(method === "GET" ? {} : { "x-csrf-token": await h.csrf() }),
      ...headers,
    },
    ...(payload ? { body: JSON.stringify(payload) } : {}),
  });
  const response = h.absorb(await handleAccount(request, h.runtime));
  const body = (await response
    .clone()
    .json()
    .catch(() => null)) as Record<string, unknown> | null;
  return { response, body };
}

describe("GET /bff/auth/account (FR-ACC-039)", () => {
  it("FR-ACC-039: the person's own facts, and only the fields the page shows", async () => {
    await h.signIn("staff", clerk);
    api("GET", "security", () =>
      Response.json({ realm: "staff", sign_in_name: "lakshmi.sample", account_id: "internal" }),
    );
    const { response, body } = await act("GET", "");
    expect(response.status).toBe(200);
    expect(body?.sign_in_name).toBe("lakshmi.sample");
    expect(body).not.toHaveProperty("account_id");
  });

  it("FR-ACC-039: an operator's own account goes through the operator session", async () => {
    await h.signIn("operator", { sub: "op", mfa: true });
    api("GET", "security", () => Response.json({ realm: "operator" }));
    const { body } = await act("GET", "?kind=operator");
    expect(body?.realm).toBe("operator");
    expect((await act("GET", "")).response.status).toBe(401);
  });

  it("is an allowlist: 404 for anything else, and for a support session", async () => {
    await h.signIn("staff", clerk);
    expect((await act("GET", "/password")).response.status).toBe(404);
    expect((await act("POST", "/../../me/schools", {})).response.status).toBe(404);
    expect((await act("DELETE", "/email/verify")).response.status).toBe(404);
    expect((await act("GET", "?kind=support")).response.status).toBe(404);
  });

  it("FR-ACC-039: the general proxy never reaches these routes or the sign-in routes", async () => {
    await h.signIn("staff", clerk);
    h.apiCalls.length = 0;
    for (const path of [
      "auth/sign-in",
      "auth/refresh",
      "%61uth/refresh",
      "me/security",
      "me/password",
      "me/mfa",
      "me/mfa/setup",
      "me/email/verify",
      "me/sign-out-everywhere",
    ]) {
      const response = await proxyToApi(h.request(`/bff/api/v1/${path}`), h.runtime);
      expect([path, response.status]).toEqual([path, 404]);
    }
    expect(h.apiCalls).toHaveLength(0);
    expect((await proxyToApi(h.request("/bff/api/v1/me"), h.runtime)).status).toBe(200);
  });
});

describe("changing the account", () => {
  it("FR-ACC-040: a new password ends this person's other sessions at once, not this one", async () => {
    await h.signIn("staff", clerk);
    const other = h.jar.get(SESSION);
    h.jar.clear();
    await h.signIn("staff", clerk);
    api("POST", "password", () => new Response(null, { status: 204 }));
    const { response } = await act("POST", "/password", {
      current_password: " old ",
      new_password: " new password with spaces ",
      is_admin: true,
    });
    expect(response.status).toBe(200);
    const call = h.apiCalls.find((r) => r.url.endsWith("/api/v1/me/password"));
    // Passwords exactly as typed, and nothing but the known fields.
    await expect(call?.json()).resolves.toEqual({
      current_password: " old ",
      new_password: " new password with spaces ",
    });
    expect(await h.runtime.store.load(other, { touch: false })).toBeNull();
    expect(await h.runtime.store.load(h.jar.get(SESSION), { touch: false })).not.toBeNull();
  });

  it("FR-ACC-040: a wrong current password or a refused new one is a field error; the session goes on", async () => {
    await h.signIn("staff", clerk);
    api("POST", "password", () => problem(401, "invalid_credentials"));
    const wrong = await act("POST", "/password", {});
    expect(wrong.response.status).toBe(422);
    expect(wrong.body?.errors).toMatchObject([
      { field: "current_password", message_key: "errors.wrong_password" },
    ]);
    api("POST", "password", () =>
      problem(422, "password_not_allowed", { reasons: ["<script>", "same_as_before"] }),
    );
    expect((await act("POST", "/password", {})).body?.errors).toMatchObject([
      { field: "new_password", message_key: "errors.password_same_as_before" },
    ]);
    expect(await h.runtime.store.load(h.jar.get(SESSION), { touch: false })).not.toBeNull();
  });

  it("FR-ACC-041: turning two-step on answers the codes and takes tokens that say so", async () => {
    await h.signIn("staff", clerk);
    api("POST", "mfa/setup/confirm", () => Response.json({ recovery_codes: ["a", "b"] }));
    const { body } = await act("POST", "/mfa/setup/confirm", { code: "123 456" });
    expect(body).toEqual({ recovery_codes: ["a", "b"] });
    const call = h.apiCalls.find((r) => r.url.endsWith("/mfa/setup/confirm"));
    await expect(call?.json()).resolves.toEqual({ code: "123456" });
    expect(h.auth.refreshes()).toBe(1);
  });

  it("FR-ACC-041: needs CSRF, and 428 leads to 'Confirm it's you'", async () => {
    await h.signIn("staff", clerk);
    expect((await act("DELETE", "/mfa", undefined, { "x-csrf-token": "no" })).response.status).toBe(
      403,
    );
    api("DELETE", "mfa", () => problem(428, "step_up_required"));
    const { response, body } = await act("DELETE", "/mfa", undefined, {
      referer: "https://office.school.example/account",
    });
    expect(response.status).toBe(428);
    expect(body?.step_up_url).toBe("/bff/auth/step-up?next=%2Faccount");
    api("DELETE", "mfa", () => problem(409, "two_step_required"));
    expect((await act("DELETE", "/mfa")).body?.code).toBe("two_step_required");
  });

  it("retries once for token_expired, and ends the session on any other 401", async () => {
    await h.signIn("staff", clerk);
    let first = true;
    api("POST", "email/verify", () => {
      if (first) {
        first = false;
        return problem(401, "token_expired");
      }
      return Response.json({ status: "accepted" }, { status: 202 });
    });
    const sent = await act("POST", "/email/verify", { email: " a@b.example " });
    expect(sent.response.status).toBe(200);
    expect(h.auth.refreshes()).toBe(1);
    api("POST", "email/verify", () => problem(401, "session_ended"));
    const ended = await act("POST", "/email/verify", { email: "a@b.example" });
    expect(ended.response.status).toBe(401);
    expect(await h.runtime.store.load(h.jar.get(SESSION), { touch: false })).toBeNull();
  });
});

describe("where you are signed in (FR-ACC-042)", () => {
  it("FR-ACC-042: lists browser and system in fixed words; signing one out ends its tokens too", async () => {
    await h.signIn("staff", clerk);
    h.jar.clear();
    await h.signIn("staff", clerk);
    const list = await handleSessions(h.request("/bff/auth/sessions"), h.runtime);
    const { data } = (await list.json()) as { data: { id: string; current: boolean }[] };
    expect(data).toHaveLength(2);
    const other = data.find((place) => !place.current);
    const ended = await handleSessions(
      h.request(`/bff/auth/sessions?id=${other?.id}`, {
        method: "DELETE",
        headers: { "x-csrf-token": await h.csrf() },
      }),
      h.runtime,
    );
    expect(ended.status).toBe(204);
    expect(h.auth.revoked).toHaveLength(1);
  });

  it.each([
    [
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0 Safari/537.36",
      "Chrome on Windows",
    ],
    [
      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/150.0 Safari/537.36 Edg/150.0",
      "Edge on Windows",
    ],
    [
      "Mozilla/5.0 (Linux; Android 14; SM-A155F) AppleWebKit/537.36 SamsungBrowser/27.0 Chrome/125 Mobile Safari/537.36",
      "Samsung Internet on Android",
    ],
    [
      "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605 Version/18.0 Mobile/15E148 Safari/604.1",
      "Safari on iPhone or iPad",
    ],
    ["curl/8 <b>x</b>", null],
    [null, null],
  ])("%s is %s", (agent, label) => {
    expect(deviceLabel(agent)).toBe(label);
  });
});
