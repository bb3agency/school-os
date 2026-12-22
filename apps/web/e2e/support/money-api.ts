/**
 * Canned API for the money and parent communication journey (e2e/journey-money.spec.ts; wave
 * Q3-4, lead decisions D98): an accountant who sets up fees, works the counter, decides the
 * approvals, closes the day, reads the dues list, pauses and lifts fee reminders in the
 * follow-up log, reads the WhatsApp delivery log and the Tally dues.
 *
 * Answered only for the stand-in sign-in name `MONEY_ACCOUNTANT`, so the other journeys and their
 * /me stay as they were. The counter, the account page and the receipts come from the R2
 * cashier stand-in (r2-api.ts) and the rest from the shared stand-in (see stand-in.ts).
 * Stateful where the journey writes; `resetMoney()` (POST /__e2e/reset) starts again.
 * Synthetic data only ("Synthetica …" names, SYN-… admission numbers).
 */
import type { components } from "@schoolos/api-client";
import { structureChanges, structureNotice } from "./f3-api";
import { R2_IDS, R2_STUDENT } from "./r2-api";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

/** The accountant of the synthetic school (the accountant system role, plus message.read). */
export const MONEY_ACCOUNTANT = "money-accountant";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const YEAR_ID = "0192f3a4-0000-7000-8000-0000000000a1";
/** The shared stand-in's class (stand-in.ts CLASS_ID). */
const CLASS_ID = "0192f3a4-0000-7000-8000-0000000000c6";
const id = (n: number) => `0192f3a4-0000-7000-8000-0000000f9${n.toString(16).padStart(3, "0")}`;

export const MONEY_IDS = {
  user: id(0x001),
  membership: id(0x002),
  maker: id(0x003),
  concession: id(0x101),
  pause: id(0x201),
  lift: id(0x202),
  message: id(0x301),
  guardian: id(0x302),
  tallyStudent: id(0x401),
  head: id(0x501),
  plan: id(0x502),
} as const;

export const MONEY_TEXT = {
  maker: "Synthetica Office Admin",
  concessionReason: "Synthetic staff ward concession",
  accountant: "Synthetica Accountant",
  tallyStudent: "Synthetica Tally Kumar",
  plan: "Synthetica Class VII fees 2026-27",
} as const;

const HEADS: Schemas["HeadOut"][] = [
  {
    id: MONEY_IDS.head,
    code: "TUI",
    name: "Tuition fee",
    kind: "tuition",
    gst_exempt: true,
    active: true,
    sort_order: 1,
    tax_tuition: true,
    version: 1,
  },
];

function plans(): Schemas["FeePlanOut"][] {
  const term = (n: number, label: string, due: string): Schemas["InstalmentOut"] => ({
    instalment_no: n,
    label,
    due_on: due,
    amounts: { [MONEY_IDS.head]: "15000.00" },
    total: "15000.00",
  });
  return [
    {
      id: MONEY_IDS.plan,
      academic_year_id: YEAR_ID,
      class_id: CLASS_ID,
      category_code: null,
      plan_version: 1,
      status: "active",
      name: MONEY_TEXT.plan,
      late_fee_rule: { kind: "none" },
      previous_plan_id: null,
      lines: [
        {
          head_id: MONEY_IDS.head,
          head_code: "TUI",
          head_name: "Tuition fee",
          annual_amount: "30000.00",
          gst_exempt: true,
        },
      ],
      instalments: [term(1, "Term 1", "2026-06-15"), term(2, "Term 2", "2027-01-15")],
      annual_total: "30000.00",
      accounts: 2,
      version: 2,
    },
  ];
}

const PERMISSIONS = [
  "support.ticket.create",
  "student.read_basic",
  "task.read",
  "document.read",
  "finance.read",
  "tally.configure",
  "message.read",
  "fee.collect",
  "fee.manage",
  "fee.concession.request",
  "fee.concession.approve",
  "fee.receipt.cancel",
  "fee.refund.request",
  "fee.refund.approve",
  "fee.report",
  "fee.reconcile",
  "fee.addon.read",
  "fee.followup.record",
];

export function isMoneySubject(subject: string): boolean {
  return subject === MONEY_ACCOUNTANT;
}

const todayIst = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date());
const addDays = (day: string, days: number) => {
  const d = new Date(`${day}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + days);
  return d.toISOString().slice(0, 10);
};
const iso = () => new Date().toISOString();

interface State {
  concession: "pending" | "approved";
  closed: Schemas["DayCloseOut"] | null;
  entries: Schemas["FeeFollowupEntryOut"][];
}

let state: State = fresh();

function fresh(): State {
  return { concession: "pending", closed: null, entries: [] };
}

export function resetMoney(): void {
  state = fresh();
}

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: MONEY_IDS.user,
    membership_id: MONEY_IDS.membership,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: MONEY_TEXT.accountant,
    preferred_language: "en",
    roles: ["accountant"],
    permissions: PERMISSIONS,
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

function approvals(): Schemas["ApprovalItem"][] {
  if (state.concession !== "pending") return [];
  return [
    {
      kind: "concession",
      id: MONEY_IDS.concession,
      account_id: R2_IDS.account,
      student_id: R2_IDS.student,
      student_name: R2_STUDENT.name,
      class_section: R2_STUDENT.classSection,
      amount: "500.00",
      summary_code: "staff_ward",
      reason: MONEY_TEXT.concessionReason,
      requested_by: MONEY_IDS.maker,
      requested_by_name: MONEY_TEXT.maker,
      requested_at: iso(),
      receipt_id: null,
      receipt_number: null,
      mine: false,
      can_decide: true,
      version: 1,
    },
  ];
}

function dailyReport(): Schemas["DailyReportOut"] {
  return {
    date: todayIst(),
    by_mode: [{ mode: "cash", count: 1, total: "7600.00" }],
    by_collector: [
      {
        membership_id: MONEY_IDS.membership,
        name: "Synthetica Cashier",
        count: 1,
        total: "7600.00",
      },
    ],
    by_head: [
      { head_id: MONEY_IDS.head, head_name: "Tuition fee", total: "7500.00" },
      { head_id: null, head_name: "Late fee", total: "100.00" },
    ],
    first_receipt_number: "RCT/2026-27/000241",
    last_receipt_number: "RCT/2026-27/000241",
    denominations: [500, 200, 100, 50, 20, 10],
    receipts: [],
    cancellations: [],
    refunds: [],
    receipts_total: "7600.00",
    cancelled_total: "0.00",
    refunded_total: "0.00",
    net_total: "7600.00",
    cash_to_hand_over: "7600.00",
    cheque_to_hand_over: "0.00",
    closed: state.closed,
    sponsor_count: 0,
    sponsor_total: "0.00",
  };
}

function pausedNow(): Schemas["FeeFollowupEntryOut"] | null {
  const live = state.entries.filter((e) => !e.corrected);
  const last = live.find((e) => e.pause_until !== null || e.pause_lifted);
  return last && last.pause_until !== null && !last.pause_lifted ? last : null;
}

function dues(): Schemas["DuesOut"] {
  const pause = pausedNow();
  return {
    as_of: todayIst(),
    rows: [
      {
        account_id: R2_IDS.account,
        student_id: R2_IDS.student,
        display_name: R2_STUDENT.name,
        admission_no: R2_STUDENT.admissionNo,
        class_section: R2_STUDENT.classSection,
        overdue: "19600.00",
        oldest_due_on: addDays(todayIst(), -40),
        balance: "27100.00",
        last_payment_on: null,
        academic_year_id: YEAR_ID,
        academic_year_label: "2026-27",
        earlier_year: false,
        paused_until: pause?.pause_until ?? null,
        promise_status: null,
        promised_by: null,
        last_contact_on: state.entries[0]?.entry_on ?? null,
        sponsored: "0.00",
      },
    ],
    students: 1,
    total_overdue: "19600.00",
    arrears_students: 0,
    arrears_total: "0.00",
    followups: {
      paused: pause ? 1 : 0,
      promises_due: 0,
      promises_due_soon: 0,
      promises_broken: 0,
      no_contact: state.entries.length ? 0 : 1,
      no_contact_days: 30,
    },
  };
}

function followups(): Schemas["FeeFollowupLogOut"] {
  const pause = pausedNow();
  return {
    account_id: R2_IDS.account,
    student_id: R2_IDS.student,
    can_record: true,
    entries: state.entries,
    total: state.entries.length,
    state: {
      as_of: todayIst(),
      last_contact_on: state.entries[0]?.entry_on ?? null,
      paused:
        pause && pause.pause_until
          ? {
              entry_id: pause.id,
              reason: (pause.pause_reason ?? "hardship") as Schemas["FeePauseOut"]["reason"],
              until: pause.pause_until,
            }
          : null,
      promise: null,
    },
  };
}

function record(body: Body): [number, unknown] {
  const lift = body.lift_pause === true;
  const entry: Schemas["FeeFollowupEntryOut"] = {
    id: lift ? MONEY_IDS.lift : MONEY_IDS.pause,
    account_id: R2_IDS.account,
    action: (body.action as Schemas["FeeFollowupEntryOut"]["action"]) ?? "record_only",
    outcome:
      typeof body.outcome === "string"
        ? (body.outcome as Schemas["FeeFollowupEntryOut"]["outcome"])
        : null,
    entry_on: todayIst(),
    corrected: false,
    corrects_id: null,
    created_at: iso(),
    has_note: false,
    note: null,
    pause_lifted: lift,
    pause_reason:
      typeof body.pause_reason === "string"
        ? (body.pause_reason as Schemas["FeeFollowupEntryOut"]["pause_reason"])
        : null,
    pause_until: typeof body.pause_until === "string" ? body.pause_until : null,
    promised_amount: null,
    promised_by: null,
    recorded_by_name: MONEY_TEXT.accountant,
  };
  state.entries = [entry, ...state.entries];
  return [201, entry];
}

function deliveryLog(): Schemas["MessagingMessagePage"] {
  const at = iso();
  return {
    items: [
      {
        id: MONEY_IDS.message,
        attempts: 1,
        kind: "template",
        language: "en",
        language_fallback: false,
        purpose: "fee_receipt",
        status: "delivered",
        guardian_id: MONEY_IDS.guardian,
        student_id: R2_IDS.student,
        phone_last4: "0042",
        queued_at: at,
        sent_at: at,
        delivered_at: at,
        read_at: null,
        failed_at: null,
        error_code: null,
        error_reason: null,
        skip_reason: null,
        source_id: R2_IDS.receipt,
        source_type: "fee_receipt",
        template_key: "fee_receipt",
        template_version: 1,
        has_link: false,
      },
    ],
    next_cursor: null,
  };
}

function tallyStatus(): Schemas["ConnectorStatus"] {
  return {
    devices_active: 1,
    silent: false,
    last_sync_at: iso(),
    as_of: todayIst(),
    company: "Synthetica School Accounts",
    groups_selected: 1,
    parties: 1,
    parties_linked: 1,
    parties_unlinked: 0,
    total_due: "4500.00",
    unlinked_due: "0.00",
  };
}

function tallyDues(): Schemas["DuesPage"] {
  return {
    data: [
      {
        student_id: MONEY_IDS.tallyStudent,
        display_name: MONEY_TEXT.tallyStudent,
        admission_no: "SYN-2026-301",
        class_section: "VIII-B",
        total_due: "4500.00",
        overdue_due: "4500.00",
        overdue_bills: 1,
        ledgers: 1,
        as_of: todayIst(),
        shared_ledger: false,
        shared_with: 0,
        bills: [],
      },
    ],
    next_cursor: null,
    totals: {
      students_with_dues: 1,
      total_due: "4500.00",
      unlinked_parties: 0,
      unlinked_due: "0.00",
      as_of: todayIst(),
      classes: [],
    },
  };
}

/** The journey's answers, or undefined to let the R2 cashier and shared stand-ins answer. */
export function moneyAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
): [number, unknown] | undefined {
  if (!isMoneySubject(subject)) return undefined;
  const path = url.pathname;
  const get = method === "GET";
  const post = method === "POST";
  if (path === "/api/v1/me" && get) return [200, me()];
  if (path === "/api/v1/messaging/settings" && get) {
    // The layout only needs to know messaging is offered here (FR-MSG-024).
    return [200, { connected: true }];
  }
  if (path === "/api/v1/tally/status" && get) return [200, tallyStatus()];
  if (path === "/api/v1/tally/dues" && get) return [200, tallyDues()];
  if (path === "/api/v1/fees/status" && get) {
    return [
      200,
      {
        enabled: true,
        today: todayIst(),
        financial_year: "2026-27",
        day_closed: state.closed !== null,
        paper_size: "A5",
        online_payments: "off",
      } satisfies Schemas["FeeStatusOut"],
    ];
  }
  if (path === "/api/v1/fees/heads" && get) return [200, HEADS];
  // The fee structure notice and the year-on-year changes (FM-10), as the F3 stand-in has them.
  if (path === "/api/v1/fees/structure-notice" && get) return [200, structureNotice()];
  if (path === "/api/v1/fees/structure-changes" && get) return [200, structureChanges(url)];
  if (path === "/api/v1/fees/plans" && get) return [200, plans()];
  if (path === "/api/v1/fees/approvals" && get) return [200, approvals()];
  if (path === `/api/v1/fees/concessions/${MONEY_IDS.concession}/approve` && post) {
    state.concession = "approved";
    return [200, { id: MONEY_IDS.concession, status: "approved" }];
  }
  if (path === "/api/v1/fees/reports/daily" && get) return [200, dailyReport()];
  if (path === "/api/v1/fees/day-closes" && post) {
    if (state.closed) {
      return [409, { type: "about:blank", title: "Conflict", status: 409, code: "day_closed" }];
    }
    const count = (body.cash_count ?? null) as {
      notes: Record<string, number>;
      coins: string;
    } | null;
    const counted = count
      ? Object.entries(count.notes).reduce((sum, [v, n]) => sum + Number(v) * n, 0) +
        Number(count.coins)
      : null;
    state.closed = {
      cash_count: count,
      cash_counted: counted === null ? null : counted.toFixed(2),
      cash_difference: counted === null ? null : (counted - 7600).toFixed(2),
      handed_to: (body.handed_to ?? null) as "bank" | "management" | "safe" | null,
      note: typeof body.note === "string" ? body.note : null,
      close_date: todayIst(),
      closed_at: iso(),
      closed_by: MONEY_IDS.membership,
      closed_by_name: MONEY_TEXT.accountant,
      receipt_count: 1,
      receipt_total: "7600.00",
    };
    return [200, dailyReport()];
  }
  if (path === "/api/v1/fees/dues" && get) return [200, dues()];
  if (path === `/api/v1/fees/accounts/${R2_IDS.account}/followups`) {
    if (get) return [200, followups()];
    if (post) return record(body);
  }
  if (path === "/api/v1/messages/search" && post) return [200, deliveryLog()];
  return undefined;
}
