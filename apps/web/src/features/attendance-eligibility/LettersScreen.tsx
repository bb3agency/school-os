"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { Link, useRouter } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatCount, formatDate } from "@/lib/format";
import * as z from "@/lib/zod";
import {
  ELIGIBILITY_KEYS,
  LETTER_DELIVERIES,
  LETTER_KEYS,
  MESSAGE_SEND,
  batchPrintHref,
  issueLetters,
  kindsFor,
  letterPrintHref,
  lettersApi,
  percentText,
  previewLetterMessages,
  sendLetterMessages,
  type AttendanceLetter,
  type EligibilityStudent,
  type LetterKind,
  type LetterMessagesPreview,
} from "./data";
import { issueFormSchema } from "./schemas";

const linkClass = "font-semibold text-primary underline-offset-4 hover:underline";
const printClass =
  "inline-flex items-center gap-2 rounded-md border border-border bg-surface px-3 py-2 text-sm font-semibold text-ink hover:bg-surface-muted print:hidden";

const BLOCKED = [
  "messaging_not_connected",
  "messaging_paused",
  "template_not_approved",
  "template_paused",
  "messaging_currency_not_inr",
] as const;
const REASONS = [
  "no_guardian",
  "no_optin",
  "opted_out",
  "optin_for_other_number",
  "no_mobile_number",
  "already_sent",
] as const;

function blockedKey(code: string): (typeof BLOCKED)[number] | "other" {
  return (BLOCKED as readonly string[]).includes(code)
    ? (code as (typeof BLOCKED)[number])
    : "other";
}

function reasonKey(code: string): (typeof REASONS)[number] | "other" {
  return (REASONS as readonly string[]).includes(code)
    ? (code as (typeof REASONS)[number])
    : "other";
}

/**
 * Issue one letter per chosen student (FR-ATT-061..FR-ATT-063): the kinds offered are those that
 * fit every chosen student's status; the register keeps today's figures. Then the issue opens on
 * the letters page to print it (and, for WhatsApp, to send the message).
 */
export function IssueLettersDialog({
  sectionId,
  sectionLabel,
  students,
  onClose,
}: {
  sectionId: string;
  sectionLabel: string;
  students: readonly EligibilityStudent[];
  onClose: () => void;
}) {
  const t = useTranslations("attendanceEligibility.letters");
  const api = useBffClient("staff");
  const router = useRouter();
  const fitting = students
    .map((s) => kindsFor(s.status))
    .reduce<LetterKind[]>(
      (acc, kinds) => acc.filter((k) => kinds.includes(k)),
      ["watch", "below_threshold", "final_notice"],
    );
  const ids = students.map((s) => s.student.student_id);
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("issue.title")}
      description={t("issue.description", { count: students.length, section: sectionLabel })}
      confirmLabel={t("issue.confirm", { count: students.length })}
      confirmDisabled={fitting.length === 0}
      consequence={t("issue.consequence")}
      schema={issueFormSchema}
      invalidate={[LETTER_KEYS.all, ELIGIBILITY_KEYS.all]}
      errorNamespace="attendanceEligibility"
      errorSummary
      submit={(data, key) => issueLetters(api, sectionId, ids, data, key)}
      onSuccess={(batch) => {
        onClose();
        router.push(`/attendance-eligibility/letters?batch=${batch.batch_id}`);
      }}
    >
      {(errors) =>
        fitting.length === 0 ? (
          <Alert tone="warning" title={t("issue.noKindTitle")}>
            {t("issue.noKindBody")}
          </Alert>
        ) : (
          <div className="space-y-4">
            <SelectField
              label={t("issue.kind")}
              hint={t("issue.kindHint")}
              name="kind"
              defaultValue={fitting[0]}
              options={fitting.map((k) => ({ value: k, label: t(`kind.${k}`) }))}
              error={errors.kind}
              required
            />
            <SelectField
              label={t("issue.delivery")}
              hint={t("issue.deliveryHint")}
              name="delivery"
              defaultValue="handed"
              options={LETTER_DELIVERIES.map((d) => ({ value: d, label: t(`delivery.${d}`) }))}
              error={errors.delivery}
              required
            />
          </div>
        )
      }
    </ActionDialog>
  );
}

/** Preview, then send the optional WhatsApp message of an issue (FR-ATT-071..FR-ATT-075). */
function MessagesDialog({ batchId, onClose }: { batchId: string; onClose: () => void }) {
  const t = useTranslations("attendanceEligibility.letters.messages");
  const api = useBffClient("staff");
  const preview = useQuery({
    queryKey: [...LETTER_KEYS.messages(batchId), "preview"],
    queryFn: () => previewLetterMessages(api, batchId),
    gcTime: 0,
    retry: false,
  });
  const data: LetterMessagesPreview | undefined = preview.data;
  const blocked = data?.blocked_reason ?? null;
  const skipped = { ...(data?.skipped_students ?? {}), ...(data?.skipped_guardians ?? {}) };
  return (
    <ActionDialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title={t("title")}
      description={t("description")}
      confirmLabel={t("confirm", { count: data?.recipients ?? 0 })}
      confirmDisabled={!data || blocked !== null || data.recipients === 0}
      consequence={t("consequence")}
      schema={z.object({})}
      invalidate={[LETTER_KEYS.messages(batchId)]}
      errorNamespace="attendanceEligibility"
      submit={(_, key) => {
        if (!data) throw new Error("preview missing");
        return sendLetterMessages(api, batchId, data, key);
      }}
      onSuccess={onClose}
    >
      {() => {
        if (preview.isPending) return <LoadingState label={t("counting")} />;
        if (preview.isError || !data)
          return <ApiErrorAlert error={preview.error} namespace="attendanceEligibility" />;
        return (
          <div className="space-y-3 text-sm">
            {blocked ? (
              <Alert tone="warning" title={t("blockedTitle")}>
                {t(`blocked.${blockedKey(blocked)}`)}
              </Alert>
            ) : null}
            <p>{t("summary", { recipients: data.recipients, students: data.students })}</p>
            {data.other_letters > 0 ? (
              <p className="text-ink-muted">{t("otherLetters", { count: data.other_letters })}</p>
            ) : null}
            {Object.keys(skipped).length > 0 ? (
              <div>
                <p className="font-semibold">{t("leftOut")}</p>
                <ul className="list-disc pl-5">
                  {Object.entries(skipped).map(([reason, count]) => (
                    <li key={reason}>{t(`reasons.${reasonKey(reason)}`, { count })}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {data.example_text ? (
              <figure className="rounded-md border border-border bg-surface-muted p-3">
                <figcaption className="mb-1 font-semibold">{t("exampleTitle")}</figcaption>
                <blockquote>{data.example_text}</blockquote>
              </figure>
            ) : null}
            <p className="text-ink-muted">{t("cost", { cost: data.estimated_cost_inr })}</p>
          </div>
        );
      }}
    </ActionDialog>
  );
}

/**
 * The attendance letter register (FT-07; FR-ATT-067, FR-ATT-068, FR-ATT-080): every letter the
 * school issued, newest first, with the figures printed on it, how it was delivered and who
 * issued it. With `batchId`, one issue: print all its letters at once and, for letters
 * delivered by WhatsApp, send the message after a preview. The register is append-only.
 */
export function LettersScreen({ batchId }: { batchId: string | null }) {
  const t = useTranslations("attendanceEligibility.letters");
  const te = useTranslations("attendanceEligibility");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const can = useStaffCan();
  const [sending, setSending] = useState(false);
  const list = useQuery({
    queryKey: LETTER_KEYS.list(batchId),
    queryFn: () => lettersApi.list(api, batchId),
    retry: false,
  });
  const count = (value: number) => formatCount(value, locale) ?? "0";
  const date = (value: string) => formatDate(value) ?? value;
  const items = list.data?.items ?? [];
  const byWhatsapp = items.filter((i) => i.delivery === "whatsapp").length;
  const first = items[0];

  const columns: ColumnV2<AttendanceLetter>[] = [
    {
      key: "student",
      stack: "title",
      header: t("colStudent"),
      cell: (row) => (
        <span className="block min-w-36">
          <span className="block font-semibold">
            <Value>{row.student.full_name}</Value>
          </span>
          <span className="block text-xs text-ink-muted">
            {row.section.label}
            {row.student.admission_no ? (
              <>
                {" · "}
                <span className="font-mono">{row.student.admission_no}</span>
              </>
            ) : null}
          </span>
        </span>
      ),
    },
    { key: "kind", header: t("colLetter"), cell: (row) => t(`kind.${row.kind}`) },
    {
      key: "attendance",
      numeric: true,
      header: t("colAttendance"),
      cell: (row) =>
        t("attendance", {
          percent: percentText(row.percent) ?? "0.0",
          attended: count(row.attended_days),
          counted: count(row.counted_days),
        }),
    },
    { key: "as_of", header: t("colAsOf"), cell: (row) => date(row.as_of) },
    { key: "delivery", header: t("colDelivery"), cell: (row) => t(`delivery.${row.delivery}`) },
    {
      key: "issued",
      header: t("colIssued"),
      cell: (row) =>
        row.issued_by_name
          ? t("issuedBy", { date: date(row.issued_at), name: row.issued_by_name })
          : date(row.issued_at),
    },
    {
      key: "print",
      stack: "actions",
      header: tc("actions"),
      className: "print:hidden",
      cell: (row) => (
        <a
          href={letterPrintHref(row.id)}
          target="_blank"
          rel="noopener noreferrer"
          className={`${linkClass} whitespace-nowrap`}
        >
          {t("print")}
          <span className="sr-only">: {row.student.full_name}</span>
        </a>
      ),
    },
  ];

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[
          { label: te("crumbHome"), href: "/" },
          { label: te("title"), href: "/attendance-eligibility" },
          { label: t("title") },
        ]}
        actions={
          <Link href="/attendance-eligibility" className={printClass}>
            <Icon name="clipboard" className="size-4" />
            {t("backLink")}
          </Link>
        }
      />

      {batchId && first ? (
        <section aria-labelledby="letters-batch" className="space-y-3">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <h2 id="letters-batch" className="text-base font-semibold text-ink">
                {t("batchTitle", { section: first.section.label })}
              </h2>
              <p className="text-sm text-ink-muted">
                {t("batchHint", { count: items.length, date: date(first.as_of) })}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3 print:hidden">
              <a
                href={batchPrintHref(batchId)}
                target="_blank"
                rel="noopener noreferrer"
                className={printClass}
              >
                <Icon name="printer" className="size-4" />
                {t("printBatch")}
              </a>
              {byWhatsapp > 0 && can(MESSAGE_SEND) ? (
                <Button variant="secondary" onClick={() => setSending(true)}>
                  {t("sendWhatsapp")}
                </Button>
              ) : null}
              <Link href="/attendance-eligibility/letters" className={linkClass}>
                {t("showAll")}
              </Link>
            </div>
          </div>
        </section>
      ) : null}

      {list.isError ? (
        <ApiErrorAlert error={list.error} namespace="attendanceEligibility" />
      ) : (
        <>
          {list.data ? (
            <p className="text-sm text-ink-muted">
              {t("count", { count: list.data.total })}
              {list.data.truncated ? ` ${t("truncated")}` : null}
            </p>
          ) : null}
          <DataTableV2
            id="attendance-letters"
            stacked
            caption={t("title")}
            captionHidden
            columns={columns}
            state={list.isPending ? { status: "loading" } : { status: "ready", data: items }}
            rowKey={(row) => row.id}
            emptyTitle={t("empty")}
            emptyBody={t("emptyBody")}
            onRetry={() => void list.refetch()}
          />
        </>
      )}

      <p className="text-sm text-ink-muted">
        <strong className="font-semibold text-ink">{t("infoTitle")}</strong>. {t("infoBody")}
      </p>

      {sending && batchId ? (
        <MessagesDialog batchId={batchId} onClose={() => setSending(false)} />
      ) : null}
    </div>
  );
}
