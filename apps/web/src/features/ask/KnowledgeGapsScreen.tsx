"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { PickField } from "@/components/form/PickField";
import { useDocumentOptions } from "@/features/documents/data";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { MetricRow } from "@/components/ui/MetricRow";
import { CursorPagination, useCursorStack } from "@/features/students/paging";
import { Link } from "@/i18n/navigation";
import { useStaffCan, useStaffMeQuery } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { ASK_PERM } from "./data";
import {
  GAP_KEYS,
  GAP_PAGE_SIZE,
  documentIdFrom,
  useGapApi,
  useGapSummary,
  useKnowledgeGaps,
  type GapStatus,
  type KnowledgeGap,
} from "./gaps";
import { AskTabs } from "./parts";
import { VerifiedAnswerDialog } from "./VerifiedAnswerDialog";

const STATUSES: readonly GapStatus[] = ["open", "closed", "dismissed"];
const PILL: Record<GapStatus, PillVariant> = { open: "review", closed: "done", dismissed: "tag" };

const noInput = z.object({});
const documentInput = z.object({
  document: z
    .string()
    .trim()
    .refine((value) => documentIdFrom(value) !== null, { error: "invalid" }),
});

/** Write a verified answer / Mark fixed by a document / Dismiss (If-Match, FR-KB-087..089). */
function GapActions({ gap }: { gap: KnowledgeGap }) {
  const t = useTranslations("ask.gaps");
  const api = useGapApi();
  const question = gap.question ?? "";
  return (
    <div className="flex flex-wrap gap-2" data-print="hide">
      <VerifiedAnswerDialog
        draft={{ question, language: "en", answer_text: "", citations: [] }}
        triggerLabel={t("writeAnswer")}
        triggerVariant="primary"
        triggerSize="sm"
        submit={(data) => api.answer(gap, data)}
        invalidate={[GAP_KEYS.all]}
      />
      <ActionDialog
        triggerLabel={t("linkDocument")}
        triggerSize="sm"
        triggerDescription={t("actionsFor", { question })}
        title={t("linkDocumentTitle")}
        description={t("linkDocumentBody")}
        confirmLabel={t("linkDocumentConfirm")}
        schema={documentInput}
        invalidate={[GAP_KEYS.all]}
        errorNamespace="ask.gaps"
        fieldMap={(field) => (field === "document_id" ? "document" : field)}
        submit={(data) =>
          api.close(gap, {
            resolution: "document",
            document_id: documentIdFrom(data.document) ?? "",
          })
        }
      >
        {(errors) => <DocumentChoice error={errors.document} />}
      </ActionDialog>
      <ActionDialog
        triggerLabel={t("dismiss")}
        triggerSize="sm"
        triggerVariant="ghost"
        triggerDescription={t("actionsFor", { question })}
        title={t("dismissTitle")}
        description={t("dismissBody")}
        confirmLabel={t("dismissConfirm")}
        schema={noInput}
        invalidate={[GAP_KEYS.all]}
        errorNamespace="ask.gaps"
        submit={() => api.close(gap, { resolution: "dismissed" })}
      />
    </div>
  );
}

/** The document that now holds the answer, by its title (pasting its page's link was the way). */
function DocumentChoice({ error }: { error: string | undefined }) {
  const t = useTranslations("ask.gaps");
  const docs = useDocumentOptions({ purpose: null, docType: null, status: "active" }, null, "");
  return (
    <PickField
      name="document"
      label={t("documentField")}
      hint={docs.problem ?? t("documentHint")}
      empty={docs.ready ? t("documentChoose") : t("documentLoading")}
      options={docs.options}
      error={error}
    />
  );
}

function GapCard({ gap, canManage }: { gap: KnowledgeGap; canManage: boolean }) {
  const t = useTranslations("ask.gaps");
  const signals = [
    gap.not_found_count ? t("signal.not_found", { count: gap.not_found_count }) : null,
    gap.unchecked_count ? t("signal.unchecked", { count: gap.unchecked_count }) : null,
    gap.not_helpful_count ? t("signal.not_helpful", { count: gap.not_helpful_count }) : null,
  ].filter((s): s is string => s !== null);
  const closedOn = formatDate(gap.closed_at);
  return (
    <li>
      <Card
        title={gap.question ?? t("questionUnreadable")}
        actions={
          <Pill variant={PILL[gap.status]} size="md">
            {t(`status.${gap.status}`)}
          </Pill>
        }
      >
        <div className="space-y-3">
          <p className="num text-sm text-ink">
            {t("asked", { count: gap.occurrences })} · {signals.join(" · ")}
          </p>
          <p className="num text-xs text-ink-muted">
            {t("seen", {
              first: formatDate(gap.first_seen_at) ?? "",
              last: formatDate(gap.last_seen_at) ?? "",
            })}
          </p>
          {gap.status !== "open" ? (
            <p className="num text-xs text-ink-muted">
              {gap.resolution === "verified_answer"
                ? t("closedWithAnswer")
                : gap.resolution === "document"
                  ? t("closedWithDocument")
                  : t("dismissedNote")}
              {gap.closed_by_name ? ` · ${t("closedBy", { name: gap.closed_by_name })}` : ""}
              {closedOn ? ` · ${closedOn}` : ""}
              {gap.document_id ? (
                <>
                  {" · "}
                  <Link
                    href={`/documents/${gap.document_id}`}
                    className="text-primary underline-offset-4 hover:underline"
                  >
                    {t("openDocument")}
                  </Link>
                </>
              ) : null}
            </p>
          ) : null}
          {canManage && gap.status === "open" ? <GapActions gap={gap} /> : null}
        </div>
      </Card>
    </li>
  );
}

function Summary() {
  const t = useTranslations("ask.gaps");
  const tc = useTranslations("common");
  const summary = useGapSummary(true);
  if (summary.status !== "ready") return null;
  const s = summary.data;
  const thisMonth = s.months[0];
  const closed = thisMonth ? thisMonth.closed_with_answer + thisMonth.closed_with_document : null;
  return (
    <MetricRow
      label={t("summaryLabel")}
      unavailableLabel={tc("notAvailable")}
      items={[
        { id: "open", label: t("openGaps"), value: String(s.open_gaps) },
        { id: "notFound", label: t("notFound"), value: String(s.not_found) },
        {
          id: "notHelpful",
          label: t("notHelpful"),
          value: String(s.not_helpful + s.unchecked),
          hint: t("uncheckedHint", { count: s.unchecked }),
        },
        {
          id: "closed",
          label: t("closedThisMonth"),
          value: closed === null ? null : String(closed),
          hint: t("retention", { days: s.retention_days }),
        },
      ]}
    />
  );
}

/**
 * Knowledge gaps (FA-06; FR-KB-085..FR-KB-090): questions Ask answered "not found", could not
 * check, or that people marked "not helpful", grouped, most asked first. Each shows one sample
 * question with numbers, phone numbers and emails masked, never who asked. Closing one writes
 * a verified answer (checked like any other) or links the document that was missing.
 * Needs `kb.verified_answer.manage`; the API checks every call.
 */
export function KnowledgeGapsScreen() {
  const t = useTranslations("ask.gaps");
  const ta = useTranslations("ask");
  const tc = useTranslations("common");
  const tl = useTranslations("students.list");
  const meQuery = useStaffMeQuery();
  const can = useStaffCan();
  const [status, setStatus] = useState<GapStatus>("open");
  const pages = useCursorStack();
  const allowed = can(ASK_PERM.manageVerified);
  const list = useKnowledgeGaps(status, pages.cursor, allowed);
  const queryClient = useQueryClient();
  const retry = () => void queryClient.invalidateQueries({ queryKey: GAP_KEYS.all });

  if (meQuery.isPending) return <LoadingState label={tc("loading")} />;
  if (!allowed) {
    return (
      <div className="space-y-5">
        <PageHeader title={ta("title")} />
        <AskTabs active="gaps" />
        <Alert tone="warning" title={t("noAccessTitle")}>
          {t("noAccessBody")}
        </Alert>
      </div>
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={ta("title")}
        description={t("description")}
        actions={
          <Link
            href="/documents"
            className="text-sm font-semibold text-primary underline-offset-4 hover:underline"
          >
            {t("uploadDocument")}
          </Link>
        }
      />
      <AskTabs active="gaps" />
      <Summary />
      <p className="text-sm text-ink-muted">{t("privacyNote")}</p>
      <SegmentedControl
        legend={t("statusFilter")}
        value={status}
        onValueChange={(value) => {
          pages.reset();
          setStatus(STATUSES.find((s) => s === value) ?? "open");
        }}
        options={STATUSES.map((value) => ({ value, label: t(`status.${value}`) }))}
      />
      {list.status === "loading" ? <LoadingState label={tc("loading")} /> : null}
      {list.status === "error" || list.status === "unavailable" ? (
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          <p>{tc("loadErrorBody")}</p>
          {list.status === "error" ? (
            <Button variant="secondary" size="sm" className="mt-3" onClick={retry}>
              <Icon name="refresh" className="size-4" />
              {tc("retry")}
            </Button>
          ) : null}
        </Alert>
      ) : null}
      {list.status === "ready" && list.data.data.length === 0 ? (
        <EmptyState
          icon="checkCircle"
          title={t(`empty.${status}.title`)}
          body={t(`empty.${status}.body`)}
        />
      ) : null}
      {list.status === "ready" && list.data.data.length > 0 ? (
        <section aria-label={t("listLabel")}>
          <ul className="space-y-3">
            {list.data.data.map((gap) => (
              <GapCard key={gap.id} gap={gap} canManage={allowed} />
            ))}
          </ul>
        </section>
      ) : null}
      <CursorPagination
        label={tl("pagesLabel")}
        page={pages.page}
        pageSize={GAP_PAGE_SIZE}
        rowCount={list.status === "ready" ? list.data.data.length : 0}
        onPrevious={pages.hasPrevious ? pages.previous : undefined}
        onNext={
          list.status === "ready" && list.data.next_cursor
            ? () => pages.next(list.data.next_cursor as string)
            : undefined
        }
      />
    </div>
  );
}
