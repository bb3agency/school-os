import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";
import { checkbox, optionalText, text } from "@/lib/validation";
import * as z from "@/lib/zod";

/**
 * Staff register and staff safety register (ADR-0067; FR-STF-001..FR-STF-040) through the BFF.
 * `staff.read` sees the register and trainings, `staff.manage` adds people and records
 * trainings, `staff.safety.read` / `staff.safety.manage` see and record verification status
 * (restricted). These values only decide what the screens offer; the API checks every call and
 * answers 404 `module_hidden` while the school's switch `staff_register_enabled` is off. Names
 * and phone numbers travel in request bodies only (SEC-008).
 */

export const STAFF_PERM = {
  read: "staff.read",
  manage: "staff.manage",
  safetyRead: "staff.safety.read",
  safetyManage: "staff.safety.manage",
  settings: "tenant.settings.manage",
} as const;

export const STAFF_ANY = [
  STAFF_PERM.read,
  STAFF_PERM.manage,
  STAFF_PERM.safetyRead,
  STAFF_PERM.safetyManage,
] as const;

export const STAFF_KEYS = {
  all: ["staff", "staff-register"] as const,
  register: ["staff", "staff-register", "list"] as const,
  person: (id: string) => ["staff", "staff-register", "person", id] as const,
  checks: (id: string) => ["staff", "staff-register", "checks", id] as const,
  safety: ["staff", "staff-register", "safety"] as const,
  trainings: ["staff", "staff-register", "trainings"] as const,
  training: (id: string) => ["staff", "staff-register", "training", id] as const,
};

type S = components["schemas"];
export type Register = S["StaffRegisterOut"];
export type Person = S["StaffRecordOut"];
export type Catalogue = S["StaffCatalogueOut"];
export type Verifications = S["StaffVerificationsOut"];
export type Verification = S["StaffVerificationOut"];
export type SafetyOverview = S["StaffSafetyOverviewOut"];
export type SafetyState = Verification["state"];
export type Trainings = S["StaffTrainingsOut"];
export type Training = S["StaffTrainingOut"];
export type TrainingDetail = S["StaffTrainingDetailOut"];
export type Category = Person["category"];
export type VerificationKind = Verification["kind"];
export type VerificationResult = Verification["result"];

export const CATEGORIES = [
  "teaching",
  "non_teaching",
  "transport",
  "support",
] as const satisfies readonly Category[];
export const KINDS = [
  "police",
  "psychometric",
  "character",
  "previous_employer",
] as const satisfies readonly VerificationKind[];
export const RESULTS = [
  "pending",
  "clear",
  "adverse",
] as const satisfies readonly VerificationResult[];

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

/** Worst first, as the API sorts the safety overview. */
export const SAFETY_ORDER: readonly SafetyState[] = [
  "adverse",
  "lapsed",
  "missing",
  "pending",
  "due_soon",
  "clear",
];

// --- forms ------------------------------------------------------------------------------------

const phone = z
  .string()
  .trim()
  .refine((value) => value === "" || /^(\+?91[\s-]?|0)?[6-9][0-9]{4}[\s-]?[0-9]{5}$/.test(value), {
    error: "invalidPhone",
  })
  .transform((value) => (value === "" ? null : value));

const optionalDate = z
  .string()
  .trim()
  .refine((value) => value === "" || /^\d{4}-\d{2}-\d{2}$/.test(value), { error: "invalidDate" })
  .transform((value) => (value === "" ? null : value));

const optionalCode = z
  .string()
  .trim()
  .transform((value) => (value === "" ? null : value));

export const personSchema = z.object({
  full_name: text(120, 2),
  designation: text(80, 2),
  category: z.enum(CATEGORIES, { error: "chooseOption" }),
  appointment_type: optionalCode,
  gender: optionalCode,
  date_of_birth: optionalDate,
  joined_on: optionalDate,
  left_on: optionalDate,
  works_with_children: checkbox,
  academic_qualification: optionalCode,
  professional_qualification: optionalCode,
  teaching_levels: z.array(z.string()).max(6, { error: "tooLong" }),
  subjects: optionalText(400),
  phone,
  remove_phone: checkbox,
  membership_id: optionalCode,
});
export type PersonInput = z.output<typeof personSchema>;

/** Subjects typed as "Mathematics, Physics" become a list (at most 10, no repeats). */
export function subjectList(value: string | null): string[] {
  if (!value) return [];
  const out: string[] = [];
  for (const part of value.split(",")) {
    const clean = part.trim().slice(0, 60);
    if (clean && !out.includes(clean)) out.push(clean);
  }
  return out.slice(0, 10);
}

/**
 * The register body. On a correction an empty phone keeps the stored number and "remove the
 * phone" sends null (FR-STF-005); on adding, an empty phone is no phone.
 */
export function personBody(input: PersonInput, editing: boolean): S["StaffMemberWrite"] {
  const body: S["StaffMemberWrite"] = {
    full_name: input.full_name,
    designation: input.designation,
    category: input.category,
    appointment_type: (input.appointment_type as S["StaffMemberWrite"]["appointment_type"]) ?? null,
    gender: (input.gender as S["StaffMemberWrite"]["gender"]) ?? null,
    date_of_birth: input.date_of_birth,
    joined_on: input.joined_on,
    left_on: input.left_on,
    works_with_children: input.works_with_children,
    academic_qualification: input.academic_qualification,
    professional_qualification: input.professional_qualification,
    teaching_levels: [...input.teaching_levels],
    subjects: subjectList(input.subjects),
    membership_id: input.membership_id,
  };
  if (input.phone !== null) body.phone = input.phone;
  else if (!editing || input.remove_phone) body.phone = null;
  return body;
}

export const verificationSchema = z.object({
  kind: z.enum(KINDS, { error: "chooseOption" }),
  result: z.enum(RESULTS, { error: "chooseOption" }),
  requested_on: optionalDate,
  received_on: optionalDate,
  issuer: optionalText(120),
  valid_until: optionalDate,
});
export type VerificationInput = z.output<typeof verificationSchema>;

export function verificationBody(input: VerificationInput): S["StaffVerificationWrite"] {
  return {
    result: input.result,
    requested_on: input.requested_on,
    received_on: input.received_on,
    issuer: input.issuer,
    valid_until: input.valid_until,
  };
}

export const trainingSchema = z.object({
  held_on: z.string().trim().min(1, { error: "required" }),
  topic: z.string().trim().min(1, { error: "chooseOption" }),
  label: optionalText(120),
  provider: text(120, 2),
  policy_id: optionalCode,
});
export type TrainingInput = z.output<typeof trainingSchema>;

export function trainingBody(
  input: TrainingInput,
  staffIds: readonly string[],
): S["StaffTrainingCreate"] {
  return {
    held_on: input.held_on,
    topic: input.topic,
    label: input.topic === "other" ? input.label : null,
    provider: input.provider,
    policy_id: input.topic === "policy_briefing" ? input.policy_id : null,
    staff_ids: [...staffIds],
  };
}

/** Ticks that differ from the saved attendance (Save is offered only then). */
export function attendanceChanged(saved: readonly string[], ticked: ReadonlySet<string>): boolean {
  return saved.length !== ticked.size || saved.some((id) => !ticked.has(id));
}

// --- calls ------------------------------------------------------------------------------------

export function fetchRegister(api: ApiClient): Promise<Register> {
  return unwrap(api.GET("/api/v1/staff-register"));
}

export function fetchPerson(api: ApiClient, id: string): Promise<Person> {
  return unwrap(
    api.GET("/api/v1/staff-register/{staff_id}", { params: { path: { staff_id: id } } }),
  );
}

export function fetchChecks(api: ApiClient, id: string): Promise<Verifications> {
  return unwrap(
    api.GET("/api/v1/staff-register/{staff_id}/verifications", {
      params: { path: { staff_id: id } },
    }),
  );
}

export function fetchSafety(api: ApiClient): Promise<SafetyOverview> {
  return unwrap(api.GET("/api/v1/staff-register/safety"));
}

export function fetchTrainings(api: ApiClient): Promise<Trainings> {
  return unwrap(api.GET("/api/v1/staff-register/trainings"));
}

export function fetchTraining(api: ApiClient, id: string): Promise<TrainingDetail> {
  return unwrap(
    api.GET("/api/v1/staff-register/trainings/{training_id}", {
      params: { path: { training_id: id } },
    }),
  );
}

export function addPerson(
  api: ApiClient,
  body: S["StaffMemberWrite"],
  key: string,
): Promise<Person> {
  return unwrap(api.POST("/api/v1/staff-register", { headers: { "Idempotency-Key": key }, body }));
}

export function updatePerson(
  api: ApiClient,
  person: Person,
  body: S["StaffMemberWrite"],
): Promise<Person> {
  return unwrap(
    api.PUT("/api/v1/staff-register/{staff_id}", {
      params: { path: { staff_id: person.id } },
      headers: { "If-Match": ifMatch(person.version) },
      body,
    }),
  );
}

export function recordCheck(
  api: ApiClient,
  staffId: string,
  input: VerificationInput,
  key: string,
): Promise<Verification> {
  return unwrap(
    api.POST("/api/v1/staff-register/{staff_id}/verifications", {
      params: { path: { staff_id: staffId } },
      headers: { "Idempotency-Key": key },
      body: { kind: input.kind, ...verificationBody(input) },
    }),
  );
}

export function updateCheck(
  api: ApiClient,
  check: Verification,
  input: VerificationInput,
): Promise<Verification> {
  return unwrap(
    api.PUT("/api/v1/staff-register/verifications/{verification_id}", {
      params: { path: { verification_id: check.id } },
      headers: { "If-Match": ifMatch(check.version) },
      body: { ...verificationBody(input), document_id: check.document?.id ?? null },
    }),
  );
}

export function recordTraining(
  api: ApiClient,
  body: S["StaffTrainingCreate"],
  key: string,
): Promise<TrainingDetail> {
  return unwrap(
    api.POST("/api/v1/staff-register/trainings", { headers: { "Idempotency-Key": key }, body }),
  );
}

export function saveAttendance(
  api: ApiClient,
  training: TrainingDetail,
  staffIds: readonly string[],
): Promise<TrainingDetail> {
  return unwrap(
    api.PUT("/api/v1/staff-register/trainings/{training_id}/attendance", {
      params: { path: { training_id: training.id } },
      headers: { "If-Match": ifMatch(training.version) },
      body: { staff_ids: [...staffIds] },
    }),
  );
}

export function removeTraining(api: ApiClient, training: TrainingDetail): Promise<TrainingDetail> {
  return unwrap(
    api.POST("/api/v1/staff-register/trainings/{training_id}/remove", {
      params: { path: { training_id: training.id } },
      headers: { "If-Match": ifMatch(training.version) },
    }),
  );
}
