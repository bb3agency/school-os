/**
 * Canned legal holds for the privacy-lifecycle journey (e2e/journey-privacy.spec.ts; wave Q4-4,
 * D103; FC-12, ADR-0059, FR-DPDP-039..048). Answered through `r3Answer` (r3-api.ts) for the R3
 * school subjects; placing and lifting are maker-checker between two holders of
 * `privacy.hold.manage` (the R3 principal and the owner below), as the API is.
 *
 * Stateful: a hold that is in force on a record class turns that class's row of every erasure
 * plan into "held for legal reasons" (FR-DPDP-045). `resetHolds()` runs with `resetR3()`.
 * Synthetic data only.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Hold = Schemas["HoldOut"];
type Body = Record<string, unknown>;

/** The owner: the second holder of `privacy.hold.manage` besides the R3 principal. */
export const DPO_OWNER = "dpo-owner";
export const HOLD_MANAGE = "privacy.hold.manage";

const BASE = "/api/v1/privacy/holds";
const DAY = 24 * 3_600_000;
const isoDate = (ms: number) =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(new Date(ms));

/** The API's words for a class while a hold applies (app/privacy/service.py). */
export const HELD_REASON =
  "Held for legal reasons: the school must keep these records while a legal hold applies.";

const REASONS: Schemas["HoldOptionOut"][] = [
  { code: "police_inquiry", label: "Police inquiry or FIR" },
  { code: "court_case", label: "Court case or tribunal" },
  { code: "parent_dispute", label: "Dispute with a family" },
];
const CLASSES: Schemas["HoldOptionOut"][] = [
  { code: "consents", label: "Optional consents" },
  { code: "behaviour_notes", label: "Behaviour notes" },
  { code: "breach_records", label: "Breach register" },
];

interface Stored {
  hold: Hold;
  placedBy: string;
  liftAskedBy: string | null;
}

let holds = new Map<string, Stored>();
let next = 1;

export function resetHolds(): void {
  holds = new Map();
  next = 1;
  resetReadiness();
}

/** Record classes a hold in force covers now (active, or a lift still waiting). */
export function heldClasses(): Set<string> {
  const out = new Set<string>();
  for (const { hold } of holds.values()) {
    if (hold.effective && hold.record_class) out.add(hold.record_class);
  }
  return out;
}

const problem = (status: number, code: string): [number, unknown] => [
  status,
  { type: "about:blank", title: code, status, code },
];

function view(stored: Stored, subject: string): Hold {
  const asker = stored.hold.status === "lift_pending" ? stored.liftAskedBy : stored.placedBy;
  return { ...stored.hold, can_approve: asker !== subject };
}

function list(subject: string): Schemas["HoldListOut"] {
  return {
    items: [...holds.values()].map((s) => view(s, subject)),
    reason_codes: REASONS,
    record_classes: CLASSES,
    max_review_on: isoDate(Date.now() + 365 * DAY),
  };
}

function place(body: Body, subject: string, names: Record<string, string>): [number, unknown] {
  const recordClass = typeof body.record_class === "string" ? body.record_class : null;
  const reason = REASONS.find((r) => r.code === body.reason_code);
  if (body.scope !== "record_class" || !recordClass || !reason) {
    return problem(422, "validation_failed");
  }
  const id = `0192f3a4-0000-7000-8000-0000000004${String(next).padStart(2, "0")}`;
  next += 1;
  const label = CLASSES.find((c) => c.code === recordClass)?.label ?? recordClass;
  const stored: Stored = {
    placedBy: subject,
    liftAskedBy: null,
    hold: {
      id,
      scope: "record_class",
      student_id: null,
      subject_label: label,
      record_class: recordClass,
      reason_code: reason.code,
      reason_label: reason.label,
      reference: typeof body.reference === "string" ? body.reference : null,
      review_on: typeof body.review_on === "string" ? body.review_on : isoDate(Date.now()),
      review_overdue: false,
      status: "pending",
      effective: false,
      placed_by_name: names[subject] ?? null,
      placed_at: new Date().toISOString(),
      approved_by_name: null,
      approved_at: null,
      lift_requested_by_name: null,
      lift_requested_at: null,
      lifted_by_name: null,
      lifted_at: null,
      rejected_at: null,
      can_approve: false,
      version: 1,
    },
  };
  holds.set(id, stored);
  return [201, view(stored, subject)];
}

function act(
  stored: Stored,
  action: string,
  subject: string,
  names: Record<string, string>,
): [number, unknown] {
  const hold = stored.hold;
  const now = new Date().toISOString();
  const name = names[subject] ?? null;
  if (action === "approve" && hold.status === "pending") {
    if (stored.placedBy === subject) return problem(403, "self_approval_forbidden");
    Object.assign(hold, { status: "active", effective: true, approved_by_name: name });
    hold.approved_at = now;
  } else if (action === "reject" && hold.status === "pending") {
    Object.assign(hold, { status: "rejected", rejected_at: now });
  } else if (action === "request-lift" && hold.status === "active") {
    stored.liftAskedBy = subject;
    Object.assign(hold, { status: "lift_pending", lift_requested_by_name: name });
    hold.lift_requested_at = now;
  } else if (action === "approve-lift" && hold.status === "lift_pending") {
    if (stored.liftAskedBy === subject) return problem(403, "self_approval_forbidden");
    Object.assign(hold, { status: "lifted", effective: false, lifted_by_name: name });
    hold.lifted_at = now;
  } else if (action === "cancel-lift" && hold.status === "lift_pending") {
    stored.liftAskedBy = null;
    Object.assign(hold, { status: "active", lift_requested_by_name: null });
    hold.lift_requested_at = null;
  } else {
    return problem(409, "invalid_state");
  }
  hold.version += 1;
  return [200, view(stored, subject)];
}

/** GET/POST /privacy/holds… for a holder; 403 for anyone else (the API's `require`). */
export function holdsAnswer(
  method: string,
  path: string,
  subject: string,
  body: Body,
  isHolder: boolean,
  names: Record<string, string>,
): [number, unknown] | undefined {
  if (path !== BASE && !path.startsWith(`${BASE}/`)) return undefined;
  if (!isHolder) return problem(403, "forbidden");
  if (path === BASE && method === "GET") return [200, list(subject)];
  if (path === BASE && method === "POST") return place(body, subject, names);
  const match = /^\/api\/v1\/privacy\/holds\/([0-9a-f-]{36})(?::([a-z-]+))?$/.exec(path);
  const stored = match ? holds.get(match[1]!) : undefined;
  if (!match || !stored) return problem(404, "not_found");
  if (!match[2] && method === "GET") return [200, view(stored, subject)];
  if (match[2] && method === "POST") return act(stored, match[2], subject, names);
  return problem(405, "method_not_allowed");
}

/* ------------------------------------------------------------------ DPDP readiness */

type ItemKey = Schemas["ReadinessChecklistItemOut"]["key"];
type MarkItem = Schemas["ReadinessMarkIn"]["item"];

/** A student added after the parents' notice, still without the notice given at admission. */
export const ADMITTED = {
  id: "0192f3a4-0000-7000-8000-00000000f604",
  name: "Synthetica Lakshmi Prasanna",
  admissionNo: "SYN-2026-304",
} as const;
const NOTICE_ON = "2026-06-10";

let marks = new Map<MarkItem, Schemas["ReadinessMarkOut"]>();
let admissionGiven = false;

export function resetReadiness(): void {
  marks = new Map();
  admissionGiven = false;
}

const ITEMS: { key: ItemKey; kind: "done" | "mark" | "requests" | "na" }[] = [
  { key: "privacy_contact", kind: "done" },
  { key: "notices", kind: "done" },
  { key: "dpa_signed", kind: "mark" },
  { key: "dpia_done", kind: "mark" },
  { key: "test_request", kind: "requests" },
  { key: "breach_contact", kind: "mark" },
  { key: "retention_reviewed", kind: "mark" },
  { key: "consent_forms", kind: "done" },
  { key: "parent_checks", kind: "na" },
];

function readiness(closedRequests: number): Schemas["ReadinessOut"] {
  const items = ITEMS.map(({ key, kind }): Schemas["ReadinessChecklistItemOut"] => {
    const mark = kind === "mark" ? (marks.get(key as MarkItem) ?? null) : null;
    let status: Schemas["ReadinessChecklistItemOut"]["status"] = "done";
    const detail: Record<string, string | number | null> = {};
    if (kind === "mark") {
      status = mark ? "done" : "todo";
      if (mark) detail.done_on = mark.done_on;
    } else if (kind === "requests") {
      status = closedRequests > 0 ? "done" : "todo";
      detail.closed_requests = closedRequests;
    } else if (kind === "na") {
      status = "not_applicable";
    }
    return { key, status, detail, mark, source: "docs/08 §12" };
  });
  const applicable = items.filter((i) => i.status !== "not_applicable");
  return {
    not_legal_advice: true,
    done: applicable.filter((i) => i.status === "done").length,
    applicable: applicable.length,
    items,
    admission: { since: NOTICE_ON, added_since: 1, without_notice: admissionGiven ? 0 : 1 },
  };
}

function pending(): Schemas["AdmissionPendingOut"] {
  return {
    not_legal_advice: true,
    since: NOTICE_ON,
    without_notice: admissionGiven ? 0 : 1,
    hidden: 0,
    items: admissionGiven
      ? []
      : [
          {
            student_id: ADMITTED.id,
            display_name: ADMITTED.name,
            admission_no: ADMITTED.admissionNo,
            class_section: "X-A",
            added_on: "2026-07-01",
          },
        ],
  };
}

/** GET /privacy/readiness, POST …/marks, the admission list and POST /privacy/admission-notices. */
export function readinessAnswer(
  method: string,
  path: string,
  subject: string,
  body: Body,
  closedRequests: number,
  names: Record<string, string>,
): [number, unknown] | undefined {
  if (path === "/api/v1/privacy/readiness" && method === "GET") {
    return [200, readiness(closedRequests)];
  }
  if (path === "/api/v1/privacy/readiness/marks" && method === "POST") {
    const item = body.item as MarkItem;
    if (!ITEMS.some((i) => i.key === item && i.kind === "mark") || typeof body.done_on !== "string")
      return problem(422, "validation_failed");
    const mark: Schemas["ReadinessMarkOut"] = {
      item,
      done_on: body.done_on,
      document_id: null,
      recorded_by_name: names[subject] ?? null,
      recorded_at: new Date().toISOString(),
    };
    marks.set(item, mark);
    return [201, mark];
  }
  if (path === "/api/v1/privacy/admission-notices/pending" && method === "GET") {
    return [200, pending()];
  }
  if (path === "/api/v1/privacy/admission-notices" && method === "POST") {
    const ids = Array.isArray(body.student_ids) ? (body.student_ids as string[]) : [];
    const recorded = ids.includes(ADMITTED.id) && !admissionGiven ? 1 : 0;
    if (recorded) admissionGiven = true;
    return [201, { recorded, already_recorded: ids.length - recorded }];
  }
  return undefined;
}

/** An erasure plan row as the API answers it while a hold applies to its class. */
export function withHolds(
  rows: Schemas["PrivacyErasurePlanRowOut"][],
): Schemas["PrivacyErasurePlanRowOut"][] {
  const held = heldClasses();
  return rows.map((row) =>
    held.has(row.class_key) && row.outcome === "erasable"
      ? { ...row, outcome: "legal_hold", reason: HELD_REASON, manual_steps: [] }
      : row,
  );
}
