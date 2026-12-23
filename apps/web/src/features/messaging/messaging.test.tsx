import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type * as Navigation from "next/navigation";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import WhatsAppSettingsPage from "@/app/[locale]/(school)/settings/whatsapp/page";
import {
  buildContentSecurityPolicy,
  EMBEDDED_SIGNUP_PATH,
  securityHeaders,
} from "@/lib/security-headers";
import { setStorageSendForTesting } from "@/features/change-requests/upload";
import { installBffStub, problem, uninstallBffStub, type BffStub } from "@/test/bff-stub";
import { intlErrors, messages, renderWithIntl } from "@/test/render";
import { me, STUDENT } from "@/test/school-fixtures";
import {
  CONFIGURE,
  READ,
  RECORD,
  estimatedCost,
  sectionSlipsHref,
  formatDayList,
  parseDayList,
  settingsBody,
  type Account,
  type GuardianOptins,
  type MessagePage,
  type Settings,
  MESSAGE_PURPOSES,
} from "./data";
import { settingsSchema } from "./schemas";
import { parseSignupMessage } from "./embedded-signup";
import { GuardianOptinsCard } from "./GuardianOptins";
import { MessagesScreen } from "./MessagesScreen";
import { connectStep } from "./WhatsAppSettingsScreen";

/**
 * WhatsApp messaging screens (R2-1C; ADR-0043; US-2201, US-2202, US-2208, US-2209):
 * connect, account state and pause, templates, settings, guardian opt-ins and the delivery log.
 * Synthetic values only; phones appear only as their last four digits.
 */

vi.mock("next/navigation", async (importOriginal) => {
  const actual = await importOriginal<typeof Navigation>();
  return {
    ...actual,
    usePathname: () => "/settings/whatsapp",
    useRouter: () => ({ push: vi.fn(), replace: vi.fn(), refresh: vi.fn(), prefetch: vi.fn() }),
    useSearchParams: () => new URLSearchParams(),
    useParams: () => ({ locale: "en" }),
  };
});

const en = messages.en.messaging;
const te = messages.te.messaging;
const GUARDIAN = "0192f3a4-0000-7000-8000-00000000f001";
const ACCOUNT = "0192f3a4-0000-7000-8000-00000000f101";

function account(overrides: Partial<Account> = {}): Account {
  return {
    connected: false,
    available: true,
    manual_token_allowed: true,
    embedded_signup: null,
    inr_required_from: "2027-01-01",
    templates: [],
    unreviewed_texts: [],
    version: 0,
    ...overrides,
  };
}

function connected(overrides: Partial<Account> = {}): Account {
  return account({
    connected: true,
    id: ACCOUNT,
    mode: "manual_token",
    status: "active",
    display_phone: "+91 90000 01234",
    display_name: "Synthetic Model School",
    quality_rating: "GREEN",
    messaging_limit: "TIER_250",
    messaging_limit_count: 250,
    default_daily_cap: 225,
    currency: "INR",
    currency_state: "confirmed_inr",
    templates: [
      {
        template_key: "school_notice",
        template_version: 1,
        language: "en",
        provider_name: "sos_school_notice_v1_en",
        status: "approved",
        provider_category: "UTILITY",
        paused_by_sos: false,
        rejected_reason: null,
        reviewed: true,
        usable: true,
        last_synced_at: null,
        origin_changed: false,
      },
      {
        template_key: "absence_alert",
        template_version: 1,
        language: "te",
        provider_name: "sos_absence_alert_v1_te",
        status: "approved",
        provider_category: "MARKETING",
        paused_by_sos: true,
        rejected_reason: null,
        reviewed: false,
        usable: false,
        last_synced_at: null,
        origin_changed: false,
      },
    ],
    version: 3,
    ...overrides,
  });
}

function settings(overrides: Partial<Settings> = {}): Settings {
  return {
    notices_enabled: false,
    absence_alerts_enabled: false,
    fee_reminders_enabled: false,
    fee_receipts_enabled: false,
    contact_changes_enabled: false,
    absence_replies_enabled: false,
    absence_replies_template_ready: false,
    late_alerts_enabled: false,
    absence_alert_time: "11:00:00",
    quiet_start: "21:00:00",
    quiet_end: "07:00:00",
    daily_cap: null,
    default_daily_cap: 225,
    office_phone: null,
    no_message_dates: [],
    utility_rate_inr: "0.115",
    gst_percent: "18",
    version: 0,
    ...overrides,
  };
}

function optins(overrides: Partial<GuardianOptins> = {}): GuardianOptins {
  return {
    id: GUARDIAN,
    guardian_id: GUARDIAN,
    has_mobile: true,
    phone_last4: "1234",
    preferred_language: null,
    effective_language: "en",
    categories: [
      {
        category: "notices",
        status: "opted_out",
        method: "whatsapp_stop",
        decided_on: "2026-10-10",
        stopped_by_parent: true,
        for_current_number: false,
      },
      {
        category: "attendance",
        status: "opted_in",
        method: "in_person",
        decided_on: "2026-10-01",
        stopped_by_parent: false,
        for_current_number: true,
      },
      {
        category: "fees",
        status: "not_asked",
        method: null,
        decided_on: null,
        stopped_by_parent: false,
        for_current_number: false,
      },
    ],
    history: [],
    version: 2,
    ...overrides,
  };
}

let stub: BffStub;

beforeEach(() => {
  stub = installBffStub("staff");
});
afterEach(() => {
  uninstallBffStub();
  expect(intlErrors).toEqual([]);
});

function signedIn(permissions: string[]) {
  stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(permissions, { roles: ["owner"] }));
}

describe("helpers", () => {
  it("accepts Embedded Signup results only from Meta's origin and shape", () => {
    const finish = {
      type: "WA_EMBEDDED_SIGNUP",
      event: "FINISH",
      data: { waba_id: "1234567890", phone_number_id: "9876543210", business_id: "555" },
    };
    expect(parseSignupMessage("https://www.facebook.com", JSON.stringify(finish))).toEqual({
      kind: "finish",
      ids: { waba_id: "1234567890", phone_number_id: "9876543210", business_id: "555" },
    });
    expect(parseSignupMessage("https://evil.example", finish).kind).toBe("ignore");
    expect(parseSignupMessage("https://facebook.com.evil.example", finish).kind).toBe("ignore");
    expect(
      parseSignupMessage("https://web.facebook.com", { ...finish, data: { waba_id: "x" } }).kind,
    ).toBe("error");
    expect(
      parseSignupMessage("https://www.facebook.com", {
        type: "WA_EMBEDDED_SIGNUP",
        event: "CANCEL",
      }).kind,
    ).toBe("cancel");
  });

  it("builds settings bodies, the slip link and the cost estimate", () => {
    expect(
      settingsBody({
        notices_enabled: true,
        absence_alerts_enabled: false,
        fee_reminders_enabled: false,
        fee_receipts_enabled: true,
        absence_alert_time: "11:00",
        quiet_start: "21:00",
        quiet_end: "07:00",
        daily_cap: "",
        office_phone: "",
        no_message_dates: "15/08/2027, 26/01/2027",
      }),
    ).toMatchObject({
      absence_alert_time: "11:00:00",
      daily_cap: null,
      office_phone: null,
      no_message_dates: ["2027-01-26", "2027-08-15"],
    });
    expect(parseDayList("31/02/2027")).toBeNull();
    expect(parseDayList("")).toEqual([]);
    expect(formatDayList(["2027-01-26"])).toBe("26/01/2027");
    expect(sectionSlipsHref("s-1", ["notices", "fees"])).toBe(
      "/bff/api/v1/sections/s-1/join-slips?categories=notices&categories=fees",
    );
    expect(estimatedCost(412, "0.115", "18")).toBe(55.91);
  });

  it("refuses quiet hours that start and end at the same time (D56)", () => {
    const form = {
      notices_enabled: "on",
      absence_alerts_enabled: "off",
      fee_reminders_enabled: "off",
      fee_receipts_enabled: "on",
      absence_alert_time: "11:00",
      quiet_start: "21:00",
      quiet_end: "21:00",
      daily_cap: "",
      office_phone: "",
      no_message_dates: "",
    };
    const empty = settingsSchema.safeParse(form);
    expect(empty.success).toBe(false);
    expect(empty.error?.issues.map((issue) => [issue.path.join("."), issue.message])).toEqual([
      ["quiet_end", "quietHoursEmpty"],
    ]);
    expect(settingsSchema.safeParse({ ...form, quiet_end: "07:00" }).success).toBe(true);
    expect(messages.en.validation.quietHoursEmpty).toBeTruthy();
    expect(messages.en.errors.field.quiet_hours_empty).toBeTruthy();
  });

  it("FR-MSG-011 XF-03: the daily cap is checked against the API's range (1 to 10,00,000)", () => {
    const form = {
      notices_enabled: "on",
      absence_alerts_enabled: "off",
      fee_reminders_enabled: "off",
      fee_receipts_enabled: "on",
      absence_alert_time: "11:00",
      quiet_start: "21:00",
      quiet_end: "07:00",
      daily_cap: "",
      office_phone: "",
      no_message_dates: "",
    };
    const cap = (daily_cap: string) =>
      settingsSchema
        .safeParse({ ...form, daily_cap })
        .error?.issues.map((issue) => [issue.path.join("."), issue.message]) ?? [];
    expect(cap("")).toEqual([]);
    expect(cap("1")).toEqual([]);
    expect(cap("1000000")).toEqual([]);
    expect(cap("0")).toEqual([["daily_cap", "dailyCapRange"]]);
    expect(cap("1000001")).toEqual([["daily_cap", "dailyCapRange"]]);
    expect(cap("12a")).toEqual([["daily_cap", "dailyCapRange"]]);
    expect(messages.en.validation.dailyCapRange).toBeTruthy();
  });

  it("allows Meta's SDK and popups on the WhatsApp settings page only", () => {
    const base = { nonce: "abc", isDev: false, upgradeInsecureRequests: true };
    expect(buildContentSecurityPolicy(base)).not.toContain("facebook");
    const meta = buildContentSecurityPolicy({ ...base, embeddedSignup: true });
    expect(meta).toContain("https://connect.facebook.net");
    expect(meta).toContain("frame-src https://www.facebook.com");
    expect(meta).toContain("frame-ancestors 'none'");
    expect(EMBEDDED_SIGNUP_PATH.test("/settings/whatsapp")).toBe(true);
    expect(EMBEDDED_SIGNUP_PATH.test("/te/settings/whatsapp")).toBe(true);
    expect(EMBEDDED_SIGNUP_PATH.test("/settings/whatsapp/../users")).toBe(false);
    expect(securityHeaders({ csp: "x", hsts: false })["Cross-Origin-Opener-Policy"]).toBe(
      "same-origin",
    );
    expect(
      securityHeaders({ csp: "x", hsts: false, allowPopups: true })["Cross-Origin-Opener-Policy"],
    ).toBe("same-origin-allow-popups");
  });

  it("has every messaging message in Telugu too", () => {
    const keys = (value: unknown, prefix = ""): string[] =>
      value && typeof value === "object"
        ? Object.entries(value).flatMap(([k, v]) => keys(v, `${prefix}${k}.`))
        : [prefix];
    expect(keys(te).sort()).toEqual(keys(en).sort());
  });
});

describe("WhatsApp settings (US-2201, US-2209)", () => {
  it("says WhatsApp is not offered here (404 module_unavailable)", async () => {
    signedIn([CONFIGURE, READ]);
    stub.routes["GET /bff/api/v1/messaging/account"] = () => problem(404, "module_unavailable");
    renderWithIntl(<WhatsAppSettingsPage />);
    expect(await screen.findByText(en.off.title)).toBeInTheDocument();
  });

  it("shows the checklist and connects with a pilot token", async () => {
    signedIn([CONFIGURE, READ]);
    stub.routes["GET /bff/api/v1/messaging/account"] = () => Response.json(account());
    stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings());
    stub.routes["POST /bff/api/v1/messaging/account/manual"] = () =>
      Response.json(connected(), { status: 201 });
    renderWithIntl(<WhatsAppSettingsPage />);
    expect(await screen.findByText(en.connect.paysMeta)).toBeInTheDocument();
    expect(screen.getByText(en.connect.inr)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en.connect.manual }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(messages.en.common.stepUpNote)).toBeInTheDocument();
    await userEvent.type(
      within(dialog).getByLabelText(new RegExp(en.connect.token)),
      "synthetic-token-0123456789-abc",
    );
    await userEvent.type(within(dialog).getByLabelText(new RegExp(en.connect.wabaId)), "1234567");
    await userEvent.type(
      within(dialog).getByLabelText(new RegExp(en.connect.phoneNumberId)),
      "7654321",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: en.connect.connect }));
    await waitFor(() =>
      expect(stub.callsTo("POST /bff/api/v1/messaging/account/manual")).toHaveLength(1),
    );
    const call = stub.callsTo("POST /bff/api/v1/messaging/account/manual")[0];
    expect(JSON.parse(call?.body ?? "{}")).toEqual({
      token: "synthetic-token-0123456789-abc",
      waba_id: "1234567",
      phone_number_id: "7654321",
    });
    expect(call?.url.search).toBe("");
  });

  it("shows a paused account with the reason and lets the owner resume", async () => {
    signedIn([CONFIGURE, READ]);
    stub.routes["GET /bff/api/v1/messaging/account"] = () =>
      Response.json(connected({ status: "paused", pause_reason: "quality_flagged" }));
    stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings());
    stub.routes["POST /bff/api/v1/messaging/account/resume"] = () =>
      problem(409, "messaging_still_restricted");
    renderWithIntl(<WhatsAppSettingsPage />);
    expect(await screen.findByText(en.account.pausedTitle)).toBeInTheDocument();
    expect(screen.getByText(en.account.pause.quality_flagged)).toBeInTheDocument();
    expect(screen.getByText(en.templates.pausedBySchoolOs)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en.account.resume }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: en.account.resume }));
    expect(await screen.findByText(en.errors.messaging_still_restricted.title)).toBeInTheDocument();
  });

  it("saves settings with If-Match", async () => {
    signedIn([CONFIGURE, READ]);
    stub.routes["GET /bff/api/v1/messaging/account"] = () => Response.json(connected());
    stub.routes["GET /bff/api/v1/messaging/settings"] = () =>
      Response.json(settings({ version: 4 }));
    stub.routes["PUT /bff/api/v1/messaging/settings"] = () =>
      Response.json(settings({ version: 5 }));
    renderWithIntl(<WhatsAppSettingsPage />);
    const phone = await screen.findByLabelText(new RegExp(en.settings.officePhone));
    await userEvent.type(phone, "9000011111");
    await userEvent.click(screen.getByRole("button", { name: en.settings.save }));
    await waitFor(() => expect(stub.callsTo("PUT /bff/api/v1/messaging/settings")).toHaveLength(1));
    const call = stub.callsTo("PUT /bff/api/v1/messaging/settings")[0];
    expect(call?.headers.get("If-Match")).toBe('W/"4"');
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      office_phone: "9000011111",
      notices_enabled: false,
      quiet_start: "21:00:00",
    });
  });

  it("shows readers the state without change buttons", async () => {
    signedIn([READ]);
    stub.routes["GET /bff/api/v1/messaging/account"] = () => Response.json(connected());
    stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings());
    renderWithIntl(<WhatsAppSettingsPage />);
    expect(await screen.findByText("+91 90000 01234")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en.account.disconnect })).toBeNull();
    expect(screen.queryByRole("button", { name: en.settings.save })).toBeNull();
  });
});

describe("guardian opt-ins (US-2202, US-2203)", () => {
  it("shows each category, a parent's STOP and a changed number, and records a decision", async () => {
    signedIn([RECORD, READ, "student.update_nonidentity"]);
    stub.routes[`GET /bff/api/v1/guardians/${GUARDIAN}/optins`] = () => Response.json(optins());
    stub.routes[`POST /bff/api/v1/guardians/${GUARDIAN}/optins`] = () =>
      problem(409, "opted_out_by_parent");
    renderWithIntl(
      <GuardianOptinsCard
        studentId={STUDENT}
        guardians={[{ id: GUARDIAN, full_name: "Synthetic Parent", version: 1 }]}
      />,
    );
    expect(await screen.findByText(en.optins.stoppedByParent)).toBeInTheDocument();
    expect(screen.getByText(en.optins.mobileEnding.replace("{last4}", "1234"))).toBeInTheDocument();
    expect(screen.getByText(en.optins.states.not_asked)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en.optins.record }));
    const dialog = await screen.findByRole("dialog");
    await within(dialog).findByLabelText(en.optins.decidedOn);
    await userEvent.click(within(dialog).getByRole("button", { name: en.optins.save }));
    await waitFor(() =>
      expect(stub.callsTo(`POST /bff/api/v1/guardians/${GUARDIAN}/optins`)).toHaveLength(1),
    );
    const call = stub.callsTo(`POST /bff/api/v1/guardians/${GUARDIAN}/optins`)[0];
    expect(call?.headers.get("If-Match")).toBe('W/"2"');
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({
      category: "notices",
      status: "opted_in",
      method: "in_person",
    });
    expect(await screen.findByText(en.errors.opted_out_by_parent.title)).toBeInTheDocument();
  });

  it("FR-UI-097: a signed form is added in the dialog, not uploaded elsewhere and its ID pasted", async () => {
    signedIn([RECORD, READ, "student.update_nonidentity"]);
    const optinsPath = `POST /bff/api/v1/guardians/${GUARDIAN}/optins`;
    stub.routes[`GET /bff/api/v1/guardians/${GUARDIAN}/optins`] = () => Response.json(optins());
    stub.routes["POST /bff/api/v1/documents/uploads"] = () =>
      Response.json({ upload_id: "up-1", url: "https://files.test/up", fields: { key: "k" } });
    stub.routes["POST /bff/api/v1/documents"] = () => Response.json({ id: "doc-9" });
    stub.routes[optinsPath] = () => Response.json(optins());
    setStorageSendForTesting(() => Promise.resolve(new Response(null, { status: 204 })));
    try {
      renderWithIntl(
        <GuardianOptinsCard
          studentId={STUDENT}
          guardians={[{ id: GUARDIAN, full_name: "Synthetic Parent", version: 1 }]}
        />,
      );
      await userEvent.click(await screen.findByRole("button", { name: en.optins.record }));
      const dialog = within(await screen.findByRole("dialog"));
      await userEvent.selectOptions(dialog.getByLabelText(en.optins.method), "signed_form");
      await dialog.findByLabelText(en.optins.evidence);
      await userEvent.click(dialog.getByRole("button", { name: en.optins.save }));
      expect(await dialog.findByText(messages.en.validation.required)).toBeVisible();
      expect(stub.callsTo(optinsPath)).toHaveLength(0);
      await userEvent.upload(
        await dialog.findByLabelText(en.optins.evidence),
        new File(["x"], "form.jpg", { type: "image/jpeg" }),
      );
      await userEvent.click(dialog.getByRole("button", { name: en.optins.save }));
      await waitFor(() => expect(stub.callsTo(optinsPath)).toHaveLength(1));
    } finally {
      setStorageSendForTesting(undefined);
    }
    expect(
      JSON.parse(stub.callsTo("POST /bff/api/v1/documents/uploads")[0]?.body ?? "{}"),
    ).toMatchObject({ purpose: "evidence" });
    expect(JSON.parse(stub.callsTo(optinsPath)[0]?.body ?? "{}")).toMatchObject({
      method: "signed_form",
      status: "opted_in",
      evidence_document_id: "doc-9",
    });
  });

  it("FR-UI-097: a class teacher, whose uploads must be shared with a section, hands the form to the office", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(me([RECORD, READ], { roles: ["class_teacher"] }));
    stub.routes[`GET /bff/api/v1/guardians/${GUARDIAN}/optins`] = () => Response.json(optins());
    renderWithIntl(
      <GuardianOptinsCard
        studentId={STUDENT}
        guardians={[{ id: GUARDIAN, full_name: "Synthetic Parent", version: 1 }]}
      />,
    );
    await userEvent.click(await screen.findByRole("button", { name: en.optins.record }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(en.optins.formByOffice)).toBeVisible();
    expect(
      within(dialog.getByLabelText(en.optins.method)).queryByRole("option", {
        name: en.optins.choices.signed_form,
      }),
    ).toBeNull();
  });

  it("FR-DDA-475: an exam coordinator who is also a class teacher hands the form to the office too", async () => {
    stub.routes["GET /bff/api/v1/me"] = () =>
      Response.json(
        me([RECORD, READ], {
          roles: ["exam_coordinator", "class_teacher"],
          scoped_permissions: [RECORD, READ],
        }),
      );
    stub.routes[`GET /bff/api/v1/guardians/${GUARDIAN}/optins`] = () => Response.json(optins());
    renderWithIntl(
      <GuardianOptinsCard
        studentId={STUDENT}
        guardians={[{ id: GUARDIAN, full_name: "Synthetic Parent", version: 1 }]}
      />,
    );
    await userEvent.click(await screen.findByRole("button", { name: en.optins.record }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(dialog.getByText(en.optins.formByOffice)).toBeVisible();
  });

  it("FR-MSG-008: the decision date defaults to today in India whatever the PC's time zone", async () => {
    // 12:00 UTC on 4 Nov is 17:30 IST on 4 Nov but already 01:00 on 5 Nov on a PC set to
    // Auckland: the API refuses a future date (date_in_future), so the PC's day must not leak.
    const zone = process.env.TZ;
    process.env.TZ = "Pacific/Auckland";
    vi.useFakeTimers({ toFake: ["Date"], now: new Date("2026-11-04T12:00:00Z") });
    try {
      signedIn([RECORD, READ, "student.update_nonidentity"]);
      stub.routes[`GET /bff/api/v1/guardians/${GUARDIAN}/optins`] = () => Response.json(optins());
      renderWithIntl(
        <GuardianOptinsCard
          studentId={STUDENT}
          guardians={[{ id: GUARDIAN, full_name: "Synthetic Parent", version: 1 }]}
        />,
      );
      await userEvent.click(await screen.findByRole("button", { name: en.optins.record }));
      const dialog = within(await screen.findByRole("dialog"));
      const decided = await dialog.findByLabelText(en.optins.decidedOn);
      expect(decided).toHaveValue("04/11/2026");
    } finally {
      vi.useRealTimers();
      if (zone === undefined) delete process.env.TZ;
      else process.env.TZ = zone;
    }
  });

  it("is hidden where messaging is not offered", async () => {
    signedIn([RECORD, READ]);
    stub.routes[`GET /bff/api/v1/guardians/${GUARDIAN}/optins`] = () =>
      problem(404, "module_unavailable");
    const { container } = renderWithIntl(
      <GuardianOptinsCard
        studentId={STUDENT}
        guardians={[{ id: GUARDIAN, full_name: "Synthetic Parent", version: 1 }]}
      />,
    );
    await waitFor(() =>
      expect(stub.callsTo(`GET /bff/api/v1/guardians/${GUARDIAN}/optins`).length).toBeGreaterThan(
        0,
      ),
    );
    await waitFor(() => expect(container.textContent).not.toContain(en.optins.title));
  });
});

describe("delivery log (US-2208)", () => {
  it("lists messages with plain reasons and the last four digits only", async () => {
    signedIn([READ]);
    const body: MessagePage = {
      items: [
        {
          id: "0192f3a4-0000-7000-8000-00000000f201",
          purpose: "absence_alert",
          kind: "template",
          template_key: "absence_alert",
          template_version: 1,
          language: "en",
          language_fallback: true,
          guardian_id: GUARDIAN,
          student_id: STUDENT,
          source_type: "attendance_day",
          source_id: "0192f3a4-0000-7000-8000-00000000f301",
          phone_last4: "1234",
          status: "failed",
          skip_reason: null,
          error_code: "meta:131026",
          error_reason: "not_on_whatsapp",
          attempts: 1,
          has_link: false,
          queued_at: "2026-10-17T05:30:00Z",
          sent_at: null,
          delivered_at: null,
          read_at: null,
          failed_at: "2026-10-17T05:31:00Z",
        },
      ],
      next_cursor: null,
    };
    stub.routes["POST /bff/api/v1/messages/search"] = () => Response.json(body);
    renderWithIntl(<MessagesScreen guardianId={GUARDIAN} />);
    expect(await screen.findByText(en.log.reasons.not_on_whatsapp)).toBeInTheDocument();
    expect(screen.getByText(en.log.fallback)).toBeInTheDocument();
    expect(screen.getByText(en.log.phoneEnding.replace("{last4}", "1234"))).toBeInTheDocument();
    const call = stub.callsTo("POST /bff/api/v1/messages/search")[0];
    expect(call?.url.search).toBe("");
    expect(JSON.parse(call?.body ?? "{}")).toMatchObject({ guardian_id: GUARDIAN, limit: 50 });
  });

  it("says a fee reminder was skipped because the follow-up log paused it (FR-FEE-251)", async () => {
    signedIn([READ]);
    const body: MessagePage = {
      items: [
        {
          id: "0192f3a4-0000-7000-8000-00000000f202",
          purpose: "fee_reminder",
          kind: "template",
          template_key: "fee_reminder",
          template_version: 1,
          language: "en",
          language_fallback: false,
          guardian_id: GUARDIAN,
          student_id: STUDENT,
          source_type: "fee_account",
          source_id: "0192f3a4-0000-7000-8000-00000000f302",
          phone_last4: "1234",
          status: "skipped",
          skip_reason: "reminders_paused",
          error_code: null,
          error_reason: null,
          attempts: 0,
          has_link: false,
          queued_at: "2026-10-17T05:30:00Z",
          sent_at: null,
          delivered_at: null,
          read_at: null,
          failed_at: null,
        },
      ],
      next_cursor: null,
    };
    stub.routes["POST /bff/api/v1/messages/search"] = () => Response.json(body);
    renderWithIntl(<MessagesScreen guardianId={GUARDIAN} />);
    const reasons = en.log.reasons as Record<string, string>;
    expect(reasons.reminders_paused).toBeTruthy();
    expect(await screen.findByText(reasons.reminders_paused ?? "")).toBeInTheDocument();
    expect(screen.queryByText(en.log.reasons.other)).not.toBeInTheDocument();
  });

  it("has a plain reason for every message that was no longer true when it was due (FR-MSG-121..123, FR-PTM-039, FR-PTM-040)", () => {
    const reasons = en.log.reasons as Record<string, string>;
    for (const code of [
      "guardian_unlinked",
      "student_left",
      "mark_changed",
      "day_off",
      "fee_paid",
      "amount_changed",
      "receipt_cancelled",
      "closure_changed",
      "ptm_cancelled",
      "ptm_slot_changed",
      "ptm_not_cancelled",
      "not_invited",
    ]) {
      expect(reasons[code], code).toBeTruthy();
    }
  });

  it("says that notices and receipts still go out on days without automatic messages (FR-MSG-124)", () => {
    expect(en.settings.noMessageDatesHint).toMatch(/receipts .* notices, still go out/);
  });

  it("filters by status in the POST body and shows the filter as a removable chip", async () => {
    signedIn([READ]);
    stub.routes["POST /bff/api/v1/messages/search"] = () =>
      Response.json({ items: [], next_cursor: null } satisfies MessagePage);
    renderWithIntl(<MessagesScreen />);
    expect(await screen.findByText(en.log.emptyTitle)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText(en.log.status), "failed");
    expect(await screen.findByText(en.log.noResultsTitle)).toBeInTheDocument();
    const search = "POST /bff/api/v1/messages/search";
    await waitFor(() =>
      expect(JSON.parse(stub.callsTo(search).at(-1)?.body ?? "{}")).toMatchObject({
        status: "failed",
      }),
    );
    expect(stub.callsTo(search).every((c) => c.url.search === "")).toBe(true);
    await userEvent.click(
      screen.getByRole("button", {
        name: `Remove filter ${en.log.status}: ${en.log.statuses.failed}`,
      }),
    );
    expect(await screen.findByText(en.log.emptyTitle)).toBeInTheDocument();
  });
});

describe("WhatsApp set-up steps", () => {
  it("derive the step from the account's state only", () => {
    expect(connectStep({ connected: false, status: null })).toBe(0);
    expect(connectStep({ connected: false, status: "connecting" })).toBe(1);
    expect(connectStep({ connected: true, status: "active" })).toBe(2);
  });

  it("the settings form says when changes are not saved yet and can discard them", async () => {
    signedIn([CONFIGURE, READ]);
    stub.routes["GET /bff/api/v1/messaging/account"] = () => Response.json(connected());
    stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings());
    renderWithIntl(<WhatsAppSettingsPage />);
    const phone = await screen.findByLabelText(new RegExp(en.settings.officePhone));
    expect(screen.getByText(messages.en.ui.saveBar.noChanges)).toBeInTheDocument();
    await userEvent.type(phone, "9000011111");
    expect(screen.getByText(messages.en.ui.saveBar.unsaved)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: en.settings.discard }));
    expect(await screen.findByLabelText(new RegExp(en.settings.officePhone))).toHaveValue("");
    expect(stub.callsTo("PUT /bff/api/v1/messaging/settings")).toHaveLength(0);
  });
});

describe("a class teacher's Messages page (web audit A2, FR-UX-AUD-009)", () => {
  it("says messages are shown per student, not that the list failed to load", async () => {
    stub.routes["GET /bff/api/v1/me"] = () => Response.json(me(["message.read"]));
    stub.routes["POST /bff/api/v1/messages/search"] = () =>
      problem(422, "validation_error", {
        errors: [{ field: "student_id", code: "filter_required", message_key: "errors.x" }],
      });
    renderWithIntl(<MessagesScreen />);
    expect(await screen.findByText(en.scopedTitle)).toBeInTheDocument();
    expect(screen.queryByText(messages.en.common.loadErrorTitle)).not.toBeInTheDocument();
  });

  it("every message purpose has a name and can be filtered", () => {
    expect([...MESSAGE_PURPOSES].sort()).toEqual(Object.keys(en.log.purposes).sort());
  });
});

describe("templates and the log's pages (web audit A2, FR-UX-AUD-009)", () => {
  it("every template key in the table has a name in words", async () => {
    signedIn([CONFIGURE, READ]);
    const [first] = connected().templates ?? [];
    stub.routes["GET /bff/api/v1/messaging/account"] = () =>
      Response.json(
        connected({
          templates: MESSAGE_PURPOSES.map((key) => ({ ...first!, template_key: key })),
        }),
      );
    stub.routes["GET /bff/api/v1/messaging/settings"] = () => Response.json(settings());
    renderWithIntl(<WhatsAppSettingsPage />);
    const names = within(await screen.findByRole("region", { name: en.templates.title }))
      .getAllByRole("row")
      .slice(1)
      .map((row) => within(row).getAllByRole("cell")[0]?.textContent ?? "");
    expect(names).toHaveLength(MESSAGE_PURPOSES.length);
    for (const name of names) expect(name).not.toMatch(/_|messaging\./);
  });

  it("the delivery log goes to the next page and back", async () => {
    signedIn([READ]);
    const row = (id: string, last4: string) => ({
      id,
      purpose: "school_notice",
      kind: "template",
      template_key: "school_notice",
      template_version: 1,
      language: "en",
      language_fallback: false,
      guardian_id: GUARDIAN,
      student_id: null,
      phone_last4: last4,
      status: "delivered",
      skip_reason: null,
      error_code: null,
      error_reason: null,
      attempts: 1,
      has_link: false,
      queued_at: "2026-10-17T05:30:00Z",
      sent_at: null,
      delivered_at: null,
      read_at: null,
      failed_at: null,
    });
    stub.routes["POST /bff/api/v1/messages/search"] = async (request) =>
      ((await request.json()) as { cursor?: string }).cursor === "c2"
        ? Response.json({ items: [row("m2", "2222")], next_cursor: null })
        : Response.json({ items: [row("m1", "1111")], next_cursor: "c2" });
    const user = userEvent.setup();
    renderWithIntl(<MessagesScreen guardianId={GUARDIAN} />);
    const ending = (last4: string) => en.log.phoneEnding.replace("{last4}", last4);
    expect(await screen.findByText(ending("1111"))).toBeInTheDocument();
    const pages = screen.getByRole("navigation", { name: en.logTitle });
    await user.click(within(pages).getByRole("button", { name: /next/i }));
    expect(await screen.findByText(ending("2222"))).toBeInTheDocument();
    await user.click(
      within(screen.getByRole("navigation", { name: en.logTitle })).getByRole("button", {
        name: /previous/i,
      }),
    );
    expect(await screen.findByText(ending("1111"))).toBeInTheDocument();
  });
});
