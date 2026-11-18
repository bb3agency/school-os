import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  forgetSessionInfo,
  keepAlive,
  loadSessionInfo,
  signOut,
  signOutEverywhere,
} from "./session-client";

const OLD = "o".repeat(43);
const NEW = "n".repeat(43);

function info(csrf: string) {
  return {
    authenticated: true,
    kind: "staff",
    display_name: "Office Clerk",
    active_tenant_id: null,
    mfa: false,
    csrf_token: csrf,
    idle_timeout_ms: 900_000,
    idle_expires_at: "2026-09-26T05:00:00.000Z",
    absolute_expires_at: "2026-09-26T16:00:00.000Z",
    expires_in_ms: 900_000,
  };
}

/**
 * The browser cached the CSRF token of an older session; meanwhile another tab signed in again
 * (new session cookie, new token). The BFF refuses the stale token with 403 csrf_failed.
 */
function staleTokenServer(answer: () => Response) {
  let current = OLD;
  const sent: (string | null)[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.startsWith("/bff/auth/session") && method === "GET") {
        return Response.json(info(current));
      }
      const token = new Headers(init?.headers).get("x-csrf-token");
      sent.push(token);
      if (token !== NEW) return Response.json({ code: "csrf_failed" }, { status: 403 });
      return answer();
    }),
  );
  return {
    sent,
    rotate: () => {
      current = NEW;
    },
  };
}

beforeEach(() => {
  forgetSessionInfo();
  vi.unstubAllGlobals();
});

describe("sign-out and stay signed in with a stale CSRF token (docs/07 §5.2, FR-IAM-003)", () => {
  it("Lock now re-reads the token once and signs out", async () => {
    const server = staleTokenServer(() => Response.json({ redirect_to: "/signed-out" }));
    await loadSessionInfo("staff");
    server.rotate();
    const navigate = vi.fn();
    await signOut("staff", navigate);
    expect(server.sent).toEqual([OLD, NEW]);
    expect(navigate).toHaveBeenCalledWith("/signed-out");
  });

  it("sign out everywhere re-reads the token once", async () => {
    const server = staleTokenServer(() => Response.json({ redirect_to: "/signed-out" }));
    await loadSessionInfo("staff");
    server.rotate();
    const navigate = vi.fn();
    await signOutEverywhere("staff", navigate);
    expect(server.sent).toEqual([OLD, NEW]);
    expect(navigate).toHaveBeenCalledWith("/signed-out");
  });

  it("stay signed in re-reads the token once", async () => {
    const server = staleTokenServer(() => Response.json(info(NEW)));
    await loadSessionInfo("staff");
    server.rotate();
    const result = await keepAlive("staff");
    expect(server.sent).toEqual([OLD, NEW]);
    expect(result.authenticated).toBe(true);
  });

  it("retries only once: a second refusal still fails", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if ((init?.method ?? "GET") === "GET") return Response.json(info(OLD));
        void input;
        return Response.json({ code: "csrf_failed" }, { status: 403 });
      }),
    );
    await expect(signOut("staff", vi.fn())).rejects.toThrow("sign out 403");
    expect(vi.mocked(fetch).mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(
      2,
    );
  });
});
