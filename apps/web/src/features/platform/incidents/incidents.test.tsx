import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installBffStub, page, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { messages, renderWithIntl, testQueryClient } from "@/test/render";
import {
  INCIDENT_KEYS,
  confirmationOf,
  reopenOf,
  type Incident,
  type IncidentDetail,
} from "./data";
import { incidentSummary } from "./schemas";
import { IncidentDetailScreen } from "./IncidentDetailScreen";
import { IncidentsScreen } from "./IncidentsScreen";
import { duplicateLandmarks } from "@/test/landmarks";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/platform/incidents",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

/**
 * Operator incident records (ADR-0050; FR-DPDP-030, FR-DPDP-031; SEC-029 two-person). The
 * clock is pinned. Synthetic data only; summaries hold categories and counts.
 */
const im = messages.en.platform.incidents;
const NOW = new Date("2026-10-21T06:00:00Z");
const INC = "0192f3a4-0000-7000-8000-00000000e001";
const OP = "0192f3a4-0000-7000-8000-0000000000f1";
const OTHER = "0192f3a4-0000-7000-8000-0000000000f2";
const T1 = "0192f3a4-0000-7000-8000-000000000001";
let stub: BffStub;

function incident(extra: Partial<Incident> = {}): Incident {
  return {
    id: INC,
    opened_at: "2026-10-21T04:00:00Z",
    is_drill: false,
    severity: "P2",
    status: "open",
    summary: "Contact details of about 300 parents in 2 schools",
    cert_in_required: true,
    cert_in_due_at: "2026-10-21T10:00:00Z",
    cert_in_reported_at: null,
    lead_operator_id: OP,
    created_by: OP,
    created_at: "2026-10-21T04:05:00Z",
    confirmed_by: null,
    first_confirmed_at: null,
    second_confirmed_by: null,
    confirmed_at: null,
    confirm_by: null,
    schools_count: 2,
    schools_notified: 1,
    reopen_count: 0,
    last_reopened_at: null,
    close_blocked_by: ["incident_cert_in_unreported"],
    version: 5,
    ...extra,
  };
}

function detail(extra: Partial<IncidentDetail> = {}): IncidentDetail {
  return {
    ...incident(),
    schools: [
      {
        tenant_id: T1,
        school_name: "Sri Venkateswara Vidya Niketan English Medium High School, Kakinada",
        tenant_code: "svvn-kakinada",
        mode: "shared",
        categories: ["contact"],
        approx_people: 300,
        window_from: null,
        window_to: null,
        school_notified_at: null,
        pulled_at: null,
        notice_due_at: null,
        reopen_pulled: 0,
        reopen_pulled_at: null,
      },
    ],
    ...extra,
  };
}

function setPermissions(permissions: readonly string[]) {
  stub.routes["GET /bff/api/v1/platform/me"] = () =>
    Response.json({ operator_id: OP, roles: ["platform_owner"], permissions, step_up_fresh: true });
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  stub = installBffStub("operator");
  stub.routes["GET /bff/api/v1/platform/tenants"] = () => page([]);
});
afterEach(() => {
  uninstallBffStub();
  vi.useRealTimers();
});

describe("summary: categories and counts only (FR-DPDP-030)", () => {
  it("refuses long digit runs and e-mail addresses, accepts counts", () => {
    expect(incidentSummary.safeParse("Phones like 9876543210 leaked").success).toBe(false);
    expect(incidentSummary.safeParse("Mail to parent@example.com exposed").success).toBe(false);
    expect(incidentSummary.safeParse("Contact details of about 300 parents").success).toBe(true);
  });

  it("the form explains why before anything is sent", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes["GET /bff/api/v1/platform/incidents"] = () => page([]);
    const user = userEvent.setup();
    renderWithIntl(<IncidentsScreen />);
    await user.click(await screen.findByRole("button", { name: im.open }));
    const dialog = screen.getByRole("dialog", { name: im.openTitle });
    await user.selectOptions(within(dialog).getByLabelText(im.severityLabel), "P1");
    await user.type(
      within(dialog).getByLabelText(im.summaryLabel),
      "Parent phone 9876543210 seen by another school",
    );
    await user.click(within(dialog).getByRole("button", { name: im.open }));
    expect(
      await within(dialog).findByText(messages.en.validation.summaryPersonalData),
    ).toBeInTheDocument();
    expect(stub.callsTo("POST /bff/api/v1/platform/incidents")).toEqual([]);
  });
});

describe("incident list", () => {
  it("shows the CERT-In clock and how many schools were told", async () => {
    setPermissions(["platform.incidents.read"]);
    stub.routes["GET /bff/api/v1/platform/incidents"] = () => page([incident()]);
    renderWithIntl(<IncidentsScreen />);
    expect(await screen.findByText("Report due in 4 h")).toBeInTheDocument();
    expect(screen.getByText("1 of 2 told")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.open })).toBeNull();
  });

  it("an operator without the incident role is told so", async () => {
    setPermissions(["platform.tenants.read"]);
    renderWithIntl(<IncidentsScreen />);
    expect(await screen.findByText(im.noPermissionTitle)).toBeInTheDocument();
  });
});

describe("two-person confirmation (SEC-029)", () => {
  it("knows who confirmed first", () => {
    const waiting = incident({ confirmed_by: OP, confirm_by: "2026-10-22T06:00:00Z" });
    expect(confirmationOf(waiting, OP)).toEqual({
      state: "waiting",
      mine: true,
      by: "2026-10-22T06:00:00Z",
    });
    expect(confirmationOf(waiting, OTHER)).toMatchObject({ state: "waiting", mine: false });
    expect(confirmationOf(incident(), OP)).toEqual({ state: "none" });
  });

  it("after my confirmation it waits for a second operator, with no second button for me", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(
        detail({
          confirmed_by: OP,
          first_confirmed_at: "2026-10-21T05:00:00Z",
          confirm_by: "2026-10-22T05:00:00Z",
        }),
      );
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(
      await screen.findByText(/Waiting for a second operator, by 22\/10\/2026/),
    ).toBeInTheDocument();
    expect(screen.getByText(im.youConfirmed)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.confirmSecond })).toBeNull();
  });

  it("FR-PLT-142: whoever confirmed first can withdraw, and nobody else is offered it", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    const url = `POST /bff/api/v1/platform/incidents/${INC}/confirm:withdraw`;
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ confirmed_by: OP, confirm_by: "2026-10-22T05:00:00Z" }));
    stub.routes[url] = () => Response.json(detail());
    const user = userEvent.setup();
    const view = renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.withdrawConfirmation }));
    const dialog = screen.getByRole("dialog", { name: im.withdrawConfirmationTitle });
    await user.click(within(dialog).getByRole("button", { name: im.withdrawConfirmation }));
    await waitFor(() => expect(stub.callsTo(url)).toHaveLength(1));
    view.unmount();
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ confirmed_by: OTHER, confirm_by: "2026-10-22T05:00:00Z" }));
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(await screen.findByRole("button", { name: im.confirmSecond })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.withdrawConfirmation })).toBeNull();
  });

  it("FR-PLT-142: an expired first confirmation is said to be over and can be given again", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ confirmed_by: OP, confirm_by: "2026-10-20T05:00:00Z" }));
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(
      await screen.findByText(/The first confirmation expired on 20\/10\/2026/),
    ).toBeInTheDocument();
    // The same operator who confirmed before may start over.
    expect(screen.getByRole("button", { name: im.confirm })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.confirmSecond })).toBeNull();
    expect(screen.queryByText(im.youConfirmed)).toBeNull();
  });

  it("another operator confirms second; a refusal is explained", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ confirmed_by: OTHER, confirm_by: "2026-10-22T05:00:00Z" }));
    stub.routes[`POST /bff/api/v1/platform/incidents/${INC}/confirm`] = () =>
      problem(409, "same_operator");
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.confirmSecond }));
    const dialog = screen.getByRole("dialog", { name: im.confirmSecondTitle });
    await user.click(within(dialog).getByRole("button", { name: im.confirmSecond }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/platform/incidents/${INC}/confirm`)).toHaveLength(1),
    );
    // FR-QA5-123: the confirmation names the incident (and its schools) as read.
    expect(
      stub
        .callsTo(`POST /bff/api/v1/platform/incidents/${INC}/confirm`)[0]
        ?.headers.get("if-match"),
    ).toBe('"5"');
    expect(
      await within(dialog).findByText(messages.en.errors.api.same_operator.title),
    ).toBeInTheDocument();
  });

  it("the CERT-In report is recorded with If-Match", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(detail());
    stub.routes[`PATCH /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ cert_in_reported_at: "2026-10-21T05:30:00Z", version: 6 }));
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.recordReport }));
    const dialog = screen.getByRole("dialog", { name: im.recordReportTitle });
    await user.click(within(dialog).getByRole("button", { name: im.recordReport }));
    await waitFor(() =>
      expect(stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`)).toHaveLength(1),
    );
    const call = stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`)[0];
    expect(call?.headers.get("if-match")).toBe('"5"');
    expect(JSON.parse(call?.body ?? "{}")).toHaveProperty("cert_in_reported_at");
  });

  it("the CERT-In report time starts at the time the dialog opens, not the page (FR-UX-AUD-029)", async () => {
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-10-21T04:30:00Z") });
    try {
      setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
      stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(detail());
      const user = userEvent.setup();
      renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
      const open = await screen.findByRole("button", { name: im.recordReport });
      vi.setSystemTime(new Date("2026-10-21T10:00:00Z"));
      await user.click(open);
      expect(screen.getByLabelText(im.reportedAt)).toHaveValue("2026-10-21T15:30");
    } finally {
      vi.useRealTimers();
    }
  });

  it("the add-school window fields say they are IST like the other times (FR-DPDP-030)", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(detail());
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.addSchool }));
    const dialog = screen.getByRole("dialog", { name: im.addSchoolTitle });
    for (const label of [im.windowFrom, im.windowTo]) {
      expect(within(dialog).getByLabelText(label)).toHaveAccessibleDescription(
        expect.stringContaining(messages.en.common.istHint),
      );
    }
  });

  it("the dialogs send the version read when they opened, not a background reload's (AA-13)", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    let version = 5;
    const confirmed = { confirmed_at: "2026-10-21T05:00:00Z" };
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ ...confirmed, version }));
    stub.routes[`PATCH /bff/api/v1/platform/incidents/${INC}`] = () => problem(412, "stale");
    const client = testQueryClient();
    const user = userEvent.setup();
    const cachedVersion = () =>
      client.getQueryData<IncidentDetail>(INCIDENT_KEYS.detail(INC))?.version;
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />, "en", client);
    const cases: [string, string, (dialog: HTMLElement) => Promise<void>][] = [
      [im.changeStatus, im.changeStatusTitle, async () => {}],
      [im.recordReport, im.recordReportTitle, async () => {}],
      [
        im.recordNotified,
        im.recordNotifiedTitle,
        async (dialog) => {
          await user.click(within(dialog).getAllByRole("checkbox")[0]!);
        },
      ],
    ];
    for (const [button, title, fill] of cases) {
      version = 5;
      await client.invalidateQueries();
      await waitFor(() => expect(cachedVersion()).toBe(5));
      await user.click(await screen.findByRole("button", { name: button }));
      const dialog = screen.getByRole("dialog", { name: title });
      // Someone else saves meanwhile: the page reloads underneath the open dialog.
      version = 9;
      await client.invalidateQueries();
      await waitFor(() => expect(cachedVersion()).toBe(9));
      await fill(dialog);
      const sent = stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`).length;
      await user.click(within(dialog).getByRole("button", { name: button }));
      await waitFor(() =>
        expect(stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`)).toHaveLength(sent + 1),
      );
      const call = stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`)[sent];
      expect(call?.headers.get("if-match"), button).toBe('"5"');
      await user.keyboard("{Escape}");
    }
  });
});

describe("a closed incident is locked; reopening takes two operators (D48)", () => {
  const closed = (extra: Partial<IncidentDetail> = {}) =>
    detail({ status: "closed", confirmed_at: "2026-10-21T05:00:00Z", ...extra });
  const waiting = (by: string) =>
    closed({
      reopen_requested_by: by,
      reopen_requested_at: "2026-10-21T05:30:00Z",
      reopen_confirm_by: "2026-10-24T05:30:00Z",
      reopen_reason: "A second school reported the same exposure",
    });

  it("knows who asked to reopen", () => {
    expect(reopenOf(waiting(OP), OP)).toMatchObject({ state: "waiting", mine: true });
    expect(reopenOf(waiting(OP), OTHER)).toMatchObject({ state: "waiting", mine: false });
    expect(reopenOf(closed(), OP)).toEqual({ state: "none" });
    expect(reopenOf(incident({ reopen_requested_by: OP }), OP)).toEqual({ state: "none" });
  });

  it("shows a closed incident read-only, with only the reopen request", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(closed());
    stub.routes[`POST /bff/api/v1/platform/incidents/${INC}/reopen`] = () =>
      Response.json(waiting(OP));
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(await screen.findByText(im.closedLocked)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.changeStatus })).toBeNull();
    expect(screen.queryByRole("button", { name: im.recordReport })).toBeNull();
    expect(screen.queryByRole("button", { name: im.recordNotified })).toBeNull();
    expect(screen.queryByRole("button", { name: im.confirmReopen })).toBeNull();
    await user.click(screen.getByRole("button", { name: im.requestReopen }));
    const dialog = screen.getByRole("dialog", { name: im.requestReopenTitle });
    const reason = within(dialog).getByLabelText(im.reopenReasonLabel);
    await user.type(reason, "Parent 9876543210 called again");
    await user.click(within(dialog).getByRole("button", { name: im.requestReopen }));
    expect(
      await within(dialog).findByText(messages.en.validation.summaryPersonalData),
    ).toBeInTheDocument();
    expect(stub.callsTo(`POST /bff/api/v1/platform/incidents/${INC}/reopen`)).toEqual([]);
    await user.clear(reason);
    await user.type(reason, "A second school reported the same exposure");
    await user.click(within(dialog).getByRole("button", { name: im.requestReopen }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/platform/incidents/${INC}/reopen`)).toHaveLength(1),
    );
    const call = stub.callsTo(`POST /bff/api/v1/platform/incidents/${INC}/reopen`)[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      reason: "A second school reported the same exposure",
    });
  });

  it("the operator who asked sees no confirm button but can withdraw", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(waiting(OP));
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(await screen.findByText(im.youRequestedReopen)).toBeInTheDocument();
    expect(screen.getByText(/A second school reported the same exposure/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.confirmReopen })).toBeNull();
    expect(screen.queryByRole("button", { name: im.requestReopen })).toBeNull();
    expect(screen.getByRole("button", { name: im.withdrawReopen })).toBeInTheDocument();
  });

  it("FR-PLT-142: an expired reopen request does not stand in the way of a new one", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json({ ...waiting(OTHER), reopen_confirm_by: "2026-10-20T05:30:00Z" });
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(await screen.findByText(/The last reopen request expired on/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: im.requestReopen })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.confirmReopen })).toBeNull();
  });

  it("a different operator confirms; a refusal is explained", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(waiting(OTHER));
    stub.routes[`POST /bff/api/v1/platform/incidents/${INC}/reopen:confirm`] = () =>
      problem(409, "approver_not_eligible");
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.confirmReopen }));
    const dialog = screen.getByRole("dialog", { name: im.confirmReopenTitle });
    await user.click(within(dialog).getByRole("button", { name: im.confirmReopen }));
    await waitFor(() =>
      expect(
        stub.callsTo(`POST /bff/api/v1/platform/incidents/${INC}/reopen:confirm`),
      ).toHaveLength(1),
    );
    expect(
      await within(dialog).findByText(messages.en.errors.api.approver_not_eligible.title),
    ).toBeInTheDocument();
    // FR-QA5-168: the confirmation names the request on screen.
    const [call] = stub.callsTo(`POST /bff/api/v1/platform/incidents/${INC}/reopen:confirm`);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ requested_at: "2026-10-21T05:30:00Z" });
  });

  it("a reader sees the closed state and no reopen actions", async () => {
    setPermissions(["platform.incidents.read"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () => Response.json(waiting(OTHER));
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(await screen.findByText(im.closedLocked)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: im.confirmReopen })).toBeNull();
    expect(screen.queryByRole("button", { name: im.withdrawReopen })).toBeNull();
  });
});

describe("close gate and reopen propagation (D49)", () => {
  it("the status dialog says why closing would be refused before anything is sent", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(
        detail({
          close_blocked_by: ["incident_cert_in_unreported", "incident_school_not_notified"],
        }),
      );
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.changeStatus }));
    const dialog = screen.getByRole("dialog", { name: im.changeStatusTitle });
    expect(within(dialog).getByText(im.closeBlockedTitle)).toBeInTheDocument();
    expect(
      within(dialog).getByText(im.closeBlocked.incident_cert_in_unreported),
    ).toBeInTheDocument();
    expect(
      within(dialog).getByText(im.closeBlocked.incident_school_not_notified),
    ).toBeInTheDocument();
    expect(stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`)).toEqual([]);
  });

  it("nothing is shown when the incident can be closed; a refusal is still explained", async () => {
    setPermissions(["platform.incidents.read", "platform.incidents.manage"]);
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json(detail({ close_blocked_by: [] }));
    stub.routes[`PATCH /bff/api/v1/platform/incidents/${INC}`] = () =>
      problem(409, "incident_school_not_notified");
    const user = userEvent.setup();
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    await user.click(await screen.findByRole("button", { name: im.changeStatus }));
    const dialog = screen.getByRole("dialog", { name: im.changeStatusTitle });
    expect(within(dialog).queryByText(im.closeBlockedTitle)).toBeNull();
    await user.selectOptions(within(dialog).getByLabelText(im.colStatus), "closed");
    await user.click(within(dialog).getByRole("button", { name: im.changeStatus }));
    await waitFor(() =>
      expect(stub.callsTo(`PATCH /bff/api/v1/platform/incidents/${INC}`)).toHaveLength(1),
    );
    expect(
      await within(dialog).findByText(im.errors.incident_school_not_notified.title),
    ).toBeInTheDocument();
  });

  it("shows whether each school has received the reopen", async () => {
    setPermissions(["platform.incidents.read"]);
    const base = detail();
    const first = base.schools[0]!;
    stub.routes[`GET /bff/api/v1/platform/incidents/${INC}`] = () =>
      Response.json({
        ...base,
        reopen_count: 1,
        last_reopened_at: "2026-10-21T05:00:00Z",
        schools: [
          { ...first, reopen_pulled: 1, reopen_pulled_at: "2026-10-21T05:01:00Z" },
          { ...first, tenant_id: OTHER, tenant_code: "other-school" },
        ],
      });
    renderWithIntl(<IncidentDetailScreen incidentId={INC} />);
    expect(await screen.findByText(/Reopen received 21\/10\/2026/)).toBeInTheDocument();
    expect(screen.getByText(im.reopenNotPulled)).toBeInTheDocument();
    // WA-03 (axe landmark-unique): no two landmarks share a role and a name.
    expect(await duplicateLandmarks()).toEqual([]);
  });
});
