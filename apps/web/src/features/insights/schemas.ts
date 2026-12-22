import * as z from "@/lib/zod";
import {
  ACTION_KINDS,
  CLOSE_REASONS,
  ERASE_REASONS,
  looksLikeAadhaar,
  type ActionKind,
  type CloseReason,
  type EraseReason,
} from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

const freeText = (max: number) =>
  z
    .string()
    .trim()
    .max(max, { error: "tooLong" })
    .refine((value) => !looksLikeAadhaar(value), { error: "noAadhaar" });

/** A behaviour note (FR-EW-010): category, date, 1..500 characters, never an Aadhaar number. */
export const noteSchema = z.object({
  category: z.enum(["positive", "observation", "concern"], { error: "chooseOption" }),
  noted_on: z.string().regex(ISO_DATE, { error: "invalidDate" }),
  text: freeText(500).refine((value) => value.length > 0, { error: "required" }),
});

/** An action on a flag (FR-EW-007): what was done, when, an optional note. */
export const actionSchema = z.object({
  kind: z.enum(ACTION_KINDS as [ActionKind, ...ActionKind[]], { error: "chooseOption" }),
  acted_on: z.string().regex(ISO_DATE, { error: "invalidDate" }),
  note: freeText(1000),
  // FT-13 (FR-EW-019): the next planned review; empty = none (an earlier one counts as held).
  review_on: z
    .union([z.literal(""), z.string().regex(ISO_DATE, { error: "invalidDate" })])
    .optional(),
});

/** Closing a flag: a reason and an optional note. */
export const closeSchema = z.object({
  reason: z.enum(CLOSE_REASONS as [CloseReason, ...CloseReason[]], { error: "chooseOption" }),
  note: freeText(1000),
});

/** Raising a flag by hand (FR-EW-008): the indicator and an optional note. */
export const raiseSchema = z.object({
  indicator: z.enum(["attendance", "behaviour", "course"], { error: "chooseOption" }),
  note: freeText(1000),
});

/** Giving a flag to another eligible staff member (FR-EW-014). */
export const assignSchema = z.object({
  owner_membership_id: z.string().uuid({ error: "chooseOption" }),
});

/** Erasing a flag or note (FR-EW-014): why, from a fixed list. */
export const eraseSchema = z.object({
  reason: z.enum(ERASE_REASONS as [EraseReason, ...EraseReason[]], { error: "chooseOption" }),
});

/** A new exam of the current year (FR-MRK-001). */
export const examSchema = z.object({
  name: z.string().trim().min(1, { error: "required" }).max(80, { error: "tooLong" }),
  held_on: z.string().regex(ISO_DATE, { error: "invalidDate" }),
});

/** The reason the principal gives to unlock an exam (FR-MRK-010): 1..500 characters. */
export const unlockSchema = z.object({
  reason: freeText(500).refine((value) => value.length > 0, { error: "required" }),
});
