import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "./query";
import { LOST_ANSWERS, untilAnswered } from "./until-answered";

describe("a send whose answer is late (FR-MSG-126)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  async function outcome(send: () => Promise<string>): Promise<unknown> {
    const done = untilAnswered(send).catch((error: unknown) => error);
    await vi.runAllTimersAsync();
    return done;
  }

  it("asks again after a lost answer and while the first try still runs", async () => {
    const answers: unknown[] = [
      new ApiError(502, "bad_gateway"),
      new ApiError(409, "idempotency_in_progress"),
      new ApiError(409, "idempotency_in_progress"),
      new TypeError("Failed to fetch"),
    ];
    const send = vi.fn(() => {
      const next = answers.shift();
      return next ? Promise.reject(next as Error) : Promise.resolve("queued");
    });
    expect(await outcome(send)).toBe("queued");
    expect(send).toHaveBeenCalledTimes(5);
  });

  it("gives up when nothing answers", async () => {
    const send = vi.fn(() => Promise.reject(new ApiError(504, undefined)));
    expect(await outcome(send)).toBeInstanceOf(ApiError);
    expect(send).toHaveBeenCalledTimes(LOST_ANSWERS);
  });

  it("shows a refusal at once", async () => {
    const send = vi.fn(() => Promise.reject(new ApiError(409, "preview_stale")));
    expect(await outcome(send)).toMatchObject({ code: "preview_stale" });
    expect(send).toHaveBeenCalledTimes(1);
  });
});
