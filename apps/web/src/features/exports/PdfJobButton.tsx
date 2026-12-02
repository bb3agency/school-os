"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { intentSignature, useIntentKey } from "@/lib/forms";
import { EXPORT_KEYS, startDownload, useExport } from "./data";
import type {
  ConsentFormsCreate,
  Export,
  PurposeConsentFormsCreate,
  ReadinessSlipsCreate,
  SchemeAttendancePdfCreate,
} from "./types";

/**
 * What to print: parent verification slips (FR-DQ-047), APAAR consent forms (FR-APC-007) or the
 * consent forms for the school's optional purposes (FR-DPDP-023).
 */
export type PdfJobRequest =
  | { kind: "readiness_slips"; body: ReadinessSlipsCreate }
  | { kind: "apaar_consent_forms"; body: ConsentFormsCreate }
  | { kind: "consent_forms"; body: PurposeConsentFormsCreate }
  // FR-COMP-074 (D88): a scheme's attendance lists of several sections in one PDF.
  | { kind: "scheme_attendance"; body: SchemeAttendancePdfCreate };

/**
 * The PDF of a print job: polls the export while the worker makes it, then offers the
 * download. The presigned link is fetched when the button is pressed and opened at once (never
 * kept). A 428 is handled by the global step-up prompt, which retries the request.
 */
function PdfJobStatus({ exportId, onRestart }: { exportId: string; onRestart: () => void }) {
  const t = useTranslations("exports.pdfJob");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const job = useExport(exportId);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);

  async function download(row: Export) {
    setPending(true);
    setError(undefined);
    try {
      const link = await unwrap(
        api.GET("/api/v1/exports/{export_id}/download-url", {
          params: { path: { export_id: row.id }, query: { format: "pdf" } },
        }),
      );
      startDownload(link.url);
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  if (job.status === "error" || job.status === "unavailable") {
    return (
      <span className="flex flex-wrap items-center gap-2">
        <span>{t("lost")}</span>
        <Button variant="secondary" size="sm" onClick={onRestart}>
          {t("again")}
        </Button>
      </span>
    );
  }
  const row = job.status === "ready" ? job.data : null;
  if (!row || row.status === "queued" || row.status === "running") {
    return (
      <span role="status" className="text-sm text-ink-muted">
        {t("making")}
      </span>
    );
  }
  if (row.status !== "ready") {
    return (
      <span className="flex flex-wrap items-center gap-2">
        <span role="status">{row.status === "expired" ? t("expired") : t("failed")}</span>
        <Button variant="secondary" size="sm" onClick={onRestart}>
          {t("again")}
        </Button>
      </span>
    );
  }
  return (
    <span className="flex flex-col gap-2">
      <span className="flex flex-wrap items-center gap-2">
        <span role="status" className="sr-only">
          {t("ready")}
        </span>
        <Button
          variant="primary"
          size="sm"
          onClick={() => void download(row)}
          disabled={pending}
          aria-disabled={pending || undefined}
          loading={pending}
        >
          {pending ? tc("working") : t("download")}
        </Button>
        {row.include_sensitive ? <span className="text-xs">{tc("stepUpNote")}</span> : null}
      </span>
      <ApiErrorAlert error={error} namespace="exports" />
    </span>
  );
}

/**
 * "Make PDF" for a print job (R1 leftovers; FR-DQ-047, FR-APC-007): asks the server to print
 * the same pages as the print view to a PDF in the background, then shows its progress and the
 * download. Every export needs a recent MFA sign-in; the global step-up prompt asks for it.
 */
export function PdfJobButton({
  request,
  label,
  describedBy,
  context,
}: {
  request: PdfJobRequest;
  /** Visible label, e.g. "Make PDF of slips". */
  label: string;
  /** Id of the text naming what is printed (screen readers: which section or student). */
  describedBy?: string;
  /** In a dense row with a short label ("PDF"): the button's whole name for screen readers. */
  context?: string;
}) {
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const tc = useTranslations("common");
  // The job belongs to what it was asked for: with another section (or period) chosen the
  // button starts again, so the first one's PDF is never offered as this one's (FR-UX-OFF-006).
  const signature = intentSignature(request);
  const [job, setJob] = useState<{ id: string; signature: string } | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);
  const intent = useIntentKey();

  async function start() {
    setPending(true);
    setError(undefined);
    // A retry after a lost answer reuses the key: one PDF job (WD-07).
    const headers = { "Idempotency-Key": intent.next(request) };
    try {
      const created =
        request.kind === "readiness_slips"
          ? await unwrap(
              api.POST("/api/v1/exports/readiness-slips", { headers, body: request.body }),
            )
          : request.kind === "apaar_consent_forms"
            ? await unwrap(
                api.POST("/api/v1/exports/apaar-consent-forms", { headers, body: request.body }),
              )
            : request.kind === "scheme_attendance"
              ? await unwrap(
                  api.POST("/api/v1/exports/scheme-attendance", { headers, body: request.body }),
                )
              : await unwrap(
                  api.POST("/api/v1/exports/consent-forms", { headers, body: request.body }),
                );
      intent.succeeded();
      setJob({ id: created.id, signature });
      void queryClient.invalidateQueries({ queryKey: EXPORT_KEYS.all });
    } catch (failure) {
      intent.failed(failure);
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  if (job?.signature === signature) {
    return <PdfJobStatus key={job.id} exportId={job.id} onRestart={() => setJob(null)} />;
  }
  return (
    <span className="flex flex-col gap-2">
      <Button
        variant="secondary"
        size="sm"
        onClick={() => void start()}
        disabled={pending}
        aria-disabled={pending || undefined}
        aria-describedby={describedBy}
        loading={pending}
      >
        {/* One name, not the short label and then the long one. */}
        <span aria-hidden={context && !pending ? true : undefined}>
          {pending ? tc("working") : label}
        </span>
        {context && !pending ? <span className="sr-only">{context}</span> : null}
      </Button>
      <ApiErrorAlert error={error} namespace="exports" />
    </span>
  );
}
