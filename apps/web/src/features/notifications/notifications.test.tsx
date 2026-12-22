import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from "vitest";
import { ACTIVITY_EVENT } from "@/lib/bff/session-client";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl, testQueryClient } from "@/test/render";
import { notification } from "@/test/school-fixtures";
import {
  bellPollDelay,
  NOTIFICATION_KEYS,
  NOTIFICATION_TOPICS,
  notificationHref,
  sameKindTogether,
  topicOf,
} from "./data";
import { NotificationBell } from "./NotificationBell";
import { groupByDay, NotificationsScreen } from "./NotificationsScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
  };
});

let stub: BffStub;
beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

describe("bell polling (FR-NOT-001)", () => {
  it("polls every minute and backs off exponentially after failures, up to 15 minutes", () => {
    expect(bellPollDelay(0)).toBe(60_000);
    expect(bellPollDelay(1)).toBe(120_000);
    expect(bellPollDelay(3)).toBe(480_000);
    expect(bellPollDelay(4)).toBe(900_000);
    expect(bellPollDelay(50)).toBe(900_000);
  });

  it("links only to screens that exist, and only for well-formed IDs", () => {
    const id = "0192f3a4-0000-7000-8000-00000000c001";
    expect(
      notificationHref({
        resource_type: "task",
        resource_id: id,
        template_key: "task.owner_left",
      }),
    ).toBe("/tasks?view=all"); // FR-DDA-165
    expect(notificationHref({ resource_type: "change_request", resource_id: id })).toBe(
      `/change-requests/${id}`,
    );
    expect(notificationHref({ resource_type: "dq_run", resource_id: id })).toBe(
      `/findings/runs/${id}`,
    );
    expect(notificationHref({ resource_type: "breakglass_grant", resource_id: id })).toBe(
      `/break-glass/${id}`,
    );
    // export.ready / export.failed, import.validated / import.committed and
    // extraction.batch.ready / .failed (app/notifications/templates.yaml resource_type).
    expect(notificationHref({ resource_type: "export", resource_id: id })).toBe(`/exports/${id}`);
    // auth.member_sign_in_locked (F12, ADR-0077): the colleague's staff account screen.
    // FR-WALK-006: SchoolOS answered a support ticket.
    expect(notificationHref({ resource_type: "support_ticket", resource_id: id })).toBe(
      `/support/${id}`,
    );
    expect(notificationHref({ resource_type: "staff_account", resource_id: id })).toBe(
      `/settings/users/${id}`,
    );
    expect(notificationHref({ resource_type: "import_batch", resource_id: id })).toBe(
      `/imports/${id}`,
    );
    expect(notificationHref({ resource_type: "extraction_batch", resource_id: id })).toBe(
      `/register-photos/${id}`,
    );
    // Wave F10 (FR-FEE-266): new sibling suggestions open the suggestions list.
    expect(notificationHref({ resource_type: "fee_sibling_suggestions", resource_id: id })).toBe(
      "/fees/siblings",
    );
    // tc_request.overdue (FR-CERT-045, Q4-1) opens the TC request log.
    expect(notificationHref({ resource_type: "tc_request_list", resource_id: id })).toBe(
      "/certificates/tc-requests",
    );
    // billing.ai_answers_quota / billing.plan_limit (quota_sync, D57) open Plan and billing.
    expect(notificationHref({ resource_type: "plan_billing", resource_id: null })).toBe(
      "/settings/billing",
    );
    // document.quarantined opens the document screen (FR-DOC-002).
    expect(notificationHref({ resource_type: "document", resource_id: id })).toBe(
      `/documents/${id}`,
    );
    expect(notificationHref({ resource_type: "document", resource_id: "../x" })).toBeNull();
    // tally.agent_silent (FR-TALLY-009) opens the connector screen.
    expect(notificationHref({ resource_type: "tally_device", resource_id: id })).toBe(
      "/settings/tally",
    );
    // A resource type with no school screen stays unlinked. Announcements are banner-only and
    // send no notification (owner decision 2026-10-04), so "announcement" is unknown too.
    expect(notificationHref({ resource_type: "announcement", resource_id: id })).toBeNull();
    expect(notificationHref({ resource_type: "not_a_screen", resource_id: id })).toBeNull();
    expect(notificationHref({ resource_type: null, resource_id: id })).toBeNull();
    expect(notificationHref({ resource_type: "change_request", resource_id: "../x" })).toBeNull();
    expect(notificationHref({ resource_type: "export", resource_id: "../x" })).toBeNull();
  });

  it("WF-01 (FR-NOT-001, FR-FEE-026, FR-RDY-006): links fee requests and portal reminders", () => {
    const id = "0192f3a4-0000-7000-8000-00000000c001";
    const account = "0192f3a4-0000-7000-8000-00000000a001";
    // fee.approval_requested: the approver opens the approvals inbox.
    expect(
      notificationHref({
        resource_type: "fee_request",
        resource_id: id,
        template_key: "fee.approval_requested",
        params: { request_id: id, kind: "concession", account_id: account },
      }),
    ).toBe("/fees/approvals");
    // fee.request_decided: the maker opens the account, where the decision and its reason show.
    expect(
      notificationHref({
        resource_type: "fee_request",
        resource_id: id,
        template_key: "fee.request_decided",
        params: { request_id: id, kind: "refund", account_id: account, decision: "rejected" },
      }),
    ).toBe(`/fees/accounts/${account}`);
    expect(
      notificationHref({
        resource_type: "fee_request",
        resource_id: id,
        template_key: "fee.request_decided",
        params: { account_id: "../x" },
      }),
    ).toBe("/fees/approvals");
    // portal_calendar.reminder (resource id: the academic year) opens the portal calendar.
    expect(notificationHref({ resource_type: "portal_calendar", resource_id: id })).toBe(
      "/findings/calendar",
    );
  });

  it("FR-UI-025: every resource type in the API's templates has a topic, named in both languages", () => {
    const repo = resolve(dirname(fileURLToPath(import.meta.url)), "../../../../..");
    const yaml = readFileSync(resolve(repo, "apps/api/app/notifications/templates.yaml"), "utf8");
    const types = [...yaml.matchAll(/^ {4}resource_type: ([a-z_]+)\s*$/gm)].map((m) => m[1] ?? "");
    const general = types.filter(
      (type) => topicOf({ resource_type: type, resource_id: null }).id === "other",
    );
    expect(general).toEqual([]);
    expect(
      topicOf({ resource_type: "section", resource_id: null, params: { kind: "attendance" } }).id,
    ).toBe("attendance");
    expect(topicOf({ resource_type: "future_thing", resource_id: null }).id).toBe("other");
    for (const catalog of [messages.en, messages.te]) {
      expect(Object.keys(catalog.notifications.topic).sort()).toEqual(
        [...NOTIFICATION_TOPICS].sort(),
      );
    }
  });

  it("WF-01 (FR-NOT-001): every resource type in the API's templates has a screen", () => {
    const repo = resolve(dirname(fileURLToPath(import.meta.url)), "../../../../..");
    const yaml = readFileSync(resolve(repo, "apps/api/app/notifications/templates.yaml"), "utf8");
    const types = new Set(
      [...yaml.matchAll(/^ {4}resource_type: ([a-z_]+)\s*$/gm)].map((m) => m[1] ?? ""),
    );
    expect(types.size).toBeGreaterThan(10);
    const id = "0192f3a4-0000-7000-8000-00000000c001";
    const unlinked = [...types].filter(
      (type) => notificationHref({ resource_type: type, resource_id: id }) === null,
    );
    expect(unlinked).toEqual([]);
  });
});

describe("notification bell (FR-NOT-001)", () => {
  it("shows the unread count from a passive poll that does not count as activity", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 3 });
    const activity = vi.fn();
    window.addEventListener(ACTIVITY_EVENT, activity);
    renderWithIntl(<NotificationBell />);
    expect(
      await screen.findByRole("button", { name: "Notifications, 3 unread" }),
    ).toBeInTheDocument();
    window.removeEventListener(ACTIVITY_EVENT, activity);
    const call = stub.callsTo("GET /bff/api/v1/notifications/unread-count")[0];
    expect(call?.headers.get("x-sos-passive")).toBe("1");
    expect(activity).not.toHaveBeenCalled();
  });

  it("stays quiet (no navigation) when the session has ended", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () =>
      problem(401, "unauthenticated");
    renderWithIntl(<NotificationBell />);
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/notifications/unread-count")).toHaveLength(1),
    );
    expect(stub.navigate).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
  });

  it("opens the latest notifications, marks one read when opened, and closes with Escape", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 1 });
    stub.routes["GET /bff/api/v1/notifications"] = () => page([notification()]);
    stub.routes["POST /bff/api/v1/notifications/0192f3a4-0000-7000-8000-00000000e0a1/read"] = () =>
      Response.json(notification({ read_at: "2026-09-26T06:00:00Z" }));
    renderWithIntl(<NotificationBell />);
    const bell = await screen.findByRole("button", { name: "Notifications, 1 unread" });
    expect(bell).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(bell);
    expect(bell).toHaveAttribute("aria-expanded", "true");
    const panel = screen.getByRole("region", { name: "Latest notifications" });
    const link = await within(panel).findByRole("link", {
      name: /A correction request is waiting for you/,
    });
    expect(link).toHaveAttribute("href", "/change-requests/0192f3a4-0000-7000-8000-00000000c001");
    // jsdom cannot navigate: stop the link's default action after React has handled the click.
    document.addEventListener("click", (event) => event.preventDefault(), { once: true });
    await userEvent.click(link);
    await waitFor(() =>
      expect(
        stub.callsTo("POST /bff/api/v1/notifications/0192f3a4-0000-7000-8000-00000000e0a1/read"),
      ).toHaveLength(1),
    );
    await userEvent.click(bell);
    await screen.findByRole("region", { name: "Latest notifications" });
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("region", { name: "Latest notifications" })).toBeNull();
    expect(bell).toHaveFocus();
  });

  it("a click elsewhere closes the panel after its short exit; focus stays where it went (docs/17 §5.5)", async () => {
    // jsdom has no Web Animations: an exit that lasts as long as it is asked to.
    const animate = (_frames: Keyframe[], { duration }: { duration: number }) => ({
      finished: new Promise((resolve) => setTimeout(resolve, duration)),
      cancel: () => undefined,
    });
    Object.assign(Element.prototype, { animate });
    onTestFinished(() => {
      Reflect.deleteProperty(Element.prototype, "animate");
    });
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 0 });
    stub.routes["GET /bff/api/v1/notifications"] = () => page([]);
    renderWithIntl(
      <>
        <NotificationBell />
        <button type="button">Elsewhere</button>
      </>,
    );
    const bell = await screen.findByRole("button", { name: /^Notifications/ });
    await waitFor(() =>
      expect(stub.callsTo("GET /bff/api/v1/notifications/unread-count")).toHaveLength(1),
    );
    await userEvent.click(bell);
    expect(screen.getByRole("region", { name: "Latest notifications" })).toHaveClass(
      "origin-top-right",
    );
    const panelId = bell.getAttribute("aria-controls") ?? "";
    const panel = document.getElementById(panelId);
    expect(panel).not.toBeNull();
    // While it fades out it takes no focus and no clicks (inert), then it is gone. Record the
    // moment it turns inert: under a loaded run the 150 ms exit can finish (and the panel
    // unmount) before the click resolves, so reading the attribute afterwards would race.
    let inertDuringExit = false;
    const observer = new MutationObserver(() => {
      if (panel?.hasAttribute("inert")) inertDuringExit = true;
    });
    if (panel) observer.observe(panel, { attributes: true, attributeFilter: ["inert"] });
    await userEvent.click(screen.getByRole("button", { name: "Elsewhere" }));
    expect(bell).toHaveAttribute("aria-expanded", "false");
    await waitFor(() => expect(inertDuringExit || panel?.hasAttribute("inert")).toBe(true));
    observer.disconnect();
    // A loaded full-suite run can stall past waitFor's 1 s default, so allow more time.
    await waitFor(
      () => expect(screen.queryByRole("region", { name: "Latest notifications" })).toBeNull(),
      { timeout: 4000 },
    );
    expect(screen.getByRole("button", { name: "Elsewhere" })).toHaveFocus();
  });

  it("FR-UI-025: groups by day, says what each is about and marks one read without opening it", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 1 });
    stub.routes["GET /bff/api/v1/notifications"] = () =>
      page([
        notification(),
        notification({
          id: "0192f3a4-0000-7000-8000-00000000e0a2",
          title: "Older",
          read_at: "2026-09-25T06:00:00Z",
          created_at: "2026-09-25T05:00:00Z",
        }),
      ]);
    const read = "POST /bff/api/v1/notifications/0192f3a4-0000-7000-8000-00000000e0a1/read";
    stub.routes[read] = () => Response.json(notification({ read_at: "2026-09-26T06:00:00Z" }));
    renderWithIntl(<NotificationBell />);
    await userEvent.click(await screen.findByRole("button", { name: "Notifications, 1 unread" }));
    const panel = screen.getByRole("region", { name: "Latest notifications" });
    // The panel fades in from nothing: the first day is there a moment before it can be seen.
    const today = await within(panel).findByRole("heading", { level: 3, name: "26/09/2026" });
    await waitFor(() => expect(today).toBeVisible());
    expect(within(panel).getByRole("heading", { level: 3, name: "25/09/2026" })).toBeVisible();
    expect(within(panel).getAllByText(/^Corrections ·/)).toHaveLength(2);
    await userEvent.click(
      within(panel).getByRole("button", {
        name: "Mark as read: A correction request is waiting for you",
      }),
    );
    await waitFor(() => expect(stub.callsTo(read)).toHaveLength(1));
    expect(screen.getByRole("region", { name: "Latest notifications" })).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Mark as read: Older" })).toBeNull();
  });

  it("FR-UI-025: nothing yet says what will come; a failed load can be tried again", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 0 });
    let fail = true;
    stub.routes["GET /bff/api/v1/notifications"] = () =>
      fail ? problem(502, "bad_gateway") : page([]);
    renderWithIntl(<NotificationBell />);
    await userEvent.click(await screen.findByRole("button", { name: /^Notifications/ }));
    const retry = await screen.findByRole("button", { name: messages.en.common.retry });
    fail = false;
    await userEvent.click(retry);
    expect(await screen.findByText(messages.en.notifications.emptyBody)).toBeInTheDocument();
  });

  it("marks everything read", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 2 });
    stub.routes["GET /bff/api/v1/notifications"] = () => page([notification()]);
    stub.routes["POST /bff/api/v1/notifications/read-all"] = () => Response.json({ updated: 2 });
    renderWithIntl(<NotificationBell />);
    await userEvent.click(await screen.findByRole("button", { name: "Notifications, 2 unread" }));
    await userEvent.click(await screen.findByRole("button", { name: "Mark all as read" }));
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/notifications/read-all")).toHaveLength(1),
    );
  });
});

describe("notifications page (FR-NOT-001)", () => {
  it("lists notifications and can show unread ones only", async () => {
    stub.routes["GET /bff/api/v1/notifications"] = () =>
      page([
        notification({
          id: "0192f3a4-0000-7000-8000-00000000c0e1",
          template_key: "export.ready",
          resource_type: "export",
          resource_id: "0192f3a4-0000-7000-8000-00000000e001",
          title: "Export ready",
        }),
        notification({
          id: "0192f3a4-0000-7000-8000-00000000c0e2",
          template_key: "document.quarantined",
          resource_type: "document",
          resource_id: "0192f3a4-0000-7000-8000-00000000d001",
          title: "File blocked",
        }),
        notification({
          id: "0192f3a4-0000-7000-8000-00000000c0e3",
          // A resource type this web build has no screen for (e.g. sent by a newer API).
          template_key: "future.thing",
          resource_type: "future_thing",
          resource_id: "0192f3a4-0000-7000-8000-00000000a001",
          title: "Something new",
        }),
      ]);
    renderWithIntl(<NotificationsScreen />);
    // The export opens its screen.
    expect(await screen.findByRole("link", { name: /Export ready/ })).toHaveAttribute(
      "href",
      expect.stringContaining("/exports/0192f3a4-0000-7000-8000-00000000e001"),
    );
    // A blocked file opens its document screen, which explains why (FR-DOC-002).
    expect(screen.getByRole("link", { name: /File blocked/ })).toHaveAttribute(
      "href",
      expect.stringContaining("/documents/0192f3a4-0000-7000-8000-00000000d001"),
    );
    // A resource type with no screen: no link, a plain "mark as read" button instead.
    expect(screen.getByRole("button", { name: "Mark as read: Something new" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Something new/ })).toBeNull();
    await userEvent.click(screen.getByRole("radio", { name: "Unread" }));
    await waitFor(() =>
      expect(
        stub
          .callsTo("GET /bff/api/v1/notifications")
          .some((call) => call.url.searchParams.get("unread") === "true"),
      ).toBe(true),
    );
  });
});

describe("notifications page, new ones while reading (FR-UI-028)", () => {
  it("offers them and shows them only when asked", async () => {
    let rows = [notification({ title: "First" })];
    stub.routes["GET /bff/api/v1/notifications"] = () => page(rows);
    const client = testQueryClient();
    // The bell in the top bar owns the count; keep it in the cache as it does.
    client.setQueryDefaults(NOTIFICATION_KEYS.unread, { gcTime: Infinity });
    client.setQueryData(NOTIFICATION_KEYS.unread, 1);
    renderWithIntl(<NotificationsScreen />, "en", client);
    await screen.findByText("First");
    expect(screen.queryByRole("button", { name: /new$/ })).toBeNull();
    rows = [notification({ id: "0192f3a4-0000-7000-8000-00000000e0a9", title: "Second" }), ...rows];
    act(() => void client.setQueryData(NOTIFICATION_KEYS.unread, 2));
    const show = await screen.findByRole("button", { name: "Show 1 new" });
    expect(screen.queryByText("Second")).toBeNull();
    await userEvent.click(show);
    expect(await screen.findByText("Second")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: /new$/ })).toBeNull());
  });
});

describe("notifications page, a failed next page (XO-05, FR-NOT-001)", () => {
  it("keeps the notifications already shown and offers Show more again", async () => {
    stub.routes["GET /bff/api/v1/notifications"] = (_request, url) =>
      url.searchParams.get("cursor")
        ? problem(502, "bad_gateway")
        : Response.json({
            data: [notification({ title: "First page item" })],
            next_cursor: "c2",
          });
    renderWithIntl(<NotificationsScreen />);
    await screen.findByText("First page item");
    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(() =>
      expect(
        stub
          .callsTo("GET /bff/api/v1/notifications")
          .some((call) => call.url.searchParams.get("cursor") === "c2"),
      ).toBe(true),
    );
    await screen.findByRole("alert");
    expect(screen.getByText("First page item")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show more" })).toBeEnabled();
  });
});

describe("notifications grouped by day (FR-NOT-001)", () => {
  it("keeps the API's newest-first order and splits at IST midnight", () => {
    const groups = groupByDay([
      notification({ id: "a", created_at: "2026-09-27T04:00:00Z" }),
      notification({ id: "b", created_at: "2026-09-26T19:00:00Z" }),
      notification({ id: "c", created_at: "2026-09-26T05:00:00Z" }),
    ]);
    expect(groups.map((g) => [g.day, g.items.map((i) => i.id)])).toEqual([
      ["27/09/2026", ["a", "b"]],
      ["26/09/2026", ["c"]],
    ]);
  });

  it("shows a day heading above each group, and 'Unread' as a segmented filter", async () => {
    stub.routes["GET /bff/api/v1/notifications"] = () =>
      page([notification({ title: "Export ready", created_at: "2026-09-26T05:00:00Z" })]);
    renderWithIntl(<NotificationsScreen />, "te");
    expect(await screen.findByRole("heading", { level: 2, name: "26/09/2026" })).toBeVisible();
    expect(screen.getByRole("radio", { name: "చదవనివి" })).not.toBeChecked();
    expect(intlErrors).toEqual([]);
  });
});

describe("what a notice is about, and many of one kind (FR-FIT-131)", () => {
  const task = (n: number, over: Record<string, unknown> = {}) =>
    notification({
      id: `0192f3a4-0000-7000-8000-00000000e1a${n}`,
      template_key: "task.assigned",
      title: "New task for you",
      body: "A task was given to you.",
      resource_type: "task",
      resource_id: `0192f3a4-0000-7000-8000-00000000e2a${n}`,
      about: `Synthetic task ${n}`,
      ...over,
    });

  it("names the task instead of the words that go with every one", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 1 });
    stub.routes["GET /bff/api/v1/notifications"] = () => page([task(1)]);
    renderWithIntl(<NotificationsScreen />);
    expect(await screen.findByText("Synthetic task 1")).toBeVisible();
    expect(screen.queryByText("A task was given to you.")).toBeNull();
  });

  it("from three of a kind in a day: one line that opens, all marked read with one press", async () => {
    stub.routes["GET /bff/api/v1/notifications/unread-count"] = () => Response.json({ count: 3 });
    stub.routes["GET /bff/api/v1/notifications"] = () =>
      page([task(1), notification({ title: "Something else" }), task(2), task(3)]);
    for (const n of [1, 2, 3]) {
      stub.routes[`POST /bff/api/v1/notifications/0192f3a4-0000-7000-8000-00000000e1a${n}/read`] =
        () => Response.json(task(n, { read_at: "2026-09-26T06:00:00Z" }));
    }
    renderWithIntl(<NotificationsScreen />);
    const line = await screen.findByText("New task for you: 3");
    expect(screen.getByText("Synthetic task 1, Synthetic task 2, Synthetic task 3")).toBeVisible();
    expect(screen.getByText("Something else")).toBeVisible();
    await userEvent.click(line);
    await userEvent.click(screen.getByRole("button", { name: "Mark these 3 as read" }));
    await waitFor(() =>
      expect(
        [1, 2, 3].map(
          (n) =>
            stub.callsTo(
              `POST /bff/api/v1/notifications/0192f3a4-0000-7000-8000-00000000e1a${n}/read`,
            ).length,
        ),
      ).toEqual([1, 1, 1]),
    );
  });

  it("two of a kind stay two lines, and other days are never mixed", () => {
    const rows = [task(1), task(2)];
    expect(sameKindTogether(rows)).toEqual([[rows[0]], [rows[1]]]);
    const three = [task(1), task(2), task(3)];
    expect(sameKindTogether(three)).toEqual([three]);
  });
});
