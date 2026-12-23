import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SchoolSettingsPage from "@/app/[locale]/(school)/settings/school/page";
import { SESSION_INFO_EVENT } from "@/lib/bff/session-client";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me } from "@/test/school-fixtures";
import { changedSettings } from "./data";
import { settingsSchema } from "./schemas";
import { SchoolSettingsScreen } from "./SchoolSettingsScreen";

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/school",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const MANAGE = "tenant.settings.manage";
const en = messages.en.schoolSettings;

// Synthetic school in the generated API shape (TenantOut).
const SETTINGS = {
  languages: ["en", "te"] as ("en" | "te")[],
  date_format: "DD/MM/YYYY" as const,
  idle_timeout_minutes: 15,
  ai_features_enabled: true,
  ai_memory_enabled: true,
  ai_monthly_budget_inr: 5000,
  operating_mode: "full" as const,
  current_erp_name: "",
  fees_enabled: false,
  parent_language: "en" as const,
  privacy_request_target_days: 7,
};
const TENANT = {
  id: "0192f3a4-0000-7000-8000-000000000001",
  code: "synth-a",
  name: "Synthetic Model School A",
  boards: ["STATE_AP", "CBSE"],
  state_code: "37",
  status: "active" as const,
  plan_tier: "shared" as const,
  deployment_mode: "shared" as const,
  settings: SETTINGS,
  version: 7,
};

let stub: BffStub;
let tenant = TENANT;

function school(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions));
  stub.routes["GET /bff/api/v1/tenant"] = () => Response.json(tenant);
}

beforeEach(() => {
  stub = installBffStub("staff");
  tenant = TENANT;
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

/**
 * ADR-0036 narrowed by ADR-0044: with Telugu switched off no Telugu script appears anywhere, and
 * the word "Telugu" only in the parent-language card (parents may get Telugu messages and pages
 * while staff screens stay English).
 */
function expectNoStaffTelugu(container: HTMLElement) {
  const text = container.textContent ?? "";
  expect(text).not.toMatch(/[\u0C00-\u0C7F]/);
  const card = screen.queryByRole("region", {
    name: messages.en.schoolSettings.parentLanguage.title,
  });
  const outside = card ? text.replace(card.textContent ?? "", "") : text;
  expect(outside).not.toMatch(/Telugu/);
}

describe("parent language (ADR-0044, FR-LANG-001, FR-LANG-005)", () => {
  const pl = messages.en.schoolSettings.parentLanguage;

  it("switches the parent language with If-Match and names it in English", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ ...TENANT, settings: { ...SETTINGS, parent_language: "te" }, version: 8 });
    renderWithIntl(<SchoolSettingsScreen />);
    const button = await screen.findByRole("button", { name: "Switch to Telugu" });
    expect(screen.getByText(pl.current, { exact: false })).toBeInTheDocument();
    await userEvent.click(button);
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    const call = stub.callsTo("PATCH /bff/api/v1/tenant")[0];
    expect(call?.headers.get("If-Match")).toBe('W/"7"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({ parent_language: "te" });
    expect(await screen.findByText(pl.saved)).toBeInTheDocument();
  });

  it("warns about unreviewed Telugu texts and is read-only without the permission", async () => {
    tenant = {
      ...TENANT,
      settings: { ...SETTINGS, parent_language: "te" as "en" },
      parent_language_unreviewed: ["public.shell"],
    } as typeof TENANT;
    school(["student.read_basic"]);
    renderWithIntl(<SchoolSettingsScreen />);
    expect(await screen.findByText(pl.unreviewed)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Switch to English" })).toBeNull();
  });
});

describe("school settings (FR-TEN-012)", () => {
  it("shows the school profile and settings read-only without tenant.settings.manage", async () => {
    school(["student.read_basic"]);
    renderWithIntl(<SchoolSettingsScreen />);
    expect(await screen.findByText("Synthetic Model School A")).toBeInTheDocument();
    expect(screen.getByText("synth-a")).toBeInTheDocument();
    expect(screen.getByText("STATE_AP, CBSE")).toBeInTheDocument();
    expect(screen.getByText("15 minutes")).toBeInTheDocument();
    expect(await screen.findByText(en.readOnlyNote)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en.form.save })).toBeNull();
    expect(screen.queryByRole("textbox")).toBeNull();
  });

  it("FR-QA5-088: no certificate cards, and no calls for them, without a certificate permission", async () => {
    school(["finance.read"]);
    renderWithIntl(<SchoolSettingsScreen />);
    expect(await screen.findByText(en.readOnlyNote)).toBeInTheDocument();
    expect(screen.queryByText(messages.en.certificates.serials.title)).toBeNull();
    expect(stub.callsTo("GET /bff/api/v1/certificates/serial-numbers")).toHaveLength(0);
    expect(stub.callsTo("GET /bff/api/v1/certificates/formats")).toHaveLength(0);
  });

  it("a manager never sees the read-only view while /me is still loading (WEB-16)", async () => {
    school([MANAGE]);
    let answerMe: () => void = () => {};
    const meReady = new Promise<void>((resolve) => (answerMe = resolve));
    stub.routes["GET /bff/api/v1/me"] = async () => {
      await meReady;
      return Response.json(me([MANAGE]));
    };
    renderWithIntl(<SchoolSettingsScreen />);
    // The tenant has loaded, /me has not: still the loading state, no read-only content.
    await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/tenant")).toHaveLength(1));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(screen.queryByText("STATE_AP, CBSE")).toBeNull();
    expect(screen.queryByText("15 minutes")).toBeNull();
    expect(screen.queryByText("Synthetic Model School A")).toBeNull();
    answerMe();
    expect(await screen.findByLabelText(en.form.idleField)).toHaveValue("15");
    expect(screen.queryByText("STATE_AP, CBSE")).toBeNull();
  });

  it("the page renders under its own title", async () => {
    school([]);
    renderWithIntl(<SchoolSettingsPage />);
    expect(await screen.findByRole("heading", { level: 1, name: en.title })).toBeInTheDocument();
  });

  it("saves only the changed settings with If-Match and says step-up may be asked", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ ...TENANT, settings: { ...SETTINGS, idle_timeout_minutes: 20 }, version: 8 });
    renderWithIntl(<SchoolSettingsScreen />);
    const idle = await screen.findByLabelText(en.form.idleField);
    expect(idle).toHaveValue("15");
    expect(screen.getByText(messages.en.common.stepUpNote)).toBeInTheDocument();
    await userEvent.clear(idle);
    await userEvent.type(idle, "20");
    await userEvent.click(screen.getByRole("radio", { name: "YYYY-MM-DD" }));
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    const call = stub.callsTo("PATCH /bff/api/v1/tenant")[0];
    expect(call?.headers.get("If-Match")).toBe('W/"7"');
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      idle_timeout_minutes: 20,
      date_format: "YYYY-MM-DD",
    });
    expect(await screen.findByText(en.form.saved)).toBeInTheDocument();
  });

  it("after saving, focus is on the result, not lost with the form that started again (FR-PHN-011)", async () => {
    school([MANAGE]);
    let tenant = { ...TENANT, settings: SETTINGS };
    stub.routes["GET /bff/api/v1/tenant"] = () => Response.json(tenant);
    stub.routes["PATCH /bff/api/v1/tenant"] = () => {
      tenant = { ...TENANT, settings: { ...SETTINGS, idle_timeout_minutes: 20 }, version: 8 };
      return Response.json(tenant);
    };
    renderWithIntl(<SchoolSettingsScreen />);
    const idle = await screen.findByLabelText(en.form.idleField);
    await userEvent.clear(idle);
    await userEvent.type(idle, "20{Enter}");
    const saved = await screen.findByText(en.form.saved);
    expect(idle).not.toBeInTheDocument();
    await waitFor(() => expect(document.activeElement).toContainElement(saved));
  });

  it("after saving, re-reads /me and the session info so a new idle timeout applies at once", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ ...TENANT, settings: { ...SETTINGS, idle_timeout_minutes: 5 }, version: 8 });
    const seen: string[] = [];
    const onInfo = (event: Event) => {
      const detail = (event as CustomEvent<{ kind: string }>).detail;
      seen.push(detail.kind);
    };
    window.addEventListener(SESSION_INFO_EVENT, onInfo);
    try {
      renderWithIntl(<SchoolSettingsScreen />);
      const idle = await screen.findByLabelText(en.form.idleField);
      await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(1));
      const sessionReads = stub.callsTo("GET /bff/auth/session").length;
      await userEvent.clear(idle);
      await userEvent.type(idle, "5");
      await userEvent.click(screen.getByRole("button", { name: en.form.save }));
      expect(await screen.findByText(en.form.saved)).toBeInTheDocument();
      // /me goes through the BFF, which applies the school's timeout to the session...
      await waitFor(() => expect(stub.callsTo("GET /bff/api/v1/me")).toHaveLength(2));
      // ...then the session facts are read again (not from the page's cache) for the warning.
      await waitFor(() => expect(seen).toEqual(["staff"]));
      const me = stub.callsTo("GET /bff/api/v1/me").at(-1);
      const info = stub.callsTo("GET /bff/auth/session").at(-1);
      expect(stub.callsTo("GET /bff/auth/session").length).toBeGreaterThan(sessionReads);
      expect(stub.calls.indexOf(info!)).toBeGreaterThan(stub.calls.indexOf(me!));
    } finally {
      window.removeEventListener(SESSION_INFO_EVENT, onInfo);
    }
  });

  it("groups the settings in cards and the AI switch sends ai_features_enabled when turned off", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({
        ...TENANT,
        settings: { ...SETTINGS, ai_features_enabled: false },
        version: 8,
      });
    // Telugu switched on explicitly (ADR-0036): the languages group is titled for it only then.
    renderWithIntl(<SchoolSettingsScreen />, { telugu: true });
    const ai = await screen.findByRole("region", { name: en.groups.ai.title });
    expect(screen.getByRole("region", { name: en.groups.languages.title })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: en.groups.session.title })).toBeInTheDocument();
    const toggle = within(ai).getByRole("switch", { name: en.form.aiToggle });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-checked", "false");
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    expect(JSON.parse(stub.callsTo("PATCH /bff/api/v1/tenant")[0]?.body ?? "{}")).toEqual({
      ai_features_enabled: false,
    });
  });

  it("the school's Ask memory switch sends ai_memory_enabled when turned off (FR-KB-012, ADR-0034)", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({
        ...TENANT,
        settings: { ...SETTINGS, ai_memory_enabled: false },
        version: 8,
      });
    renderWithIntl(<SchoolSettingsScreen />);
    const ai = await screen.findByRole("region", { name: en.groups.ai.title });
    const toggle = within(ai).getByRole("switch", { name: en.form.memoryToggle });
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    expect(JSON.parse(stub.callsTo("PATCH /bff/api/v1/tenant")[0]?.body ?? "{}")).toEqual({
      ai_memory_enabled: false,
    });
  });

  it("sends nothing when nothing changed, and checks values before sending", async () => {
    school([MANAGE]);
    // Telugu switched on explicitly (ADR-0036): the language choice is shown only then.
    renderWithIntl(<SchoolSettingsScreen />, { telugu: true });
    await userEvent.click(await screen.findByRole("button", { name: en.form.save }));
    expect(await screen.findByText(en.form.nothingChanged)).toBeInTheDocument();

    const idle = screen.getByLabelText(en.form.idleField);
    await userEvent.clear(idle);
    await userEvent.type(idle, "3");
    await userEvent.click(screen.getByRole("checkbox", { name: "English" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "తెలుగు" }));
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    // The message shows under the field and, linked to it, in the error summary on top.
    const summary = await screen.findByRole("alert", { name: messages.en.ui.errorSummary.title });
    expect(
      within(summary).getByRole("link", { name: messages.en.validation.invalidNumber }),
    ).toHaveAttribute("href", `#${idle.id}`);
    expect(screen.getAllByText(messages.en.validation.invalidNumber)).toHaveLength(2);
    // Under the field, and with the field's name in the summary (FR-QA5-079).
    expect(screen.getAllByText(messages.en.validation.chooseOption)).toHaveLength(1);
    expect(
      within(summary).getByRole("link", { name: /: Choose one of the options\.$/ }),
    ).toBeInTheDocument();
    expect(idle).toHaveAttribute("aria-invalid", "true");
    expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(0);
  });

  it("the save bar says when changes are not saved, and Discard puts back the loaded values", async () => {
    school([MANAGE]);
    renderWithIntl(<SchoolSettingsScreen />);
    const idle = await screen.findByLabelText(en.form.idleField);
    const bar = messages.en.ui.saveBar;
    const form = within(idle.closest("form") as HTMLElement);
    expect(form.getByText(bar.noChanges)).toBeInTheDocument();
    const discard = form.getByRole("button", { name: en.discard });
    expect(discard).toBeDisabled();
    await userEvent.clear(idle);
    await userEvent.type(idle, "20");
    expect(await form.findByText(bar.unsaved)).toBeInTheDocument();
    await userEvent.click(form.getByRole("button", { name: en.discard }));
    await waitFor(() => expect(screen.getByLabelText(en.form.idleField)).toHaveValue("15"));
    // The form was put back (remounted with the loaded values).
    const reset = within(screen.getByLabelText(en.form.idleField).closest("form") as HTMLElement);
    expect(reset.getByText(bar.noChanges)).toBeInTheDocument();
    // A switch counts as a change too.
    const ai = screen.getByRole("region", { name: en.groups.ai.title });
    await userEvent.click(within(ai).getByRole("switch", { name: en.form.aiToggle }));
    expect(await reset.findByText(bar.unsaved)).toBeInTheDocument();
    expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(0);
  });

  it("with Telugu switched off, no language choice is shown or sent (ADR-0036)", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      Response.json({ ...TENANT, settings: { ...SETTINGS, idle_timeout_minutes: 20 }, version: 8 });
    const { container } = renderWithIntl(<SchoolSettingsScreen />);
    const idle = await screen.findByLabelText(en.form.idleField);
    const off = messages.englishOnly.schoolSettings;
    expect(screen.getByRole("region", { name: off.groups.languages.title })).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: en.form.languagesField })).toBeNull();
    expect(screen.queryByRole("checkbox", { name: "English" })).toBeNull();
    expectNoStaffTelugu(container);
    await userEvent.clear(idle);
    await userEvent.type(idle, "20");
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    await waitFor(() => expect(stub.callsTo("PATCH /bff/api/v1/tenant")).toHaveLength(1));
    expect(JSON.parse(stub.callsTo("PATCH /bff/api/v1/tenant")[0]?.body ?? "{}")).toEqual({
      idle_timeout_minutes: 20,
    });
  });

  it("with Telugu switched off, the read-only settings list no languages (ADR-0036)", async () => {
    school(["student.read_basic"]);
    const { container } = renderWithIntl(<SchoolSettingsScreen />);
    expect(await screen.findByText("15 minutes")).toBeInTheDocument();
    expect(screen.queryByText(en.form.languagesField)).toBeNull();
    expectNoStaffTelugu(container);
  });

  it("on 412 says someone else changed the settings and reloads the latest on request", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () => problem(412, "precondition_failed");
    renderWithIntl(<SchoolSettingsScreen />);
    const budget = await screen.findByLabelText(en.form.budgetField);
    await userEvent.clear(budget);
    await userEvent.type(budget, "8000");
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    expect(await screen.findByText(en.errors.precondition_failed.title)).toBeInTheDocument();
    tenant = { ...TENANT, settings: { ...SETTINGS, ai_monthly_budget_inr: 6000 }, version: 8 };
    await userEvent.click(screen.getByRole("button", { name: en.form.reload }));
    await waitFor(() => expect(screen.getByLabelText(en.form.budgetField)).toHaveValue("6,000"));
    expect(screen.queryByText(en.errors.precondition_failed.title)).toBeNull();
  });

  it("maps a server 422 on a field to that field", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = () =>
      problem(422, "validation_error", {
        errors: [
          { field: "ai_monthly_budget_inr", code: "invalid", message_key: "errors.invalid" },
        ],
      });
    renderWithIntl(<SchoolSettingsScreen />);
    const budget = await screen.findByLabelText(en.form.budgetField);
    await userEvent.clear(budget);
    await userEvent.type(budget, "9000");
    await userEvent.click(screen.getByRole("button", { name: en.form.save }));
    await waitFor(() => expect(budget).toHaveAttribute("aria-invalid", "true"));
  });

  it("computes the change set and validates like the API", () => {
    const parsed = settingsSchema.parse({
      languages: ["te", "en"],
      date_format: "DD/MM/YYYY",
      idle_timeout_minutes: "15",
      ai_features_enabled: "on",
      ai_memory_enabled: "on",
      ai_monthly_budget_inr: "5000",
    });
    expect(changedSettings(SETTINGS, parsed)).toEqual({});
    expect(changedSettings(SETTINGS, { ...parsed, ai_memory_enabled: false })).toEqual({
      ai_memory_enabled: false,
    });
    expect(
      changedSettings(SETTINGS, { ...parsed, languages: ["te"], ai_features_enabled: false }),
    ).toEqual({ languages: ["te"], ai_features_enabled: false });
    expect(settingsSchema.safeParse({ ...parsed, idle_timeout_minutes: "31" }).success).toBe(false);
    expect(
      settingsSchema
        .safeParse({
          languages: ["en"],
          date_format: "MM/DD/YYYY",
          idle_timeout_minutes: "15",
          ai_monthly_budget_inr: "10000001",
        })
        .error?.issues.map((issue) => issue.path[0]),
    ).toEqual(["date_format", "ai_monthly_budget_inr"]);
  });

  it("renders in Telugu with no missing messages", async () => {
    school([MANAGE]);
    renderWithIntl(<SchoolSettingsScreen />, "te");
    expect(
      await screen.findByRole("heading", { level: 1, name: messages.te.schoolSettings.title }),
    ).toBeInTheDocument();
    expect(
      await screen.findByLabelText(messages.te.schoolSettings.form.idleField),
    ).toBeInTheDocument();
    const profile = screen.getByRole("region", { name: messages.te.schoolSettings.profile.title });
    expect(within(profile).getByText("Synthetic Model School A")).toBeInTheDocument();
  });
});

describe("the cards of one page do not undo each other (web audit A2, FR-UX-AUD-014)", () => {
  const lh = messages.en.certificates.letterhead;

  it("saving one card keeps what is typed in another; its own save says saved", async () => {
    school([MANAGE]);
    stub.routes["PATCH /bff/api/v1/tenant"] = (request) =>
      request.json().then((body: Record<string, unknown>) => {
        tenant = {
          ...tenant,
          settings: { ...tenant.settings, ...body },
          version: tenant.version + 1,
        } as typeof TENANT;
        return Response.json(tenant);
      });
    renderWithIntl(<SchoolSettingsScreen />);
    const place = await screen.findByLabelText(lh.fields.place);
    await userEvent.type(place, "Vijayawada");
    await userEvent.click(screen.getByRole("button", { name: "Switch to Telugu" }));
    expect(
      await screen.findByText(messages.en.schoolSettings.parentLanguage.saved),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(lh.fields.place)).toHaveValue("Vijayawada");
    await userEvent.click(screen.getByRole("button", { name: lh.save }));
    expect(await screen.findByText(lh.saved)).toBeInTheDocument();
    expect(stub.callsTo("PATCH /bff/api/v1/tenant").at(-1)?.headers.get("If-Match")).toBe('W/"8"');
  });
});

/** Whether closing the tab now would ask first (the shared unsaved-changes warning). */
function asksBeforeLeaving(): boolean {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

describe("leaving school settings changed and not saved (FR-DDA-514)", () => {
  it("asks once a setting differs from what is stored", async () => {
    school([MANAGE]);
    const { container } = renderWithIntl(<SchoolSettingsScreen />);
    await screen.findByRole("button", { name: "Switch to Telugu" });
    expect(asksBeforeLeaving()).toBe(false);
    const box = await waitFor(() => {
      const found = [...container.querySelectorAll<HTMLInputElement>("form input")].find(
        (input) => input.type === "checkbox" && !input.disabled,
      );
      if (!found) throw new Error("no setting yet");
      return found;
    });
    await userEvent.click(box);
    await waitFor(() => expect(asksBeforeLeaving()).toBe(true));
  });
});
