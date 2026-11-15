"use client";

import type { components } from "@schoolos/api-client";
import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button } from "@/components/ui/Button";
import { exportRefetchInterval, startDownload } from "@/features/exports/data";
import { pollHeaders } from "@/lib/bff/poll";
import { pollFailed, unwrap, useBffClient } from "@/lib/bff/query";
import { useIntentKey } from "@/lib/forms";

/**
 * "Download as one PDF" of an inspection pack (FR-COMP-071..073; D88): the server prints the
 * index, the registers the pack includes, the Appendix IX page and the parents' privacy notice
 * into one PDF in the background (202), the file is polled until it is ready, then the
 * presigned link is fetched when the button is pressed and opened at once (never kept). A pack
 * with registers needs a recent MFA sign-in; the global step-up prompt asks for it.
 */

export type PackFile = components["schemas"]["InspectionPackFileOut"];

const fileKey = (exportId: string) => ["staff", "compliance", "pack-file", exportId] as const;

function usePackFile(exportId: string) {
  const api = useBffClient("staff");
  return useQuery({
    queryKey: fileKey(exportId),
    queryFn: (context) =>
      unwrap(
        api.GET("/api/v1/compliance/inspection-pack-files/{export_id}", {
          headers: pollHeaders(context),
          params: { path: { export_id: exportId } },
        }),
      ),
    refetchInterval: (query) =>
      exportRefetchInterval(
        query.state.data ? [query.state.data] : undefined,
        query.state.dataUpdateCount,
        pollFailed(query.state),
      ),
    refetchIntervalInBackground: false,
    retry: false,
  });
}

export function PackPdfButton({ packId, label }: { packId: string; label: string }) {
  const t = useTranslations("compliance.packs.pdf");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const [file, setFile] = useState<PackFile | null>(null);
  const [pending, setPending] = useState(false);
  const inFlight = useRef(false);
  const [error, setError] = useState<unknown>(undefined);
  const intent = useIntentKey();

  async function make() {
    if (inFlight.current) return;
    inFlight.current = true;
    setPending(true);
    setError(undefined);
    try {
      const made = await unwrap(
        api.POST("/api/v1/compliance/inspection-packs/{pack_id}/pdf", {
          params: { path: { pack_id: packId } },
          headers: { "Idempotency-Key": intent.next({ packId }) },
        }),
      );
      intent.succeeded();
      setFile(made);
    } catch (failure) {
      intent.failed(failure);
      setError(failure);
    } finally {
      inFlight.current = false;
      setPending(false);
    }
  }

  return (
    <span className="flex flex-col items-start gap-1">
      {file ? (
        <PackFileStatus exportId={file.export_id} label={label} onRestart={() => setFile(null)} />
      ) : (
        <Button
          variant="secondary"
          size="sm"
          disabled={pending}
          aria-disabled={pending || undefined}
          loading={pending}
          onClick={() => void make()}
        >
          {pending ? tc("working") : t("make")}
          <span className="sr-only">: {label}</span>
        </Button>
      )}
      <ApiErrorAlert error={error} namespace="compliance" />
    </span>
  );
}

function PackFileStatus({
  exportId,
  label,
  onRestart,
}: {
  exportId: string;
  label: string;
  onRestart: () => void;
}) {
  const t = useTranslations("compliance.packs.pdf");
  const tc = useTranslations("common");
  const api = useBffClient("staff");
  const file = usePackFile(exportId);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(undefined);

  async function download() {
    setPending(true);
    setError(undefined);
    try {
      const link = await unwrap(
        api.GET("/api/v1/compliance/inspection-pack-files/{export_id}/download-url", {
          params: { path: { export_id: exportId } },
        }),
      );
      startDownload(link.url);
    } catch (failure) {
      setError(failure);
    } finally {
      setPending(false);
    }
  }

  const status = file.data?.status;
  if (file.isError || status === "failed" || status === "expired") {
    return (
      <span className="flex flex-wrap items-center gap-2 text-sm">
        <span role="status">{status === "expired" ? t("expired") : t("failed")}</span>
        <Button variant="secondary" size="sm" onClick={onRestart}>
          {t("again")}
          <span className="sr-only">: {label}</span>
        </Button>
      </span>
    );
  }
  if (status !== "ready") {
    return (
      <span role="status" className="text-sm text-ink-muted">
        {t("making")}
      </span>
    );
  }
  return (
    <span className="flex flex-col items-start gap-1">
      <Button
        variant="primary"
        size="sm"
        disabled={pending}
        aria-disabled={pending || undefined}
        loading={pending}
        onClick={() => void download()}
      >
        {pending ? tc("working") : t("download")}
        <span className="sr-only">: {label}</span>
      </Button>
      <ApiErrorAlert error={error} namespace="compliance" />
    </span>
  );
}
