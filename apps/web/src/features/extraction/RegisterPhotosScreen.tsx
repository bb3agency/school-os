"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useId, useRef, useState, type FormEvent } from "react";
import { progressClasses } from "@/components/ui/progress-classes";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { FileField } from "@/components/form/FileField";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button, buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { Icon } from "@/components/ui/Icon";
import { PageHeader } from "@/components/ui/PageHeader";
import {
  extensionOf,
  uploadDocument,
  useUploadKeys,
  waitUntilScanned,
  type UploadProgress,
} from "@/features/imports/upload";
import { PERM, useStaffPermissions, type Permissions } from "@/features/students/me";
import { CursorPagination, useCursorStack } from "@/features/students/paging";
import { ProblemAlert } from "@/features/students/ProblemAlert";
import { Link, useRouter } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { existingDocumentId } from "@/lib/api-errors";
import { formatBytes, formatCount, formatDateTime } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { useMountedRef } from "@/lib/use-mounted";
import {
  MAX_PHOTO_BYTES,
  MAX_PHOTOS,
  PHOTO_EXTENSIONS,
  type BatchStatus,
  type ExtractionBatch,
} from "./types";

export const EXTRACTION_KEY = ["staff", "extraction"] as const;
/** The list of register photo batches with their counts. */
export const BATCHES_KEY = [...EXTRACTION_KEY, "batches"] as const;
const ACCEPT = ".jpg,.jpeg,.png,image/jpeg,image/png";
/** The upload card's id: the header's primary action jumps to it. */
const UPLOAD_ANCHOR = "upload-photos";

/** Workflow pills: being read = in progress, rows to check = review, all checked = done. */
const batchPill: Record<BatchStatus, PillVariant> = {
  queued: "progress",
  processing: "progress",
  review: "review",
  completed: "done",
  failed: "negative",
};

export function BatchStatusBadge({ status }: { status: BatchStatus }) {
  const t = useTranslations("extraction.batchStatus");
  return <Pill variant={batchPill[status]}>{t(status)}</Pill>;
}

export type PhotoProblem =
  "photosMissing" | "photosTooMany" | "photoType" | "photoPdf" | "photoTooLarge";

/** Checks before anything is sent (the API checks again). */
export function checkPhotos(files: readonly File[]): PhotoProblem | null {
  if (files.length === 0) return "photosMissing";
  if (files.length > MAX_PHOTOS) return "photosTooMany";
  for (const file of files) {
    const ext = extensionOf(file.name);
    if (ext === "pdf") return "photoPdf";
    if (!(PHOTO_EXTENSIONS as readonly string[]).includes(ext)) return "photoType";
    if (file.size > MAX_PHOTO_BYTES) return "photoTooLarge";
  }
  return null;
}

interface Progress {
  current: number;
  total: number;
  step: UploadProgress | null;
  starting: boolean;
}

/** US-402 AC1: upload register-page photos, then start reading them (POST /extraction-batches). */
export function UploadPhotos({ onStarted }: { onStarted: (batch: ExtractionBatch) => void }) {
  const t = useTranslations("extraction.upload");
  const ts = useTranslations("students");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const fileRef = useRef<HTMLInputElement>(null);
  const statusId = useId();
  const photosId = `${statusId}-photos`;
  const [problem, setProblem] = useState<PhotoProblem | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [progress, setProgress] = useState<Progress | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const busy = progress !== null;
  const uploadKeys = useUploadKeys();
  const queryClient = useQueryClient();
  const mounted = useMountedRef();

  async function start(files: readonly File[]) {
    const ids: string[] = [];
    // Each photo keeps its keys while the same photos are tried again after a lost answer, so
    // a retry replays what was saved instead of adding second copies (WD-07).
    for (const [index, file] of files.entries()) {
      setProgress({ current: index + 1, total: files.length, step: null, starting: false });
      try {
        ids.push(
          await uploadDocument(api, file, "register_scan", {
            onProgress: (step) =>
              setProgress({ current: index + 1, total: files.length, step, starting: false }),
            keys: uploadKeys.keys({ file }),
          }),
        );
      } catch (failure) {
        // A photo SchoolOS already has (its reading failed, or the page was reloaded before the
        // batch started) is read from the stored file: the API refuses one already being read
        // (FR-DDA-201).
        const existing = existingDocumentId(failure);
        if (!existing) throw failure;
        await waitUntilScanned(api, existing);
        ids.push(existing);
      }
    }
    setProgress({ current: files.length, total: files.length, step: null, starting: true });
    return unwrap(
      api.POST("/api/v1/extraction-batches", {
        headers: { "Idempotency-Key": uploadKeys.keys({ files }).create },
        // The same picture chosen twice is one stored file, so one page.
        body: { document_ids: [...new Set(ids)] },
      }),
    );
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const files = [...(fileRef.current?.files ?? [])];
    const found = checkPhotos(files);
    setProblem(found);
    setError(undefined);
    if (found) {
      // The error summary takes focus and links to the field (docs/17 §4.4).
      setAttempt((value) => value + 1);
      return;
    }
    start(files)
      .then((batch) => {
        uploadKeys.succeeded();
        // The new batch is in the list at once, not after the cache time (FR-UX-OFF-011).
        void queryClient.invalidateQueries({ queryKey: BATCHES_KEY });
        if (!mounted.current) return;
        form.reset();
        setProgress(null);
        onStarted(batch);
      })
      .catch((failure: unknown) => {
        uploadKeys.failed(failure);
        setProgress(null);
        setError(failure);
      });
  }

  const statusText = (value: Progress) => {
    if (value.starting) return t("starting");
    const stage =
      value.step?.stage === "uploading" && value.step.percent !== undefined
        ? t("stagePercent", { percent: value.step.percent })
        : value.step
          ? t(`stage.${value.step.stage}`)
          : "";
    return t("photoOf", { current: value.current, total: value.total, stage });
  };

  const textOf = (value: PhotoProblem) =>
    value === "photosTooMany" ? t("photosTooMany", { max: MAX_PHOTOS }) : t(value);
  const problemText = problem ? textOf(problem) : undefined;

  return (
    <form noValidate onSubmit={onSubmit} className="space-y-4">
      <ErrorSummary
        errors={problemText ? [{ fieldId: photosId, message: problemText }] : []}
        attempt={attempt}
      />
      <FileField
        inputRef={fileRef}
        id={photosId}
        name="photos"
        label={t("photos")}
        hint={t("photosHint", {
          max: MAX_PHOTOS,
          size: formatBytes(MAX_PHOTO_BYTES, locale) ?? "25 MB",
        })}
        error={problemText}
        title={t("dropTitle")}
        icon="camera"
        accept={ACCEPT}
        multiple
        disabled={busy}
        check={(files) => {
          const found = checkPhotos(files);
          return found ? textOf(found) : null;
        }}
        onFiles={() => setProblem(null)}
      />
      <Alert tone="warning" title={ts("aadhaarWarningTitle")}>
        {t("aadhaarNote")}
      </Alert>
      <div id={statusId} role="status" aria-live="polite" className="min-h-6 space-y-2">
        {progress ? (
          <>
            <p className="text-sm">{statusText(progress)}</p>
            <progress
              max={progress.total}
              value={progress.starting ? progress.total : progress.current - 1}
              aria-label={t("progressLabel")}
              className={progressClasses}
            />
          </>
        ) : null}
      </div>
      <ProblemAlert error={error} namespace={["extraction.errors", "imports.errors"]} />
      <div className="flex justify-end">
        <Button type="submit" disabled={busy} aria-describedby={statusId}>
          {busy ? t("working") : t("submit")}
        </Button>
      </div>
    </form>
  );
}

/** Batches per page of the list (cursor paging, docs/09 §2). */
const BATCH_PAGE_SIZE = 25;

export interface RegisterPhotosViewProps {
  batches: Loadable<readonly ExtractionBatch[]>;
  permissions: Permissions;
  page: number;
  onNext?: (() => void) | undefined;
  onPrevious?: (() => void) | undefined;
  onStarted: (batch: ExtractionBatch) => void;
}

/** US-402 / FR-IMP-020..023: register photos read into a verification queue. */
export function RegisterPhotosView({
  batches,
  permissions,
  page,
  onNext,
  onPrevious,
  onStarted,
}: RegisterPhotosViewProps) {
  const t = useTranslations("extraction.list");
  const tn = useTranslations("school.nav");
  const locale = useLocale() as Locale;
  const count = (value: number) => formatCount(value, locale) ?? String(value);
  const canUpload = permissions.has(PERM.importRun) && permissions.has(PERM.documentUpload);
  const historyId = useId();

  const columns: ColumnV2<ExtractionBatch>[] = [
    {
      key: "started",
      header: t("colStarted"),
      cell: (row) => (
        <Link
          href={`/register-photos/${row.id}`}
          className="num font-semibold text-primary underline underline-offset-4"
        >
          {formatDateTime(row.created_at) ?? t("open")}
          <span className="sr-only">{t("openHint")}</span>
        </Link>
      ),
    },
    {
      key: "pages",
      header: t("colPages"),
      numeric: true,
      cell: (row) => t("pagesDone", { done: count(row.pages_done), total: count(row.page_count) }),
    },
    {
      key: "pending",
      header: t("colPending"),
      numeric: true,
      cell: (row) =>
        row.items_pending > 0 ? (
          <Pill variant="review">{count(row.items_pending)}</Pill>
        ) : (
          count(row.items_pending)
        ),
    },
    {
      key: "confirmed",
      header: t("colConfirmed"),
      numeric: true,
      cell: (row) => count(row.items_confirmed),
    },
    {
      key: "withheld",
      header: t("colWithheld"),
      numeric: true,
      cell: (row) =>
        row.pages_withheld > 0 ? (
          <Pill variant="negative">{count(row.pages_withheld)}</Pill>
        ) : (
          count(row.pages_withheld)
        ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <BatchStatusBadge status={row.status} />,
    },
  ];

  // Jumps to the upload card on this page; the form's submit stays the one primary button.
  const uploadLink = (
    <a href={`#${UPLOAD_ANCHOR}`} className={buttonClasses("secondary")}>
      <Icon name="camera" className="size-4" />
      {t("uploadAction")}
    </a>
  );

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
        actions={canUpload ? uploadLink : undefined}
      />
      {canUpload ? (
        <div id={UPLOAD_ANCHOR} tabIndex={-1} className="scroll-mt-20 focus:outline-none">
          <Card title={t("uploadTitle")} description={t("uploadDescription")}>
            <UploadPhotos onStarted={onStarted} />
          </Card>
        </div>
      ) : null}
      <section aria-labelledby={historyId} className="space-y-3">
        <DataTableV2
          toolbar={
            <h2 id={historyId} className="text-lg font-semibold text-ink">
              {t("historyTitle")}
            </h2>
          }
          id="register-photo-batches"
          stacked
          caption={t("historyTitle")}
          captionHidden
          columns={columns}
          state={batches}
          rowKey={(row) => row.id}
          emptyTitle={t("emptyTitle")}
          emptyBody={t("emptyBody")}
          emptyAction={canUpload ? uploadLink : undefined}
          footer={
            onNext || onPrevious ? (
              <CursorPagination
                label={t("pagesLabel")}
                page={page}
                pageSize={BATCH_PAGE_SIZE}
                rowCount={batches.status === "ready" ? batches.data.length : 0}
                onPrevious={onPrevious}
                onNext={onNext}
              />
            ) : undefined
          }
        />
      </section>
    </div>
  );
}

/** GET /extraction-batches (cursor). */
export function RegisterPhotosScreen() {
  const api = useBffClient("staff");
  const router = useRouter();
  const permissions = useStaffPermissions();
  const pages = useCursorStack();
  const query = { limit: BATCH_PAGE_SIZE, ...(pages.cursor ? { cursor: pages.cursor } : {}) };
  const list = useApiQuery([...BATCHES_KEY, query], () =>
    unwrap(api.GET("/api/v1/extraction-batches", { params: { query } })),
  );
  const batches: Loadable<readonly ExtractionBatch[]> =
    list.status === "ready" ? { status: "ready", data: list.data.data } : list;
  const next = list.status === "ready" ? list.data.next_cursor : null;
  return (
    <RegisterPhotosView
      batches={batches}
      permissions={permissions}
      page={pages.page}
      onNext={next ? () => pages.next(next) : undefined}
      onPrevious={pages.hasPrevious ? pages.previous : undefined}
      onStarted={(batch) => router.push(`/register-photos/${batch.id}`)}
    />
  );
}
