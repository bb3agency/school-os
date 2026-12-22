/**
 * The audit log in words a principal reads (FR-FIT-112). The API keeps stable codes
 * ("fee.receipt.issued"): the screen shows a sentence for the everyday ones (messages
 * `school.audit.actions`) and turns every other code into plain words, so no row shows a raw code.
 * The code itself stays in the CSV download and as the row's tooltip.
 */

/** Everyday actions, in the order of the filter: the ones people look for. */
export const COMMON_ACTIONS = [
  "auth.login.succeeded",
  "auth.login.locked",
  "student.created",
  "student.removed",
  "student.withdrawn",
  "student.sensitive_revealed",
  "change_request.submitted",
  "change_request.approved",
  "change_request.rejected",
  "enrollment.transferred",
  "import.committed",
  "import.reverted",
  "certificate.issued",
  "certificate.cancelled",
  "register.viewed",
  "export.requested",
  "export.downloaded",
  "fee.receipt.issued",
  "fee.receipt.cancelled",
  "fee.concession.approved",
  "fee.refund.approved",
  "marks.recorded",
  "attendance.recorded",
  "report_card.approved",
  "document.deleted",
  "document.download_url_issued",
  "compliance.certificate.recorded",
  "compliance.certificate.removed",
  "compliance.inspection_pack.generated",
  "user.invited",
  "membership.role_granted",
  "membership.role_revoked",
  "membership.status_changed",
  "tenant.settings_updated",
  "kb.query.asked",
  "messaging.broadcast.sent",
  "breakglass.approved",
  "audit.exported",
] as const;
export type CommonAction = (typeof COMMON_ACTIONS)[number];

export function isCommonAction(action: string): action is CommonAction {
  return (COMMON_ACTIONS as readonly string[]).includes(action);
}

/** Message key of an action: next-intl reads a dot as a level. */
export function actionKey<T extends string>(action: T): string {
  return action.replaceAll(".", "_");
}

/** First parts of codes that say nothing to a school. */
const AREAS: Record<string, string> = {
  apaar: "APAAR",
  auth: "sign-in",
  breakglass: "support access",
  dq: "record check",
  extraction: "register photo",
  hpc: "holistic card",
  kb: "Ask",
  membership: "staff access",
  ptm: "parent-teacher meeting",
  tc_request: "TC request",
  tenant: "school",
};

function sentence(words: string): string {
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** "compliance.policy.ack_requested" → "Compliance policy ack requested". */
export function plainAction(action: string): string {
  const [area = "", ...rest] = action.split(".");
  return sentence([AREAS[area] ?? area, ...rest].join(" ").replaceAll("_", " "));
}

/** "fee_receipt" → "Fee receipt". */
export function plainRecord(type: string): string {
  return sentence(
    (AREAS[type] ?? type)
      .replace(/^kb_/, "Ask ")
      .replace(/^dq_/, "record check ")
      .replaceAll("_", " "),
  );
}

/**
 * The screen of a record, where there is one to open by its id, and what the read behind that screen
 * admits: no link for someone the record would refuse (FR-SHW-012). audit-words.test.tsx compares
 * the lists with route-permissions.json, which is too large to send to the browser for this.
 */
export const RECORD_PATHS: Record<string, { path: string; anyOf: readonly string[] }> = {
  certificate: {
    path: "/certificates/",
    anyOf: ["certificate.read", "certificate.issue", "certificate.approve"],
  },
  change_request: {
    path: "/change-requests/",
    anyOf: ["student.identity_change.request", "student.identity_change.approve"],
  },
  document: { path: "/documents/", anyOf: ["document.read"] },
  export: {
    path: "/exports/",
    anyOf: [
      "export.board",
      "export.portal",
      "student.export",
      "dq.readiness.read",
      "apaar.consent.read",
      "apaar.consent.record",
      "consent.read",
      "consent.record",
      "attendance.read",
      "export.read_all",
    ],
  },
  fee_receipt: {
    path: "/fees/receipts/",
    anyOf: ["fee.collect", "finance.read"],
  },
  import_batch: { path: "/imports/", anyOf: ["import.run"] },
  parent_notice: { path: "/notices/", anyOf: ["notice.draft"] },
  student: { path: "/students/", anyOf: ["student.read_basic"] },
};

/** `permissions` null: not known yet, the link stays (the record's own page answers). */
export function recordHref(
  type: string,
  id: string | null | undefined,
  permissions: readonly string[] | null = null,
): string | null {
  const record = RECORD_PATHS[type];
  if (!record || !id) return null;
  if (permissions && !record.anyOf.some((held) => permissions.includes(held))) return null;
  return `${record.path}${id}`;
}

const ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

const CODE = /^[a-z][a-z0-9]*(_[a-z0-9]+)+$/;

/** Details that hold the code of an action ("change_request.approved"), said as the Action column does. */
const ACTION_KEYS: ReadonlySet<string> = new Set(["action", "event_type"]);

type Words = { yes: string; no: string };

const isEmpty = (value: unknown): boolean =>
  value === null ||
  value === undefined ||
  value === "" ||
  (typeof value === "object" && !Array.isArray(value) && Object.values(value).every(isEmpty));

function plainValue(value: unknown, words: Words, key = ""): string {
  if (typeof value === "boolean") return value ? words.yes : words.no;
  if (typeof value === "string") {
    if (ID.test(value)) return value.slice(0, 8);
    if (ACTION_KEYS.has(key)) return plainAction(value);
    // A code or a field name ("father_name"), never a text someone typed.
    return CODE.test(value) ? value.replaceAll("_", " ") : value;
  }
  if (Array.isArray(value)) return value.map((item) => plainValue(item, words, key)).join(", ");
  // Details inside a detail (the filters of a download) stand in brackets.
  if (typeof value === "object" && value !== null) {
    return `(${pairs(value as Record<string, unknown>, words)})`;
  }
  return String(value);
}

function pairs(summary: Readonly<Record<string, unknown>>, words: Words): string {
  return Object.entries(summary)
    .filter(([, value]) => !isEmpty(value))
    .map(
      ([key, value]) => `${sentence(key.replaceAll("_", " "))}: ${plainValue(value, words, key)}`,
    )
    .join("; ");
}

const MAX_SUMMARY = 240;

/**
 * Audit summaries hold IDs, field names, counts and codes only (the API rejects personal data).
 * Shown as "Key: value" pairs, as text (never HTML); empty values are left out, long ids cut to
 * their first eight characters, yes and no written out.
 */
export function formatSummary(
  summary: Readonly<Record<string, unknown>>,
  words: Words = { yes: "yes", no: "no" },
): string {
  const text = pairs(summary, words);
  return text.length > MAX_SUMMARY ? `${text.slice(0, MAX_SUMMARY - 1)}…` : text;
}
