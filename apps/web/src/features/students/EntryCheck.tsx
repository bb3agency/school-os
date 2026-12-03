"use client";

import type { components } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { Link } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { toIsoDate } from "./dates";
import { StudentStatusBadge } from "./parts";

/**
 * While a child is typed in at the counter (FR-FIT-006, FR-FIT-007): records that may be the same
 * child, and the family it may belong to. What was typed goes in the request body, never the URL
 * (SEC-008), and the answer holds no phone number. Suggestions only: nothing is linked or merged
 * until the person says so.
 */
export type EntryCheck = components["schemas"]["EntryCheckOut"];
export type Family = components["schemas"]["FamilyOut"];
type EntryCheckIn = components["schemas"]["EntryCheckIn"];

/** A whole Indian mobile number as people type it, or null while it is still being typed. */
export function wholeMobile(text: string | undefined): string | null {
  const digits = (text ?? "").replace(/[\s-]/g, "").replace(/^(?:\+?91|0)(?=[6-9]\d{9}$)/, "");
  return /^[6-9]\d{9}$/.test(digits) ? digits : null;
}

export interface Typed {
  full_name?: string | undefined;
  dob?: string | undefined;
  father_name?: string | undefined;
  mother_name?: string | undefined;
  phones?: readonly (string | undefined)[];
  student_id?: string | undefined;
}

/** What there is to ask with what has been typed; null when it is too little for an answer. */
export function entryQuestion(typed: Typed): EntryCheckIn | null {
  const text = (value: string | undefined) => value?.trim() || undefined;
  const name = text(typed.full_name);
  const father = text(typed.father_name);
  const mother = text(typed.mother_name);
  const dob = toIsoDate(typed.dob ?? "") ?? undefined;
  const phones = (typed.phones ?? []).map(wholeMobile).filter((phone) => phone !== null);
  const child = name && (dob || father);
  if (!child && !(father && mother) && phones.length === 0) return null;
  return {
    ...(child ? { full_name: name } : {}),
    ...(child && dob ? { dob } : {}),
    ...(father ? { father_name: father } : {}),
    ...(mother ? { mother_name: mother } : {}),
    phones: [...new Set(phones)],
    ...(typed.student_id ? { student_id: typed.student_id } : {}),
  };
}

const NOTHING: EntryCheck = { same_child: [], families: [] };

/** The answer for what has been typed. An error or a slow answer never stands in the way. */
export function useEntryCheck(typed: Typed, enabled = true): EntryCheck {
  const api = useBffClient("staff");
  const body = entryQuestion(typed);
  const answer = useApiQuery(
    ["staff", "students", "entry-check", body],
    () => unwrap(api.POST("/api/v1/students/entry-check", { body: body ?? { phones: [] } })),
    { enabled: enabled && body !== null },
  );
  return body !== null && answer.status === "ready" ? answer.data : NOTHING;
}

/** "Is this child already here?": current and former records, each a link. */
export function SameChildNotice({ found }: { found: EntryCheck["same_child"] }) {
  const t = useTranslations("students.entry");
  return (
    <div role="status">
      {found.length > 0 ? (
        <Alert tone="warning" title={t("sameChildTitle")}>
          <p>{t("sameChildBody")}</p>
          <ul className="mt-2 space-y-1">
            {found.map((child) => (
              <li key={child.student_id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Link href={`/students/${child.student_id}`} className="font-semibold underline">
                  {[child.display_name, child.admission_no, child.class_section]
                    .filter(Boolean)
                    .join(" · ")}
                </Link>
                <StudentStatusBadge status={child.status} />
                <span className="text-sm">{t(`sameChildReason.${child.reason}`)}</span>
              </li>
            ))}
          </ul>
        </Alert>
      ) : null}
    </div>
  );
}

const CHILDREN_SHOWN = 4;

export function useFamilyText() {
  const t = useTranslations("students.entry");
  const tg = useTranslations("students.guardians");
  return {
    children: (family: Family) =>
      [
        ...family.children
          .slice(0, CHILDREN_SHOWN)
          .map((child) =>
            child.class_section
              ? `${child.display_name ?? ""} (${child.class_section})`
              : (child.display_name ?? ""),
          ),
        ...(family.children.length > CHILDREN_SHOWN
          ? [t("moreChildren", { count: family.children.length - CHILDREN_SHOWN })]
          : []),
      ].join(", "),
    parents: (family: Family) =>
      family.parents
        .map((parent) => {
          const who =
            parent.relation_detail ??
            (parent.relationship === "father" || parent.relationship === "mother"
              ? tg(`relationship.${parent.relationship}`)
              : tg("relationship.guardian"));
          return `${parent.full_name} (${who})`;
        })
        .join(", "),
  };
}

/** Brothers and sisters found by the number or by both parents' names: link the same parents. */
export function FamilyNotice({
  families,
  onUse,
}: {
  families: readonly Family[];
  onUse: (family: Family) => void;
}) {
  const t = useTranslations("students.entry");
  const text = useFamilyText();
  return (
    <div role="status" className="space-y-3 empty:hidden">
      {families.map((family) => (
        <Alert
          key={family.parents.map((parent) => parent.guardian_id).join()}
          tone="info"
          title={t(family.reason === "phone" ? "familyByPhone" : "familyByNames", {
            children: text.children(family),
          })}
        >
          <p>{t("familyParents", { parents: text.parents(family) })}</p>
          <Button
            variant="secondary"
            size="sm"
            className="mt-2"
            onClick={() => onUse(family)}
            disabled={family.parents.length === 0}
          >
            {t("useFamily")}
          </Button>
        </Alert>
      ))}
    </div>
  );
}
