import * as z from "@/lib/zod";
import { gstinMatchesPan, optionalGstin, optionalPan, optionalText, text } from "@/lib/validation";
import { GROUP_KINDS } from "./data";

/**
 * The forms of this module (zod). Apart from ./data, so a screen that only reads does not load
 * the validation library (FR-SHW-061).
 */

export const newGroupSchema = z
  .object({
    name: text(200),
    legal_name: text(200),
    kind: z.enum(GROUP_KINDS, { error: "chooseOption" }),
    gstin: optionalGstin,
    pan: optionalPan,
    notes: optionalText(1000),
  })
  .superRefine((value, ctx) => {
    if (!gstinMatchesPan(value.gstin, value.pan)) {
      ctx.addIssue({ code: "custom", path: ["pan"], message: "gstinPanMismatch" });
    }
  });

export const attachSchema = z.object({
  tenant_id: z.string().trim().min(1, { error: "chooseOption" }),
});
