import * as z from "@/lib/zod";
import { uuid } from "@/lib/validation";
import { SCOPE_MODES, type ScopeValues } from "./parts";
import { MAX_SCOPES } from "./types";

export const rolesField = z
  .array(z.string().regex(/^[a-z][a-z0-9_]{1,63}$/, { error: "chooseRole" }))
  .min(1, { error: "chooseRole" })
  .max(20, { error: "tooManyRoles" });

/** zod fields of the scope editor (API: `school`, or class and section ids, or nothing). */
export const scopeFields = {
  scope_mode: z.enum(SCOPE_MODES, { error: "chooseOption" }),
  class_refs: z.array(uuid),
  section_refs: z.array(uuid),
};

/** "Choose at least one" for the chosen mode; the API takes at most 200 scopes. */
export function refineScopes(data: ScopeValues, context: z.RefinementCtx): void {
  if (data.scope_mode !== "chosen") return;
  if (data.class_refs.length === 0 && data.section_refs.length === 0) {
    context.addIssue({ code: "custom", path: ["class_refs"], message: "chooseScope" });
  }
  if (data.class_refs.length + data.section_refs.length > MAX_SCOPES) {
    context.addIssue({ code: "custom", path: ["class_refs"], message: "tooManyScopes" });
  }
}
