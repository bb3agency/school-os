// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHarness, type Harness } from "@/test/bff-harness";
import { TEST_CODE, TEST_PASSWORD } from "@/test/fake-auth";
import { callApi } from "@/server/bff/upstream";
import { MemoryKeyValue, type KeyValue } from "@/server/session/kv";
import { clientHash } from "./flow";
import { handleMfa, handleSignIn, handleStepUp } from "./sign-in";
import {
  AUTH_RATE_LIMITS,
  AuthLimiter,
  accountHash,
  clientIp,
  ipHash,
  retryMinutes,
} from "./rate-limit";

/** Sign-in rate limits and failure backoff in the BFF (P2-07; ASVS 2.2.1). Synthetic only. */

describe("clientIp", () => {
  const headers = (xff?: string) => new Headers(xff ? { "x-forwarded-for": xff } : {});

  it("takes the entry the trusted proxy appended, never the client's own", () => {
    expect(clientIp(headers("6.6.6.6, 198.51.100.7"), 1)).toBe("198.51.100.7");
    expect(clientIp(headers("198.51.100.7, 10.0.0.9"), 2)).toBe("198.51.100.7");
  });

  it("is unknown without a proxy, a header or a valid address", () => {
    expect(clientIp(headers("198.51.100.7"), 0)).toBe("unknown");
    expect(clientIp(headers(), 1)).toBe("unknown");
    expect(clientIp(headers("not-an-ip"), 1)).toBe("unknown");
  });
});

describe("ipHash", () => {
  it("matches the API's keyed hash (app/core/ratelimit.py) for the same key", () => {
    const key = new TextEncoder().encode("synthetic-service-token-key-for-tests-0123");
    expect(ipHash(key, "198.51.100.7")).toBe("jaokdjnbigiblkkm");
  });

  it("FR-QA5-020: counts an IPv6 address as its /64 network, as the API does", () => {
    const key = new TextEncoder().encode("k".repeat(32));
    // The values of app.core.ratelimit for the same key.
    const expected = {
      "203.0.113.7": "jeaacjaefphenean",
      "::ffff:203.0.113.7": "jeaacjaefphenean",
      "2001:DB8:1:2::9": "bhceimgnmhjjejij",
      "2001:db8:1:2:aaaa:bbbb:cccc:dddd": "bhceimgnmhjjejij",
      "2001:db8::1": "mkilhclnnkjdnlcm",
      "2001:0:0:1::5": "biljfbldbeognjml",
      "::1": "akabnjjeihaaffhm",
    };
    for (const [ip, hash] of Object.entries(expected)) expect(ipHash(key, ip), ip).toBe(hash);
  });
});

describe("AuthLimiter", () => {
  it("limits starts per IP within the window, then lets them through again", async () => {
    let now = 1_000_000;
    const limiter = new AuthLimiter(new MemoryKeyValue(() => now), () => now);
    const { limit, windowS } = AUTH_RATE_LIMITS.perIp;
    for (let i = 0; i < limit; i += 1) expect(await limiter.check("aaaa")).toBe(0);
    expect(await limiter.check("aaaa")).toBe(windowS);
    expect(await limiter.check("bbbb")).toBe(0);
    now += windowS * 1000;
    expect(await limiter.check("aaaa")).toBe(0);
  });

  it("backs off exponentially after the free failures and clears on success", async () => {
    let now = 1_000_000;
    const limiter = new AuthLimiter(new MemoryKeyValue(() => now), () => now);
    const { free, baseDelayS } = AUTH_RATE_LIMITS.failures;
    for (let i = 0; i < free; i += 1) expect(await limiter.fail("aaaa")).toBe(0);
    expect(await limiter.fail("aaaa")).toBe(baseDelayS);
    expect(await limiter.fail("aaaa")).toBe(baseDelayS * 2);
    expect(await limiter.check("aaaa")).toBe(baseDelayS * 2);
    now += baseDelayS * 2 * 1000;
    expect(await limiter.check("aaaa")).toBe(0);
    await limiter.clear("aaaa");
    expect(await limiter.fail("aaaa")).toBe(0);
  });

  it("backs off one identity on its own key and clears it on success (FR-IAM-015)", async () => {
    let now = 1_000_000;
    const limiter = new AuthLimiter(new MemoryKeyValue(() => now), () => now);
    const { free, baseDelayS } = AUTH_RATE_LIMITS.accountFailures;
    for (let i = 0; i < free; i += 1) expect(await limiter.failAccount("acct")).toBe(0);
    expect(await limiter.failAccount("acct")).toBe(baseDelayS);
    expect(await limiter.checkAccount("acct")).toBe(baseDelayS);
    expect(await limiter.check("acct")).toBe(0); // the per-IP key space is separate
    now += baseDelayS * 1000;
    expect(await limiter.checkAccount("acct")).toBe(0);
    await limiter.clearAccount("acct");
    expect(await limiter.failAccount("acct")).toBe(0);
  });

  it("hashes identities and turns seconds into whole minutes", () => {
    const key = new TextEncoder().encode("synthetic-service-token-key-for-tests-0123");
    const one = accountHash(key, "https://idp.example/pool", "sub-1");
    expect(one).toMatch(/^[0-9a-f]{32}$/);
    expect(accountHash(key, "https://idp.example/pool", "sub-2")).not.toBe(one);
    expect(accountHash(key, "https://idp.example/other", "sub-1")).not.toBe(one);
    expect([retryMinutes(1), retryMinutes(60), retryMinutes(61), retryMinutes(900)]).toEqual([
      1, 1, 2, 15,
    ]);
  });

  it("fails closed to a per-process limiter while Valkey is down", async () => {
    const down = new Proxy({} as KeyValue, {
      get: () => () => Promise.reject(new Error("valkey down")),
    });
    const limiter = new AuthLimiter(down, () => 1_000_000);
    const { limit } = AUTH_RATE_LIMITS.perIp;
    for (let i = 0; i < limit; i += 1) await limiter.check("aaaa");
    expect(await limiter.check("aaaa")).toBeGreaterThan(0);
  });
});

describe("sign-in routes", () => {
  let h: Harness;
  let warn: { mock: { calls: unknown[][] }; mockRestore: () => void };

  beforeEach(async () => {
    vi.stubEnv("SOS_WEB_TEST_LOGS", "1");
    h = await createHarness();
    warn = vi.spyOn(console, "warn").mockImplementation(() => undefined);
  });

  afterEach(() => {
    warn.mockRestore();
    vi.unstubAllEnvs();
  });

  const events = (name: string) =>
    warn.mock.calls
      .map((args: unknown[]) => JSON.parse(String(args[0])) as Record<string, unknown>)
      .filter((line: Record<string, unknown>) => line.event === name);

  const wrong = (ip: string) =>
    handleSignIn(
      h.post(
        "/bff/auth/sign-in",
        { realm: "staff", identifier: "lakshmi.sample", password: "not-the-password" },
        { "x-forwarded-for": ip },
      ),
      h.runtime,
    );

  it("wrong passwords log signin_failed with an address hash and then back off (FR-ACC-031)", async () => {
    const { free } = AUTH_RATE_LIMITS.failures;
    for (let i = 0; i <= free; i += 1) {
      const response = await wrong("198.51.100.7");
      expect(response.status).toBe(401);
      await expect(response.json()).resolves.toMatchObject({ code: "invalid_credentials" });
    }
    const failed = events("signin_failed");
    expect(failed).toHaveLength(free + 1);
    expect(failed[0]?.ip_hash).toMatch(/^[a-p]{16}$/);
    expect(JSON.stringify(failed)).not.toMatch(/198\.51\.100\.7|lakshmi|not-the-password/);
    expect(failed.at(-1)?.retry_after_s).toBe(AUTH_RATE_LIMITS.failures.baseDelayS);

    const waiting = await wrong("198.51.100.7");
    expect(waiting.status).toBe(429);
    expect(waiting.headers.get("retry-after")).toBe("1");
    await expect(waiting.json()).resolves.toMatchObject({
      code: "too_many_attempts",
      retry_after_s: 1,
    });
    // The API is told of the wait, and only it can let somebody through (FR-ACC-076).
    await expect(h.auth.calls.at(-1)?.json()).resolves.toMatchObject({ address_wait_s: 1 });
    expect(events("auth_rate_limited")).toHaveLength(1);
    // Another address is not affected (no lockout of other people).
    expect((await wrong("198.51.100.8")).status).toBe(401);
  });

  it("FR-ACC-076: wrong names from the school's own address stop nobody who signed in there before", async () => {
    const here = { "x-forwarded-for": "198.51.100.7" };
    const signIn = (sub: string, password = TEST_PASSWORD) =>
      handleSignIn(
        h.post("/bff/auth/sign-in", { realm: "staff", identifier: sub, password }, here),
        h.runtime,
      );
    h.auth.addPerson("staff", { sub: "office.sample" });
    h.auth.addPerson("staff", { sub: "owner.sample", askCode: true, mfa: true });
    h.auth.addPerson("staff", { sub: "new.sample" });
    expect((await signIn("office.sample")).status).toBe(200);
    expect((await handleMfaAfter(await signIn("owner.sample"))).status).toBe(200);
    const type = async () => {
      for (let i = 0; i < AUTH_RATE_LIMITS.failures.free + 4; i += 1) {
        await h.runtime.authLimiter.fail(clientHash(h.post("/x", {}, here), h.runtime));
      }
    };
    await type();

    expect((await signIn("office.sample")).status).toBe(200); // and this ends the address's wait
    await type();
    const [unknown, stranger] = [await signIn("new.sample"), await signIn("nobody.sample")];
    const answer = async (res: Response) => ({ ...(await res.json()), request_id: "" });
    expect([unknown.status, stranger.status]).toEqual([429, 429]);
    expect(await answer(unknown)).toEqual(await answer(stranger));
    expect((await signIn("", "")).status).toBe(429);

    // The code after a right password does not wait for what others typed meanwhile.
    const halfway = await signIn("owner.sample");
    expect(halfway.status).toBe(200);
    await type();
    expect((await handleMfaAfter(halfway)).status).toBe(200);
    await type();
    const withoutStep = h.post("/bff/auth/mfa", { realm: "staff", code: TEST_CODE }, here);
    withoutStep.headers.delete("cookie");
    expect((await handleMfa(withoutStep, h.runtime)).status).toBe(429);

    async function handleMfaAfter(signedIn: Response): Promise<Response> {
      const cookie = signedIn.headers.getSetCookie().map((line) => line.split(";")[0]);
      const headers = { ...here, cookie: cookie.join("; ") };
      return handleMfa(
        h.post("/bff/auth/mfa", { realm: "staff", code: TEST_CODE }, headers),
        h.runtime,
      );
    }
  });

  it("FR-ACC-076: the number of requests per address holds for everybody", async () => {
    const here = { "x-forwarded-for": "198.51.100.9" };
    h.auth.addPerson("staff", { sub: "office.sample" });
    const hash = clientHash(h.post("/x", {}, here), h.runtime);
    for (let i = 0; i < AUTH_RATE_LIMITS.perIp.limit; i += 1) {
      await h.runtime.authLimiter.checkWindow(hash);
    }
    const body = { realm: "staff", identifier: "office.sample", password: TEST_PASSWORD };
    const asked = h.auth.calls.length;
    expect((await handleSignIn(h.post("/bff/auth/sign-in", body, here), h.runtime)).status).toBe(
      429,
    );
    expect(h.auth.calls.length).toBe(asked);
  });

  it("locks one person's step-up across addresses after wrong passwords (FR-IAM-015)", async () => {
    const { free, baseDelayS } = AUTH_RATE_LIMITS.accountFailures;
    await h.signIn("staff", { sub: "staff-locked", mfa: true });
    const csrf = await h.csrf();
    const confirm = (password: string, ip: string) =>
      handleStepUp(
        h.post("/bff/auth/step-up", { password }, { "x-csrf-token": csrf, "x-forwarded-for": ip }),
        h.runtime,
        "staff",
      );
    for (let i = 0; i <= free; i += 1) {
      expect((await confirm("not-the-password", `198.51.100.${i + 1}`)).status).toBe(422);
    }
    const failed = events("step_up_failed");
    expect(failed.at(-1)?.account_hash).toMatch(/^[0-9a-f]{32}$/);
    expect(failed.at(-1)?.retry_after_s).toBe(baseDelayS);
    expect(JSON.stringify(failed)).not.toContain("staff-locked");
    // Even the right password waits now, from any address; the session itself goes on.
    expect((await confirm(TEST_PASSWORD, "198.51.100.200")).status).toBe(429);
    expect(events("auth_account_locked")).toHaveLength(1);
    expect(await h.csrf()).toBe(csrf);
  });
});

describe("BFF to API", () => {
  it("forwards only the client address its own proxy vouches for", async () => {
    const h = await createHarness();
    const call = (incoming?: Headers) =>
      callApi(h.runtime, {
        session: { kind: "staff", activeTenantId: null } as never,
        accessToken: "synthetic-access-token",
        method: "GET",
        path: "/api/v1/me",
        requestId: "req_synthetic_xff",
        ...(incoming ? { incomingHeaders: incoming } : {}),
      });
    await call(new Headers({ "x-forwarded-for": "6.6.6.6, 198.51.100.7" }));
    await call();
    const [withBrowser, serverSide] = h.apiCalls.slice(-2);
    expect(withBrowser?.headers.get("x-forwarded-for")).toBe("198.51.100.7");
    expect(serverSide?.headers.has("x-forwarded-for")).toBe(false);
  });
});
