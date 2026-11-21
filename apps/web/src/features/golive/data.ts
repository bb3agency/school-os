import type { ApiClient, components } from "@schoolos/api-client";
import { unwrap } from "@/lib/bff/query";

/**
 * In-school go-live checklist (FA-11 school side, FR-ONB-001..020): steps derived live from the
 * school's own records, counts only, for the people who set the school up (owner, principal,
 * office admin: `tenant.structure.manage`).
 */

export const GOLIVE_READ = "tenant.structure.manage";
export const GOLIVE_KEYS = {
  checklist: ["staff", "go-live"] as const,
};

/**
 * The checklist is counted live (FR-ONB-001): every screen that shows it reads it again when it
 * opens, so coming back from a step (a year added, an import made or undone, a colleague
 * invited) never shows the counts from before it (the app default keeps answers 30 s). Wave Q3
 * journey onboarding (D98).
 */
export const GOLIVE_FRESH = { staleTime: 0, refetchOnMount: "always" } as const;

type S = components["schemas"];
export type GoLive = S["GoLiveOut"];
export type GoLiveStep = S["GoLiveStepOut"];
export type GoLiveStatus = GoLiveStep["status"];

/** Step keys of app/golive/steps.yaml (the web has a title and help text for each). */
export const STEP_KEYS = [
  "structure",
  "students",
  "register",
  "staff",
  "staff_register",
  "class_teachers",
  "whatsapp",
  "fees",
  "certificates",
  "dpdp",
  "calendar",
  "documents",
] as const;
export type StepKey = (typeof STEP_KEYS)[number];

export function isStepKey(key: string): key is StepKey {
  return (STEP_KEYS as readonly string[]).includes(key);
}

export async function fetchGoLive(api: ApiClient): Promise<GoLive> {
  return unwrap(api.GET("/api/v1/go-live"));
}

/** Steps done of the steps that apply (not-applicable ones are left out of both). */
export function progressOf(out: Pick<GoLive, "done" | "todo" | "restricted">): {
  done: number;
  total: number;
  percent: number;
} {
  const total = out.done + out.todo + out.restricted;
  return {
    done: out.done,
    total,
    percent: total === 0 ? 100 : Math.round((out.done / total) * 100),
  };
}

/** The first step still to do that this person can open, or null. */
export function nextStep(out: Pick<GoLive, "steps">): GoLiveStep | null {
  return out.steps.find((s) => s.status === "todo" && isStepKey(s.key)) ?? null;
}

/** A count of the step (0 when the API did not send it). */
export function count(step: GoLiveStep, key: string): number {
  const value = step.counts[key];
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** ICU arguments for the step's counts line (`goLive.steps.<key>.counts`). */
export function countArgs(step: GoLiveStep): Record<string, string | number> {
  const c = (key: string) => count(step, key);
  const yes = (key: string) => (c(key) > 0 ? "yes" : "no");
  switch (step.key) {
    case "structure":
      return { year: yes("current_year"), classes: c("classes"), sections: c("sections") };
    case "students":
      return { students: c("students") };
    case "register":
      return { checked: yes("checked"), blockers: c("blockers"), warnings: c("warnings") };
    case "staff":
      return { active: c("active"), invited: c("invited"), withoutRole: c("without_role") };
    case "staff_register":
      return { working: c("working"), teaching: c("teaching") };
    case "class_teachers":
      return { withTeacher: c("with_class_teacher"), sections: c("sections") };
    case "whatsapp":
      return {
        connected: yes("connected"),
        optedIn: c("opted_in"),
        phones: c("guardians_with_phone"),
        percent: c("share_percent"),
        target: step.threshold ?? 0,
      };
    case "fees":
      return { heads: c("heads"), plans: c("active_plans") };
    case "certificates":
      return {
        filled: c("letterhead_filled"),
        fields: c("letterhead_fields"),
        issued: c("issued_this_year"),
      };
    case "dpdp":
      return { done: c("done"), applicable: c("applicable") };
    case "calendar":
      return { confirmed: c("confirmed"), upcoming: c("upcoming"), days: step.threshold ?? 0 };
    case "documents":
      return { indexed: c("indexed"), target: step.threshold ?? 0 };
    default:
      return {};
  }
}
