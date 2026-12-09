/**
 * The stand-in's break-glass hand-over and "somebody is locked out" (ADR-0080 decisions 8 and 11):
 * the control plane's and the school host's answers, with the API's rules that a browser can see
 * (one use, the same browser, a fresh confirmation). Synthetic only; `resetSupportAccess()` starts
 * it again. Only the subjects `SUPPORT_OPERATOR` and `SECOND_OPERATOR` get these answers.
 */
import { createHash, randomBytes } from "node:crypto";
import type { components } from "@schoolos/api-client";

type Schemas = components["schemas"];
type Answer = [number, unknown];

export const SUPPORT_OPERATOR = "support-operator";
export const SECOND_OPERATOR = "second-operator";
const SUPPORT_SUBJECT = "0192f3a4-0000-7000-8000-00000000ab01";
const SCHOOL = "0192f3a4-0000-7000-8000-000000000001";
const REQUEST = "0192f3a4-0000-7000-8000-00000000ab02";
const OWNER = "0192f3a4-0000-7000-8000-00000000ab03";
export const ONE_TIME_PASSWORD = "kqrm-2r9t-xw4h-npd7";
const IDS: Record<string, string> = {
  [SUPPORT_OPERATOR]: "0192f3a4-0000-7000-8000-0000000000f1",
  [SECOND_OPERATOR]: "0192f3a4-0000-7000-8000-0000000000f2",
};

let handovers = new Map<string, string>();
let recovery: Schemas["RecoveryOut"] | null = null;
/** "Confirm it's you" was done since the last reset: the first hand-over asks for it. */
let confirmed = false;

export function resetSupportAccess(): void {
  handovers = new Map();
  recovery = null;
  confirmed = false;
}

export function confirmedAgain(): void {
  confirmed = true;
}

const problem = (status: number, code: string): Answer => [
  status,
  { type: "about:blank", title: "Refused", status, code },
];

const PERMISSIONS = [
  "platform.tenants.read",
  "platform.breakglass.request",
  "platform.operators.manage",
  "platform.identity.recover",
];

const REQUEST_ROW: Schemas["BreakGlassOut"] = {
  id: REQUEST,
  tenant_id: SCHOOL,
  requested_by: IDS[SUPPORT_OPERATOR]!,
  reason_code: "support_request",
  reason: "Import batch shows duplicate rows; need to read the batch to fix it",
  scope: {},
  duration_minutes: 60,
  emergency: false,
  status: "active",
  emergency_confirmed_by_1: null,
  emergency_confirmed_by_2: null,
  created_at: "2026-12-03T04:30:00Z",
  confirm_by: null,
  open_url: null,
};

const OWNERS: Schemas["SchoolOwnerOut"][] = [
  {
    membership_id: OWNER,
    display_name: "Synthetica Venkata Naga Sai Lakshmi Prasanna Kumari Bhimavarapu",
    two_step: true,
    has_password: true,
    email_confirmed: false,
    works_elsewhere: false,
    last_sign_in_at: "2026-11-20T04:30:00Z",
  },
];

const OPERATORS: Schemas["OperatorOut"][] = [
  ["Synthetica Support", "support@schoolos.example", IDS[SUPPORT_OPERATOR]!, "active"],
  ["Synthetica Second", "second@schoolos.example", IDS[SECOND_OPERATOR]!, "active"],
  ["Synthetica New", "new@schoolos.example", "0192f3a4-0000-7000-8000-0000000000f3", "invited"],
].map(([display_name = "", email = "", id = "", status]) => ({
  id,
  email,
  display_name,
  status: status === "invited" ? "invited" : "active",
  mfa_enrolled: status !== "invited",
  roles: ["platform_owner"],
  version: 1,
  last_login_at: null,
  created_at: "2026-09-01T04:30:00Z",
}));

const SCHOOL_DETAIL: Schemas["TenantDetailOut"] = {
  tenant_id: SCHOOL,
  school_name: "Sri Saraswati High School",
  code: "sshs",
  tier: "shared",
  tenant_status: "active",
  subscription_status: "trial",
  plan_code: "standard",
  deployment_status: "healthy",
  app_version: "2026.12.1",
  last_heartbeat_at: null,
  created_at: "2026-06-01T04:30:00Z",
  boards: ["CBSE"],
  tenant_status_reason: null,
  security_hold: false,
  offboard_requested_at: null,
  offboard_approved_at: null,
  subscription: null,
  counts: { users: 12, active_memberships: 11, academic_years: 2, sections: 18 },
  open_tickets: 0,
  invoices: [],
  flag_overrides: {},
  provisioning: null,
};

const list = (data: unknown[]): Answer => [200, { data, next_cursor: null }];

/** `POST /auth/support/redeem`: for anybody who holds the hand-over and the secret. */
export function redeemSupport(
  body: Record<string, unknown>,
  tokens: (subject: string) => object,
): Answer {
  const challenge = handovers.get(String(body.assertion ?? ""));
  const mine = createHash("sha256")
    .update(String(body.verifier ?? ""))
    .digest("base64url");
  if (!challenge || challenge !== mine) return problem(401, "support_handover_invalid");
  handovers.delete(String(body.assertion));
  const signed = { ...tokens(SUPPORT_SUBJECT), display_name: "SchoolOS support" };
  return [200, { ...signed, request_id: REQUEST, tenant_id: SCHOOL }];
}

function ask(body: Record<string, unknown>): Answer {
  if (recovery?.status === "requested") return problem(409, "recovery_open");
  recovery = {
    id: "0192f3a4-0000-7000-8000-00000000ab04",
    kind: body.what === "two_step" ? "owner_two_step" : "owner_password",
    status: "requested",
    operator_id: null,
    operator_name: null,
    tenant_id: SCHOOL,
    membership_id: OWNER,
    owner_name: OWNERS[0]!.display_name,
    requested_by: IDS[SUPPORT_OPERATOR]!,
    requested_by_name: "Synthetica Support",
    confirmed_by: null,
    confirmed_by_name: null,
    confirmed_at: null,
    created_at: "2026-12-03T04:30:00Z",
    confirm_by: "2026-12-06T04:30:00Z",
  };
  return [201, recovery];
}

function confirm(subject: string): Answer {
  if (!recovery) return problem(404, "not_found");
  if (recovery.requested_by === IDS[subject]) return problem(409, "same_operator");
  recovery = {
    ...recovery,
    status: "done",
    confirmed_by: IDS[subject]!,
    confirmed_by_name: "Synthetica Second",
    confirmed_at: "2026-12-03T05:00:00Z",
    confirm_by: null,
  };
  return [
    200,
    {
      recovery,
      credential: {
        sign_in_name: "lakshmi-prasanna.sshs",
        one_time_password: ONE_TIME_PASSWORD,
        expires_at: "2026-12-10T05:00:00Z",
      },
    },
  ];
}

export function supportAccessAnswer(
  method: string,
  path: string,
  body: Record<string, unknown>,
  subject: string,
): Answer | undefined {
  if (subject === SUPPORT_SUBJECT) {
    if (path === "/api/v1/breakglass/support-session") {
      return [200, { grant_id: OWNER, platform_request_id: REQUEST, tenant_id: SCHOOL, scope: {} }];
    }
    return undefined; // the school's pages answer as for anybody
  }
  if (!Object.hasOwn(IDS, subject)) return undefined;
  const key = `${method} ${path.replace("/api/v1/platform", "")}`;
  const answers: Record<string, () => Answer> = {
    "GET /me": () => [
      200,
      {
        operator_id: IDS[subject],
        roles: ["platform_owner"],
        permissions: PERMISSIONS,
        step_up_fresh: confirmed,
      },
    ],
    "GET /break-glass-requests": () =>
      list([
        {
          ...REQUEST_ROW,
          open_url:
            subject === SUPPORT_OPERATOR
              ? `/bff/auth/support/start?request=${REQUEST}&tenant=${SCHOOL}`
              : null,
        },
      ]),
    [`POST /break-glass-requests/${REQUEST}/handover`]: () => {
      if (!confirmed) return problem(428, "step_up_required");
      const assertion = `e2e.${randomBytes(24).toString("base64url")}.handover`;
      handovers.set(assertion, String(body.challenge ?? ""));
      return [200, { assertion, redeem_url: "/support-sign-in", expires_in_s: 60 }];
    },
    "GET /operators": () => list(OPERATORS),
    [`GET /tenants/${SCHOOL}`]: () => [200, SCHOOL_DETAIL],
    "GET /recoveries": () => list(recovery ? [recovery] : []),
    [`GET /tenants/${SCHOOL}/owners`]: () => list(OWNERS),
    [`POST /tenants/${SCHOOL}/owner-recoveries`]: () => ask(body),
    [`POST /recoveries/${recovery?.id}/confirm`]: () => confirm(subject),
  };
  return Object.hasOwn(answers, key) ? answers[key]?.() : undefined;
}
