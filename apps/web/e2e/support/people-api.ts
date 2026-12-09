/**
 * Canned API for journey Q4-3, people and compliance (e2e/journey-people.spec.ts; wave Q4, lead
 * decisions D103). Two stand-in sign-in names of one CBSE school:
 *
 * - the principal (staff register, compliance, committees, wellbeing, disclosure, brief, go-live);
 * - the owner (school settings, compliance and the brief, but no `staff.read`: ADR-0067
 *   decision 6, an owner decision still open).
 *
 * Stateful only where the journey changes something: the school's switch
 * `staff_register_enabled` (PATCH /tenant), which the shell's layout reads from `modules_hidden`,
 * and the people added to the register. Compliance screens answer from the F3 office's canned
 * school (f3-api.ts), the disclosure from the R3 principal's (r3-api.ts). Synthetic data only.
 */
import type { components } from "@schoolos/api-client";
import { F3_OFFICE, f3Answer } from "./f3-api";
import { DPO_PRINCIPAL, r3Answer } from "./r3-api";

type Schemas = components["schemas"];
type Body = Record<string, unknown>;

export const PEOPLE_PRINCIPAL = "q4-people-principal";
export const PEOPLE_OWNER = "q4-people-owner";

const T1 = "0192f3a4-0000-7000-8000-000000000001";
const id = (suffix: string) => `0192f3a4-0000-7000-8000-0000004${suffix.padStart(7, "0")}`;

export const PEOPLE_TEXT = {
  driver: "Synthetica Driver Ramesh",
  teacher: "Synthetica Teacher Kavya",
} as const;

const SHARED = [
  "compliance.read",
  "compliance.manage",
  "committees.read",
  "committees.manage",
  "brief.read",
  "tenant.settings.manage",
  "tenant.structure.manage",
  "disclosure.edit",
  "disclosure.publish",
];
const PERMISSIONS: Record<string, string[]> = {
  [PEOPLE_PRINCIPAL]: [
    ...SHARED,
    "staff.read",
    "staff.manage",
    "staff.safety.read",
    "staff.safety.manage",
    "wellbeing.referral.manage",
  ],
  [PEOPLE_OWNER]: [...SHARED, "user.manage", "role.assign"],
};

export function isPeopleSubject(subject: string): boolean {
  return subject in PERMISSIONS;
}

interface State {
  staffOn: boolean;
  version: number;
  people: Schemas["StaffRecordOut"][];
}

function person(
  suffix: string,
  full_name: string,
  designation: string,
  category: Schemas["StaffRecordOut"]["category"],
  login: boolean,
): Schemas["StaffRecordOut"] {
  return {
    id: id(suffix),
    full_name,
    designation,
    category,
    appointment_type: null,
    gender: null,
    date_of_birth: null,
    joined_on: "2024-06-01",
    left_on: null,
    working: true,
    works_with_children: true,
    academic_qualification: null,
    professional_qualification: null,
    teaching_levels: [],
    subjects: [],
    phone_last4: login ? null : "0101",
    phone: null,
    login: login ? { membership_id: id("91"), display_name: full_name, active: true } : null,
    udise_missing: [],
    safety: { state: "missing", next_due: null },
    created_at: "2026-11-20T04:30:00Z",
    updated_at: "2026-11-20T04:30:00Z",
    version: 1,
  } as Schemas["StaffRecordOut"];
}

function fresh(): State {
  return {
    staffOn: false,
    version: 3,
    people: [
      person("11", PEOPLE_TEXT.driver, "Bus driver", "transport", false),
      person("12", PEOPLE_TEXT.teacher, "TGT Science", "teaching", true),
    ],
  };
}

let state = fresh();

export function resetPeople(): void {
  state = fresh();
}

function me(subject: string): Schemas["app__identity__schemas__MeOut"] {
  const owner = subject === PEOPLE_OWNER;
  return {
    user_id: id(owner ? "21" : "22"),
    membership_id: id(owner ? "31" : "32"),
    tenant_id: T1,
    tenant_ids: [T1],
    display_name: owner ? "Synthetica Owner" : "Synthetica Principal",
    preferred_language: "en",
    roles: [owner ? "owner" : "principal"],
    permissions: PERMISSIONS[subject] ?? [],
    scopes: [{ type: "school", ref: null }],
    mfa: true,
    tenant_status: "active",
    settings: { idle_timeout_minutes: 15, date_format: "DD/MM/YYYY", languages: ["en"] },
  };
}

const CATALOGUE: Schemas["StaffCatalogueOut"] = {
  categories: [
    { value: "teaching", label: "Teaching" },
    { value: "transport", label: "Transport" },
  ],
  appointment_types: [{ value: "regular", label: "Regular" }],
  genders: [{ value: "female", label: "Female" }],
  academic_qualifications: [{ value: "graduate", label: "Graduate" }],
  professional_qualifications: [{ value: "b_ed", label: "B.Ed. or equivalent" }],
  teaching_levels: [{ value: "primary", label: "Primary (I-V)" }],
  verification_kinds: [
    { value: "police", label: "Police verification", revalidate_months: 36, required: true },
  ],
  training_topics: [
    { value: "psychological_first_aid", label: "Psychological first aid", wellbeing: true },
  ],
  verified: false,
};

function register(): Schemas["StaffRegisterOut"] {
  const working = state.people.filter((p) => p.working);
  return {
    items: state.people,
    total: state.people.length,
    counts: {
      working: working.length,
      left: state.people.length - working.length,
      teaching: working.filter((p) => p.category === "teaching").length,
      without_login: working.filter((p) => p.login === null).length,
      udise_incomplete: 0,
    },
    catalogue: CATALOGUE,
    logins: [],
    can_manage: true,
    can_read_safety: true,
    today: "2026-11-23",
  };
}

/** The go-live staff register step (FR-ONB-031): counts for `staff.read`, restricted otherwise. */
function goLive(subject: string): Schemas["GoLiveOut"] {
  const { working, teaching } = register().counts;
  const status: Schemas["GoLiveStepOut"]["status"] = !state.staffOn
    ? "not_applicable"
    : subject === PEOPLE_OWNER
      ? "restricted"
      : "done";
  const step: Schemas["GoLiveStepOut"] = {
    key: "staff_register",
    status,
    counts: status === "done" ? { working, teaching } : {},
    threshold: 1,
    href: "/staff-register",
    opened: true,
  };
  return {
    version: 1,
    steps: [
      {
        key: "staff",
        status: "done",
        counts: { active: 4, invited: 0, without_role: 0 },
        threshold: 2,
        href: "/settings/users",
        opened: true,
      },
      step,
    ],
    done: status === "done" ? 2 : 1,
    todo: 0,
    not_applicable: status === "not_applicable" ? 1 : 0,
    restricted: status === "restricted" ? 1 : 0,
    complete: status !== "restricted",
  };
}

function brief(): Schemas["WeeklyBriefOut"] {
  return {
    id: null,
    stored: false,
    week_start: "2026-11-16",
    week_end: "2026-11-22",
    as_of: "2026-11-23",
    built_at: null,
    previous_week_start: null,
    small_cell_min: 5,
    readiness: [
      {
        profile_key: "cbse-registration",
        label: "CBSE registration",
        students: null,
        ready: null,
        needs_parent: null,
        needs_school: null,
        blocked: null,
        ready_change: null,
      },
    ],
    findings: { blockers: 0, warnings: 0, students_with_blockers: 0 },
    changes_waiting: 0,
    certificates_issued: 0,
    deadlines: [],
    deadline_days: 14,
    fees: null,
    ask: { answers: 0, included: 0 },
  } as Schemas["WeeklyBriefOut"];
}

/**
 * The journey's answer to a request, or undefined when this module does not own the path.
 * `fallback` is the shared stand-in's answer (the school profile it decorates).
 */
export function peopleAnswer(
  method: string,
  url: URL,
  subject: string,
  body: Body,
  fallback: () => [number, unknown],
): [number, unknown] | undefined {
  if (!isPeopleSubject(subject)) return undefined;
  const path = url.pathname;
  const get = method === "GET";

  if (path === "/api/v1/me" && get) return [200, me(subject)];
  if (path === "/api/v1/tenant" && (get || method === "PATCH")) {
    if (method === "PATCH" && typeof body.staff_register_enabled === "boolean") {
      state.staffOn = body.staff_register_enabled;
      state.version += 1;
    }
    const [, base] = fallback();
    const tenant = (base ?? {}) as Record<string, unknown>;
    const hidden = ((tenant.modules_hidden as string[] | undefined) ?? []).filter(
      (key) => key !== "staff",
    );
    return [
      200,
      {
        ...tenant,
        boards: ["CBSE"],
        version: state.version,
        modules_hidden: state.staffOn ? hidden : [...hidden, "staff"],
        settings: {
          ...((tenant.settings as Record<string, unknown> | undefined) ?? {}),
          staff_register_enabled: state.staffOn,
        },
      },
    ];
  }
  if (path.startsWith("/api/v1/staff-register")) {
    if (!state.staffOn) return [404, { status: 404, code: "module_hidden", title: "Not found" }];
    if (subject === PEOPLE_OWNER)
      return [403, { status: 403, code: "forbidden", title: "Forbidden" }];
    if (path === "/api/v1/staff-register" && get) return [200, register()];
    if (path === "/api/v1/staff-register/trainings" && get) {
      const trainings: Schemas["StaffTrainingsOut"] = {
        items: [],
        topics: CATALOGUE.training_topics,
        can_manage: true,
      };
      return [200, trainings];
    }
    if (path === "/api/v1/staff-register/safety" && get) {
      return [
        200,
        {
          items: [],
          counts: {
            working_with_children: 2,
            without_clear_checks: 2,
            due_soon: 0,
            lapsed: 0,
            pending: 0,
            adverse: 0,
          },
          required_kinds: CATALOGUE.verification_kinds,
          due_soon_days: 60,
          can_manage: true,
          today: "2026-11-23",
        },
      ];
    }
    return undefined;
  }
  if (path === "/api/v1/go-live" && get) return [200, goLive(subject)];
  if (path === "/api/v1/brief/weekly" && get) return [200, brief()];
  if (path === "/api/v1/brief/weekly/history" && get) return [200, { items: [] }];
  if (path === "/api/v1/brief/preferences" && get)
    return [200, { in_app: true, email: false, email_available: false, version: 0 }];
  if (path === "/api/v1/wellbeing/referral-settings" && get) {
    const settings: Schemas["ReferralSettingsOut"] = {
      enabled: false,
      counsellor: null,
      can_change: true,
      can_use: false,
      staff: [],
      version: 0,
    };
    return [200, settings];
  }
  if (path.startsWith("/api/v1/wellbeing/"))
    return [404, { status: 404, code: "module_hidden", title: "Not found" }];
  // Compliance screens: the F3 office's canned school; the disclosure: the R3 principal's.
  if (path.startsWith("/api/v1/compliance/")) return f3Answer(method, url, F3_OFFICE, body);
  if (path.startsWith("/api/v1/disclosure/")) return r3Answer(method, url, DPO_PRINCIPAL, body);
  return undefined;
}
