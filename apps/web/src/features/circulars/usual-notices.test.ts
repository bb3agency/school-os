import { describe, expect, it } from "vitest";
import { looksPersonal } from "./data";
import { USUAL_NOTICES, USUAL_TEXTS, blanksLeft } from "./usual-notices";

describe("FR-FIT-088: the usual notices", () => {
  it.each(USUAL_NOTICES)("%s fits the notice limits and has its blanks to fill in", (key) => {
    const { title, body } = USUAL_TEXTS[key];
    expect(title.length).toBeLessThanOrEqual(120);
    expect(body.length).toBeLessThanOrEqual(1500);
    expect(blanksLeft(title).length).toBeGreaterThan(0);
    expect(looksPersonal(title) || looksPersonal(body)).toBe(false);
    // The fee notice never makes an exam or a certificate depend on the fee (owner decision D16).
    expect(body).not.toMatch(/hall ticket|certificate|not be allowed/i);
  });

  it("finds each blank once, in order, and nothing in a finished text", () => {
    expect(blanksLeft("Holiday on [date]", "Closed on [date] for [reason].")).toEqual([
      "[date]",
      "[reason]",
    ]);
    expect(blanksLeft("Holiday on 15/08/2026", "Closed (all classes).")).toEqual([]);
  });
});
