import type { SessionKind } from "./session-client";

/**
 * "Confirm it's you" without losing the page (SEC-005, docs/07 §5.2, FR-ACC-036).
 *
 * When the API answers 428 step_up_required, the BFF client asks the registered handler
 * (StepUpHost, mounted by the school and platform layouts) to confirm the person's identity: a
 * dialog on the page they are on asks for the password (and the code). The client then sends the
 * original request once more, with a fresh CSRF token. Nothing is written to browser storage:
 * the pending request lives only in memory in this tab. Without a handler the whole page goes to
 * the step-up route instead. A SchoolOS support session (ADR-0023) still confirms in a small
 * window that returns to `/step-up-complete`, until wave I1-5.
 */

/** BroadcastChannel name shared by the step-up window and the page that opened it. */
export const STEP_UP_CHANNEL = "sos-step-up";

/** Message the step-up window posts when sign-in is complete. Carries no data. */
export const STEP_UP_COMPLETE = "step-up-complete";

/**
 * Resolves true when the user confirmed their identity (retry the request), false when they
 * cancelled. `fallbackUrl` is the full-page step-up address for "continue in this tab".
 */
export type StepUpHandler = (fallbackUrl: string) => Promise<boolean>;

const handlers = new Map<SessionKind, StepUpHandler>();

/** Register the page's step-up handler; returns the unregister function. */
export function registerStepUpHandler(kind: SessionKind, handler: StepUpHandler): () => void {
  handlers.set(kind, handler);
  return () => {
    if (handlers.get(kind) === handler) handlers.delete(kind);
  };
}

export function stepUpHandler(kind: SessionKind): StepUpHandler | undefined {
  return handlers.get(kind);
}

/** The user closed the "confirm it's you" prompt: the action was not done. */
export class StepUpCancelledError extends Error {
  constructor() {
    super("step-up cancelled");
    this.name = "StepUpCancelledError";
  }
}

const STEP_UP_ROUTES: Record<SessionKind, string> = {
  staff: "/bff/auth/step-up",
  operator: "/bff/auth/platform/step-up",
  support: "/bff/auth/support/step-up",
};

/** The BFF's step-up route of a session: POST confirms (staff, operators), GET is the page. */
export function stepUpUrl(kind: SessionKind): string {
  return STEP_UP_ROUTES[kind];
}

/** Support sessions only: the route that returns to the completion page, for its own window. */
export function supportStepUpWindowUrl(): string {
  return `${STEP_UP_ROUTES.support}?next=${encodeURIComponent("/step-up-complete")}`;
}
