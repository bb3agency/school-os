import * as z from "@/lib/zod";
import { UUID_PATTERN } from "@/lib/patterns";
import { isoDate, requiredInt, text, uuid } from "@/lib/validation";
import { YEAR_LABEL_PATTERN, CLASS_CODE_PATTERN, yearLabelFits, sectionNames } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

const yearFields = z.object({
  label: z
    .string()
    .trim()
    .min(1, { error: "required" })
    .regex(YEAR_LABEL_PATTERN, { error: "invalid" }),
  starts_on: z.string().trim().min(1, { error: "required" }).pipe(isoDate),
  ends_on: z.string().trim().min(1, { error: "required" }).pipe(isoDate),
});

function checkYear(
  value: { label: string; starts_on: string; ends_on: string },
  ctx: z.RefinementCtx,
): void {
  if (!yearLabelFits(value.label, value.starts_on)) {
    ctx.addIssue({ code: "custom", path: ["label"], message: "invalid" });
  }
  if (!(value.starts_on < value.ends_on)) {
    ctx.addIssue({ code: "custom", path: ["ends_on"], message: "endAfterStart" });
  }
}

export const yearCreateSchema = yearFields
  .extend({
    is_current: z
      .string()
      .optional()
      .transform((value) => value === "on"),
  })
  .superRefine(checkYear);

export const yearEditSchema = yearFields.superRefine(checkYear);

const className = text(100);

export const classCreateSchema = z.object({
  code: z
    .string()
    .trim()
    .toUpperCase()
    .min(1, { error: "required" })
    .regex(CLASS_CODE_PATTERN, { error: "invalid" }),
  display_en: className,
  display_te: className,
  sort_order: requiredInt(0, 10000),
});

export const classEditSchema = z.object({
  display_en: className,
  display_te: className,
  sort_order: requiredInt(0, 10000),
});

/**
 * ADR-0036: the class forms ask for the Telugu name only while Telugu is switched on. With it
 * off the field is not shown, so it may be absent.
 */
export function classCreateSchemaFor(telugu: boolean) {
  return classCreateSchema.extend({ display_te: telugu ? className : className.optional() });
}

export function classEditSchemaFor(telugu: boolean) {
  return classEditSchema.extend({ display_te: telugu ? className : className.optional() });
}

/**
 * The class teacher picker: "" means no class teacher (null); absent (undefined) means the
 * picker was not shown, so the field is left as it is.
 */
const classTeacher = z
  .string()
  .trim()
  .optional()
  .refine((value) => value === undefined || value === "" || UUID_PATTERN.test(value), {
    error: "chooseOption",
  })
  .transform((value) => (value === undefined ? undefined : value === "" ? null : value));

export const sectionCreateSchema = z.object({
  academic_year_id: uuid,
  class_id: uuid,
  name: text(16),
  class_teacher_membership_id: classTeacher,
});

export const sectionEditSchema = z.object({
  name: text(16),
  class_teacher_membership_id: classTeacher,
});

export const manySectionsSchema = z.object({
  names: z
    .string()
    .trim()
    .min(1, { error: "required" })
    .refine((value) => sectionNames(value).every((name) => name.length <= 16), { error: "tooLong" })
    .refine((value) => sectionNames(value).length <= 20, { error: "invalid" }),
  class_ids: z.array(uuid).min(1, { error: "chooseOption" }),
});
