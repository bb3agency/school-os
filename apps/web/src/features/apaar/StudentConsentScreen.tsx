"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState, type FormEvent } from "react";
import * as z from "@/lib/zod";
import { DateField } from "@/components/form/DateField";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { FileField } from "@/components/form/FileField";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { TextAreaField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { PdfJobButton } from "@/features/exports/PdfJobButton";
import { todayInIndia } from "@/features/change-requests/dates";
import {
  checkEvidence,
  EVIDENCE_ACCEPT,
  StorageUploadError,
} from "@/features/change-requests/upload";
import { useEvidenceUpload } from "@/features/change-requests/use-evidence-upload";
import { useTypedFormWarning } from "@/features/sheets/unsaved";
import { containsFullAadhaar } from "@/features/students/aadhaar";
import { apiFieldErrors } from "@/lib/api-errors";
import { ApiError, newIdempotencyKey, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { typedDateToIso, useDateInput } from "@/lib/date-format";
import { formatDate, formatDateTime } from "@/lib/format";
import { formValues } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import { ConsentStatusPill } from "./parts";
import {
  APAAR_KEYS,
  APAAR_READ,
  APAAR_RECORD,
  FORM_LANGUAGES,
  RELATIONSHIPS,
  isConsentStatus,
  nextStatuses,
  studentFormHref,
  type ConsentEntry,
  type ConsentInput,
  type ConsentStatus,
} from "./types";

const NOTE_MAX = 500;
const EARLIEST = "2023-10-01";

/**
 * Client checks mirroring the API (FR-APC-001); message keys under `apaar.validation`. A decision
 * other than "pending" needs who decided and the date on the form; "given" needs the signed
 * form (checked where the file is chosen). A note that looks like an Aadhaar number is refused.
 */
/** DPDP Rule 10 (FR-DPDP-068): how the office checked the signer (no document number kept). */
export const PARENT_CHECKS = ["guardian_on_record", "identity_document_seen"] as const;
export type ParentCheck = (typeof PARENT_CHECKS)[number];
export function isParentCheck(value: string): value is ParentCheck {
  return (PARENT_CHECKS as readonly string[]).includes(value);
}

export function buildConsentSchema(today = todayInIndia()) {
  return z
    .object({
      status: z.string().refine(isConsentStatus, { error: "chooseStatus" }),
      relationship: z.string().default(""),
      guardian_id: z.string().default(""),
      decided_on: z.string().trim().default(""),
      form_language: z.string().default(""),
      parent_check: z.string().default(""),
      note: z.string().trim().max(NOTE_MAX, { error: "noteTooLong" }).default(""),
    })
    .superRefine((data, context) => {
      if (containsFullAadhaar(data.note)) {
        context.addIssue({ code: "custom", path: ["note"], message: "noAadhaar" });
      }
      if (data.status === "pending") return;
      if (!data.relationship && !data.guardian_id) {
        context.addIssue({ code: "custom", path: ["relationship"], message: "chooseRelationship" });
      }
      // DPDP Rule 10 (FR-DPDP-068): a consent says how the signer was checked.
      if (data.status === "given" && !isParentCheck(data.parent_check)) {
        context.addIssue({ code: "custom", path: ["parent_check"], message: "chooseParentCheck" });
      }
      if (data.parent_check === "guardian_on_record" && !data.guardian_id) {
        context.addIssue({
          code: "custom",
          path: ["guardian_id"],
          message: "chooseGuardianForCheck",
        });
      }
      const iso = data.decided_on ? typedDateToIso(data.decided_on) : null;
      if (!data.decided_on) {
        context.addIssue({ code: "custom", path: ["decided_on"], message: "dateRequired" });
      } else if (!iso) {
        context.addIssue({ code: "custom", path: ["decided_on"], message: "invalidDate" });
      } else if (iso > today) {
        context.addIssue({ code: "custom", path: ["decided_on"], message: "dateInFuture" });
      } else if (iso < EARLIEST) {
        context.addIssue({ code: "custom", path: ["decided_on"], message: "dateTooEarly" });
      }
    });
}

/** The id of a form field (error summary links). */
function fieldId(field: string): string {
  return `consent-${field}`;
}

/** Server field → form field. */
function formField(field: string): string {
  const name = field.split(".").pop() ?? field;
  return name === "evidence_document_id" ? "evidence" : name;
}

/**
 * One student's APAAR consent (US-1901, US-1902): the current state, every recorded decision
 * (history is never overwritten), the printable form, and recording the parent's decision with
 * the signed form uploaded as evidence. "Refused" is a full answer, never "missing".
 */
export function StudentConsentScreen({ studentId }: { studentId: string }) {
  const t = useTranslations("apaar.student");
  const ta = useTranslations("apaar");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const crumbs = [{ label: ta("title"), href: "/apaar" }, { label: t("title") }];

  const consent = useQuery({
    queryKey: APAAR_KEYS.student(studentId),
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/apaar-consent", {
          params: { path: { student_id: studentId } },
        }),
      ),
    retry: false,
  });
  const student = useQuery({
    queryKey: ["staff", "students", studentId],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}", { params: { path: { student_id: studentId } } }),
      ),
    staleTime: 60_000,
    retry: false,
  });

  if (consent.isPending) return <LoadingState label={tc("loading")} />;
  if (!consent.data) {
    return (
      <div className="space-y-5">
        <PageHeader breadcrumb={crumbs} title={t("title")} />
        <ApiErrorAlert error={consent.error} />
      </div>
    );
  }
  const data = consent.data;
  const name = student.data?.canonical.full_name?.value ?? null;
  const subtitle = [name, student.data?.admission_no, student.data?.enrollment?.label]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="space-y-5">
      <PageHeader breadcrumb={crumbs} title={t("title")} description={subtitle || undefined} />
      <div className="grid gap-4 md:grid-cols-2 md:items-start">
        <Card title={t("currentTitle")}>
          <div className="flex flex-wrap items-center gap-3">
            <ConsentStatusPill status={data.status} />
            {data.current?.decided_on ? (
              <span className="text-sm">
                {t("decidedOn", { date: formatDate(data.current.decided_on) ?? "" })}
              </span>
            ) : null}
          </div>
          {data.status === "refused" || data.status === "withdrawn" ? (
            <p className="mt-3 text-sm">{t("refusedNote")}</p>
          ) : null}
          {can([APAAR_READ, APAAR_RECORD]) ? (
            <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2" data-print="hide">
              <a
                href={studentFormHref(studentId)}
                target="_blank"
                rel="noopener"
                className="font-semibold text-primary underline-offset-4 hover:underline"
              >
                {t("printForm")}
              </a>
              {FORM_LANGUAGES.map((language) => (
                <a
                  key={language}
                  href={studentFormHref(studentId, language)}
                  target="_blank"
                  rel="noopener"
                  lang={language}
                  className="text-primary underline-offset-4 hover:underline"
                >
                  {t(`printIn.${language}`)}
                </a>
              ))}
              <PdfJobButton
                label={t("pdfForm")}
                request={{ kind: "apaar_consent_forms", body: { student_id: studentId } }}
              />
            </div>
          ) : null}
        </Card>

        {can(APAAR_RECORD) ? (
          <RecordDecision studentId={studentId} current={data.status} version={data.version} />
        ) : null}
      </div>

      <History entries={data.history} />
    </div>
  );
}

function History({ entries }: { entries: readonly ConsentEntry[] }) {
  const t = useTranslations("apaar.student");
  const ta = useTranslations("apaar");
  const columns: ColumnV2<ConsentEntry>[] = [
    {
      key: "recorded",
      stack: "field",
      header: t("colRecorded"),
      cell: (row) => (
        <span className="num text-xs whitespace-nowrap text-ink-muted">
          {formatDateTime(row.recorded_at)}
        </span>
      ),
    },
    {
      key: "status",
      stack: "title",
      header: t("colDecision"),
      cell: (row) => <ConsentStatusPill status={row.status} />,
    },
    {
      key: "who",
      header: t("colWho"),
      cell: (row) =>
        row.relationship ? ta(`relationships.${row.relationship}`) : <Value>{null}</Value>,
    },
    {
      key: "date",
      header: t("colDate"),
      cell: (row) => (
        <span className="num">
          <Value>{row.decided_on ? formatDate(row.decided_on) : null}</Value>
        </span>
      ),
    },
    {
      key: "form",
      header: t("colForm"),
      cell: (row) => (row.evidence_document_id ? ta("formOnFile") : ta("noForm")),
    },
    {
      key: "by",
      header: t("colRecordedBy"),
      cell: (row) => <Value>{row.recorded_by_name}</Value>,
    },
    {
      key: "note",
      stack: "wide",
      header: t("colNote"),
      cell: (row) => <Value>{row.note}</Value>,
    },
  ];
  return (
    <section aria-labelledby="consent-history" className="space-y-3">
      <DataTableV2
        toolbar={
          <h2 id="consent-history" className="text-lg font-semibold text-ink">
            {t("historyTitle")}
          </h2>
        }
        id="apaar-history"
        stacked
        caption={t("historyTitle")}
        captionHidden
        columns={columns}
        state={{ status: "ready", data: [...entries] }}
        rowKey={(row) => row.id}
        emptyTitle={t("historyEmptyTitle")}
        emptyBody={t("historyEmptyBody")}
      />
    </section>
  );
}

type Step = "idle" | "presign" | "send" | "register" | "submit";

function RecordDecision({
  studentId,
  current,
  version,
}: {
  studentId: string;
  current: ConsentStatus;
  version: number;
}) {
  const t = useTranslations("apaar.record");
  const ta = useTranslations("apaar");
  const tv = useTranslations("apaar.validation");
  const tf = useTranslations("errors.field");
  const tc = useTranslations("common");
  const dates = useDateInput();
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const options = nextStatuses(current);
  const [chosen, setStatus] = useState<ConsentStatus | null>(null);
  // After a saved decision the answers that may follow are others (withdrawn: given or refused).
  const status: ConsentStatus =
    chosen && options.includes(chosen) ? chosen : (options[0] ?? "given");
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [error, setError] = useState<unknown>(undefined);
  const [step, setStep] = useState<Step>("idle");
  const [attempt, setAttempt] = useState(0);
  const [done, setDone] = useState(false);
  // Checked before the request starts: a second Enter or click in the same frame does not see
  // `pending` yet (XP-05).
  const inFlight = useRef(false);
  const submitKey = useRef(newIdempotencyKey());
  const { upload, forget } = useEvidenceUpload(api);
  const tr = useTranslations("entryRecovery");
  // FR-DDA-513: the parent's answer is copied from the signed form and sent by one button.
  const typed = useTypedFormWarning(tr("leaveWarning"));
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

  function clientMessage(key: string): string {
    return translateOr(tv, key, "invalid", dates.hint("2026-07-15"));
  }

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current) return;
    const form = event.currentTarget;
    const raw = formValues(form);
    const file =
      (form.elements.namedItem("evidence") as HTMLInputElement | null)?.files?.[0] ?? null;
    const parsed = buildConsentSchema().safeParse({ ...raw, status });
    const next: Record<string, string> = {};
    if (!parsed.success) {
      for (const issue of parsed.error.issues) {
        const field = issue.path.map(String).join(".") || "form";
        if (!(field in next)) next[field] = clientMessage(issue.message);
      }
    }
    // PRV-021: consent is recorded only with the signed form.
    if (status === "given" || file) {
      const problem = checkEvidence(file);
      if (problem)
        next.evidence = clientMessage(status === "given" && !file ? "formRequired" : problem);
    }
    setErrors(next);
    setError(undefined);
    setDone(false);
    if (!parsed.success || Object.keys(next).length > 0) {
      // The error summary takes focus and links to each field (docs/17 §4.4).
      setAttempt((value) => value + 1);
      return;
    }
    const data = parsed.data;
    inFlight.current = true;
    try {
      let documentId: string | null = null;
      if (file) {
        documentId = await upload(file, t("formTitle"), setStep);
      }
      setStep("submit");
      const relationship = RELATIONSHIPS.find((value) => value === data.relationship) ?? null;
      const language = FORM_LANGUAGES.find((value) => value === data.form_language) ?? null;
      const body: ConsentInput = {
        status,
        relationship: status === "pending" ? null : relationship,
        guardian_id: status !== "pending" && data.guardian_id ? data.guardian_id : null,
        decided_on:
          status !== "pending" && data.decided_on
            ? (typedDateToIso(data.decided_on) ?? data.decided_on)
            : null,
        form_language: status === "pending" ? null : language,
        parent_check:
          status === "given" && isParentCheck(data.parent_check) ? data.parent_check : null,
        evidence_document_id: documentId,
        note: data.note ? data.note : null,
      };
      await unwrap(
        api.POST("/api/v1/students/{student_id}/apaar-consent", {
          params: { path: { student_id: studentId } },
          headers: { "Idempotency-Key": submitKey.current, "If-Match": `W/"${version}"` },
          body,
        }),
      );
      submitKey.current = newIdempotencyKey();
      form.reset();
      typed.sent();
      setDone(true);
      // The student's Consents tab shows the APAAR answer too.
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: APAAR_KEYS.all }),
        queryClient.invalidateQueries({ queryKey: ["staff", "consents"] }),
      ]);
    } catch (failure) {
      if (failure instanceof StorageUploadError) {
        setErrors({ evidence: clientMessage("uploadFailed") });
        return;
      }
      const mapped: Record<string, string> = {};
      let unmapped = true;
      for (const { field, key } of apiFieldErrors(failure)) {
        const target = formField(field);
        if (form.elements.namedItem(target)) {
          unmapped = false;
          if (!(target in mapped)) mapped[target] = translateOr(tf, key, "invalid");
        }
      }
      setErrors(mapped);
      if (Object.keys(mapped).length > 0) setAttempt((value) => value + 1);
      if (failure instanceof ApiError && failure.status < 500) {
        submitKey.current = newIdempotencyKey();
        if (mapped.evidence) forget();
      }
      if (unmapped) setError(failure);
    } finally {
      inFlight.current = false;
      setStep("idle");
    }
  }

  const busy = step !== "idle";
  const guardianOptions = (guardians.data ?? []).map((guardian) => ({
    value: guardian.id,
    label: `${guardian.full_name} · ${ta(`relationships.${guardian.relationship === "father" || guardian.relationship === "mother" ? guardian.relationship : "guardian"}`)}`,
  }));

  return (
    <Card title={t("title")} description={t("description")}>
      {done ? (
        <Alert tone="success" live title={t("savedTitle")}>
          {t("savedBody")}
        </Alert>
      ) : null}
      <form
        noValidate
        onSubmit={(event) => void onSubmit(event)}
        onChange={typed.onChange}
        className="space-y-5"
      >
        <ErrorSummary
          attempt={attempt}
          errors={Object.entries(errors).map(([field, message]) => ({
            fieldId: fieldId(field),
            message,
          }))}
        />
        <SegmentedControl
          legend={t("decision")}
          legendVisible
          value={status}
          onValueChange={(value) => {
            if (isConsentStatus(value)) setStatus(value);
          }}
          options={options.map((value) => ({ value, label: t(`decisions.${value}`) }))}
        />
        {status === "refused" ? <Alert tone="info">{t("refuseNote")}</Alert> : null}
        {status !== "pending" ? (
          <div className="grid gap-4 xl:grid-cols-2">
            {guardianOptions.length > 0 ? (
              <SelectField
                id={fieldId("guardian_id")}
                name="guardian_id"
                label={t("guardian")}
                hint={t("guardianHint")}
                error={errors.guardian_id}
                defaultValue=""
                placeholder={t("guardianNone")}
                options={guardianOptions}
              />
            ) : null}
            <SelectField
              id={fieldId("relationship")}
              name="relationship"
              label={t("relationship")}
              error={errors.relationship}
              defaultValue=""
              placeholder={tc("chooseOne")}
              options={RELATIONSHIPS.map((value) => ({
                value,
                label: ta(`relationships.${value}`),
              }))}
            />
            <DateField
              id={fieldId("decided_on")}
              name="decided_on"
              label={t("decidedOn")}
              error={errors.decided_on}
            />
            {status === "given" ? (
              <SelectField
                id={fieldId("parent_check")}
                name="parent_check"
                label={ta("parentCheck.label")}
                hint={ta("parentCheck.hint")}
                error={errors.parent_check}
                defaultValue=""
                placeholder={tc("chooseOne")}
                options={PARENT_CHECKS.map((value) => ({
                  value,
                  label: ta(`parentCheck.options.${value}`),
                }))}
              />
            ) : null}
            <SelectField
              id={fieldId("form_language")}
              name="form_language"
              label={t("formLanguage")}
              defaultValue=""
              placeholder={tc("chooseOne")}
              options={FORM_LANGUAGES.map((value) => ({
                value,
                label: ta(`settings.languages.${value}`),
              }))}
            />
          </div>
        ) : null}
        {status !== "pending" ? (
          <FileField
            check={(files) => {
              const problem = checkEvidence(files[0]);
              return problem ? clientMessage(problem) : null;
            }}
            id={fieldId("evidence")}
            label={status === "given" ? t("signedForm") : t("signedFormOptional")}
            hint={t("signedFormHint")}
            error={errors.evidence}
            name="evidence"
            accept={EVIDENCE_ACCEPT}
          />
        ) : null}
        <TextAreaField
          id={fieldId("note")}
          name="note"
          label={t("note")}
          hint={t("noteHint")}
          error={errors.note}
          maxLength={NOTE_MAX}
          rows={3}
        />
        <div role="status" aria-live="polite" className="text-sm">
          {busy ? t(`step.${step}`) : null}
        </div>
        <ApiErrorAlert error={error} namespace="apaar" />
        <div className="flex justify-end">
          <Button type="submit" disabled={busy} aria-disabled={busy || undefined}>
            {busy ? tc("working") : t("submit")}
          </Button>
        </div>
      </form>
    </Card>
  );
}
