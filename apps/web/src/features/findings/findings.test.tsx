import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  CSRF,
  installBffStub,
  page,
  problem,
  uninstallBffStub,
  type BffStub,
} from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl, testQueryClient } from "@/test/render";
import { ToastProvider } from "@/components/ui/Toaster";
import { finding, me, SECTION, STUDENT, structureRoutes } from "@/test/school-fixtures";
import { FindingDetailScreen } from "./FindingDetailScreen";
import { FindingsScreen } from "./FindingsScreen";
import { findingHref, findingsHref, findingsQuery, parseFindingFilters } from "./filters";
import { RulesScreen } from "./RulesScreen";
import { RunChecksDialog, RunProgress, runPollDelay } from "./RunChecks";

const replace = vi.hoisted(() => vi.fn());
const push = vi.hoisted(() => vi.fn());

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/findings",
    useRouter: () => ({ push, replace, refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const READ = ["dq.findings.read", "student.read_basic"];
let stub: BffStub;

function common(permissions: string[]) {
  Object.assign(stub.routes, structureRoutes());
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/dq/rules"] = () => Response.json([]);
  stub.routes["GET /bff/api/v1/dq/profiles"] = () =>
    Response.json([
      {
        key: "cisce-registration-2026",
        version: 1,
        label_en: "CISCE registration 2026",
        label_te: "CISCE నమోదు 2026",
        required_fields: ["full_name"],
        needs_apaar: true,
      },
    ]);
  stub.routes["GET /bff/api/v1/attributes"] = () =>
    Response.json([
      {
        key: "date_of_birth",
        data_type: "date",
        classification: "C3",
        is_identity: true,
        label_en: "Date of birth",
        label_te: "పుట్టిన తేదీ",
        sort_order: 2,
        allowed_sources: null,
        allowed_values: null,
        precedence: [],
        is_global: true,
      },
    ]);
  stub.routes["GET /bff/api/v1/dq/summary"] = () =>
    Response.json({
      profile_key: null,
      blockers: 1,
      warnings: 1,
      students_with_blockers: 1,
      by_severity: {},
      by_rule: [],
      last_run: null,
    });
}

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  // Every string the screens showed exists in the catalogue (NFR-I18N-001).
  expect(intlErrors).toEqual([]);
});

describe("findings filters (US-501)", () => {
  it("defaults to unresolved findings and drops unknown values", () => {
    const filters = parseFindingFilters({
      status: "bogus",
      severity: ["blocker", "nope"],
      rule_id: "DQ-999",
      section_id: "not-a-uuid",
      student_id: STUDENT,
    });
    expect(filters).toEqual({
      status: ["open", "reopened", "needs_confirmation"],
      severity: ["blocker"],
      ruleId: null,
      profileKey: null,
      sectionId: null,
      studentId: STUDENT,
      matchClass: null,
      byStudent: false,
    });
    expect(findingsQuery(filters)).toEqual({
      status: ["open", "reopened", "needs_confirmation"],
      severity: ["blocker"],
      student_id: STUDENT,
    });
  });
});

describe("findings list (US-501 AC1/AC2, FR-DQ-006)", () => {
  it("separates blockers from warnings, shows masked values, the explanation and the fix", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () =>
      page([
        finding(),
        finding({
          id: "0192f3a4-0000-7000-8000-00000000f002",
          severity: "low",
          blocker: false,
          rule_id: "DQ-007",
          explanation: {
            code: "X",
            en: "Initials used instead of the surname.",
            te: "ఇంటి పేరు బదులు పొడి అక్షరాలు.",
          },
          routes: [],
          values: [
            {
              attribute_key: "full_name",
              source: "udise_plus",
              value_id: "0192f3a4-0000-7000-8000-00000000a009",
              masked: "A. T.",
              value: "A. Test",
              sensitive: false,
            },
          ],
        }),
      ]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    const blockers = await screen.findByRole("region", { name: "1 blocker" });
    expect(within(blockers).getByText("Asha Test")).toBeInTheDocument();
    expect(within(blockers).getByText("••/••/2012")).toBeInTheDocument();
    expect(within(blockers).getAllByText(/hidden to protect personal details/).length).toBe(2);
    expect(
      within(blockers).getByText("How to fix: Correct the school record with a change request."),
    ).toBeInTheDocument();
    const warnings = screen.getByRole("region", { name: "1 warning" });
    expect(within(warnings).getByText("A. Test")).toBeInTheDocument();
    // Status filter defaults to unresolved (the API's default too).
    const call = stub.callsTo("GET /bff/api/v1/dq/findings")[0];
    expect(call?.url.searchParams.getAll("status")).toEqual([
      "open",
      "reopened",
      "needs_confirmation",
    ]);
  });

  it("FR-DDA-350: a list longer than one page counts every problem in its headings and never says there are no warnings", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        profile_key: null,
        blockers: 130,
        warnings: 45,
        students_with_blockers: 90,
        by_severity: { blocker: 130, high: 0, medium: 0, low: 45 },
        by_rule: [],
        last_run: null,
      });
    stub.routes["GET /bff/api/v1/dq/findings"] = () =>
      Response.json({ data: [finding()], next_cursor: "next" });
    const { unmount } = renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByRole("region", { name: "130 blockers" })).toBeInTheDocument();
    const warnings = screen.getByRole("region", { name: "45 warnings" });
    expect(within(warnings).queryByText("No warnings in this list.")).not.toBeInTheDocument();
    expect(
      within(warnings).getAllByText(
        "Warnings come after the blockers. Choose Show more to reach them.",
      )[0],
    ).toBeInTheDocument();
    unmount();

    // Narrowed by a check, the summary's numbers are not this list's: no number at all.
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({ rule_id: "DQ-001" })} />);
    expect(await screen.findByRole("region", { name: "Blockers" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Warnings" })).toBeInTheDocument();
  });

  it("shows the explanation in Telugu for Telugu readers", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([finding()]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />, "te");
    expect(
      await screen.findByText("రిజిస్టర్‌లో మరియు జనన ధృవీకరణ పత్రంలో పుట్టిన తేదీ వేరుగా ఉంది."),
    ).toBeInTheDocument();
  });

  it("shows only the counts the API returns, and filters one severity at a time (NFR-A11Y-001)", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        profile_key: null,
        blockers: 1,
        warnings: 1,
        students_with_blockers: 1,
        by_severity: { blocker: 1, low: 1 },
        by_rule: [],
        last_run: null,
      });
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([finding()]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({ severity: "blocker" })} />);
    const summary = await screen.findByLabelText("Summary");
    await waitFor(() => expect(within(summary).getAllByText("1")).toHaveLength(3));
    // Counts stand on the severity buttons; severities with no findings get no invented zero.
    const severities = screen.getByRole("group", { name: "Severity" });
    expect(within(severities).getByRole("radio", { name: "Low 1" })).toBeInTheDocument();
    expect(within(severities).getByRole("radio", { name: "Medium" })).toBeInTheDocument();
    expect(screen.getByText("Not checked yet")).toBeInTheDocument();
    const severity = screen.getByRole("group", { name: "Severity" });
    expect(within(severity).getByRole("radio", { name: "Blocker 1" })).toBeChecked();
    expect(within(severity).getByRole("radio", { name: "All" })).not.toBeChecked();
    // The active filter shows as a chip (the default status filter does not).
    expect(
      screen.getByRole("button", { name: "Remove filter Severity: Blocker" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove filter Status/ })).toBeNull();
  });

  it("removing a filter chip opens the same list without that filter", () => {
    const filters = parseFindingFilters({
      status: ["open", "resolved"],
      severity: ["blocker", "high"],
      rule_id: "DQ-003",
      student_id: STUDENT,
    });
    expect(findingsHref(filters, "severity")).toBe(
      `/findings?status=open&status=resolved&rule_id=DQ-003&student_id=${STUDENT}`,
    );
    expect(findingsHref(filters, "status")).toBe(
      `/findings?severity=blocker&severity=high&rule_id=DQ-003&student_id=${STUDENT}`,
    );
    expect(findingsHref(parseFindingFilters({}))).toBe("/findings");
  });

  it("FR-UI-080: one press shows one severity; counts stand only beside the list they count", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/summary"] = () =>
      Response.json({
        profile_key: null,
        blockers: 3,
        warnings: 1,
        students_with_blockers: 2,
        by_severity: { blocker: 3 },
        by_rule: [],
        last_run: null,
      });
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([finding()]);
    const { unmount } = renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    await userEvent.click(await screen.findByRole("radio", { name: "Blocker 3" }));
    expect(replace).toHaveBeenLastCalledWith("/findings?severity=blocker", { scroll: false });
    unmount();
    // One student's problems: the school's counts are not this list's, so none is shown.
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({ student_id: STUDENT })} />);
    expect(await screen.findByRole("region", { name: "1 blocker" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "Blocker" })).toBeInTheDocument();
  });

  it("FR-UI-080: shows days and codes as people write them and opens the problem by the student's name", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () =>
      page([
        finding({
          values: [
            {
              attribute_key: "date_of_birth",
              source: "admission_register",
              value_id: "0192f3a4-0000-7000-8000-00000000a008",
              masked: "••/••/2014",
              value: "2014-06-12",
              sensitive: false,
            },
          ],
        }),
      ]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByText("12/06/2014")).toBeInTheDocument();
    expect(screen.queryByText("2014-06-12")).toBeNull();
    expect(screen.getByRole("link", { name: /^Asha Test/ })).toHaveAttribute(
      "href",
      "/findings/0192f3a4-0000-7000-8000-00000000f001?from=list",
    );
  });

  it("says what to do when nothing is found", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByText("No problems found")).toBeInTheDocument();
  });

  it("offers a check run only to people who may resolve findings (read-only holders read)", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([]);
    const { unmount } = renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByText("No problems found")).toBeInTheDocument();
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    expect(screen.queryByRole("button", { name: "Check now" })).not.toBeInTheDocument();
    unmount();
    common([...READ, "dq.findings.resolve"]);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByRole("button", { name: "Check now" })).toBeInTheDocument();
  });
});

describe("finding detail (US-502, FR-DQ-020)", () => {
  function detail(permissions: string[], overrides = {}) {
    common(permissions);
    stub.routes["GET /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001"] = () =>
      Response.json(finding(overrides));
    stub.routes["GET /bff/api/v1/change-requests"] = () => page([]);
  }

  it("resolving needs a note or a request, and sends If-Match with the finding's version", async () => {
    // A high (not blocker) finding: resolving it needs only dq.findings.resolve (DL-06).
    detail([...READ, "dq.findings.resolve"], { severity: "high", blocker: false });
    stub.routes["POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/resolve"] = () =>
      Response.json(finding({ status: "resolved" }));
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    await userEvent.click(await screen.findByRole("button", { name: "Resolve" }));
    const dialog = screen.getByRole("dialog", { name: "Resolve this problem" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Resolve" }));
    expect(within(dialog).getByLabelText("What was done")).toHaveAttribute("aria-invalid", "true");
    expect(
      stub.callsTo("POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/resolve"),
    ).toHaveLength(0);

    await userEvent.type(within(dialog).getByLabelText("What was done"), "Checked the register.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Resolve" }));
    await waitFor(() =>
      expect(
        stub.callsTo("POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/resolve"),
      ).toHaveLength(1),
    );
    const call = stub.callsTo(
      "POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/resolve",
    )[0];
    expect(call?.headers.get("if-match")).toBe('W/"3"');
    expect(call?.headers.get("x-csrf-token")).toBe(CSRF);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      note: "Checked the register.",
      change_request_id: null,
    });
  });

  it("explains the finding in English only while Telugu is switched off (ADR-0036)", async () => {
    detail(READ);
    const { container } = renderWithIntl(
      <FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />,
    );
    expect(await screen.findByText("Problem DQ-003")).toBeInTheDocument();
    // The values side by side: one column per source.
    const sources = screen.getByRole("list", { name: "Values from each source" });
    expect(within(sources).getAllByRole("listitem").length).toBeGreaterThan(0);
    expect(container.textContent ?? "").not.toMatch(/Telugu|[ఀ-౿]/);
    expect(container.querySelector("[lang='te']")).toBeNull();
  });

  it("shows the Telugu explanation beside the English one when Telugu is switched on (ADR-0036)", async () => {
    detail(READ);
    const { container } = renderWithIntl(
      <FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />,
      { telugu: true },
    );
    expect(await screen.findByText("Problem DQ-003")).toBeInTheDocument();
    expect(container.querySelector("[lang='te']")?.textContent ?? "").toMatch(/[ఀ-౿]/);
  });

  it("offers no actions without permission, and never a way to edit the record", async () => {
    detail(READ);
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    expect(await screen.findByText("Problem DQ-003")).toBeInTheDocument();
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
    expect(screen.queryByRole("button", { name: "Resolve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Accept as it is" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Request a correction" })).not.toBeInTheDocument();
  });

  it("links to a change request for school-record problems when the user may request one", async () => {
    detail([...READ, "student.identity_change.request"]);
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    const link = await screen.findByRole("link", { name: "Request a correction" });
    expect(link.getAttribute("href")).toBe(
      `/change-requests/new?student_id=${STUDENT}&finding_id=0192f3a4-0000-7000-8000-00000000f001&attribute_key=date_of_birth`,
    );
  });

  it("hides resolve on a blocker from a clerk who may not waive, and says who can (DL-06)", async () => {
    detail([...READ, "dq.findings.resolve"], { severity: "blocker", rule_id: "DQ-002" });
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    expect(await screen.findByTestId("blocker-resolve-hint")).toHaveTextContent(
      /office admin or principal can resolve or accept it/,
    );
    expect(screen.queryByRole("button", { name: "Resolve" })).not.toBeInTheDocument();
  });

  it("resolving a blocker asks a waive holder to confirm it's them (DL-06)", async () => {
    detail([...READ, "dq.findings.resolve", "dq.findings.waive"], {
      severity: "blocker",
      rule_id: "DQ-002",
    });
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    await userEvent.click(await screen.findByRole("button", { name: "Resolve" }));
    const dialog = screen.getByRole("dialog", { name: "Resolve this problem" });
    expect(within(dialog).getByText(/stops certificates and submissions/)).toBeInTheDocument();
    expect(within(dialog).getByText(/you may be asked for your password/)).toBeInTheDocument();
    expect(screen.queryByTestId("blocker-resolve-hint")).not.toBeInTheDocument();
  });

  it("a blocker waiting for confirmation explains why and lets a waive holder confirm it (A-01)", async () => {
    detail([...READ, "dq.findings.resolve", "dq.findings.waive"], {
      severity: "blocker",
      rule_id: "DQ-002",
      status: "needs_confirmation",
    });
    stub.routes["POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/resolve"] = () =>
      Response.json(finding({ status: "resolved", severity: "blocker", rule_id: "DQ-002" }));
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    expect(await screen.findByTestId("needs-confirmation")).toHaveTextContent(
      /changed without evidence/,
    );
    expect(screen.getAllByText("Needs confirmation").length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Resolve" }));
    const dialog = screen.getByRole("dialog", { name: "Resolve this problem" });
    await userEvent.type(within(dialog).getByLabelText("What was done"), "Checked the card.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Resolve" }));
    await waitFor(() =>
      expect(
        stub.callsTo("POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/resolve"),
      ).toHaveLength(1),
    );
  });

  it("accepting (waive) warns about step-up and explains finding_not_open", async () => {
    detail([...READ, "dq.findings.waive"]);
    stub.routes["POST /bff/api/v1/dq/findings/0192f3a4-0000-7000-8000-00000000f001/waive"] = () =>
      problem(409, "finding_not_open");
    renderWithIntl(<FindingDetailScreen findingId="0192f3a4-0000-7000-8000-00000000f001" />);
    await userEvent.click(await screen.findByRole("button", { name: "Accept as it is" }));
    const dialog = screen.getByRole("dialog", { name: "Accept this problem as it is" });
    expect(within(dialog).getByText(/you may be asked for your password/)).toBeInTheDocument();
    await userEvent.type(
      within(dialog).getByLabelText("Why is it right as it is?"),
      "Known spelling",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Accept as it is" }));
    expect(await within(dialog).findByText("This problem is already closed")).toBeInTheDocument();
  });
});

describe("run checks (FR-DQ-002)", () => {
  it("backs off while polling, up to 15 seconds", () => {
    expect(runPollDelay(0)).toBe(2000);
    expect(runPollDelay(1)).toBe(3000);
    expect(runPollDelay(20)).toBe(15_000);
  });

  it("starts a check for the ticked sections with an Idempotency-Key", async () => {
    common([...READ, "dq.findings.resolve"]);
    stub.routes["POST /bff/api/v1/dq/runs"] = () =>
      Response.json(
        {
          id: "0192f3a4-0000-7000-8000-00000000ab01",
          trigger: "manual",
          event_type: null,
          status: "completed",
          profile_key: null,
          scope: {},
          stats: { students: 40, blockers: 2, warnings: 5, new: 3, reopened: 1, cleared: 0 },
          created_at: "2026-09-26T05:00:00Z",
          started_at: "2026-09-26T05:00:00Z",
          finished_at: "2026-09-26T05:00:02Z",
          error_code: null,
        },
        { status: 202 },
      );
    renderWithIntl(<RunChecksDialog />);
    await userEvent.click(screen.getByRole("button", { name: "Check now" }));
    const dialog = screen.getByRole("dialog", { name: "Check student records" });
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: "Class 9 · A" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Start check" }));
    expect(
      await within(dialog).findByText("40 students checked: 2 blockers and 5 warnings."),
    ).toBeInTheDocument();
    const call = stub.callsTo("POST /bff/api/v1/dq/runs")[0];
    expect(call?.headers.get("idempotency-key")).toMatch(/[0-9a-f-]{36}/);
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      scope: { section_ids: [SECTION] },
      profile_key: null,
    });
  });
});

describe("rules (FR-DQ-001)", () => {
  it("lists the checks in the reader's language", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/rules"] = () =>
      Response.json([
        {
          id: "DQ-003",
          version: 1,
          check: "cross_source",
          scope: "student",
          attribute_keys: ["date_of_birth"],
          sources: ["admission_register", "birth_certificate"],
          requires_profile: false,
          severity: { mode: "fixed", level: "blocker", floor: null, cap: null },
          explanation: { code: "DQ-003", en: "Dates of birth agree.", te: "పుట్టిన తేదీలు ఒకటే." },
          routes: [],
        },
      ]);
    renderWithIntl(<RulesScreen />, "te");
    expect(await screen.findByText("పుట్టిన తేదీలు ఒకటే.")).toBeInTheDocument();
    expect(screen.getByText("పుట్టిన తేదీ")).toBeInTheDocument();
  });
});

/** The page re-renders with new URL filters (a chip is a client navigation). */
function Refiltered({ before, after }: { before: object; after: object }) {
  const [params, setParams] = useState(before);
  return (
    <>
      <button type="button" onClick={() => setParams(after)}>
        new url
      </button>
      <FindingsScreen filters={parseFindingFilters({ ...params })} />
    </>
  );
}

describe("findings list on a bad connection and after a chip is removed", () => {
  it("says the list could not be loaded, never that there is nothing to fix (FR-UX-OFF-001)", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => problem(503, "service_unavailable");
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByText(messages.en.common.loadErrorTitle)).toBeInTheDocument();
    expect(screen.queryByText(messages.en.findings.emptyTitle)).not.toBeInTheDocument();
  });

  it("the filter form shows only the filters that remain (FR-UX-OFF-004)", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([]);
    renderWithIntl(
      <Refiltered
        before={{ severity: "blocker", rule_id: "DQ-001" }}
        after={{ severity: "blocker" }}
      />,
    );
    const rule = () =>
      screen.getByRole<HTMLSelectElement>("combobox", { name: messages.en.findings.filterRule });
    expect(rule().value).toBe("DQ-001");
    await userEvent.setup().click(screen.getByRole("button", { name: "new url" }));
    expect(rule().value).toBe("");
  });
});

describe("what finished checks and decided findings refresh (FR-UX-OFF-031)", () => {
  const RUN = "0192f3a4-0000-7000-8000-00000000e501";

  it("a queued check refreshes the readiness figures once it has finished", async () => {
    stub.routes[`GET /bff/api/v1/dq/runs/${RUN}`] = () =>
      Response.json({ id: RUN, status: "completed", stats: {}, finished_at: null });
    const client = testQueryClient();
    const spy = vi.spyOn(client, "invalidateQueries");
    renderWithIntl(<RunProgress runId={RUN} />, "en", client);
    await screen.findByText(messages.en.findings.run.completedTitle);
    const refreshed = () => spy.mock.calls.map(([filter]) => JSON.stringify(filter?.queryKey));
    await waitFor(() =>
      expect(refreshed()).toContain(JSON.stringify(["staff", "dq", "readiness"])),
    );
    // A cleared blocker may unlock a certificate.
    expect(refreshed()).toContain(JSON.stringify(["staff", "certificates", "preview"]));
  });
});

describe("working through many findings (FR-FIT-064..066)", () => {
  const A = "0192f3a4-0000-7000-8000-00000000f001";
  const B = "0192f3a4-0000-7000-8000-00000000f002";
  const C = "0192f3a4-0000-7000-8000-00000000f003";
  const warning = (id: string, over: Parameters<typeof finding>[0] = {}) =>
    finding({ id, severity: "medium", blocker: false, match_class: "PARTIAL", ...over });

  beforeEach(() => push.mockReset());

  it("FR-FIT-064: filters by the kind of name difference and by student, and keeps both", () => {
    const filters = parseFindingFilters({ match_class: "PARTIAL", order: "student" });
    expect(findingsQuery(filters)).toMatchObject({ match_class: ["PARTIAL"], order: "student" });
    expect(findingsHref(filters)).toBe("/findings?match_class=PARTIAL&order=student");
    expect(findingsHref(filters, "match_class")).toBe("/findings?order=student");
    expect(parseFindingFilters({ match_class: "EXACT", order: "x" })).toMatchObject({
      matchClass: null,
      byStudent: false,
    });
    expect(findingHref(A, filters)).toBe(
      `/findings/${A}?match_class=PARTIAL&order=student&from=list`,
    );
    expect(findingHref(A, null)).toBe(`/findings/${A}`);
  });

  it("FR-FIT-064: shows each student's class", async () => {
    common(READ);
    const base = finding();
    stub.routes["GET /bff/api/v1/dq/findings"] = () =>
      page([finding({ student: { ...base.student, class_section: "X-A" } })]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByText("Class X-A")).toBeInTheDocument();
  });

  it("FR-FIT-065: accepts the ticked warnings with one usual reason; blockers have no box", async () => {
    common([...READ, "dq.findings.resolve", "dq.findings.waive"]);
    stub.routes["GET /bff/api/v1/dq/findings"] = () =>
      page([finding({ id: C }), warning(A), warning(B)]);
    stub.routes["POST /bff/api/v1/dq/findings/waive"] = () =>
      Response.json({ done: 1, skipped: 1 });
    const user = userEvent.setup();
    renderWithIntl(
      <ToastProvider>
        <FindingsScreen filters={parseFindingFilters({})} />
      </ToastProvider>,
    );
    const boxes = await screen.findAllByRole("checkbox", { name: /^Select Asha Test/ });
    expect(boxes.length % 2).toBe(0); // two warnings, never the blocker
    await user.click(screen.getAllByRole("checkbox", { name: /select all/i })[0]!);
    await user.click(await screen.findByRole("button", { name: "Accept as they are" }));
    const dialog = screen.getByRole("dialog", { name: "Accept 2 problems as they are" });
    await user.selectOptions(within(dialog).getByLabelText(/Usual reasons/), "surname");
    expect(within(dialog).getByLabelText(/Why is it right/)).toHaveValue(
      "Same child: Aadhaar leaves out the surname. Checked with the admission register.",
    );
    await user.click(within(dialog).getByRole("button", { name: "Accept as they are" }));
    // The decided rows leave the list, and the bar with them: a toast says what happened.
    expect(await screen.findByText("1 problem closed.")).toBeInTheDocument();
    expect(screen.getByText(/1 was left as it is/)).toBeInTheDocument();
    const call = stub.callsTo("POST /bff/api/v1/dq/findings/waive")[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      items: [
        { id: A, version: 3 },
        { id: B, version: 3 },
      ],
      reason: "Same child: Aadhaar leaves out the surname. Checked with the admission register.",
    });
  });

  it("FR-FIT-065: someone who may only read has no boxes", async () => {
    common(READ);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([warning(A)]);
    renderWithIntl(<FindingsScreen filters={parseFindingFilters({})} />);
    expect(await screen.findByRole("link", { name: /^Asha Test/ })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /^Select/ })).toBeNull();
  });

  it("FR-FIT-066: N opens the next problem of the list, and a decision does too", async () => {
    common([...READ, "dq.findings.resolve"]);
    stub.routes["GET /bff/api/v1/dq/findings"] = () => page([warning(A), warning(B), warning(C)]);
    stub.routes[`GET /bff/api/v1/dq/findings/${B}`] = () => Response.json(warning(B));
    stub.routes[`POST /bff/api/v1/dq/findings/${B}/resolve`] = () =>
      Response.json(warning(B, { status: "resolved" }));
    const from = parseFindingFilters({ match_class: "PARTIAL" });
    const user = userEvent.setup();
    renderWithIntl(<FindingDetailScreen findingId={B} from={from} />);
    const nav = await screen.findByRole("navigation", { name: "Problems of this list" });
    expect(within(nav).getByText("2 of 3")).toBeInTheDocument();
    expect(within(nav).getByRole("link", { name: "Previous problem" })).toHaveAttribute(
      "href",
      `/findings/${A}?match_class=PARTIAL&from=list`,
    );
    await user.keyboard("n");
    const next = expect.stringContaining(`/findings/${C}?match_class=PARTIAL&from=list`);
    expect(push).toHaveBeenCalledTimes(1);
    expect(push).toHaveBeenLastCalledWith(next);
    await user.click(screen.getByRole("button", { name: "Resolve" }));
    const dialog = screen.getByRole("dialog", { name: "Resolve this problem" });
    await user.type(within(dialog).getByLabelText("What was done"), "nnn");
    expect(push).toHaveBeenCalledTimes(1); // typing never moves on
    await user.click(within(dialog).getByRole("button", { name: "Resolve" }));
    await waitFor(() => expect(push).toHaveBeenCalledTimes(2));
    expect(push).toHaveBeenLastCalledWith(next);
  });
});
