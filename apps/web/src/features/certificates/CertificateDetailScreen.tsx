"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useRef } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { Menu } from "@/components/ui/Menu";
import { PageHeader } from "@/components/ui/PageHeader";
import { Timeline, type TimelineItem } from "@/components/ui/Timeline";
import { Value } from "@/components/ui/Value";
import { runPollDelay } from "@/lib/poll-delay";
import { Link, useRouter } from "@/i18n/navigation";
import { pollHeaders } from "@/lib/bff/poll";
import { unwrap, useApiMutation, useApiQuery, useBffClient } from "@/lib/bff/query";
import { RetryFailed } from "@/lib/bff/retry-failed";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import {
  CertificateStatusBadge,
  DownloadPdfButton,
  inputText,
  PrintViewLink,
  useInputLabel,
  useCertificateTitle,
  useCertificateTypes,
} from "./parts";
import { PrintCard } from "./PrintCard";
import {
  CERT_ISSUE,
  CERT_KEYS,
  certificateWrites,
  ifMatch,
  REASON_MAX,
  REASON_MIN,
  type Certificate,
  type CertificateContent,
  type ContentLine,
} from "./types";
import { VerificationCard } from "./VerificationCard";

/**
 * Pause before reading an issued certificate again while its PDF is made (2 s, 3 s, 4.5 s … at
 * most 15 s; XO-03). Tests shorten it.
 */
let pdfPollDelay: (attempt: number) => number = runPollDelay;
export function setCertificatePollDelayForTesting(delay: ((attempt: number) => number) | null) {
  pdfPollDelay = delay ?? runPollDelay;
}

const reasonText = (z: Zod) =>
  z
    .string()
    .trim()
    .min(1, { error: "required" })
    .min(REASON_MIN, { error: "reasonTooShort" })
    .max(REASON_MAX, { error: "tooLong" });
const reasonSchema = (z: Zod) => z.object({ reason: reasonText(z) });
const approveSchema = (z: Zod) =>
  z.object({
    note: z
      .string()
      .trim()
      .max(REASON_MAX, { error: "tooLong" })
      .transform((value) => (value === "" ? null : value)),
  });

function ReasonField({
  label,
  hint,
  error,
}: {
  label: string;
  hint: string;
  error: string | undefined;
}) {
  return (
    <TextAreaField
      name="reason"
      label={label}
      hint={hint}
      error={error}
      maxLength={REASON_MAX}
      rows={3}
    />
  );
}

/** Approve / reject (checkers, step-up) and withdraw (the requester) of a pending request. */
function Decisions({ certificate }: { certificate: Certificate }) {
  const t = useTranslations("certificates.detail");
  const api = useBffClient("staff");
  const path = { certificate_id: certificate.id };
  const headers = { "If-Match": ifMatch(certificate.version) };
  // Approving a TC ends the student's enrolments (FR-CERT-006): their pages refresh too.
  const invalidate = certificateWrites(certificate.certificate_type === "transfer");
  return (
    <div className="flex flex-wrap gap-2">
      {certificate.can_approve ? (
        <>
          <ActionDialog
            triggerLabel={t("approve")}
            triggerVariant="primary"
            title={t("approveTitle")}
            description={t("approveBody")}
            confirmLabel={t("approve")}
            stepUp
            consequence={
              certificate.certificate_type === "transfer"
                ? t("approveConsequenceTc")
                : t("approveConsequence")
            }
            schema={approveSchema}
            invalidate={invalidate}
            errorNamespace="certificates"
            submit={(input) =>
              unwrap(
                api.POST("/api/v1/certificates/{certificate_id}/approve", {
                  params: { path },
                  headers,
                  body: { note: input.note, draft_sha256: certificate.draft_sha256 ?? "" },
                }),
              )
            }
          >
            {(errors) => (
              <TextAreaField
                name="note"
                label={t("approveNote")}
                hint={t("approveNoteHint")}
                error={errors.note}
                maxLength={REASON_MAX}
                rows={3}
              />
            )}
          </ActionDialog>
          <ActionDialog
            triggerLabel={t("reject")}
            triggerVariant="danger"
            title={t("rejectTitle")}
            description={t("rejectBody")}
            confirmLabel={t("reject")}
            confirmVariant="danger"
            stepUp
            consequence={t("rejectConsequence")}
            schema={reasonSchema}
            invalidate={invalidate}
            errorNamespace="certificates"
            submit={(input) =>
              unwrap(
                api.POST("/api/v1/certificates/{certificate_id}/reject", {
                  params: { path },
                  headers,
                  body: input,
                }),
              )
            }
          >
            {(errors) => (
              <ReasonField label={t("rejectReason")} hint={t("reasonHint")} error={errors.reason} />
            )}
          </ActionDialog>
        </>
      ) : null}
      {certificate.can_withdraw ? (
        <ActionDialog
          triggerLabel={t("withdraw")}
          triggerVariant="secondary"
          title={t("withdrawTitle")}
          description={t("withdrawBody")}
          confirmLabel={t("withdraw")}
          confirmVariant="danger"
          consequence={t("withdrawConsequence")}
          schema={(z) => z.object({})}
          invalidate={invalidate}
          errorNamespace="certificates"
          submit={() =>
            unwrap(
              api.POST("/api/v1/certificates/{certificate_id}/withdraw", {
                params: { path },
                headers,
              }),
            )
          }
        />
      ) : null}
    </div>
  );
}

/** Duplicate (reason) and cancel (step-up, reason) of an issued certificate. */
function IssuedActions({ certificate }: { certificate: Certificate }) {
  const t = useTranslations("certificates.detail");
  const api = useBffClient("staff");
  const router = useRouter();
  const path = { certificate_id: certificate.id };
  const invalidate = [CERT_KEYS.all] as const;
  return (
    <div className="flex flex-wrap gap-2">
      {certificate.can_duplicate ? (
        <ActionDialog
          triggerLabel={t("duplicate")}
          triggerVariant="secondary"
          title={t("duplicateTitle")}
          description={
            certificate.requires_approval ? t("duplicateBodyApproval") : t("duplicateBody")
          }
          confirmLabel={t("duplicate")}
          schema={reasonSchema}
          invalidate={invalidate}
          errorNamespace="certificates"
          submit={(input, key) =>
            unwrap(
              api.POST("/api/v1/certificates/{certificate_id}/duplicates", {
                params: { path },
                headers: { "Idempotency-Key": key },
                body: input,
              }),
            )
          }
          onSuccess={(created) => router.push(`/certificates/${created.id}`)}
        >
          {(errors) => (
            <ReasonField
              label={t("duplicateReason")}
              hint={t("reasonHint")}
              error={errors.reason}
            />
          )}
        </ActionDialog>
      ) : null}
      {certificate.can_cancel ? (
        <ActionDialog
          triggerLabel={t("cancel")}
          triggerVariant="danger"
          title={t("cancelTitle")}
          description={
            certificate.certificate_type === "transfer" ? t("cancelBodyTc") : t("cancelBody")
          }
          confirmLabel={t("cancel")}
          confirmVariant="danger"
          stepUp
          schema={reasonSchema}
          invalidate={invalidate}
          errorNamespace="certificates"
          submit={(input) =>
            unwrap(
              api.POST("/api/v1/certificates/{certificate_id}/cancel", {
                params: { path },
                headers: { "If-Match": ifMatch(certificate.version) },
                body: input,
              }),
            )
          }
        >
          {(errors) => (
            <ReasonField label={t("cancelReason")} hint={t("reasonHint")} error={errors.reason} />
          )}
        </ActionDialog>
      ) : null}
    </div>
  );
}

/** Class by class on a study certificate (FR-FIT-022). */
function StudyYearLines({ content }: { content: CertificateContent }) {
  const t = useTranslations("certificates.issue.study");
  const years = content.study_years ?? [];
  if (years.length === 0) return null;
  return (
    <dl className="divide-y divide-border">
      {years.map((year) => (
        <div
          key={year.academic_year_label}
          className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4"
        >
          <dt className="text-sm text-ink-muted">
            {t("classIn", { year: year.academic_year_label })}
          </dt>
          <dd>
            <Value>{year.class_label}</Value>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Printed({ content, locale }: { content: CertificateContent; locale: string }) {
  return (
    <>
      <Lines lines={content.fields} locale={locale} />
      <Lines lines={content.details} locale={locale} />
      <StudyYearLines content={content} />
      <Lines lines={content.blanks} locale={locale} />
    </>
  );
}

function Lines({ lines, locale }: { lines: readonly ContentLine[]; locale: string }) {
  const shown = lines.filter((line) => line.label_en !== "");
  return (
    <dl className="divide-y divide-border">
      {shown.map((line) => (
        <div key={line.key} className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4">
          <dt className="text-sm text-ink-muted">
            {locale === "te" && line.label_te ? line.label_te : line.label_en}
          </dt>
          <dd className="break-words text-ink">
            <Value>{line.value}</Value>
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * One certificate (US-1101..US-1107): what it prints (frozen once issued), where it is in the
 * workflow, and what the viewer may do: approve or reject (not the requester; step-up),
 * withdraw, print, download the PDF, issue a duplicate or cancel (step-up).
 */
export function CertificateDetailScreen({ certificateId }: { certificateId: string }) {
  const t = useTranslations("certificates");
  const td = useTranslations("certificates.detail");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const locale = useLocale();
  const api = useBffClient("staff");
  const me = useStaffMe();
  const canIssue = useStaffCan()(CERT_ISSUE);
  const types = useCertificateTypes();
  const inputLabel = useInputLabel();
  const title = useCertificateTitle();
  // The PDF is made in the background after issue (or "Make the PDF again"): read the
  // certificate again until it is ready or failed, so the download opens without a reload.
  const pdfPolls = useRef(0);
  const query = useApiQuery(
    CERT_KEYS.one(certificateId),
    (context) =>
      unwrap(
        api.GET("/api/v1/certificates/{certificate_id}", {
          // The PDF polls are passive (XB-07).
          headers: pollHeaders(context),
          params: { path: { certificate_id: certificateId } },
        }),
      ),
    {
      refetchInterval: (current) => {
        if (current?.pdf_status !== "queued") {
          pdfPolls.current = 0;
          return false;
        }
        pdfPolls.current += 1;
        return pdfPollDelay(pdfPolls.current - 1);
      },
    },
  );
  const retry = useApiMutation(
    () =>
      unwrap(
        api.POST("/api/v1/certificates/{certificate_id}/render", {
          params: { path: { certificate_id: certificateId } },
        }),
      ),
    { invalidate: [CERT_KEYS.all] },
  );
  const crumbs = (last: string) => [{ label: t("title"), href: "/certificates" }, { label: last }];

  if (query.status === "loading") return <LoadingState label={tc("loading")} />;
  if (query.status !== "ready") {
    return (
      <div className="space-y-5">
        <PageHeader breadcrumb={crumbs(t("nav"))} title={t("nav")} />
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          <p>
            {query.status === "error" && query.reason
              ? te(`load.${query.reason}`)
              : tc("loadErrorBody")}
          </p>
          {query.status === "error" && !query.reason ? <RetryFailed /> : null}
        </Alert>
      </div>
    );
  }
  const data = query.data;
  const catalog = types.status === "ready" ? types.data : null;
  const mine = me?.membership_id === data.requested_by;
  const name = title(data);
  const issued = data.status === "issued" || data.status === "cancelled";

  const steps: TimelineItem[] = [
    {
      id: "asked",
      title: data.requires_approval ? td("prepared") : td("requested"),
      time: <Value>{formatDateTime(data.requested_at)}</Value>,
      body: mine ? td("byYou") : td("bySomeoneElse"),
      status: "done",
    },
  ];
  if (data.status === "pending") {
    steps.push({ id: "waiting", title: td("waitingApproval"), status: "current" });
  }
  if (data.status === "rejected" || data.status === "withdrawn") {
    steps.push({
      id: "closed",
      title: t(`status.${data.status}`),
      ...(data.decided_at ? { time: <Value>{formatDateTime(data.decided_at)}</Value> } : {}),
      body: data.decision_note ? (
        <p className="whitespace-pre-line">{data.decision_note}</p>
      ) : undefined,
      status: "done",
    });
  }
  if (issued && data.issued_at) {
    steps.push({
      id: "issued",
      title: data.requires_approval ? td("approvedIssued") : td("issued"),
      time: <Value>{formatDateTime(data.issued_at)}</Value>,
      body: data.decision_note ? (
        <p className="whitespace-pre-line">{data.decision_note}</p>
      ) : undefined,
      status: "done",
    });
  }
  if (data.status === "cancelled") {
    steps.push({
      id: "cancelled",
      title: t("status.cancelled"),
      ...(data.cancelled_at ? { time: <Value>{formatDateTime(data.cancelled_at)}</Value> } : {}),
      body: <p className="whitespace-pre-line">{data.cancel_reason}</p>,
      status: "done",
    });
  }

  const inputs = Object.entries(data.inputs);
  // The print view is the page's main action once there is something to print; a pending
  // request's main action is the decision (the draft print view stays on the Print card).
  const printable = data.status !== "rejected" && data.status !== "withdrawn";
  const printInHeader = printable && data.status !== "pending";
  const more = (
    <Menu
      label={t("more")}
      variant="button"
      align="end"
      trigger={t("more")}
      entries={[
        {
          kind: "link",
          id: "student",
          label: td("openStudent"),
          href: `/students/${data.student_id}`,
          icon: "users",
        },
        // The same family often needs it again for another office: one step back to the form.
        ...(canIssue
          ? [
              {
                kind: "link" as const,
                id: "another",
                label: td("issueAnother"),
                href: `/students/${data.student_id}/certificates/new${
                  data.certificate_type === "transfer" ? "" : `?type=${data.certificate_type}`
                }`,
                icon: "plus" as const,
              },
            ]
          : []),
        {
          kind: "link",
          id: "all-for-student",
          label: td("allForStudent"),
          href: `/certificates?student_id=${data.student_id}`,
          icon: "file",
        },
        {
          kind: "link",
          id: "list",
          label: td("backToList"),
          href: "/certificates",
          icon: "chevronLeft",
        },
      ]}
    />
  );

  return (
    <div className="space-y-5">
      <PageHeader
        sticky
        breadcrumb={crumbs(name)}
        title={name}
        description={
          <span className="mt-1 flex flex-wrap items-center gap-2">
            <Value>{data.student_name}</Value>
            {data.admission_no ? (
              <Pill variant="tag">
                <span className="font-mono">
                  {td("admissionNo", { number: data.admission_no })}
                </span>
              </Pill>
            ) : null}
          </span>
        }
        badge={<CertificateStatusBadge status={data.status} size="md" />}
        actions={
          <>
            {more}
            {data.status === "pending" ? <Decisions certificate={data} /> : null}
            {printInHeader ? <PrintViewLink certificateId={data.id} variant="primary" /> : null}
          </>
        }
      />

      {data.status === "pending" && data.can_approve ? (
        <Alert tone="info" title={td("waitingForYouTitle")}>
          {td("waitingForYouBody")}
        </Alert>
      ) : null}
      {data.status === "pending" && mine ? (
        <Alert tone="info" title={td("ownRequestTitle")}>
          {td("ownRequestBody")}
        </Alert>
      ) : null}
      {data.original_certificate_id ? (
        <Alert tone="info" title={td("duplicateOfTitle", { copy: data.duplicate_no ?? "—" })}>
          <span className="space-y-1">
            <span className="block whitespace-pre-line">{data.duplicate_reason}</span>
            <Link
              href={`/certificates/${data.original_certificate_id}`}
              className="text-primary underline"
            >
              {td("openOriginal")}
            </Link>
          </span>
        </Alert>
      ) : null}
      {data.status === "cancelled" ? (
        <Alert tone="warning" title={td("cancelledTitle")}>
          {data.certificate_type === "transfer" ? td("cancelledBodyTc") : td("cancelledBody")}
        </Alert>
      ) : null}

      <div className="grid items-start gap-4 xl:grid-cols-[3fr_2fr]">
        <div className="min-w-0 space-y-4">
          {data.content ? (
            <Card title={td("printedTitle")} description={td("printedBody")}>
              <Printed content={data.content} locale={locale} />
            </Card>
          ) : data.draft ? (
            // FR-FIT-026: the person who approves reads every line here, also on a phone.
            <Card title={td("draftTitle")} description={td("requestedBody")}>
              <Printed content={data.draft} locale={locale} />
            </Card>
          ) : (
            <Card title={td("requestedTitle")} description={td("requestedBody")}>
              {inputs.length === 0 ? (
                <p className="text-sm text-ink-muted">{td("noInputs")}</p>
              ) : (
                <dl className="divide-y divide-border">
                  {inputs.map(([key, value]) => {
                    const input = catalog
                      ?.find((type) => type.key === data.certificate_type)
                      ?.inputs.find((one) => one.key === key);
                    return (
                      <div key={key} className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4">
                        <dt className="text-sm text-ink-muted">
                          {input ? inputLabel(input) : key}
                        </dt>
                        <dd className="break-words text-ink">
                          {inputText(catalog, data, key, value, locale)}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              )}
            </Card>
          )}
        </div>
        <div className="min-w-0 space-y-4">
          <Card title={td("timelineTitle")}>
            <Timeline label={td("timelineLabel")} items={steps} />
          </Card>
          {printable ? (
            <PrintCard
              certificate={data}
              title={td("printTitle")}
              description={issued ? td("printBody") : td("draftBody")}
            >
              {issued ? <DownloadPdfButton certificate={data} variant="secondary" /> : null}
              {/* FR-CERT-046: no new PDF of a cancelled certificate (API 409), and only for
                  who may issue (POST .../render needs certificate.issue). */}
              {canIssue && data.status === "issued" && data.pdf_status === "failed" ? (
                <div className="mt-4">
                  <Button
                    variant="secondary"
                    size="sm"
                    onClick={() => retry.mutate(undefined)}
                    disabled={retry.isPending}
                  >
                    {retry.isPending ? tc("working") : td("retryPdf")}
                  </Button>
                  {retry.isError ? (
                    <div className="mt-3">
                      <ApiErrorAlert error={retry.error} namespace="certificates" />
                    </div>
                  ) : null}
                </div>
              ) : null}
            </PrintCard>
          ) : null}
          {/* R2-1A (ADR-0045; US-2002, US-2004): the code, its checks, add and withdraw. */}
          {issued ? <VerificationCard certificateId={data.id} /> : null}
          {data.status === "issued" && (data.can_duplicate || data.can_cancel) ? (
            <Card title={td("issuedActionsTitle")} description={td("issuedActionsBody")}>
              <IssuedActions certificate={data} />
            </Card>
          ) : null}
        </div>
      </div>
    </div>
  );
}
