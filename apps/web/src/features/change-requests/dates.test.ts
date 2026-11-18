import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { todayInIndia } from "./dates";

/**
 * "Today" on date fields is the calendar day in India (PRD §8), whatever the PC's time zone.
 * `new Date().toISOString().slice(0, 10)` is the UTC day: from 00:00 to 05:30 IST it is still
 * yesterday, so a `max={today}` refused today's date and a `min={today}` allowed yesterday.
 */
describe("PRD §8 today in India", () => {
  it("is already the next day at 01:30 IST (20:00 UTC)", () => {
    expect(todayInIndia(new Date("2026-11-18T20:00:00Z"))).toBe("2026-11-19");
    expect(todayInIndia(new Date("2026-11-18T18:29:59Z"))).toBe("2026-11-18");
  });

  const screens = [
    "../udise/UdiseScreens.tsx",
    "../udise-followup/FollowupsScreen.tsx",
    "../holds/HoldsScreen.tsx",
    "../fix-letters/FixLettersScreen.tsx",
    "../export-packs/PackScreens.tsx",
  ];
  it.each(screens)("%s takes today from todayInIndia, not the UTC or PC day", (file) => {
    const source = readFileSync(join(__dirname, file), "utf8");
    expect(source).not.toMatch(/toISOString\(\)\.slice\(0, ?10\)/);
    expect(source).not.toMatch(/getTimezoneOffset/);
    expect(source).toContain("todayInIndia()");
  });
});
