import * as z from "@/lib/zod";
import { type RetentionCategory } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

/**
 * One field per configurable category: a whole number of days within the category's bounds.
 * Built from the loaded settings so the form checks exactly what the API will; the API still
 * validates every value.
 */
export function retentionSchema(categories: readonly RetentionCategory[]) {
  const shape: Record<string, z.ZodType<number>> = {};
  for (const category of categories) {
    if (!category.configurable) continue;
    shape[category.key] = z
      .string()
      .trim()
      .min(1, { error: "required" })
      .refine(
        (value) =>
          /^\d+$/.test(value) &&
          Number(value) >= category.min_days &&
          Number(value) <= category.max_days,
        { error: "invalidNumber" },
      )
      .transform(Number) as unknown as z.ZodType<number>;
  }
  return z.object(shape);
}
