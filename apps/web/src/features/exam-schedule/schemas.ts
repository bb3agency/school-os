import * as z from "@/lib/zod";
import { UNLOCK_MIN } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

// --- rooms ----------------------------------------------------------------------------------

const count = (max: number) =>
  z.coerce
    .number({ error: "invalidNumber" })
    .int({ error: "invalidNumber" })
    .min(1, { error: "invalidNumber" })
    .max(max, { error: "invalidNumber" });

export const roomFormSchema = z.object({
  name: z.string().trim().min(1, { error: "required" }).max(60, { error: "tooLong" }),
  bench_rows: count(40),
  bench_columns: count(12),
  seats_per_bench: count(3),
});

export type RoomInput = z.output<typeof roomFormSchema>;

export const unlockFormSchema = z.object({
  reason: z.string().trim().min(UNLOCK_MIN, { error: "tooShort" }).max(500, { error: "tooLong" }),
});
