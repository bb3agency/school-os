import * as z from "@/lib/zod";
import { parseAclValue } from "./parts";
import { MAX_ACL } from "./types";

/** zod field for the ACL checkboxes (values `type:ref`), with the API's limit. */
export const aclField = z
  .array(z.string().refine((value) => parseAclValue(value) !== null, { error: "chooseOption" }))
  .max(MAX_ACL, { error: "tooManyAclEntries" });

/** "Whole school" or "only some": the second needs at least one choice. */
export const visibilityField = z.enum(["school", "limited"], { error: "chooseOption" });

export function refineAcl(
  data: { visibility: "school" | "limited"; acl: string[] },
  context: z.RefinementCtx,
): void {
  if (data.visibility === "limited" && data.acl.length === 0) {
    context.addIssue({ code: "custom", path: ["acl"], message: "chooseWhoCanSee" });
  }
}
