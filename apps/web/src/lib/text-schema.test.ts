import { describe, expect, it } from "vitest";
import { zodErrorKeys } from "./forms";
import { SIX_DIGITS, textSchema } from "./text-schema";

/** The zod-free schema of the sign-in pages (FR-ACC-044, NFR-PERF-030). */
describe("textSchema", () => {
  const schema = textSchema(
    { name: { trim: true }, password: {}, repeat: {} },
    ({ password, repeat }) => (password === repeat ? {} : { repeat: "passwordsDiffer" }),
  );
  const keys = (raw: unknown) => {
    const result = schema.safeParse(raw);
    return result.success ? null : zodErrorKeys(result.error);
  };

  it("keeps known text fields only, trims only where asked", () => {
    const raw = { name: " a ", password: " b ", repeat: " b ", extra: "x" };
    expect(schema.safeParse(raw)).toEqual({
      success: true,
      data: { name: "a", password: " b ", repeat: " b " },
    });
  });

  it("every field is required; the fields are compared once they are all there", () => {
    expect(keys({ name: "  ", password: "x" })).toEqual({ name: "required", repeat: "required" });
    expect(keys({ name: "a", password: "x", repeat: 5 })).toEqual({ repeat: "required" });
    expect(keys({ name: "a", password: "x", repeat: "y" })).toEqual({ repeat: "passwordsDiffer" });
    expect(keys(null)).toHaveProperty("name", "required");
  });

  it("checks a pattern", () => {
    const code = textSchema({ code: SIX_DIGITS });
    expect(code.safeParse({ code: "246810" }).success).toBe(true);
    const short = code.safeParse({ code: "2468" });
    expect(!short.success && zodErrorKeys(short.error)).toEqual({ code: "sixDigits" });
  });
});
