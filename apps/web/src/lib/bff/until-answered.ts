import { ApiError } from "./query";

/** How long to wait before asking again whether the first try went through. */
export const ANSWER_RETRY_MS = 3000;
/** Answers lost on the way (no network, 502, 503, 504) before the person is told. */
export const LOST_ANSWERS = 3;
/** A first try that died is remembered by the API for 60 s (docs/09 §2). */
export const RUNNING_ANSWERS = 25;

function lost(error: unknown): boolean {
  if (error instanceof ApiError) return [502, 503, 504].includes(error.status);
  return error instanceof TypeError; // fetch: no network
}

/**
 * A send to many families whose answer does not arrive (docs/09 §2, FR-MSG-126): the messages may
 * well be queued, so this is not an error yet. The same request with the same Idempotency-Key is
 * asked again until the API says what became of the first one; it never sends twice. `send` must
 * use one key for every call.
 */
export async function untilAnswered<T>(send: () => Promise<T>): Promise<T> {
  let lostAnswers = 0;
  let running = 0;
  for (;;) {
    try {
      return await send();
    } catch (error) {
      if (error instanceof ApiError && error.code === "idempotency_in_progress") running += 1;
      else if (lost(error)) lostAnswers += 1;
      else throw error;
      if (lostAnswers >= LOST_ANSWERS || running >= RUNNING_ANSWERS) throw error;
      await new Promise((resolve) => setTimeout(resolve, ANSWER_RETRY_MS));
    }
  }
}
