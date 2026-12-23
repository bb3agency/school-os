import { describe, expect, it } from "vitest";
import { daysUntil } from "./parts";

const at = (iso: string) => new Date(iso).getTime();

describe("correction request expiry", () => {
  it("FR-DDA-331: counts calendar days in India, so tomorrow morning is not 'today'", () => {
    const afternoon = at("2026-12-22T15:00:00+05:30");
    expect(daysUntil("2026-12-23T10:00:00+05:30", afternoon)).toBe(1);
    expect(daysUntil("2026-12-24T10:00:00+05:30", afternoon)).toBe(2);
    expect(daysUntil("2026-12-22T18:00:00+05:30", afternoon)).toBe(0);
    // 00:30 IST on the 23rd is still the 22nd in UTC.
    expect(daysUntil("2026-12-23T00:30:00+05:30", afternoon)).toBe(1);
  });

  it("FR-DDA-331: a moment that has passed is expired, also earlier the same day", () => {
    const afternoon = at("2026-12-22T15:00:00+05:30");
    expect(daysUntil("2026-12-22T10:00:00+05:30", afternoon)).toBeLessThan(0);
  });
});
