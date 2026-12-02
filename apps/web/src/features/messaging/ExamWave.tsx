"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { Value } from "@/components/ui/Value";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { untilAnswered } from "@/lib/bff/until-answered";
import { formatCount, formatDateTime, formatInr } from "@/lib/format";
import {
  WAVE_GUARDIAN_REASONS,
  WAVE_STUDENT_REASONS,
  type ExamWavePreview,
  type ExamWaveSent,
} from "@/features/fees/before-exams";

const NO_FIELDS = z.object({});

function Counts({ preview }: { preview: ExamWavePreview }) {
  const t = useTranslations("messaging.examWave");
  const locale = useLocale() as Locale;
  const count = (n: number) => formatCount(n, locale) ?? "0";
  const cells: [string, string][] = [
    [t("families"), count(preview.families)],
    [t("recipients"), count(preview.recipients)],
    [t("cost"), formatInr(preview.estimated_cost_inr, locale) ?? "—"],
  ];
  return (
    <dl className="grid gap-3 sm:grid-cols-3">
      {cells.map(([label, value]) => (
        <div key={label}>
          <dt className="text-sm text-ink-muted">{label}</dt>
          <dd className="num text-2xl font-semibold text-ink">
            <Value>{value}</Value>
          </dd>
        </div>
      ))}
    </dl>
  );
}

function Reasons({
  title,
  codes,
  counts,
  label,
}: {
  title: string;
  codes: readonly string[];
  counts: Record<string, number>;
  label: (code: string) => string;
}) {
  const locale = useLocale() as Locale;
  const shown = codes.filter((code) => (counts[code] ?? 0) > 0);
  if (shown.length === 0) return null;
  return (
    <div className="space-y-1">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      <ul className="space-y-1 text-sm text-ink">
        {shown.map((code) => (
          <li key={code} className="flex justify-between gap-4">
            <span>{label(code)}</span>
            <span className="num">{formatCount(counts[code] ?? 0, locale)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Preview({ preview }: { preview: ExamWavePreview }) {
  const t = useTranslations("messaging.examWave");
  const ts = useTranslations("messaging.send");
  const tr = useTranslations("messaging.log.reasons");
  const blocked = preview.blocked_reason;
  return (
    <section aria-label={t("previewLabel")} className="space-y-4">
      <Counts preview={preview} />
      <p className="text-sm text-ink-muted">
        {t("ofDues", {
          families: preview.families_with_dues,
          students: preview.students_with_dues,
        })}{" "}
        {ts("costNote")}
      </p>
      {preview.earlier.messages > 0 ? (
        <Alert tone="info" title={t("earlierTitle")}>
          {t("earlierBody", {
            families: preview.earlier.families,
            when: formatDateTime(preview.earlier.last_queued_at) ?? "—",
          })}
        </Alert>
      ) : null}
      <Reasons
        title={t("skippedStudents")}
        codes={WAVE_STUDENT_REASONS}
        counts={preview.skipped_students}
        label={(code) => t(`studentReasons.${code as (typeof WAVE_STUDENT_REASONS)[number]}`)}
      />
      <Reasons
        title={t("skippedGuardians")}
        codes={WAVE_GUARDIAN_REASONS}
        counts={preview.skipped_guardians}
        label={(code) => tr(code as "no_optin")}
      />
      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">{t("wordingTitle")}</h3>
        <p className="rounded-md border border-border bg-surface-muted p-3 text-sm text-ink">
          {t("wording")}
        </p>
      </div>
      {blocked ? (
        <Alert tone="warning" title={ts("blockedTitle")}>
          {tr.has(blocked as "no_optin") ? tr(blocked as "no_optin") : ts("blockedOther")}{" "}
          <Link href="/settings/whatsapp" className="underline underline-offset-4">
            {ts("openSettings")}
          </Link>
        </Alert>
      ) : preview.recipients === 0 ? (
        <p className="text-sm text-ink-muted">{t("nobody")}</p>
      ) : null}
    </section>
  );
}

/**
 * "Send reminders before the exam" (FR-FEE-152..157; D89; docs/17 §5.8). Asks the API who would
 * get a message for the chosen exam (no state is kept on the server), shows counts only (no
 * names), who is left out and why, what earlier waves for the exam reached, the wording parents
 * read ("It is not a condition for the exam") and the estimated Meta cost, then sends with the
 * consequence line. One Idempotency-Key per dialog; a family gets one wave per exam.
 */
export function ExamWaveDialog({
  exam,
  open,
  onOpenChange,
}: {
  exam: { key: string; label: string } | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useTranslations("messaging.examWave");
  const api = useBffClient("staff");
  const [answer, setAnswer] = useState<{
    for: string;
    preview: ExamWavePreview | null;
    error: unknown;
  } | null>(null);

  useEffect(() => {
    if (!open || !exam) return;
    let current = true;
    const key = exam.key;
    unwrap(api.POST("/api/v1/fees/before-exams/reminders/preview", { body: { exam: key } }))
      .then((out) => {
        if (current) setAnswer({ for: key, preview: out, error: undefined });
      })
      .catch((failure: unknown) => {
        if (current) setAnswer({ for: key, preview: null, error: failure });
      });
    return () => {
      current = false;
    };
  }, [api, open, exam]);

  const mine = answer !== null && exam !== null && answer.for === exam.key ? answer : null;
  const preview = mine?.preview ?? null;
  const error = mine?.error;
  const sendable = preview !== null && !preview.blocked_reason && preview.recipients > 0;

  return (
    <ActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t("title")}
      description={t("description", { exam: exam?.label ?? "" })}
      confirmLabel={t("confirm", { count: preview?.recipients ?? 0 })}
      confirmDisabled={!sendable}
      consequence={sendable ? t("consequence") : undefined}
      schema={NO_FIELDS}
      errorNamespace="messaging"
      submit={(_, idempotencyKey) => {
        if (!exam || !preview) throw new Error("no preview");
        return untilAnswered(() =>
          unwrap(
            api.POST("/api/v1/fees/before-exams/reminders", {
              headers: { "Idempotency-Key": idempotencyKey },
              body: { exam: exam.key, preview_token: preview.preview_token },
            }),
          ),
        );
      }}
      renderResult={(result: ExamWaveSent, close) => (
        <>
          <Alert tone="success" live>
            {t("queued", { count: result.queued })}
          </Alert>
          <div className="flex justify-end">
            <Button onClick={close}>{t("done")}</Button>
          </div>
        </>
      )}
    >
      {() => (
        <>
          <ApiErrorAlert error={error} namespace="messaging" />
          {preview ? (
            <Preview preview={preview} />
          ) : error === undefined ? (
            <p role="status" className="text-sm text-ink-muted">
              {t("checking")}
            </p>
          ) : null}
        </>
      )}
    </ActionDialog>
  );
}
