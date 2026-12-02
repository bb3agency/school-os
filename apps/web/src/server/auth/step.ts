import "server-only";
import type { Realm } from "@/server/auth/auth-api";
import { signInPath } from "@/server/config";
import { deriveKey, SealError, seal, unseal } from "@/server/session/crypto";

/**
 * What the browser carries between the steps of one sign-in (ADR-0080, FR-ACC-033): the API's
 * ticket, or a set-up/reset link while the person chooses a password. Always in an HttpOnly
 * cookie sealed with AES-256-GCM (a key of its own derived from SESSION_SECRET), never in an
 * address and never readable by a script. The API decides what a ticket is still worth.
 */

/** A ticket lives 10 minutes at the API; the cookie goes with it. */
export const STEP_TTL_SECONDS = 600;

export const STEPS = {
  mfa_required: "two-step",
  mfa_setup_required: "set-up-two-step",
  password_change_required: "new-password",
} as const;
export type StepStatus = keyof typeof STEPS;

export interface SignInStep {
  realm: Realm;
  status: StepStatus;
  ticket: string;
  next: string;
}

export interface LinkStep {
  realm: Realm;
  purpose: "setup" | "reset" | "verify_email";
  token: string;
  signInName: string | null;
}

/** Break-glass, between leaving for the operator console and coming back (`support.ts`). */
export interface SupportStep {
  requestId: string;
  tenantId: string;
  /** The secret of this browser; only its SHA-256 travels. */
  verifier: string;
  next: string;
}

/** The page of a step, e.g. `/sign-in/two-step` or `/platform/sign-in/new-password`. */
export function stepPath(realm: Realm, status: StepStatus): string {
  return `${signInPath(realm)}/${STEPS[status]}`;
}

export class StepCodec {
  private readonly key: Buffer;

  constructor(
    sessionSecret: Uint8Array,
    private readonly now: () => number = Date.now,
  ) {
    this.key = deriveKey(sessionSecret, "sign-in-step");
  }

  private encode(value: object, purpose: string): string {
    const expiresAt = this.now() + STEP_TTL_SECONDS * 1000;
    return seal(this.key, JSON.stringify({ ...value, expiresAt }), purpose);
  }

  /** null when missing, tampered with, for another purpose, or expired. */
  private decode<T>(cookieValue: string | undefined, purpose: string): T | null {
    if (!cookieValue) return null;
    try {
      const value = JSON.parse(unseal(this.key, cookieValue, purpose)) as T & { expiresAt: number };
      return value.expiresAt > this.now() ? value : null;
    } catch (error) {
      if (error instanceof SealError || error instanceof SyntaxError) return null;
      throw error;
    }
  }

  sealStep(step: SignInStep): string {
    return this.encode(step, `sign-in:${step.realm}`);
  }

  openStep(cookieValue: string | undefined, realm: Realm): SignInStep | null {
    return this.decode<SignInStep>(cookieValue, `sign-in:${realm}`);
  }

  sealLink(link: LinkStep): string {
    return this.encode(link, "sign-in-link");
  }

  openLink(cookieValue: string | undefined): LinkStep | null {
    return this.decode<LinkStep>(cookieValue, "sign-in-link");
  }

  sealSupport(step: SupportStep): string {
    return this.encode(step, "support-handover");
  }

  openSupport(cookieValue: string | undefined): SupportStep | null {
    return this.decode<SupportStep>(cookieValue, "support-handover");
  }
}
