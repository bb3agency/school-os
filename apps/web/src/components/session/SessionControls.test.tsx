import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ACTIVITY_EVENT, forgetSessionInfo, refreshSessionInfo } from "@/lib/bff/session-client";
import { draftStorage } from "@/lib/device-drafts";
import { messages, renderWithIntl } from "@/test/render";
import { IDLE_RETRY_MS, IDLE_WARNING_MS, SessionControls } from "./SessionControls";

const CSRF = "k".repeat(43);
const MINUTE = 60_000;
let expiresInMs: number;
let idleTimeoutMs: number;
let absoluteInMs: number;
let logoutRedirect: string;
let requests: Request[];
/** The server's view (BFF session store): set on the first read, slid by activity. */
let server: { idleAt: number; absoluteAt: number; ended: boolean } | null;
/** How /bff/auth/session answers: normally, not at all (offline), 503 or 401. */
/** Who the cookie names now. */
let person: string;
let network: "ok" | "offline" | "5xx" | "401";

function serverState() {
  server ??= {
    idleAt: Date.now() + expiresInMs,
    absoluteAt: Date.now() + absoluteInMs,
    ended: false,
  };
  return server;
}

/** A BFF call slid the server's idle timeout (this tab or another one). */
function slideOnServer() {
  const state = serverState();
  state.idleAt = Math.min(Date.now() + idleTimeoutMs, state.absoluteAt);
}

/** This tab's BFF client reports a successful call: the server slid the timeout too. */
function activity() {
  slideOnServer();
  window.dispatchEvent(new CustomEvent(ACTIVITY_EVENT, { detail: { kind: "staff" } }));
}

function info() {
  const state = serverState();
  if (state.ended) return Response.json({ authenticated: false, kind: "staff" });
  const left = Math.max(0, Math.min(state.idleAt, state.absoluteAt) - Date.now());
  return Response.json({
    authenticated: true,
    kind: "staff",
    person,
    display_name: "Office Clerk",
    active_tenant_id: null,
    mfa: false,
    csrf_token: CSRF,
    idle_timeout_ms: idleTimeoutMs,
    idle_expires_at: new Date(state.idleAt).toISOString(),
    absolute_expires_at: new Date(state.absoluteAt).toISOString(),
    expires_in_ms: left,
  });
}

beforeEach(() => {
  forgetSessionInfo();
  requests = [];
  server = null;
  network = "ok";
  person = "p1";
  expiresInMs = 15 * MINUTE;
  idleTimeoutMs = 15 * MINUTE;
  absoluteInMs = 12 * 60 * MINUTE;
  logoutRedirect = "/signed-out";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const request = new Request(new URL(input, "http://localhost:3000"), init);
      requests.push(request);
      const path = new URL(request.url).pathname;
      if (path === "/bff/auth/session") {
        if (network === "offline") throw new TypeError("Failed to fetch");
        if (network === "5xx") return new Response(null, { status: 503 });
        if (network === "401") return Response.json({ code: "unauthenticated" }, { status: 401 });
        if (request.method === "POST") slideOnServer();
        return info();
      }
      if (path === "/bff/auth/logout") {
        if (network === "offline") throw new TypeError("Failed to fetch");
        if (network === "5xx") return new Response(null, { status: 503 });
        serverState().ended = true;
        return Response.json({ redirect_to: logoutRedirect });
      }
      if (path === "/bff/auth/sessions" && request.method === "DELETE") {
        return Response.json({ redirect_to: logoutRedirect, revoked: 3 });
      }
      return new Response(null, { status: 404 });
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

async function flush() {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(0);
  });
}

describe("SessionControls (docs/07 §5.2 shared-PC mode)", () => {
  it.each([
    ["staff", "/account"],
    ["operator", "/platform/account"],
  ] as const)(
    "FR-ACC-039: %s reach 'Your account' from their name in the sidebar",
    (kind, href) => {
      renderWithIntl(<SessionControls kind={kind} displayName="Office Clerk" variant="sidebar" />);
      const link = screen.getByRole("link", { name: /Office Clerk.*Your account/ });
      expect(link).toHaveAttribute("href", href);
    },
  );

  it("a SchoolOS support session has no account here", () => {
    renderWithIntl(<SessionControls kind="support" displayName="Operator" variant="sidebar" />);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("FR-UI-087: the sidebar's account area is one row: the person's link and the lock, both by keyboard", () => {
    renderWithIntl(
      <SessionControls
        {...{ role: "Office staff" }}
        kind="staff"
        displayName="Venkata Naga Sai Lakshmi Prasanna Kumari"
        variant="sidebar"
      />,
    );
    const link = screen.getByRole("link", {
      name: /Signed in as Venkata Naga Sai Lakshmi Prasanna Kumari.*Office staff.*Your account/,
    });
    const lock = screen.getByRole("button", { name: messages.en.auth.lockNow });
    // Named "Lock now", seen as "Lock": the visible word is part of the name (WCAG 2.5.3).
    expect(lock).toHaveTextContent(messages.en.auth.lock);
    expect(messages.en.auth.lockNow).toContain(messages.en.auth.lock);
    expect(lock).toHaveAccessibleDescription(messages.en.auth.lockNowHint);
    expect(link.parentElement).toBe(lock.parentElement);
    expect([link, lock].every((control) => control.tabIndex === 0)).toBe(true);
  });

  it("shows who is signed in and a visible Lock now button that signs out at once", async () => {
    const navigate = vi.fn();
    logoutRedirect = "https://idp.example/staff/endsession?client_id=staff-client";
    renderWithIntl(
      <SessionControls kind="staff" displayName="Office Clerk" navigate={navigate} />,
      "te",
    );
    expect(screen.getByText("Office Clerk గా సైన్ ఇన్ అయ్యారు")).toBeInTheDocument();
    const lock = screen.getByRole("button", { name: messages.te.auth.lockNow });
    expect(lock).toBeVisible();
    await act(async () => {
      fireEvent.click(lock);
    });
    await vi.waitFor(() => expect(navigate).toHaveBeenCalledWith(logoutRedirect));
    const logout = requests.find((r) => r.url.includes("/bff/auth/logout"));
    expect(logout?.method).toBe("POST");
    expect(logout?.headers.get("x-csrf-token")).toBe(CSRF);
  });

  it("FR-QA5-196: Lock now asks first while attendance waits on this computer to be sent", async () => {
    const navigate = vi.fn();
    // Attendance saved with no network, waiting to be sent (FT-11; ids and statuses only).
    draftStorage()?.setItem("sos.draft.attendance.s1.2026-12-08", "{}");
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false);
    try {
      renderWithIntl(
        <SessionControls kind="staff" displayName="Class Teacher" navigate={navigate} />,
      );
      const lock = screen.getByRole("button", { name: messages.en.auth.lockNow });
      await act(async () => {
        fireEvent.click(lock);
      });
      expect(confirm).toHaveBeenCalledWith(messages.en.auth.lockUnsaved);
      expect(requests.some((r) => r.url.includes("/bff/auth/logout"))).toBe(false);
      expect(draftStorage()?.getItem("sos.draft.attendance.s1.2026-12-08")).toBe("{}");
      // Asked again and answered OK: locked, and the kept day goes with the session.
      confirm.mockReturnValueOnce(true);
      await act(async () => {
        fireEvent.click(lock);
      });
      await vi.waitFor(() => expect(navigate).toHaveBeenCalled());
      expect(draftStorage()?.getItem("sos.draft.attendance.s1.2026-12-08")).toBeNull();
    } finally {
      confirm.mockRestore();
      draftStorage()?.removeItem("sos.draft.attendance.s1.2026-12-08");
    }
  });

  it("operators get a plain Sign out button", () => {
    renderWithIntl(<SessionControls kind="operator" navigate={vi.fn()} tone="dark" />);
    expect(screen.getByRole("button", { name: messages.en.auth.signOut })).toBeInTheDocument();
  });

  it("FR-QA5-012: warns 2 minutes before the idle timeout and signs out when nobody answers", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    expiresInMs = 5 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    const dialog = screen.getByRole("dialog", { hidden: true });
    expect(dialog).not.toHaveAttribute("open");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * MINUTE - IDLE_WARNING_MS - 1_000);
    });
    expect(dialog).not.toHaveAttribute("open");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2_000);
    });
    expect(dialog).toHaveAttribute("open");
    expect(screen.getByText(messages.en.auth.idle.title)).toBeInTheDocument();
    // FR-QA5-012: it opens while somebody types. The next space or Enter keeps them signed in; on
    // "Sign out now" it would sign them out and lose what they typed.
    expect(screen.getByRole("button", { name: messages.en.auth.idle.stay })).toHaveFocus();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(IDLE_WARNING_MS);
    });
    expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle");
    expect(requests.some((r) => r.url.includes("/bff/auth/logout"))).toBe(true);
  });

  it("'Stay signed in' slides the timeout on the server and closes the warning", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    expiresInMs = 2 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(MINUTE + 1_000);
    });
    const dialog = screen.getByRole("dialog");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: messages.en.auth.idle.stay }));
      await vi.advanceTimersByTimeAsync(0);
    });
    expect(dialog).not.toHaveAttribute("open");
    const keepAlive = requests.find(
      (r) => r.method === "POST" && r.url.includes("/bff/auth/session"),
    );
    expect(keepAlive?.headers.get("x-csrf-token")).toBe(CSRF);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10 * MINUTE);
    });
    expect(navigate).not.toHaveBeenCalled();
  });

  it("BFF activity pushes the deadline back", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    expiresInMs = 2 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    act(() => {
      activity();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * MINUTE);
    });
    expect(screen.getByRole("dialog", { hidden: true })).not.toHaveAttribute("open");
    expect(navigate).not.toHaveBeenCalled();
  });

  it("follows the school's idle timeout from the session info (FR-IAM-003)", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    idleTimeoutMs = 5 * MINUTE;
    expiresInMs = 5 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2 * MINUTE);
    });
    // Activity slides the deadline by the school's 5 minutes, not the 15 minute default.
    act(() => {
      activity();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * MINUTE - IDLE_WARNING_MS + 1_000);
    });
    expect(screen.getByRole("dialog")).toHaveAttribute("open");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(IDLE_WARNING_MS);
    });
    expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle");
  });

  it("times a new idle timeout as soon as the session info is refreshed (FR-TEN-012)", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    // The school lowered its timeout to 5 minutes; the server applied it (GET /me).
    idleTimeoutMs = 5 * MINUTE;
    serverState().idleAt = Date.now() + 5 * MINUTE;
    await act(async () => {
      await refreshSessionInfo("staff");
    });
    expect(requests.filter((r) => new URL(r.url).pathname === "/bff/auth/session")).toHaveLength(2);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * MINUTE - IDLE_WARNING_MS + 1_000);
    });
    expect(screen.getByRole("dialog")).toHaveAttribute("open");
    // Activity now slides by 5 minutes, not the 15 it started with.
    act(() => {
      activity();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * MINUTE);
    });
    expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle");
  });

  it("FR-IAM-003 WS-02: another tab kept the session alive: no warning, no sign-out", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    expiresInMs = 2 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    // The person works in another tab: its BFF calls slide the shared server session.
    slideOnServer();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5 * MINUTE);
    });
    expect(screen.getByRole("dialog", { hidden: true })).not.toHaveAttribute("open");
    expect(navigate).not.toHaveBeenCalled();
    expect(requests.some((r) => r.url.includes("/bff/auth/logout"))).toBe(false);
  });

  it("SEC-021 WS-02: a support session in use is not signed out (its BFF calls report as the school console)", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    expiresInMs = 2 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="support" navigate={navigate} />);
    await flush();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30_000);
    });
    // The school console's BFF client reports activity as "staff" for a support session.
    act(() => {
      activity();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(MINUTE + 30_000);
    });
    expect(navigate).not.toHaveBeenCalled();
    expect(requests.some((r) => r.url.includes("/bff/auth/logout"))).toBe(false);
  });

  describe("FR-ACC-048: the tabs that stayed open", () => {
    async function open() {
      vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
      const navigate = vi.fn();
      renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
      await flush();
      return navigate;
    }
    const doubts = {
      "this tab is shown again": () => document.dispatchEvent(new Event("visibilitychange")),
      "the browser brings the page back as it was": () =>
        window.dispatchEvent(Object.assign(new Event("pageshow"), { persisted: true })),
    };
    for (const [what, doubt] of Object.entries(doubts)) {
      it(`${what}: locked elsewhere leaves at once, somebody else goes to their home`, async () => {
        const navigate = await open();
        doubt();
        await flush();
        expect(navigate).not.toHaveBeenCalled();

        person = "p2";
        doubt();
        await flush();
        expect(navigate).toHaveBeenLastCalledWith("/");

        serverState().ended = true;
        doubt();
        await flush();
        expect(navigate).toHaveBeenLastCalledWith("/signed-out");
      });
    }

    it("another tab says the session changed", async () => {
      const navigate = await open();
      serverState().ended = true;
      const otherTab = new BroadcastChannel("sos-session");
      otherTab.postMessage("changed");
      await vi.waitFor(() => expect(navigate).toHaveBeenCalledWith("/signed-out"));
      otherTab.close();
    });

    it("offline proves nothing: the page stays", async () => {
      const navigate = await open();
      network = "offline";
      document.dispatchEvent(new Event("visibilitychange"));
      await flush();
      expect(navigate).not.toHaveBeenCalled();
    });
  });

  it("FR-IAM-003 WS-02: the session ended in another tab: this tab leaves the page", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    expiresInMs = 2 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    serverState().ended = true;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(MINUTE + 1_000);
    });
    expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle");
    expect(screen.getByRole("dialog", { hidden: true })).not.toHaveAttribute("open");
  });

  it("never counts activity past the absolute session limit", async () => {
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "Date"] });
    idleTimeoutMs = 30 * MINUTE;
    expiresInMs = 10 * MINUTE;
    absoluteInMs = 10 * MINUTE;
    const navigate = vi.fn();
    renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
    await flush();
    act(() => {
      activity();
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10 * MINUTE);
    });
    expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle");
  });

  it.each(["offline", "5xx"] as const)(
    "FR-DDA-426: 'Sign out now' that did not reach the server (%s) does not say 'You are signed out'",
    async (down) => {
      vi.useFakeTimers({
        toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"],
      });
      expiresInMs = 2 * MINUTE;
      const navigate = vi.fn();
      renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
      await flush();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1_000);
      });
      const dialog = screen.getByRole("dialog");
      const out = () => screen.getByRole("button", { name: messages.en.auth.idle.signOut });
      network = down;
      await act(async () => {
        fireEvent.click(out());
        await vi.advanceTimersByTimeAsync(0);
      });
      // The session is still alive: the next person at this PC would have it.
      expect(serverState().ended).toBe(false);
      expect(navigate).not.toHaveBeenCalled();
      expect(dialog).toHaveAttribute("open");
      expect(screen.getByRole("alert")).toHaveTextContent(messages.en.auth.signOutFailed);
      // Back on the line, the same button signs out.
      network = "ok";
      await act(async () => {
        fireEvent.click(out());
        await vi.advanceTimersByTimeAsync(0);
      });
      await vi.waitFor(() => expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle"));
    },
  );

  describe("FR-UX-NAV-005: offline or a server error never signs out; only an ended session does", () => {
    const timers = {
      toFake: ["setTimeout", "clearTimeout", "setInterval", "clearInterval", "Date"],
    } as Parameters<typeof vi.useFakeTimers>[0];

    it("keeps the session when offline at the deadline, says so, and signs out once the server says it ended", async () => {
      vi.useFakeTimers(timers);
      expiresInMs = 2 * MINUTE;
      const navigate = vi.fn();
      renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
      await flush();
      network = "offline";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2 * MINUTE + 1_000);
      });
      expect(navigate).not.toHaveBeenCalled();
      expect(requests.some((r) => r.url.includes("/bff/auth/logout"))).toBe(false);
      expect(screen.getByRole("dialog")).toHaveAttribute("open");
      expect(screen.getByText(messages.en.auth.idle.unreachable)).toBeInTheDocument();
      expect(screen.getByRole("status")).toHaveTextContent(messages.en.auth.idle.retrying);
      // Still offline after several retries: still no sign-out.
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3 * IDLE_RETRY_MS);
      });
      expect(navigate).not.toHaveBeenCalled();
      // Back online: the server's idle timeout has passed, so now it signs out.
      network = "ok";
      await act(async () => {
        window.dispatchEvent(new Event("online"));
        await vi.advanceTimersByTimeAsync(0);
      });
      await vi.waitFor(() => expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle"));
    });

    it("a 5xx on 'Stay signed in' keeps the warning open and retries until the server answers", async () => {
      vi.useFakeTimers(timers);
      expiresInMs = 2 * MINUTE;
      const navigate = vi.fn();
      renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
      await flush();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(MINUTE + 1_000);
      });
      const dialog = screen.getByRole("dialog");
      network = "5xx";
      await act(async () => {
        fireEvent.click(screen.getByRole("button", { name: messages.en.auth.idle.stay }));
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(navigate).not.toHaveBeenCalled();
      expect(dialog).toHaveAttribute("open");
      expect(screen.getByText(messages.en.auth.idle.unreachable)).toBeInTheDocument();
      // The server recovers before the session ends: the retry slides it, the warning closes.
      network = "ok";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(IDLE_RETRY_MS);
      });
      expect(dialog).not.toHaveAttribute("open");
      expect(screen.queryByText(messages.en.auth.idle.unreachable)).not.toBeInTheDocument();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(10 * MINUTE);
      });
      expect(navigate).not.toHaveBeenCalled();
    });

    it("a 5xx at the deadline does not sign out", async () => {
      vi.useFakeTimers(timers);
      expiresInMs = 2 * MINUTE;
      const navigate = vi.fn();
      renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
      await flush();
      network = "5xx";
      await act(async () => {
        await vi.advanceTimersByTimeAsync(5 * MINUTE);
      });
      expect(navigate).not.toHaveBeenCalled();
      expect(requests.some((r) => r.url.includes("/bff/auth/logout"))).toBe(false);
    });

    it("a 401 on 'Stay signed in' means the session ended: signed out", async () => {
      vi.useFakeTimers(timers);
      expiresInMs = 2 * MINUTE;
      const navigate = vi.fn();
      renderWithIntl(<SessionControls kind="staff" navigate={navigate} />);
      await flush();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(MINUTE + 1_000);
      });
      network = "401";
      await act(async () => {
        fireEvent.click(screen.getByRole("button", { name: messages.en.auth.idle.stay }));
        await vi.advanceTimersByTimeAsync(0);
      });
      expect(navigate).toHaveBeenCalledWith("/signed-out?reason=idle");
    });
  });
});
