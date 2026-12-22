import * as z from "@/lib/zod";
import { uuid } from "@/lib/validation";
import { SCOPE_MODES, type ScopeValues } from "./parts";
import { MAX_CLASSES, MAX_SECTIONS } from "./types";

/** zod fields for the scope picker (API: sections or classes of the current year, or none). */
export const scopeFields = {
  scope: z.enum(SCOPE_MODES, { error: "chooseOption" }),
  class_ids: z.array(uuid).max(MAX_CLASSES, { error: "tooManyClasses" }),
  section_ids: z.array(uuid).max(MAX_SECTIONS, { error: "tooManySections" }),
};

/** Adds "choose at least one" issues for the chosen mode. */
export function refineScope(data: ScopeValues, context: z.RefinementCtx): void {
  if (data.scope === "classes" && data.class_ids.length === 0) {
    context.addIssue({ code: "custom", path: ["class_ids"], message: "chooseClasses" });
  }
  if (data.scope === "sections" && data.section_ids.length === 0) {
    context.addIssue({ code: "custom", path: ["section_ids"], message: "chooseSections" });
  }
}
