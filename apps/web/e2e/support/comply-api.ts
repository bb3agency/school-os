/**
 * Canned, stateful compliance certificate register for the stand-in (wave N1; FR-FIT-100..105):
 * two fire certificates side by side, a renewal, the earlier certificates and all dates in one
 * list, as `app.compliance` answers them. Used by the subjects of f3-api.ts. Synthetic data only.
 */
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Certificate = Schemas["ComplianceCertificateOut"];
type Body = Record<string, unknown>;

const day = (offset: number): string =>
  new Date(Date.now() + offset * 86_400_000 + 5.5 * 3_600_000).toISOString().slice(0, 10);
const DAY = 86_400_000;

const OWNER: Schemas["ComplianceOwnerOut"] = {
  membership_id: "0192f3a4-0000-7000-8000-00000000e601",
  display_name: "Synthetica Office Admin",
  active: true,
};

function kind(
  key: string,
  label: string,
  over: Partial<Schemas["KindOut"]> = {},
): Schemas["KindOut"] {
  return {
    kind: key,
    label,
    authority: "The office named on the paper",
    typical_validity_months: 12,
    note: "Type the dates printed on your certificate.",
    disclosure_items: [],
    applies: true,
    offered: true,
    only_if: null,
    apply_before_days: null,
    ...over,
  };
}

const KINDS: Schemas["KindOut"][] = [
  kind("fire_noc", "Fire safety certificate (fire NOC)", { typical_validity_months: 60 }),
  kind("building_safety", "Building safety (structural stability) certificate"),
  kind("state_recognition", "School recognition (state education department)"),
  kind("land_papers", "Land certificate, ownership or lease papers", {
    typical_validity_months: null,
  }),
  kind("water_safety", "Drinking water test report or certificate"),
  kind("health_sanitation", "Health and sanitation certificate"),
  kind("lift_licence", "Lift licence or registration", {
    applies: false,
    only_if: "the school has a lift",
  }),
  kind("insurance", "Insurance policy", { applies: false, only_if: "the school has a policy" }),
  kind("tax_exemption", "Income tax registration of the society or trust (12AB, 80G)", {
    applies: false,
    only_if: "the society or trust has the exemption",
    apply_before_days: 183,
  }),
  kind("cbse_affiliation", "CBSE affiliation letter and latest extension", {
    applies: false,
    offered: false,
  }),
  kind("other", "Other certificate (named by the school)", { applies: false }),
];

interface State {
  next: number;
  certificates: Certificate[];
}

function build(id: number, fields: Partial<Certificate> & Pick<Certificate, "kind">): Certificate {
  const info = KINDS.find((k) => k.kind === fields.kind);
  const until = fields.valid_until ?? null;
  const left = until ? Math.round((Date.parse(until) - Date.parse(day(0))) / DAY) : null;
  const soon = info?.apply_before_days ? info.apply_before_days + 30 : 90;
  return {
    id: `0192f3a4-0000-7000-8000-00000000e7${String(id).padStart(2, "0")}`,
    kind_label: fields.label ?? info?.label ?? fields.kind,
    label: null,
    covers: null,
    reference_no: null,
    issued_by: null,
    valid_from: null,
    apply_by:
      until && info?.apply_before_days
        ? new Date(Date.parse(until) - info.apply_before_days * DAY).toISOString().slice(0, 10)
        : null,
    state: left === null ? "no_expiry" : left < 0 ? "expired" : left <= soon ? "expiring" : "valid",
    days_left: left,
    document: null,
    owner: null,
    notes: null,
    status: "current",
    superseded_by: null,
    recorded_by_name: "Synthetica Office Admin",
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    version: 1,
    ...fields,
    valid_until: until,
  };
}

function fresh(): State {
  return {
    next: 10,
    certificates: [
      build(1, {
        kind: "fire_noc",
        covers: "Main block, ground and two floors, 39 classrooms",
        reference_no: "SYN-FIRE-001",
        issued_by: "Synthetic Fire Station",
        valid_from: day(-400),
        valid_until: day(22),
        owner: OWNER,
      }),
      build(2, { kind: "building_safety", valid_until: day(-6), reference_no: "SYN-BLD-07" }),
      build(3, { kind: "state_recognition", valid_until: day(1500) }),
      build(4, { kind: "tax_exemption", covers: "12AB", valid_until: day(200) }),
      build(5, {
        kind: "fire_noc",
        reference_no: "SYN-FIRE-000",
        valid_from: day(-765),
        valid_until: day(-401),
        status: "superseded",
      }),
    ],
  };
}

let state = fresh();

export function resetComply(): void {
  state = fresh();
}

const ORDER = ["expired", "missing", "expiring", "valid", "no_expiry"];

function register(): Schemas["RegisterOut"] {
  const current = state.certificates.filter((c) => c.status === "current");
  const held = new Set(current.map((c) => c.kind));
  const rows: Schemas["RegisterRowOut"][] = [
    ...current.map((c) => ({
      kind: c.kind,
      kind_label: c.kind_label,
      state: c.state,
      certificate: c,
    })),
    ...KINDS.filter((k) => k.applies && !held.has(k.kind)).map((k) => ({
      kind: k.kind,
      kind_label: k.label,
      state: "missing" as const,
      certificate: null,
    })),
  ].sort((a, b) => ORDER.indexOf(a.state) - ORDER.indexOf(b.state));
  const count = (wanted: string) => rows.filter((r) => r.state === wanted).length;
  return {
    rows,
    counts: {
      expired: count("expired"),
      expiring: count("expiring"),
      missing: count("missing"),
      valid: count("valid"),
      no_expiry: count("no_expiry"),
      wellbeing_open: 0,
    },
    kinds: KINDS,
    expiring_days: 90,
    verified: false,
    today: day(0),
    owners: [OWNER],
  };
}

function dates(): Schemas["ComplianceDatesOut"] {
  const item = (
    source: Schemas["ComplianceDateOut"]["source"],
    key: string,
    title: string,
    offset: number,
    over: Partial<Schemas["ComplianceDateOut"]> = {},
  ): Schemas["ComplianceDateOut"] => ({
    source,
    id: `${source}:${key}`,
    title,
    detail: null,
    due_on: day(offset),
    days_left: offset,
    state: offset < 0 ? "overdue" : offset <= 30 ? "due_soon" : "later",
    owner_name: null,
    record_id: null,
    ...over,
  });
  const items = [
    ...state.certificates
      .filter((c) => c.status === "current" && c.days_left !== null && c.days_left <= 366)
      .flatMap((c) => [
        ...(c.apply_by
          ? [
              item(
                "certificate_apply",
                c.id,
                c.kind_label,
                Math.round((Date.parse(c.apply_by) - Date.parse(day(0))) / DAY),
                { detail: c.covers ?? null },
              ),
            ]
          : []),
        item("certificate", c.id, c.kind_label, c.days_left ?? 0, {
          detail: c.covers ?? null,
          owner_name: c.owner?.display_name ?? null,
        }),
      ]),
    item("check", "fire_drill", "Fire evacuation drill", 12),
    item(
      "check",
      "posh_annual_report",
      "Yearly report of the Internal Committee (POSH Act) to the District Officer",
      59,
    ),
    item("committee_meeting", "c1", "School Safety Committee", -3),
    item("policy", "p1", "Child protection policy", 120),
    item("portal", "ssc", "SSC nominal rolls (BSEAP)", 45),
  ].sort((a, b) => a.days_left - b.days_left);
  return {
    items,
    overdue: items.filter((i) => i.state === "overdue").length,
    due_soon: items.filter((i) => i.state === "due_soon").length,
    due_soon_days: 30,
    until: day(366),
    certificates_missing: 3,
    checks_never: 12,
    today: day(0),
  };
}

/** FR-FIT-112: an ordinary afternoon of the office, as the audit log keeps it. */
function auditEvents(action: string | null): Schemas["AuditEventOut"][] {
  const rows: Array<[string, string, Record<string, unknown>]> = [
    [
      "compliance.certificate.recorded",
      "compliance_certificate",
      { kind: "fire_noc", valid_until: day(900), renews_id: null },
    ],
    ["certificate.issued", "certificate", { type: "study", copies: 1 }],
    ["fee.receipt.issued", "fee_receipt", { mode: "cash", lines: 2 }],
    ["change_request.approved", "change_request", { fields: ["father_name"] }],
    ["dq.run.completed", "dq_run", { students: 412, findings: 7, manual: true }],
    ["membership.role_granted", "membership", { role: "class_teacher" }],
    ["student.created", "student", { source: "manual" }],
    ["auth.login.succeeded", "session", {}],
  ];
  return rows
    .filter(([code]) => !action || code === action)
    .map(([code, type, summary], index) => ({
      id: `0192f3a4-0000-7000-8000-00000000e9${String(index).padStart(2, "0")}`,
      seq: 90 - index,
      occurred_at: new Date(Date.now() - index * 900_000).toISOString(),
      actor_type: "user",
      actor_id: OWNER.membership_id,
      actor_name: OWNER.display_name,
      action: code,
      resource_type: type,
      resource_id: `0192f3a4-0000-7000-8000-00000000ea${String(index).padStart(2, "0")}`,
      summary,
      request_id: null,
    }));
}

/** [status, body] for the register's own paths, or undefined for the rest. */
export function complyAnswer(method: string, url: URL, body: Body): [number, unknown] | undefined {
  const path = url.pathname;
  if (method === "GET" && path === "/api/v1/compliance/certificates") return [200, register()];
  if (method === "GET" && path === "/api/v1/compliance/dates") return [200, dates()];
  if (method === "GET" && path === "/api/v1/audit/events")
    return [200, { data: auditEvents(url.searchParams.get("action")), next_cursor: null }];
  if (method === "POST" && path === "/api/v1/compliance/certificates") {
    const text = (key: string) => (typeof body[key] === "string" ? (body[key] as string) : null);
    const wanted = String(body.kind ?? "");
    const held = state.certificates.filter((c) => c.kind === wanted && c.status === "current");
    const renews = body.renews_id
      ? held.find((c) => c.id === body.renews_id)
      : body.another
        ? undefined
        : held[0];
    state.next += 1;
    const created = build(state.next, {
      kind: wanted,
      label: text("label"),
      covers: text("covers"),
      reference_no: text("reference_no"),
      issued_by: text("issued_by"),
      valid_from: text("valid_from"),
      valid_until: text("valid_until"),
      owner: body.owner_membership_id ? OWNER : null,
    });
    if (renews) {
      renews.status = "superseded";
      renews.superseded_by = created.id;
    }
    state.certificates.push(created);
    return [201, created];
  }
  const one = /^\/api\/v1\/compliance\/certificates\/([0-9a-f-]{36})$/.exec(path);
  if (method === "GET" && one) {
    const found = state.certificates.find((c) => c.id === one[1]);
    if (!found) return undefined;
    const history = state.certificates.filter(
      (c) => c.kind === found.kind && c.status !== "current",
    );
    return [200, { ...found, history } satisfies Schemas["CertificateDetailOut"]];
  }
  return undefined;
}
