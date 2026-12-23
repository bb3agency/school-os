"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { Combobox } from "@/components/form/Combobox";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";

export type SubjectKind = "student" | "guardian" | "member" | "staff";
export const SUBJECT_KINDS: readonly SubjectKind[] = ["student", "guardian", "member", "staff"];

export interface PickedStudent {
  id: string;
  label: string;
}

/** GET /staff needs one of these (display names and role keys only). */
const STAFF_LIST = ["tenant.structure.manage", "user.manage"];
/** GET /staff-register needs this (wave F9, FR-STF-046: people without a login too). */
const STAFF_REGISTER = "staff.read";

/**
 * Who the request is about: a student (search combobox, `POST /students/search`: the name goes
 * in a body, never a URL), one of a student's parents or guardians, or a staff member. The
 * chosen id is submitted in a hidden or select field named `student_id`, `guardian_id`,
 * `membership_id` or (a person in the staff register, with or without a login; FR-STF-046)
 * `staff_member_id`.
 */
export function SubjectPicker({
  kind,
  onKindChange,
  error,
  fieldId,
}: {
  kind: SubjectKind;
  onKindChange: (kind: SubjectKind) => void;
  error?: string | undefined;
  fieldId: string;
}) {
  const t = useTranslations("privacy.new.subject");
  const [student, setStudent] = useState<PickedStudent | null>(null);
  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-semibold text-ink">{t("legend")}</legend>
      <SegmentedControl
        legend={t("kindLegend")}
        value={kind}
        onValueChange={(value) => {
          const next = SUBJECT_KINDS.find((item) => item === value);
          if (next) onKindChange(next);
        }}
        options={SUBJECT_KINDS.map((value) => ({ value, label: t(`kinds.${value}`) }))}
        block="phone"
      />
      {kind === "member" ? (
        <StaffSelect fieldId={fieldId} error={error} />
      ) : kind === "staff" ? (
        <StaffRegisterSelect fieldId={fieldId} error={error} />
      ) : (
        <>
          {student ? (
            <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface-muted px-3 py-2">
              <span className="min-w-0 font-semibold break-words text-ink">{student.label}</span>
              {kind === "student" ? (
                <input type="hidden" name="student_id" value={student.id} />
              ) : null}
              <Button variant="ghost" size="sm" onClick={() => setStudent(null)}>
                {t("change")}
              </Button>
            </div>
          ) : (
            <StudentCombobox
              fieldId={fieldId}
              error={kind === "student" ? error : undefined}
              onPick={setStudent}
            />
          )}
          {kind === "guardian" ? (
            student ? (
              <GuardianSelect studentId={student.id} fieldId={fieldId} error={error} />
            ) : error ? (
              <p id={`${fieldId}-error`} className="text-sm font-semibold text-danger">
                {error}
              </p>
            ) : (
              <p className="text-sm text-ink-muted">{t("guardianFirst")}</p>
            )
          ) : null}
        </>
      )}
    </fieldset>
  );
}

function GuardianSelect({
  studentId,
  fieldId,
  error,
}: {
  studentId: string;
  fieldId: string;
  error?: string | undefined;
}) {
  const t = useTranslations("privacy.new.subject");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const guardians = useQuery({
    queryKey: ["staff", "students", studentId, "guardians"],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/guardians", {
          params: { path: { student_id: studentId } },
        }),
      ),
    retry: false,
  });
  if (guardians.isError) return <ApiErrorAlert error={guardians.error} />;
  const options = (guardians.data ?? []).map((guardian) => ({
    value: guardian.id,
    label: guardian.full_name,
  }));
  return (
    <SelectField
      id={fieldId}
      name="guardian_id"
      label={t("guardian")}
      error={error}
      defaultValue=""
      placeholder={guardians.isPending ? tc("loading") : tc("chooseOne")}
      options={options}
    />
  );
}

function StaffSelect({ fieldId, error }: { fieldId: string; error?: string | undefined }) {
  const t = useTranslations("privacy.new.subject");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const allowed = can(STAFF_LIST);
  const staff = useQuery({
    queryKey: ["staff", "staff-list"],
    queryFn: () => unwrap(api.GET("/api/v1/staff", { params: { query: { limit: 200 } } })),
    enabled: allowed,
    retry: false,
  });
  if (!allowed) return <p className="text-sm text-ink-muted">{t("staffNotAllowed")}</p>;
  if (staff.isError) return <ApiErrorAlert error={staff.error} />;
  return (
    <SelectField
      id={fieldId}
      name="membership_id"
      label={t("member")}
      error={error}
      defaultValue=""
      placeholder={staff.isPending ? tc("loading") : tc("chooseOne")}
      options={(staff.data?.data ?? []).map((member) => ({
        value: member.membership_id,
        label: member.display_name,
      }))}
    />
  );
}

function StaffRegisterSelect({ fieldId, error }: { fieldId: string; error?: string | undefined }) {
  const t = useTranslations("privacy.new.subject");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const allowed = can(STAFF_REGISTER);
  const register = useQuery({
    queryKey: ["staff", "staff-register", "privacy-subjects"],
    queryFn: () => unwrap(api.GET("/api/v1/staff-register")),
    enabled: allowed,
    retry: false,
  });
  if (!allowed) return <p className="text-sm text-ink-muted">{t("registerNotAllowed")}</p>;
  if (register.isError) {
    return <p className="text-sm text-ink-muted">{t("registerUnavailable")}</p>;
  }
  return (
    <SelectField
      id={fieldId}
      name="staff_member_id"
      label={t("staffEntry")}
      hint={t("staffEntryHint")}
      error={error}
      defaultValue=""
      placeholder={register.isPending ? tc("loading") : tc("chooseOne")}
      options={(register.data?.items ?? []).map((person) => ({
        value: person.id,
        label: `${person.full_name} · ${person.designation}`,
      }))}
    />
  );
}

/** Find a student; also used by the legal hold dialog (FC-12). */
export function StudentCombobox({
  fieldId,
  error,
  onPick,
}: {
  fieldId: string;
  error?: string | undefined;
  onPick: (student: PickedStudent) => void;
}) {
  const t = useTranslations("privacy.new.subject");
  const api = useBffClient("staff");
  return (
    <Combobox
      id={fieldId}
      label={t("searchLabel")}
      hint={t("searchHint")}
      error={error}
      listLabel={t("matches")}
      loadingText={t("searching")}
      emptyText={t("noMatches")}
      search={async (query) => {
        // Names go in the body, never in a URL (SEC-008).
        const page = await unwrap(
          api.POST("/api/v1/students/search", { body: { query, limit: 8 } }),
        );
        return {
          rows: page.data.map((row) => ({
            value: row.id,
            label: [row.display_name ?? t("noName"), row.admission_no, row.class_section]
              .filter(Boolean)
              .join(" · "),
          })),
          more: Boolean(page.next_cursor),
        };
      }}
      onPick={(option) => onPick({ id: option.value, label: option.label })}
      renderError={(failure) => <ApiErrorAlert error={failure} />}
    />
  );
}
