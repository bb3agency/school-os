/**
 * Canned API for journey Q3-1, onboarding and go-live (e2e/journey-onboarding.spec.ts; wave Q3,
 * lead decisions D98): the operator provisions a school, activates it and its subscription; the
 * office admin sets up the year, classes and sections, invites a colleague, imports the class
 * list (and undoes it) and follows the go-live checklist, which is counted from this state as
 * the API counts it (app/golive/service.py). Only the two journey subjects below are answered
 * here; the import itself is the M1 import stand-in (journey-api.ts), whose commit and undo this
 * module watches. `resetOnboarding()` (POST /__e2e/reset) starts again. Synthetic data only.
 */
import type { components } from "@schoolos/api-client";
import { IDS } from "./journey-api";

import { credentialFor, signInNameOf } from "./people-sign-in-api";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

export const ONB_OPERATOR = "onb-operator";
export const ONB_OFFICE = "onb-office";
export const ONB_IDS = {
  tenant: "0192f3a4-0000-7000-8000-0000000003b1",
  deployment: "0192f3a4-0000-7000-8000-0000000003b2",
  subscription: "0192f3a4-0000-7000-8000-0000000003b3",
  billingAccount: "0192f3a4-0000-7000-8000-0000000003b4",
  plan: "0192f3a4-0000-7000-8000-00000000a001",
  invitedUser: "0192f3a4-0000-7000-8000-0000000003c1",
  invitedMembership: "0192f3a4-0000-7000-8000-0000000003c2",
} as const;
/** The school side answers as the stand-in's canned school (its /tenant, /me/schools…). */
const T1 = "0192f3a4-0000-7000-8000-000000000001";
const OFFICE_MEMBERSHIP = "0192f3a4-0000-7000-8000-0000000003a1";

const OFFICE_PERMISSIONS = [
  "support.ticket.create",
  "student.read_basic",
  "student.create",
  "tenant.structure.manage",
  "user.manage",
  "role.assign",
  "import.run",
  "import.commit",
  "document.upload",
  "document.read",
  "dq.findings.read",
];

const iso = () => new Date().toISOString();
const page = (data: unknown[]) => ({ data, next_cursor: null });
const notFound = () =>
  [404, { type: "about:blank", title: "Not found", status: 404, code: "not_found" }] as [
    number,
    unknown,
  ];
let counter = 0;
const newId = (block: string) =>
  `0192f3a4-0000-7000-8000-${block}${String((counter += 1)).padStart(12 - block.length, "0")}`;

interface State {
  provisioned: boolean;
  tenantStatus: "provisioning" | "active";
  subscriptionStatus: "trial" | "active";
  schoolName: string;
  code: string;
  years: Schemas["AcademicYearOut"][];
  classes: Schemas["ClassOut"][];
  sections: Schemas["SectionOut"][];
  users: Schemas["UserOut"][];
  students: number;
  notifications: Schemas["NotificationOut"][];
}

function fresh(): State {
  return {
    provisioned: false,
    tenantStatus: "provisioning",
    subscriptionStatus: "trial",
    schoolName: "",
    code: "",
    years: [],
    classes: [],
    sections: [],
    users: [],
    students: 0,
    notifications: [],
  };
}
let state = fresh();

export function resetOnboarding(): void {
  state = fresh();
  counter = 0;
}

/* ------------------------------------------------------------------ control plane */

function subscription(): Schemas["SubscriptionOut"] {
  const trial = state.subscriptionStatus === "trial";
  return {
    id: ONB_IDS.subscription,
    tenant_id: ONB_IDS.tenant,
    billing_account_id: ONB_IDS.billingAccount,
    plan_id: ONB_IDS.plan,
    pending_plan_id: null,
    status: state.subscriptionStatus,
    trial_ends_at: trial ? "2099-01-01T00:00:00Z" : null,
    current_period_start: "2026-11-01",
    current_period_end: "2026-11-30",
    price_override_inr: null,
    override_reason: null,
    past_due_since: null,
    grace_ends_on: null,
    cancel_at_period_end: false,
    cancelled_at: null,
    version: trial ? 1 : 2,
  };
}

function tenantDetail(): Schemas["TenantDetailOut"] {
  return {
    tenant_id: ONB_IDS.tenant,
    school_name: state.schoolName,
    code: state.code,
    tier: "shared",
    tenant_status: state.tenantStatus,
    deployment_status: "healthy",
    plan_code: "standard",
    subscription_status: state.subscriptionStatus,
    app_version: "2026.11.1",
    last_heartbeat_at: null,
    created_at: "2026-11-18T04:30:00Z",
    boards: [],
    tenant_status_reason: null,
    security_hold: false,
    offboard_requested_at: null,
    offboard_requested_by: null,
    offboard_request_expires_at: null,
    offboard_approved_at: null,
    subscription: subscription(),
    counts: null,
    open_tickets: 0,
    invoices: [],
    flag_overrides: {},
    provisioning: null,
    offboarding: null,
  };
}

function operatorAnswer(method: string, path: string, body: Body): [number, unknown] | undefined {
  const post = method === "POST";
  if (path === "/api/v1/platform/tenants" && post) {
    state.provisioned = true;
    state.schoolName = String(body.school_name ?? "");
    state.code = String(body.code ?? "");
    const out: Schemas["ProvisionOut"] = {
      tenant_id: ONB_IDS.tenant,
      deployment_id: ONB_IDS.deployment,
      subscription_id: ONB_IDS.subscription,
      billing_account_id: ONB_IDS.billingAccount,
      tier: "shared",
      tenant_status: "provisioning",
      owner_invite: "created",
      owner_credential: credentialFor("Synthetica Owner"),
      heartbeat_key: null,
      heartbeat_key_id: null,
    };
    return [201, out];
  }
  if (!state.provisioned) return undefined;
  const detail = `/api/v1/platform/tenants/${ONB_IDS.tenant}`;
  if (path === detail && method === "GET") return [200, tenantDetail()];
  if (path === `${detail}/activate` && post) {
    state.tenantStatus = "active";
    return [200, tenantDetail()];
  }
  if (path === `/api/v1/platform/subscriptions/${ONB_IDS.subscription}` && method === "GET")
    return [200, subscription()];
  if (path === `/api/v1/platform/subscriptions/${ONB_IDS.subscription}/activate` && post) {
    if (state.tenantStatus !== "active") return notFound();
    state.subscriptionStatus = "active";
    return [200, subscription()];
  }
  return undefined;
}

/* ------------------------------------------------------------------ school side */

function me(): Schemas["app__identity__schemas__MeOut"] {
  return {
    user_id: "0192f3a4-0000-7000-8000-0000000003a0",
    membership_id: OFFICE_MEMBERSHIP,
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: "Synthetica Office Admin",
    preferred_language: "en",
    roles: ["office_admin"],
    permissions: OFFICE_PERMISSIONS,
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en", "te"] },
  };
}

function notify(key: "import.committed" | "import.reverted" | "import.validated", rows: number) {
  const titles = {
    "import.validated": "Import checked",
    "import.committed": "Import added to student records",
    "import.reverted": "Import undone",
  } as const;
  state.notifications.unshift({
    id: newId("0000000e"),
    template_key: key,
    language: "en",
    title: titles[key],
    body: `${rows} rows.`,
    params: { import_id: IDS.importNew, rows },
    resource_type: "import_batch",
    resource_id: IDS.importNew,
    created_at: iso(),
    read_at: null,
  });
}

/** The checklist as app/golive/service.py counts it, for the state above. */
function goLive(): Schemas["GoLiveOut"] {
  const current = state.years.find((year) => year.is_current);
  const sections = current ? state.sections.filter((s) => s.academic_year_id === current.id) : [];
  const active = 1;
  const invited = state.users.filter((user) => user.status === "invited").length;
  type Step = Schemas["GoLiveStepOut"];
  const step = (
    key: string,
    done: boolean,
    counts: Record<string, number>,
    href: string,
    threshold: number | null = null,
  ): Step => ({ key, status: done ? "done" : "todo", counts, threshold, href, opened: true });
  const restricted = (key: string, href: string): Step => ({
    key,
    status: "restricted",
    counts: {},
    threshold: null,
    href,
    opened: true,
  });
  const off = (key: string, href: string): Step => ({
    key,
    status: "not_applicable",
    counts: {},
    threshold: null,
    href,
    opened: true,
  });
  const steps: Step[] = [
    step(
      "structure",
      Boolean(current) && state.classes.length > 0 && sections.length > 0,
      { current_year: current ? 1 : 0, classes: state.classes.length, sections: sections.length },
      "/settings/structure",
    ),
    step("students", state.students >= 1, { students: state.students }, "/imports", 1),
    step("register", false, { checked: 0, blockers: 0, warnings: 0 }, "/findings"),
    step("staff", active >= 2, { active, invited, without_role: 0 }, "/settings/users", 2),
    step(
      "class_teachers",
      false,
      { sections: sections.length, with_class_teacher: 0 },
      "/settings/structure",
    ),
    off("whatsapp", "/settings/whatsapp"),
    off("fees", "/fees/setup"),
    restricted("certificates", "/settings/school"),
    restricted("dpdp", "/privacy/readiness"),
    restricted("calendar", "/findings/calendar"),
    step("documents", false, { indexed: 0 }, "/documents/new", 3),
  ];
  const count = (status: Step["status"]) => steps.filter((s) => s.status === status).length;
  return {
    version: 1,
    steps,
    done: count("done"),
    todo: count("todo"),
    not_applicable: count("not_applicable"),
    restricted: count("restricted"),
    complete: false,
  };
}

function schoolAnswer(
  method: string,
  url: URL,
  body: Body,
  next: () => [number, unknown] | undefined,
): [number, unknown] | undefined {
  const path = url.pathname;
  const get = method === "GET";
  const post = method === "POST";
  const now = iso();
  if (path === "/api/v1/me" && get) return [200, me()];
  if (path === "/api/v1/go-live" && get) return [200, goLive()];

  // US-202 (FR-TEN-010..013): the school starts with no structure.
  if (path === "/api/v1/academic-years" && get) return [200, page(state.years)];
  if (path === "/api/v1/academic-years" && post) {
    const isCurrent = body.is_current === true;
    if (isCurrent) state.years = state.years.map((year) => ({ ...year, is_current: false }));
    const year: Schemas["AcademicYearOut"] = {
      id: newId("0000000a"),
      label: String(body.label ?? ""),
      starts_on: String(body.starts_on ?? ""),
      ends_on: String(body.ends_on ?? ""),
      is_current: isCurrent,
      archived_at: null,
      in_use: false,
      version: 1,
      created_at: now,
      updated_at: now,
    };
    state.years.push(year);
    return [201, year];
  }
  if (path === "/api/v1/classes" && get) return [200, page(state.classes)];
  if (path === "/api/v1/classes" && post) {
    const created: Schemas["ClassOut"] = {
      id: newId("0000000c"),
      code: String(body.code ?? ""),
      display_en: String(body.display_en ?? ""),
      display_te:
        typeof body.display_te === "string" && body.display_te
          ? body.display_te
          : String(body.display_en ?? ""),
      sort_order: Number(body.sort_order ?? 0),
      archived_at: null,
      in_use: false,
      version: 1,
      created_at: now,
      updated_at: now,
    };
    state.classes.push(created);
    return [201, created];
  }
  // FR-FIT-110: the standard classes, only the range asked for.
  if (path === "/api/v1/classes/defaults" && post) {
    const codes = [
      "NUR",
      "LKG",
      "UKG",
      "I",
      "II",
      "III",
      "IV",
      "V",
      "VI",
      "VII",
      "VIII",
      "IX",
      "X",
    ];
    const from = codes.indexOf(String(body.first ?? "NUR"));
    const to = codes.indexOf(String(body.last ?? "X"));
    codes.forEach((code, index) => {
      if (index < from || index > to || state.classes.some((c) => c.code === code)) return;
      const name =
        index < 3 ? code : body.names === "number" ? `Class ${index - 2}` : `Class ${code}`;
      state.classes.push({
        id: newId("0000000c"),
        code,
        display_en: name,
        display_te: name,
        sort_order: (index + 1) * 10,
        archived_at: null,
        in_use: false,
        version: 1,
        created_at: now,
        updated_at: now,
      });
    });
    return [200, page(state.classes)];
  }
  // FR-FIT-109: many sections at once.
  if (path === "/api/v1/sections/several" && post) {
    const names = Array.isArray(body.names) ? (body.names as string[]) : [];
    const classIds = Array.isArray(body.class_ids) ? (body.class_ids as string[]) : [];
    const created = classIds.flatMap((classId) =>
      names.map((name) => ({
        id: newId("0000000d"),
        academic_year_id: String(body.academic_year_id ?? ""),
        class_id: classId,
        name,
        class_teacher_membership_id: null,
        archived_at: null,
        in_use: false,
        version: 1,
        created_at: now,
        updated_at: now,
      })),
    );
    state.sections.push(...created);
    return [201, { created, existing: 0 } satisfies Schemas["SectionsCreated"]];
  }
  if (path === "/api/v1/sections" && get) {
    const year = url.searchParams.get("academic_year_id");
    return [200, page(state.sections.filter((s) => !year || s.academic_year_id === year))];
  }
  if (path === "/api/v1/sections" && post) {
    const section: Schemas["SectionOut"] = {
      id: newId("0000000d"),
      academic_year_id: String(body.academic_year_id ?? ""),
      class_id: String(body.class_id ?? ""),
      name: String(body.name ?? ""),
      class_teacher_membership_id: null,
      archived_at: null,
      in_use: false,
      version: 1,
      created_at: now,
      updated_at: now,
    };
    state.sections.push(section);
    return [201, section];
  }

  // US-102 (FR-IAM-010..014): invite a colleague with a role.
  if (path === "/api/v1/users" && get) return [200, page(state.users)];
  if (path === "/api/v1/users" && post) {
    const user: Schemas["UserOut"] = {
      id: ONB_IDS.invitedUser,
      membership_id: ONB_IDS.invitedMembership,
      display_name: String(body.display_name ?? ""),
      sign_in_name: signInNameOf(String(body.display_name ?? "")),
      email: typeof body.email === "string" && body.email ? body.email : null,
      preferred_language: "en",
      status: "invited",
      expires_at: null,
      roles: Array.isArray(body.roles) ? (body.roles as string[]) : [],
      scopes: Array.isArray(body.scopes) ? (body.scopes as Schemas["UserOut"]["scopes"]) : [],
      last_login_at: null,
      created_at: now,
      contact_hidden: false,
      invitation_withdrawn: false,
      profile_shared: false,
      version: 1,
    };
    state.users = [user];
    const out: Schemas["PersonOut"] = { ...user, credential: credentialFor(user.display_name) };
    return [201, out];
  }
  if (path === `/api/v1/users/${ONB_IDS.invitedUser}` && get) {
    const user = state.users[0];
    return user ? [200, user] : notFound();
  }

  // The bell (FR-NOT-001): what the import raised.
  if (path === "/api/v1/notifications" && get) return [200, page(state.notifications)];
  if (path === "/api/v1/notifications/unread-count" && get)
    return [200, { count: state.notifications.filter((n) => !n.read_at).length }];

  // US-401: the M1 import stand-in answers; its result moves the student count. Any other
  // path is left to the rest of the stand-in (undefined).
  const action = /^\/api\/v1\/imports\/[0-9a-f-]{36}\/(validate|commit|revert)$/.exec(path)?.[1];
  if (!post || !action) return undefined;
  const answer = next();
  if (answer && answer[0] < 300) {
    const batch = answer[1] as Schemas["ImportOut"];
    const rows = batch.stats.committed ?? batch.stats.valid ?? 0;
    if (action === "validate") notify("import.validated", batch.stats.rows ?? 0);
    if (action === "commit") {
      state.students += rows;
      notify("import.committed", rows);
    }
    if (action === "revert") state.students = 0;
  }
  return answer;
}

/**
 * This journey's answer, or undefined when the request is not one of its subjects' (the
 * stand-in then answers as before). `next` asks the M1 import stand-in (journey-api.ts).
 */
export function onboardingAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  next: () => [number, unknown] | undefined,
): [number, unknown] | undefined {
  if (subject === ONB_OPERATOR) return operatorAnswer(method, url.pathname, body);
  if (subject === ONB_OFFICE) return schoolAnswer(method, url, body, next);
  return undefined;
}
