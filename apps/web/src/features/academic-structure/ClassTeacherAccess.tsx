"use client";

import type { ApiClient, Section } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { USER_KEYS } from "@/features/users/data";
import type { StaffUser } from "@/features/users/types";
import { unwrap, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { fetchAllPages, ifMatch, isArchived } from "./data";

const ASSIGN = ["role.assign", "user.manage"] as const;
const CLASS_TEACHER = "class_teacher";

export interface AccessGap {
  user: StaffUser;
  /** Sections they are class teacher of and cannot open. */
  sections: Section[];
  /** Without the Class teacher role the section alone does not let them take attendance. */
  hasRole: boolean;
}

/**
 * Class teachers who cannot open a section they are class teacher of: naming the class teacher
 * gives no access (FR-TEN-014, SEC-015), and last year's section stays last year's. People whose
 * role covers the whole school need none.
 */
export function accessGaps(sections: readonly Section[], users: readonly StaffUser[]): AccessGap[] {
  const byMembership = new Map(users.map((user) => [user.membership_id, user]));
  const gaps = new Map<string, AccessGap>();
  for (const section of sections) {
    const user = byMembership.get(section.class_teacher_membership_id ?? "");
    if (!user || isArchived(section)) continue;
    const hasRole = user.roles.includes(CLASS_TEACHER);
    if (!hasRole && !user.roles.includes("teacher")) continue;
    const reached = user.scopes.some(
      (scope) =>
        scope.type === "school" || scope.ref === section.id || scope.ref === section.class_id,
    );
    if (reached && hasRole) continue;
    const gap = gaps.get(user.id) ?? { user, sections: [], hasRole };
    if (!reached) gap.sections.push(section);
    gaps.set(user.id, gap);
  }
  return [...gaps.values()];
}

async function giveAccess(api: ApiClient, gaps: readonly AccessGap[]): Promise<void> {
  for (const { user, sections } of gaps) {
    if (sections.length === 0) continue;
    await unwrap(
      api.PUT("/api/v1/users/{user_id}/scopes", {
        params: { path: { user_id: user.id } },
        headers: { "If-Match": ifMatch(user.version) },
        body: {
          // What they have stays, last year's section too.
          scopes: [
            ...user.scopes,
            ...sections.map((s) => ({ type: "section", ref: s.id }) as const),
          ],
        },
      }),
    );
  }
}

const fetchUsers = (api: ApiClient): Promise<StaffUser[]> =>
  fetchAllPages((cursor) =>
    unwrap(
      api.GET("/api/v1/users", {
        params: { query: { limit: 200, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );

/**
 * "Can the class teachers open their sections?" (FR-YEAR-011). Asked with a button: the staff
 * list needs a fresh sign-in, which must not pop up for someone who only looks at the sections.
 * One more button gives everybody their section, so the first morning of a new year does not
 * start with one visit to Users and roles per teacher.
 */
export function ClassTeacherAccess({
  sections,
  nameOf,
}: {
  sections: readonly Section[];
  nameOf: (section: Section) => string;
}) {
  const t = useTranslations("academicStructure.teacherAccess");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const [given, setGiven] = useState(0);
  const check = useApiMutation(() => fetchUsers(api));
  const gaps = check.data ? accessGaps(sections, check.data) : [];
  const fixable = gaps.filter((gap) => gap.sections.length > 0);
  const give = useApiMutation(() => giveAccess(api, fixable), {
    invalidate: [USER_KEYS.all],
    onSuccess: () => setGiven(fixable.length),
  });
  if (!sections.some((s) => s.class_teacher_membership_id && !isArchived(s))) return null;
  if (!can(ASSIGN[0]) || !can(ASSIGN[1])) {
    return <p className="text-sm text-ink-muted">{t("ask")}</p>;
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <Button
          variant="secondary"
          onClick={() => {
            setGiven(0);
            check.mutate(undefined);
          }}
          loading={check.isPending}
          disabled={check.isPending || give.isPending}
        >
          {t("check")}
        </Button>
        <span className="text-sm text-ink-muted">{t("hint")}</span>
      </div>
      <ApiErrorAlert error={check.error} namespace="school.users" />
      <ApiErrorAlert error={give.error} namespace="school.users" />
      {given > 0 && gaps.length === 0 ? (
        <Alert tone="success" live>
          {t("given", { count: given })}
        </Alert>
      ) : check.data && gaps.length === 0 ? (
        <Alert tone="success" live>
          {t("allGood")}
        </Alert>
      ) : null}
      {gaps.length > 0 ? (
        <Alert tone="warning" live title={t("missingTitle", { count: gaps.length })}>
          <ul className="list-disc space-y-1 pl-5">
            {gaps.map((gap) => (
              <li key={gap.user.id}>
                {gap.sections.length > 0
                  ? t("missingLine", {
                      name: gap.user.display_name,
                      sections: gap.sections.map(nameOf).join(", "),
                    })
                  : gap.user.display_name}
                {gap.hasRole ? null : ` ${t("noRole")}`}
              </li>
            ))}
          </ul>
          {fixable.length > 0 ? (
            <Button
              className="mt-3"
              // Read again after a failure in the middle too: whoever has access is off the list.
              onClick={() => give.mutate(undefined, { onSettled: () => check.mutate(undefined) })}
              loading={give.isPending}
              disabled={give.isPending}
            >
              {t("give", { count: fixable.length })}
            </Button>
          ) : null}
        </Alert>
      ) : null}
    </div>
  );
}
