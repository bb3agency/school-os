import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  AuthRedirectError,
  createBffClient,
  createBffFetch,
  PASSIVE_HEADER,
  TENANT_SUSPENDED_EVENT,
} from "./fetch";
import { ACTIVITY_EVENT, forgetSessionInfo, signOut } from "./session-client";
import { registerStepUpHandler, StepUpCancelledError } from "./step-up";

const CSRF = "c".repeat(43);

/** Who the shared cookie names now: another tab can change it. */
let signedIn = { person: "p1", active_tenant_id: "school-1", csrf_token: CSRF };

function sessionResponse() {
  return Response.json({
    authenticated: true,
    kind: "staff",
    person: signedIn.person,
    display_name: "Office Clerk",
    active_tenant_id: signedIn.active_tenant_id,
    mfa: false,
    csrf_token: signedIn.csrf_token,
    idle_timeout_ms: 900_000,
    idle_expires_at: "2026-09-26T05:00:00.000Z",
    absolute_expires_at: "2026-09-26T16:00:00.000Z",
    expires_in_ms: 900_000,
  });
}

/** Global fetch (session info) + the BFF call under test. */
function setup(api: (request: Request) => Response | Promise<Response>) {
  const calls: Request[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input instanceof Request ? input.url : input);
      if (url.includes("/bff/auth/session")) return sessionResponse();
      throw new Error(`unexpected global fetch ${url}`);
    }),
  );
  const navigate = vi.fn();
  const bffFetch = createBffFetch({
    kind: "staff",
    locale: "te",
    navigate,
    fetchImpl: async (request) => {
      calls.push(request.clone());
      return api(request);
    },
  });
  return { calls, navigate, bffFetch };
}

beforeEach(() => {
  signedIn = { person: "p1", active_tenant_id: "school-1", csrf_token: CSRF };
  forgetSessionInfo();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/settings/users?page=2");
});

describe("browser BFF client (SEC-004)", () => {
  it("sends the CSRF token on state-changing calls only, and the UI language", async () => {
    const { calls, bffFetch } = setup(() => Response.json({}));
    await bffFetch(new Request("http://localhost:3000/bff/api/v1/classes"));
    await bffFetch(
      new Request("http://localhost:3000/bff/api/v1/classes", { method: "POST", body: "{}" }),
    );
    expect(calls[0]?.headers.get("x-csrf-token")).toBeNull();
    expect(calls[0]?.headers.get("accept-language")).toBe("te");
    expect(calls[1]?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(calls[1]?.credentials).toBe("same-origin");
  });

  it("goes to sign-in on 401 and comes back to the current page", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json({ code: "unauthenticated" }, { status: 401 }),
    );
    await expect(
      bffFetch(new Request("http://localhost:3000/bff/api/v1/users")),
    ).rejects.toBeInstanceOf(AuthRedirectError);
    expect(navigate).toHaveBeenCalledWith("/bff/auth/login?next=%2Fsettings%2Fusers%3Fpage%3D2");
  });

  it("FR-QA5-013: a request that crossed 'Confirm it's you' is sent again, not lost with the page", async () => {
    // The step-up gave the session a new id while this request was on its way with the old one.
    const { calls, navigate, bffFetch } = setup(() =>
      calls.length === 1
        ? Response.json({ code: "unauthenticated" }, { status: 401 })
        : Response.json({ id: "saved" }),
    );
    const response = await bffFetch(
      new Request("http://localhost:3000/bff/api/v1/users", { method: "POST", body: '{"a":1}' }),
    );
    expect(response.status).toBe(200);
    expect(calls).toHaveLength(2);
    expect(await calls[1]?.text()).toBe('{"a":1}');
    expect(calls[1]?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(navigate).not.toHaveBeenCalled();
  });

  it("FR-QA5-013: nothing is sent again for somebody else who is signed in by now", async () => {
    const { calls, navigate, bffFetch } = setup(() => {
      signedIn = { person: "p2", active_tenant_id: "school-1", csrf_token: "n".repeat(43) };
      return Response.json({ code: "unauthenticated" }, { status: 401 });
    });
    await expect(
      bffFetch(
        new Request("http://localhost:3000/bff/api/v1/users", { method: "POST", body: "{}" }),
      ),
    ).rejects.toBeInstanceOf(AuthRedirectError);
    expect(calls).toHaveLength(1);
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  it("goes to the step-up URL on 428", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json(
        {
          code: "step_up_required",
          step_up_url: "/bff/auth/step-up?next=%2Fsettings%2Fusers",
        },
        { status: 428 },
      ),
    );
    await expect(bffFetch(new Request("http://localhost:3000/bff/api/v1/users"))).rejects.toThrow();
    expect(navigate).toHaveBeenCalledWith("/bff/auth/step-up?next=%2Fsettings%2Fusers");
  });

  it("ignores a step_up_url that points anywhere else", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json(
        { code: "step_up_required", step_up_url: "https://evil.example/" },
        { status: 428 },
      ),
    );
    await expect(bffFetch(new Request("http://localhost:3000/bff/api/v1/users"))).rejects.toThrow();
    expect(navigate).toHaveBeenCalledWith("/bff/auth/step-up?next=%2Fsettings%2Fusers%3Fpage%3D2");
  });

  it("re-reads the CSRF token once after csrf_failed and retries with the same body", async () => {
    let first = true;
    const { calls, bffFetch } = setup(() => {
      if (first) {
        first = false;
        return Response.json({ code: "csrf_failed" }, { status: 403 });
      }
      return Response.json({ ok: true });
    });
    const response = await bffFetch(
      new Request("http://localhost:3000/bff/api/v1/classes", { method: "POST", body: '{"a":1}' }),
    );
    expect(response.status).toBe(200);
    expect(calls).toHaveLength(2);
    await expect(calls[1]?.text()).resolves.toBe('{"a":1}');
  });

  describe("FR-ACC-048: a page that stayed open while the session changed in another tab", () => {
    const write = () =>
      new Request("http://localhost:3000/bff/api/v1/classes", { method: "POST", body: "{}" });
    /** The BFF: only the token of the session as it is now. */
    const bff = (request: Request) =>
      request.headers.get("x-csrf-token") === signedIn.csrf_token
        ? Response.json({ ok: true })
        : Response.json({ code: "csrf_failed" }, { status: 403 });

    it("never sends what one person typed in the name of the next, and goes to their home", async () => {
      const { calls, navigate, bffFetch } = setup(bff);
      expect((await bffFetch(write())).status).toBe(200);
      signedIn = { person: "p2", active_tenant_id: "school-1", csrf_token: "d".repeat(43) };
      const over = vi.fn();
      window.addEventListener("sos:session-over", over, { once: true });
      await expect(bffFetch(write())).rejects.toBeInstanceOf(AuthRedirectError);
      // Sent once, with the token of the session that is gone: the BFF refused it.
      expect(calls.map((call) => call.headers.get("x-csrf-token"))).toEqual([CSRF, CSRF]);
      expect(navigate).toHaveBeenCalledWith("/");
      expect(over).toHaveBeenCalled();
    });

    it("never writes into the school chosen in another tab; the page stays and says reload", async () => {
      const { calls, navigate, bffFetch } = setup(bff);
      await bffFetch(write());
      signedIn = { person: "p1", active_tenant_id: "school-2", csrf_token: "e".repeat(43) };
      const response = await bffFetch(write());
      expect(response.status).toBe(403);
      await expect(response.json()).resolves.toMatchObject({ code: "csrf_failed" });
      expect(calls.some((call) => call.headers.get("x-csrf-token") === "e".repeat(43))).toBe(false);
      expect(navigate).not.toHaveBeenCalled();
    });

    it("goes on when the same person signed in again for the same school", async () => {
      const { navigate, bffFetch } = setup(bff);
      await bffFetch(write());
      signedIn = { ...signedIn, csrf_token: "f".repeat(43) };
      expect((await bffFetch(write())).status).toBe(200);
      expect(navigate).not.toHaveBeenCalled();
    });
  });

  it("reports activity after a successful call (idle timer slides)", async () => {
    const { bffFetch } = setup(() => Response.json({}));
    const listener = vi.fn();
    window.addEventListener(ACTIVITY_EVENT, listener);
    await bffFetch(new Request("http://localhost:3000/bff/api/v1/classes"));
    window.removeEventListener(ACTIVITY_EVENT, listener);
    expect(listener).toHaveBeenCalledTimes(1);
  });

  it("the typed client calls same-origin /bff/api/v1 paths", async () => {
    const seen: string[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: Request) => {
        seen.push(input.url);
        return Response.json({ data: [], next_cursor: null });
      }),
    );
    const client = createBffClient({ kind: "operator", locale: "en", navigate: vi.fn() });
    await client.GET("/api/v1/platform/tenants", { params: { query: { q: "sri" } } });
    expect(seen).toEqual(["http://localhost:3000/bff/api/v1/platform/tenants?q=sri"]);
  });
});

describe("background polls and suspended schools (FR-NOT-001, BR-08)", () => {
  it("a request still under way when the person locks does not go to sign-in (FR-ACC-049)", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json({ code: "unauthenticated" }, { status: 401 }),
    );
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) =>
        String(input).includes("/bff/auth/logout")
          ? Response.json({ redirect_to: "/signed-out" })
          : sessionResponse(),
      ),
    );
    const left = vi.fn();
    await signOut("staff", left);
    await expect(bffFetch(new Request("http://localhost/bff/api/v1/me"))).rejects.toThrow(
      AuthRedirectError,
    );
    expect(left).toHaveBeenCalledWith("/signed-out");
    expect(navigate).not.toHaveBeenCalled();
  });

  it("a passive GET neither reports activity nor leaves the page on 401", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json({ code: "unauthenticated" }, { status: 401 }),
    );
    const listener = vi.fn();
    window.addEventListener(ACTIVITY_EVENT, listener);
    const response = await bffFetch(
      new Request("http://localhost:3000/bff/api/v1/notifications/unread-count", {
        headers: { [PASSIVE_HEADER]: "1" },
      }),
    );
    expect(response.status).toBe(401);
    expect(navigate).not.toHaveBeenCalled();

    const ok = setup(() => Response.json({ count: 2 }));
    await ok.bffFetch(
      new Request("http://localhost:3000/bff/api/v1/notifications/unread-count", {
        headers: { [PASSIVE_HEADER]: "1" },
      }),
    );
    window.removeEventListener(ACTIVITY_EVENT, listener);
    expect(listener).not.toHaveBeenCalled();
    // The header travels to the BFF, which reads the session without sliding it.
    expect(ok.calls[0]?.headers.get(PASSIVE_HEADER)).toBe("1");
  });

  it("the passive header is ignored on writes (they always count as activity)", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json({ code: "unauthenticated" }, { status: 401 }),
    );
    await expect(
      bffFetch(
        new Request("http://localhost:3000/bff/api/v1/notifications/read-all", {
          method: "POST",
          headers: { [PASSIVE_HEADER]: "1" },
        }),
      ),
    ).rejects.toBeInstanceOf(AuthRedirectError);
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  it("announces 403 tenant_suspended to the page, and only that code", async () => {
    const listener = vi.fn();
    window.addEventListener(TENANT_SUSPENDED_EVENT, listener);
    const suspended = setup(() =>
      Response.json({ code: "tenant_suspended", status: 403 }, { status: 403 }),
    );
    const response = await suspended.bffFetch(
      new Request("http://localhost:3000/bff/api/v1/users"),
    );
    expect(response.status).toBe(403);
    const forbidden = setup(() =>
      Response.json({ code: "forbidden", status: 403 }, { status: 403 }),
    );
    await forbidden.bffFetch(new Request("http://localhost:3000/bff/api/v1/users"));
    window.removeEventListener(TENANT_SUSPENDED_EVENT, listener);
    expect(listener).toHaveBeenCalledTimes(1);
  });
});

describe("step-up and retry (ADR-0018, SEC-005)", () => {
  const stepUp = () =>
    Response.json(
      { code: "step_up_required", step_up_url: "/bff/auth/step-up?next=%2Ffindings" },
      { status: 428 },
    );

  it("asks the page's step-up handler, then sends the same request once more", async () => {
    let first = true;
    const { calls, navigate, bffFetch } = setup(() => {
      if (first) {
        first = false;
        return stepUp();
      }
      return Response.json({ ok: true });
    });
    const handler = vi.fn(async () => true);
    const unregister = registerStepUpHandler("staff", handler);
    try {
      const response = await bffFetch(
        new Request("http://localhost:3000/bff/api/v1/dq/findings/x/waive", {
          method: "POST",
          body: '{"reason":"Checked with the register"}',
        }),
      );
      expect(response.status).toBe(200);
    } finally {
      unregister();
    }
    expect(handler).toHaveBeenCalledWith("/bff/auth/step-up?next=%2Ffindings");
    expect(navigate).not.toHaveBeenCalled();
    expect(calls).toHaveLength(2);
    await expect(calls[1]?.text()).resolves.toBe('{"reason":"Checked with the register"}');
    expect(calls[1]?.headers.get("x-csrf-token")).toBe(CSRF);
  });

  it("cancelling the prompt fails the call without leaving the page", async () => {
    const { calls, navigate, bffFetch } = setup(() => stepUp());
    const unregister = registerStepUpHandler("staff", async () => false);
    try {
      await expect(
        bffFetch(new Request("http://localhost:3000/bff/api/v1/users")),
      ).rejects.toBeInstanceOf(StepUpCancelledError);
    } finally {
      unregister();
    }
    expect(navigate).not.toHaveBeenCalled();
    expect(calls).toHaveLength(1);
  });

  it("FR-IAM-036, FR-ACC-036: confirmed and still refused: the action needs two-step, and the page stays", async () => {
    const { calls, navigate, bffFetch } = setup(() => stepUp());
    const unregister = registerStepUpHandler("staff", async () => true);
    try {
      const response = await bffFetch(new Request("http://localhost:3000/bff/api/v1/users"));
      expect(response.status).toBe(403);
      await expect(response.json()).resolves.toMatchObject({ code: "two_step_needed" });
    } finally {
      unregister();
    }
    expect(calls).toHaveLength(2);
    expect(navigate).not.toHaveBeenCalled();
  });

  it("a handler registered for operators is not used for staff calls", async () => {
    const { navigate, bffFetch } = setup(() => stepUp());
    const handler = vi.fn(async () => true);
    const unregister = registerStepUpHandler("operator", handler);
    try {
      await expect(
        bffFetch(new Request("http://localhost:3000/bff/api/v1/users")),
      ).rejects.toBeInstanceOf(AuthRedirectError);
    } finally {
      unregister();
    }
    expect(handler).not.toHaveBeenCalled();
    expect(navigate).toHaveBeenCalledTimes(1);
  });

  it("a SchoolOS support session keeps the BFF's support step-up URL (ADR-0023)", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json(
        {
          code: "step_up_required",
          step_up_url: "/bff/auth/support/step-up?next=%2Fstudents",
        },
        { status: 428 },
      ),
    );
    await expect(
      bffFetch(new Request("http://localhost:3000/bff/api/v1/students")),
    ).rejects.toBeInstanceOf(AuthRedirectError);
    expect(navigate).toHaveBeenCalledWith("/bff/auth/support/step-up?next=%2Fstudents");
  });

  it("an ended support session goes to the support signed-out page, not staff sign-in", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json(
        { code: "unauthenticated", login_url: "/signed-out?kind=support" },
        { status: 401 },
      ),
    );
    await expect(
      bffFetch(new Request("http://localhost:3000/bff/api/v1/students")),
    ).rejects.toBeInstanceOf(AuthRedirectError);
    expect(navigate).toHaveBeenCalledWith("/signed-out?kind=support");
  });

  it("any other login_url from a 401 is ignored (staff sign-in, back to this page)", async () => {
    const { navigate, bffFetch } = setup(() =>
      Response.json(
        { code: "unauthenticated", login_url: "https://evil.example/" },
        { status: 401 },
      ),
    );
    await expect(bffFetch(new Request("http://localhost:3000/bff/api/v1/users"))).rejects.toThrow();
    expect(navigate).toHaveBeenCalledWith("/bff/auth/login?next=%2Fsettings%2Fusers%3Fpage%3D2");
  });
});
