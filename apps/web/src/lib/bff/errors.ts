/**
 * What a call through the BFF can fail with, and which failures pass by themselves. No runtime
 * imports on purpose: the query provider in the root layout needs this on every page, the public
 * ones too, and must not bring the API client with it (NFR-PERF-030).
 */
import type { Problem } from "@schoolos/api-client";

/** The API does not offer this endpoint on this deployment (405/501). */
export class NotAvailableError extends Error {
  constructor() {
    super("not available yet");
    this.name = "NotAvailableError";
  }
}

/** A problem+json answer from the API (or the BFF). `problem` never holds tokens. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string | undefined,
    readonly problem: Partial<Problem> = {},
  ) {
    super(`API error ${status}`);
    this.name = "ApiError";
  }
}

/** Thrown while the page navigates away to sign in or step up. */
export class AuthRedirectError extends Error {
  constructor(readonly target: string) {
    super("redirecting to sign-in");
    this.name = "AuthRedirectError";
  }
}

/** The user closed the "confirm it's you" prompt: the action was not done. */
export class StepUpCancelledError extends Error {
  constructor() {
    super("step-up cancelled");
    this.name = "StepUpCancelledError";
  }
}

/**
 * A failure that says nothing about the data already shown (server trouble, timeout, rate
 * limit, offline): the last good answer stays on screen. Sign-in, step-up, no access, a
 * suspended school, a record that is gone and a route this deployment lacks are not.
 * Pollers keep asking after a transient failure (the screen still shows the old state).
 */
export function isTransientError(error: unknown): boolean {
  if (error instanceof ApiError) {
    return error.status >= 500 || error.status === 408 || error.status === 429;
  }
  return !(
    error instanceof NotAvailableError ||
    error instanceof AuthRedirectError ||
    error instanceof StepUpCancelledError
  );
}
