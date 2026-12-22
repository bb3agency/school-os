"use client";

import { TICKET_CATEGORIES, TICKET_PRIORITIES, type SupportTicket } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import * as z from "@/lib/zod";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { known, priorityTone, ticketTone } from "@/features/status";
import { TicketThread } from "@/features/support/TicketThread";
import { Link } from "@/i18n/navigation";
import { CursorPagination, usePagedList } from "@/features/students/paging";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import { useApiForm } from "@/lib/forms";
import { text } from "@/lib/validation";

const KEY = ["staff", "support-tickets"] as const;
/** Every ticket of the school; without it a member sees the tickets they opened (R-17). */
const SUPPORT_MANAGE = "support.manage";

function StudentDataWarning() {
  const t = useTranslations("support");
  return (
    <Alert tone="warning" title={t("piiWarningTitle")}>
      {t("piiWarningBody")}
    </Alert>
  );
}

/** Ids of the new-ticket fields, for the error summary's links. */
const FIELD_IDS = {
  subject: "support-subject",
  category: "support-category",
  priority: "support-priority",
  body: "support-body",
} as const;

const ticketSchema = z.object({
  subject: text(200),
  category: z.enum(TICKET_CATEGORIES, { error: "chooseOption" }),
  priority: z.enum(TICKET_PRIORITIES, { error: "chooseOption" }),
  body: text(4000),
});

/** Tickets per page of the list (cursor paging, docs/09 §2). */
const TICKET_PAGE_SIZE = 100;

/** FR-DDA-373: on a school's own server a ticket reaches nobody, so support is by phone. */
function ByPhoneNotice() {
  const t = useTranslations("school.support");
  return (
    <Alert tone="info" title={t("byPhoneTitle")}>
      {t("byPhoneBody")}
    </Alert>
  );
}

/** FR-PLT-027 (docs/16 §15): the school's own tickets and "open a ticket". */
export function SupportScreen({ byPhone = false }: { byPhone?: boolean }) {
  const t = useTranslations("school.support");
  const ts = useTranslations("support");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.ticket");
  const tprio = useTranslations("status.priority");
  const tcat = useTranslations("support.categories");
  const api = useBffClient("staff");
  const [opened, setOpened] = useState<SupportTicket | null>(null);
  const [attempt, setAttempt] = useState(0);
  const can = useStaffCan();
  // The API returns only what the caller may read; this changes the wording only.
  const allTickets = can(SUPPORT_MANAGE);
  const listTitle = allTickets ? t("listTitle") : t("listTitleOwn");
  const { rows: tickets, pager } = usePagedList([...KEY, "list"], (cursor) =>
    unwrap(
      api.GET("/api/v1/support/tickets", {
        params: { query: { limit: TICKET_PAGE_SIZE, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );
  const form = useApiForm({
    schema: ticketSchema,
    invalidate: [KEY],
    submit: (data, key) =>
      unwrap(
        api.POST("/api/v1/support/tickets", {
          // Idempotency-Key: a retry after a timeout never opens a second ticket.
          headers: { "Idempotency-Key": key },
          body: data,
        }),
      ),
    onInvalid: () => setAttempt((value) => value + 1),
    onSuccess: (ticket, element) => {
      element.reset();
      setOpened(ticket);
    },
  });

  const summary: SummaryError[] = Object.entries(FIELD_IDS).flatMap(([name, fieldId]) => {
    const message = form.errors[name];
    return message ? [{ fieldId, message }] : [];
  });

  const columns: ColumnV2<SupportTicket>[] = [
    {
      key: "number",
      header: t("colNumber"),
      cell: (row) => (
        <Link
          href={`/support/${row.id}`}
          className="font-mono text-xs whitespace-nowrap text-primary underline underline-offset-4 hover:no-underline"
        >
          {row.number}
        </Link>
      ),
    },
    { key: "subject", header: t("colSubject"), cell: (row) => row.subject },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <Badge tone={ticketTone[row.status]}>{tstatus(row.status)}</Badge>,
    },
    {
      key: "updated",
      header: t("colUpdated"),
      cell: (row) => (
        <span className="num font-mono text-xs whitespace-nowrap text-ink-muted">
          <Value>{formatDateTime(row.updated_at ?? row.created_at)}</Value>
        </span>
      ),
    },
  ];
  const paged = Boolean(pager.onPrevious || pager.onNext);

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={byPhone ? t("byPhoneDescription") : t("description")}
        breadcrumb={[{ label: t("home"), href: "/" }, { label: t("title") }]}
      />
      {byPhone ? <ByPhoneNotice /> : <StudentDataWarning />}
      <div className={byPhone ? "grid gap-4" : "grid gap-4 xl:grid-cols-[3fr_2fr]"}>
        <section aria-labelledby="support-list-title" className="min-w-0 space-y-3">
          <div className="space-y-1">
            <h2 id="support-list-title" className="text-lg font-semibold text-ink">
              {listTitle}
            </h2>
            {allTickets ? null : <p className="text-sm text-ink-muted">{t("ownOnlyNote")}</p>}
          </div>
          <DataTableV2
            id="support-tickets"
            caption={listTitle}
            captionHidden
            columns={columns}
            state={tickets}
            rowKey={(row) => row.id}
            emptyTitle={t("emptyTitle")}
            emptyBody={byPhone ? t("byPhoneEmptyBody") : t("emptyBody")}
            footer={
              paged ? (
                <CursorPagination label={t("pagesLabel")} pageSize={TICKET_PAGE_SIZE} {...pager} />
              ) : undefined
            }
            stacked
          />
        </section>
        {byPhone ? null : (
          <Card
            title={t("newTitle")}
            description={t("newBody")}
            tone="default"
            className="min-w-0 self-start"
          >
            <form noValidate onSubmit={form.onSubmit} className="space-y-4">
              <ErrorSummary errors={summary} attempt={attempt} />
              <TextField
                id={FIELD_IDS.subject}
                name="subject"
                label={t("subject")}
                error={form.errors.subject}
                maxLength={200}
                autoComplete="off"
              />
              <div className="grid gap-4 md:grid-cols-2">
                <SelectField
                  id={FIELD_IDS.category}
                  name="category"
                  label={t("category")}
                  error={form.errors.category}
                  defaultValue="other"
                  options={TICKET_CATEGORIES.map((value) => ({ value, label: tcat(value) }))}
                />
                <SelectField
                  id={FIELD_IDS.priority}
                  name="priority"
                  label={t("priority")}
                  hint={t("priorityHint")}
                  error={form.errors.priority}
                  defaultValue="p3"
                  options={TICKET_PRIORITIES.map((value) => ({ value, label: tprio(value) }))}
                />
              </div>
              <TextAreaField
                id={FIELD_IDS.body}
                name="body"
                label={t("message")}
                hint={ts("piiShortHint")}
                error={form.errors.body}
                maxLength={4000}
                rows={6}
              />
              <ApiErrorAlert error={form.error} />
              {opened ? (
                <Alert tone="success" live title={t("openedTitle", { number: opened.number })}>
                  {t("openedBody")}
                </Alert>
              ) : null}
              <div className="flex justify-end">
                <Button type="submit" disabled={form.pending}>
                  {form.pending ? tc("working") : t("send")}
                </Button>
              </div>
            </form>
          </Card>
        )}
      </div>
    </div>
  );
}

const replySchema = z.object({ body: text(4000) });

/** One of the school's tickets: thread (no internal notes) and reply. */
export function SupportTicketScreen({
  ticketId,
  byPhone = false,
}: {
  ticketId: string;
  byPhone?: boolean;
}) {
  const t = useTranslations("school.support");
  const ts = useTranslations("support");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const tstatus = useTranslations("status.ticket");
  const tprio = useTranslations("status.priority");
  const api = useBffClient("staff");
  const ticket = useApiQuery([...KEY, ticketId], () =>
    unwrap(
      api.GET("/api/v1/support/tickets/{ticket_id}", {
        params: { path: { ticket_id: ticketId } },
      }),
    ),
  );
  const reply = useApiForm({
    schema: replySchema,
    invalidate: [KEY],
    // The key makes a retry after a lost answer one reply, not two (docs/09 §2).
    submit: (data, key) =>
      unwrap(
        api.POST("/api/v1/support/tickets/{ticket_id}/messages", {
          headers: { "Idempotency-Key": key },
          params: { path: { ticket_id: ticketId } },
          body: data,
        }),
      ),
    onSuccess: (_result, element) => element.reset(),
  });

  if (ticket.status === "loading") return <LoadingState label={tc("loading")} />;
  if (ticket.status !== "ready") {
    return (
      <Alert tone="danger" title={tc("loadErrorTitle")}>
        {ticket.status === "error" && ticket.reason
          ? te(`load.${ticket.reason}`)
          : tc("loadErrorBody")}
      </Alert>
    );
  }
  const data = ticket.data;
  const priority = known(priorityTone, data.priority);
  return (
    <div className="space-y-5">
      <PageHeader
        title={`${data.number} · ${data.subject}`}
        badge={<Badge tone={ticketTone[data.status]}>{tstatus(data.status)}</Badge>}
        description={priority ? t("priorityLine", { priority: tprio(priority) }) : undefined}
        breadcrumb={[
          { label: t("home"), href: "/" },
          { label: t("title"), href: "/support" },
          { label: data.number },
        ]}
      />
      {byPhone ? <ByPhoneNotice /> : <StudentDataWarning />}
      <Card title={t("thread")}>
        <TicketThread ticket={data} schoolSide />
        {byPhone ? null : data.status !== "closed" ? (
          <form
            noValidate
            onSubmit={reply.onSubmit}
            className="mt-6 space-y-3 border-t border-border pt-4"
          >
            {/* FR-PLT-144: it closes by itself; a reply reopens it. */}
            {data.status === "resolved" ? (
              <p className="text-sm text-ink-muted">{t("resolvedNote")}</p>
            ) : null}
            <TextAreaField
              name="body"
              label={t("reply")}
              hint={ts("piiShortHint")}
              error={reply.errors.body}
              maxLength={4000}
              rows={4}
            />
            <ApiErrorAlert error={reply.error} />
            <div className="flex justify-end">
              <Button type="submit" disabled={reply.pending}>
                {reply.pending ? tc("working") : t("send")}
              </Button>
            </div>
          </form>
        ) : (
          <p className="mt-4 text-sm text-ink-muted">{t("closedNote")}</p>
        )}
      </Card>
      <p>
        <Link href="/support" className="text-primary underline">
          {t("backToList")}
        </Link>
      </p>
    </div>
  );
}
