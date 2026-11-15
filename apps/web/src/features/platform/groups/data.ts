import type { components } from "@schoolos/api-client";
import * as z from "@/lib/zod";
import { gstinMatchesPan, optionalGstin, optionalPan, optionalText, text } from "@/lib/validation";

/**
 * School groups in the operator console (FA-09; ADR-0069; FR-PLT-035..060): trusts and
 * societies that run several schools, the schools an operator attached, the group's billing
 * account and its consolidated invoice. Control-plane data only: school names and codes,
 * subscription status and invoice amounts, never student data.
 */
type Schemas = components["schemas"];

export type SchoolGroup = Schemas["SchoolGroupOut"];
export type SchoolGroupDetail = Schemas["SchoolGroupDetailOut"];
export type SchoolGroupSchool = Schemas["SchoolGroupSchoolOut"];
export type GroupInvoicePreview = Schemas["GroupInvoicePreviewOut"];
export type GroupInvoiceSchool = Schemas["GroupInvoiceSchoolOut"];
export type GroupKind = SchoolGroup["kind"];

type Exhaustive<T extends string, L extends readonly T[]> = [T] extends [L[number]] ? L : never;

const kinds = ["trust", "society", "company", "other"] as const satisfies readonly GroupKind[];
export const GROUP_KINDS: Exhaustive<GroupKind, typeof kinds> = kinds;

export const GROUPS_READ = "platform.groups.read";
export const GROUPS_MANAGE = "platform.groups.manage";

export const GROUP_KEYS = {
  all: ["operator", "groups"] as const,
  list: ["operator", "groups", "list"] as const,
  detail: (id: string) => ["operator", "groups", "detail", id] as const,
  account: (id: string) => ["operator", "groups", "detail", id, "billing-account"] as const,
  preview: (id: string, month: string) =>
    ["operator", "groups", "detail", id, "preview", month] as const,
  invoices: (id: string) => ["operator", "invoices", "group", id] as const,
};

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

/** YYYY-MM, the month whose school drafts a consolidated invoice bills. */
export const MONTH_PATTERN = /^2\d{3}-(0[1-9]|1[0-2])$/;

/** The current month in India (IST) as YYYY-MM. */
export function currentMonth(now: Date = new Date()): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Kolkata",
    year: "numeric",
    month: "2-digit",
  }).formatToParts(now);
  const year = parts.find((p) => p.type === "year")?.value ?? "2026";
  const month = parts.find((p) => p.type === "month")?.value ?? "01";
  return `${year}-${month}`;
}

/** The preview's lines in one block per school, in the invoice's order. */
export function linesBySchool(
  preview: Pick<GroupInvoicePreview, "lines" | "schools">,
): { school: GroupInvoiceSchool; lines: GroupInvoicePreview["lines"] }[] {
  return preview.schools
    .filter((school) => !school.skipped)
    .map((school) => ({
      school,
      lines: preview.lines.filter((line) => line.tenant_id === school.tenant_id),
    }));
}
