/**
 * The stand-in's own sign-in routes (`/api/v1/auth/*` and the own-account routes under
 * `/api/v1/me/`, ADR-0080), with the API's answers. Any sign-in name works with `E2E_PASSWORD`
 * and becomes the stand-in subject of the other support files, so every spec signs in through the
 * real page. A few names play a first sign-in, two-step or a lock (sign-in.spec.ts). Synthetic
 * only; state is per run and `resetAuth()` (POST /__e2e/reset) starts it again.
 */
import { randomBytes } from "node:crypto";
import {
  confirmedAgain,
  redeemSupport,
  resetSupportAccess,
  supportAccessAnswer,
} from "./support-access-api";

export const E2E_PASSWORD = "four synthetic words here";
export const E2E_ONE_TIME = "KQ7M-2R9T-XW4H";
export const E2E_CODE = "246810";
export const E2E_RECOVERY_CODE = "7fk2-m9qd-x4hp";

/** Sign-in names with a story of their own; they all become the a11y clerk's school. */
export const SIGN_IN = {
  /** Has a one-time password, then must set up two-step. */
  newcomer: "venkata-naga-sai-lakshmi.sshs",
  twoStep: "principal.sshs",
  locked: "locked.sshs",
  plain: "lakshmi.sshs",
  /** The longest believable one: every screen that shows it must wrap, not cut. */
  long: "venkata-naga-sai-lakshmi-prasanna-kumari-bhimavarapu.sri-venkateswara-vidya-niketan-kkd",
} as const;
export const LINKS = { setup: "e2e-setup-link", reset: "e2e-reset-link", email: "e2e-email-link" };

type Status = "mfa_required" | "mfa_setup_required" | "password_change_required";
type Answer = [number, unknown];

interface Ticket {
  subject: string;
  steps: Status[];
}

let tickets = new Map<string, Ticket>();
let twoStepOn = new Set<string>([SIGN_IN.twoStep]);
let usedLinks = new Set<string>();
/** The next write answers 428 until the person confirms (POST /__e2e/auth/stale). */
let stale = false;
let codesLeft = 10;

export function resetAuth(): void {
  tickets = new Map();
  twoStepOn = new Set([SIGN_IN.twoStep]);
  usedLinks = new Set();
  stale = false;
  codesLeft = 10;
  resetSupportAccess();
}

export function makeStale(): void {
  stale = true;
}

const problem = (status: number, code: string, extra: object = {}): Answer => [
  status,
  { type: "about:blank", title: "Refused", status, code, ...extra },
];

const encode = (value: object) => Buffer.from(JSON.stringify(value)).toString("base64url");

/** Shaped like a token so that `subjectOf` in stand-in.ts can read who it is for. */
function tokens(subject: string) {
  const name = subject.replace(/\.sshs$/, "").replace(/-/g, " ");
  return {
    access_token: `${encode({ alg: "none" })}.${encode({ sub: subject })}.e2e`,
    access_expires_at: new Date(Date.now() + 600_000).toISOString(),
    refresh_token: `${encode({ sub: subject })}.${randomBytes(9).toString("hex")}`,
    subject,
    display_name: `Synthetic ${name}`,
    auth_time: new Date().toISOString(),
    mfa: true,
  };
}

function next(subject: string, steps: Status[]) {
  const [status, ...rest] = steps;
  if (!status) return { status: "signed_in", tokens: tokens(subject), ticket: null };
  const ticket = randomBytes(12).toString("hex");
  tickets.set(ticket, { subject, steps: rest });
  return { status, tokens: null, ticket };
}

const CODES = Array.from({ length: 10 }, (_, i) =>
  i === 0 ? E2E_RECOVERY_CODE : `a${i}b2-c3d${i}-e4f${i}`,
);
const ENROLMENT = {
  secret: "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
  otpauth_uri: "otpauth://totp/SchoolOS",
  // Any square drawing: nothing scans it here.
  qr_svg:
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 29 29"><path d="M2 2h7v7H2zM20 2h7v7h-7zM2 20h7v7H2zM12 4h3v5h-3zM11 12h8v3h-8zM20 18h5v6h-5zM12 19h4v7h-4z"/></svg>',
};

function passwordProblem(value: unknown): Answer | null {
  const password = typeof value === "string" ? value : "";
  if (password.length >= 12) return null;
  return problem(422, "password_not_allowed", { reasons: ["too_short"] });
}

const rightCode = (code: unknown) => code === E2E_CODE || code === E2E_RECOVERY_CODE;

function authRoute(path: string, body: Record<string, unknown>, bearer: string): Answer {
  const ticket = tickets.get(String(body.ticket ?? ""));
  const identifier = String(body.identifier ?? "");
  switch (path) {
    case "sign-in": {
      if (identifier === SIGN_IN.locked) {
        return problem(429, "too_many_attempts", { retry_after_s: 540 });
      }
      if (identifier === SIGN_IN.newcomer && body.password === E2E_ONE_TIME) {
        return [200, next(identifier, ["password_change_required", "mfa_setup_required"])];
      }
      if (body.password !== E2E_PASSWORD) return problem(401, "invalid_credentials");
      return [200, next(identifier, twoStepOn.has(identifier) ? ["mfa_required"] : [])];
    }
    case "password/forgot":
      return [202, { status: "accepted", email_enabled: true }];
    case "mfa":
      if (!ticket) return problem(401, "ticket_invalid");
      if (!rightCode(body.code)) return problem(401, "invalid_code");
      return [200, next(ticket.subject, ticket.steps)];
    case "mfa/setup":
      return ticket ? [200, ENROLMENT] : problem(401, "ticket_invalid");
    case "mfa/setup/confirm":
      if (!ticket) return problem(401, "ticket_invalid");
      if (body.code !== E2E_CODE) return problem(401, "invalid_code");
      twoStepOn.add(ticket.subject);
      return [200, { recovery_codes: CODES, next: next(ticket.subject, ticket.steps) }];
    case "password/first":
      if (!ticket) return problem(401, "ticket_invalid");
      return passwordProblem(body.new_password) ?? [200, next(ticket.subject, ticket.steps)];
    case "links/inspect":
    case "links/redeem": {
      const token = String(body.token ?? "");
      const purpose =
        token === LINKS.setup
          ? "setup"
          : token === LINKS.reset
            ? "reset"
            : token === LINKS.email
              ? "verify_email"
              : null;
      if (!purpose || usedLinks.has(token)) return problem(404, "link_invalid");
      if (path === "links/inspect") {
        return [
          200,
          {
            purpose,
            realm: "staff",
            sign_in_name: token === LINKS.setup ? SIGN_IN.long : SIGN_IN.plain,
          },
        ];
      }
      const refused = purpose === "verify_email" ? null : passwordProblem(body.new_password);
      if (refused) return refused;
      usedLinks.add(token);
      if (purpose === "verify_email") {
        return [200, { status: "email_verified", tokens: null, ticket: null }];
      }
      return [200, next(SIGN_IN.plain, [])];
    }
    case "refresh": {
      const [who = ""] = String(body.refresh_token ?? "").split(".");
      const { sub } = JSON.parse(Buffer.from(who, "base64url").toString() || "{}") as {
        sub?: string;
      };
      return sub ? [200, tokens(sub)] : problem(401, "session_ended");
    }
    case "revoke":
      return [204, null];
    case "support/redeem":
      return redeemSupport(body, tokens);
    case "step-up":
      if (body.password !== E2E_PASSWORD) return problem(401, "invalid_credentials");
      if (twoStepOn.has(bearer) && !body.code) return problem(422, "code_required");
      if (twoStepOn.has(bearer) && !rightCode(body.code)) return problem(401, "invalid_code");
      stale = false;
      confirmedAgain();
      return [200, tokens(bearer)];
    default:
      return problem(404, "not_found");
  }
}

function accountRoute(method: string, path: string, body: Record<string, unknown>, who: string) {
  const on = twoStepOn.has(who);
  const answers: Record<string, () => Answer> = {
    "GET security": () => [
      200,
      {
        realm: "staff",
        sign_in_name: who,
        email: "lakshmi@school.example",
        email_verified: false,
        mfa_enabled: on,
        mfa_required: who === SIGN_IN.twoStep,
        recovery_codes_left: on ? codesLeft : 0,
        password_changed_at: "2026-09-20T04:30:00Z",
      },
    ],
    "POST password": () =>
      body.current_password === E2E_PASSWORD
        ? (passwordProblem(body.new_password) ?? [204, null])
        : problem(401, "invalid_credentials"),
    "POST mfa/setup": () => [200, ENROLMENT],
    "POST mfa/setup/confirm": () => {
      if (body.code !== E2E_CODE) return problem(401, "invalid_code");
      twoStepOn.add(who);
      codesLeft = 10;
      return [200, { recovery_codes: CODES }];
    },
    "DELETE mfa": () => {
      twoStepOn.delete(who);
      return [204, null];
    },
    "POST mfa/recovery-codes": () => [200, { recovery_codes: CODES }],
    "POST email/verify": () => [202, { status: "accepted" }],
    "POST sign-out-everywhere": () => [204, null],
  };
  const key = `${method} ${path}`;
  return Object.hasOwn(answers, key) ? answers[key] : undefined;
}

/** First in the stand-in's chain; undefined when the path is not about signing in. */
export function authAnswer(
  method: string,
  path: string,
  body: Record<string, unknown>,
  subject: string,
): Answer | undefined {
  if (path.startsWith("/api/v1/auth/")) {
    if (method !== "POST") return problem(405, "method_not_allowed");
    return authRoute(path.slice("/api/v1/auth/".length), body, subject);
  }
  const signInStep = /^\/api\/v1\/me\/(login-event|accept-invitations)$/.test(path);
  if (stale && method !== "GET" && !signInStep) return problem(428, "step_up_required");
  const support = supportAccessAnswer(method, path, body, subject);
  if (support) return support;
  if (!path.startsWith("/api/v1/me/")) return undefined;
  return accountRoute(method, path.slice("/api/v1/me/".length), body, subject)?.();
}
