/**
 * Poll a queued or running job: 2 s, 3 s, 4.5 s … at most every 15 s (slow office links).
 * Shared by every screen that waits for a worker (checks, PDFs, exports, batches); it lives
 * here so importing it never pulls another area's screen and messages into a bundle (WP-04).
 */
export function runPollDelay(attempt: number): number {
  return Math.min(Math.round(2000 * 1.5 ** Math.max(0, attempt)), 15_000);
}
