"use client";

import type { ReactNode } from "react";

import {
  TICKET_CATEGORIES,
  TICKET_PRIORITIES,
  TICKET_STATUSES,
  type SupportTicket,
} from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import * as z from "@/lib/zod";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Timeline, type TimelineItem } from "@/components/ui/Timeline";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { TicketThread } from "@/features/support/TicketThread";
import { known, priorityTone, ticketTone } from "@/features/status";
import { Link } from "@/i18n/navigation";
import { CursorPagination, usePagedList } from "@/features/students/paging";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useApiForm } from "@/lib/forms";
import { loadError, type Loadable } from "@/lib/loadable";
import { checkbox, text, uuid } from "@/lib/validation";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { PK, ifMatch, useCan, useOperatorAccess, useOperatorMe, useSchoolDirectory } from "./data";
import { SchoolField } from "./SchoolField";
import { OperatorAccessError } from "./OperatorAccessError";
import { FilterCard, activeFilters, knownLabel } from "./FilterCard";
import { MonoTime } from "./pills";

/** Always-visible warning on every support screen (docs/16 §15; CLAUDE.md §11). */
export function StudentDataWarning() {
  const t = useTranslations("support");
  return (
    <Alert tone="warning" title={t("piiWarningTitle")}>
      {t("piiWarningBody")}
    </Alert>
  );
}

function StatusBadge({ ticket }: { ticket: SupportTicket }) {
  const tstatus = useTranslations("status.ticket");
  return <Badge tone={ticketTone[ticket.status]}>{tstatus(ticket.status)}</Badge>;
}

function PriorityBadge({ priority }: { priority: string }) {
  const tprio = useTranslations("status.priority");
  const value = known(priorityTone, priority);
  return value ? (
    <Badge tone={priorityTone[value]}>{tprio(value)}</Badge>
  ) : (
    <Badge>{priority}</Badge>
  );
}

/** Operator ticket queue table. */
export function TicketTable({
  tickets,
  caption,
  toolbar,
  schoolName,
}: {
  tickets: Loadable<readonly SupportTicket[]>;
  caption: string;
  /** Filters above the rows, inside the table card (docs/17 §4.3). */
  toolbar?: ReactNode;
  schoolName?: (tenantId: string) => string;
}) {
  const t = useTranslations("platform.support");
  const columns: ColumnV2<SupportTicket>[] = [
    {
      key: "number",
      header: t("colSubject"),
      name: t("colSubject"),
      cell: (row) => (
        <span className="block min-w-60">
          <Link
            href={`/platform/support/${row.id}`}
            className="font-semibold text-primary underline-offset-4 hover:underline"
          >
            {row.subject}
          </Link>
          <span className="block font-mono text-xs break-anywhere text-ink-muted">
            <span className="sr-only">{t("colNumber")}: </span>
            {row.number}
          </span>
        </span>
      ),
    },
    ...(schoolName
      ? [
          {
            key: "school",
            header: t("colSchool"),
            cell: (row: SupportTicket) => (
              <span className="block min-w-40">{schoolName(row.tenant_id)}</span>
            ),
          },
        ]
      : []),
    {
      key: "priority",
      header: t("colPriority"),
      cell: (row) => <PriorityBadge priority={row.priority} />,
    },
    {
      key: "sla",
      header: t("colSla"),
      cell: (row) => (
        <MonoTime
          value={row.first_responded_at ? row.resolution_due_at : row.first_response_due_at}
        />
      ),
    },
    { key: "status", header: t("colStatus"), cell: (row) => <StatusBadge ticket={row} /> },
    {
      key: "updated",
      header: t("colUpdated"),
      cell: (row) => <MonoTime value={row.updated_at} />,
    },
  ];
  return (
    <DataTableV2
      id="platform.tickets"
      // Phones: one card per row (docs/17 §5.7).
      stacked
      toolbar={toolbar}
      caption={caption}
      captionHidden
      columns={columns}
      state={tickets}
      rowKey={(row) => row.id}
      emptyTitle={t("emptyTitle")}
      emptyBody={t("emptyBody")}
    />
  );
}

export interface TicketFilters {
  status?: string;
  priority?: string;
  mine?: boolean;
}

/** Channels an operator logs a ticket from; the school's own tickets come in as `app`. */
const OPERATOR_CHANNELS = ["email", "phone", "whatsapp"] as const;
/** Channels a ticket can show: the operator ones plus "app" (opened by the school). */
const SHOWN_CHANNELS = ["app", ...OPERATOR_CHANNELS] as const;

const newTicketSchema = z.object({
  tenant_id: uuid,
  channel: z.enum(OPERATOR_CHANNELS, { error: "chooseOption" }),
  category: z.enum(TICKET_CATEGORIES, { error: "chooseOption" }),
  priority: z.enum(TICKET_PRIORITIES, { error: "chooseOption" }),
  subject: text(200),
  body: text(4000),
});

/** FR-PLT-027 (docs/16 §5.14): the operator queue with filters. */
export function PlatformSupportScreen({ filters = {} }: { filters?: TicketFilters }) {
  const t = useTranslations("platform.support");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.ticket");
  const tprio = useTranslations("status.priority");
  const tcat = useTranslations("support.categories");
  const api = useBffClient("operator");
  const access = useOperatorAccess();
  const me = access.me;
  const can = useCan();
  const { nameOf, schools } = useSchoolDirectory();
  const query = {
    limit: 200,
    ...(filters.status ? { status: filters.status } : {}),
    ...(filters.priority ? { priority: filters.priority } : {}),
    ...(filters.mine && me ? { assigned_to: me.operator_id } : {}),
  };
  const { rows: tickets, pager } = usePagedList(
    [...PK.tickets, "list", query],
    (cursor) =>
      unwrap(
        api.GET("/api/v1/platform/support/tickets", {
          params: { query: { ...query, ...(cursor ? { cursor } : {}) } },
        }),
      ),
    { enabled: !filters.mine || me !== undefined },
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={
          can("platform.support.manage") ? (
            <ActionDialog
              triggerLabel={t("newTicket")}
              triggerVariant="primary"
              title={t("newTicketTitle")}
              description={t("newTicketBody")}
              confirmLabel={t("newTicket")}
              schema={newTicketSchema}
              invalidate={[PK.tickets, PK.dashboard]}
              submit={(data, key) =>
                unwrap(
                  api.POST("/api/v1/platform/support/tickets", {
                    params: { header: { "Idempotency-Key": key } },
                    body: data,
                  }),
                )
              }
            >
              {(errors) => (
                <>
                  <StudentDataWarning />
                  <SchoolField
                    name="tenant_id"
                    label={t("colSchool")}
                    error={errors.tenant_id}
                    schools={schools}
                  />
                  <div className="grid gap-4 sm:grid-cols-2">
                    <SelectField
                      name="channel"
                      label={t("channel")}
                      error={errors.channel}
                      defaultValue="email"
                      options={OPERATOR_CHANNELS.map((value) => ({
                        value,
                        label: t(`channels.${value}`),
                      }))}
                    />
                    <SelectField
                      name="category"
                      label={t("category")}
                      error={errors.category}
                      defaultValue="other"
                      options={TICKET_CATEGORIES.map((value) => ({ value, label: tcat(value) }))}
                    />
                    <SelectField
                      name="priority"
                      label={t("colPriority")}
                      error={errors.priority}
                      defaultValue="p3"
                      options={TICKET_PRIORITIES.map((value) => ({ value, label: tprio(value) }))}
                    />
                  </div>
                  <TextField
                    name="subject"
                    label={t("colSubject")}
                    error={errors.subject}
                    maxLength={200}
                  />
                  <TextAreaField
                    name="body"
                    label={t("message")}
                    error={errors.body}
                    maxLength={4000}
                    rows={5}
                  />
                </>
              )}
            </ActionDialog>
          ) : undefined
        }
      />
      <StudentDataWarning />
      {filters.mine ? <OperatorAccessError access={access} /> : null}
      <TicketTable
        toolbar={
          <FilterCard
            bare
            clearHref={
              filters.status || filters.priority || filters.mine ? "/platform/support" : undefined
            }
            path="/platform/support"
            active={activeFilters([
              {
                param: "status",
                raw: filters.status ?? "",
                label: t("colStatus"),
                value: knownLabel(TICKET_STATUSES, filters.status ?? "", tstatus),
              },
              {
                param: "priority",
                raw: filters.priority ?? "",
                label: t("colPriority"),
                value: knownLabel(TICKET_PRIORITIES, filters.priority ?? "", tprio),
              },
              filters.mine && {
                param: "mine",
                raw: "true",
                label: t("assignedToMe"),
                value: tc("yes"),
              },
            ])}
          >
            <SelectField
              name="status"
              label={t("colStatus")}
              placeholder={tc("all")}
              defaultValue={filters.status ?? ""}
              options={TICKET_STATUSES.map((value) => ({ value, label: tstatus(value) }))}
              className="w-52"
            />
            <SelectField
              name="priority"
              label={t("colPriority")}
              placeholder={tc("all")}
              defaultValue={filters.priority ?? ""}
              options={TICKET_PRIORITIES.map((value) => ({ value, label: tprio(value) }))}
              className="w-44"
            />
            <label className="flex min-h-10 items-center gap-2 text-sm">
              <input
                type="checkbox"
                name="mine"
                value="true"
                defaultChecked={filters.mine ?? false}
                className="size-4 accent-primary"
              />
              {t("assignedToMe")}
            </label>
          </FilterCard>
        }
        // "Assigned to me" needs to know who is asking (FR-PLT-146).
        tickets={filters.mine && access.failed ? loadError : tickets}
        caption={t("title")}
        schoolName={nameOf}
      />
      <CursorPagination label={t("pagesLabel")} pageSize={query.limit} {...pager} />
    </div>
  );
}

const replySchema = z.object({ body: text(4000), internal_note: checkbox });

/** One ticket: thread, reply or internal note, status, priority, assignee, PII flag. */
export function PlatformTicketScreen({ ticketId }: { ticketId: string }) {
  const t = useTranslations("platform.support");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.ticket");
  const tprio = useTranslations("status.priority");
  const te = useTranslations("errors");
  const tcat = useTranslations("support.categories");
  const api = useBffClient("operator");
  const me = useOperatorMe();
  const can = useCan();
  const { nameOf } = useSchoolDirectory();
  const key = [...PK.tickets, ticketId];
  const ticket = useApiQuery(key, () =>
    unwrap(
      api.GET("/api/v1/platform/support/tickets/{ticket_id}", {
        params: { path: { ticket_id: ticketId } },
      }),
    ),
  );
  const manage = can("platform.support.manage");

  const reply = useApiForm({
    schema: replySchema,
    invalidate: [PK.tickets],
    // Idempotency-Key: a retry after a lost response never posts the reply twice.
    submit: (data, idempotencyKey) =>
      unwrap(
        api.POST("/api/v1/platform/support/tickets/{ticket_id}/messages", {
          params: {
            path: { ticket_id: ticketId },
            header: { "Idempotency-Key": idempotencyKey },
          },
          body: data,
        }),
      ),
    onSuccess: (_result, form) => form.reset(),
  });

  const patchSchema = z.object({
    status: z.enum(TICKET_STATUSES, { error: "chooseOption" }),
    priority: z.enum(TICKET_PRIORITIES, { error: "chooseOption" }),
    assigned: z.enum(["keep", "me", "none"]),
    personal_data_flagged: checkbox,
  });
  const current = ticket.status === "ready" ? ticket.data : null;
  const update = useApiForm({
    schema: patchSchema,
    invalidate: [PK.tickets, PK.dashboard],
    submit: (data) => {
      if (!current) return Promise.reject(new Error("not loaded"));
      const assigned_to =
        data.assigned === "me"
          ? (me?.operator_id ?? null)
          : data.assigned === "none"
            ? null
            : current.assigned_to;
      return unwrap(
        api.PATCH("/api/v1/platform/support/tickets/{ticket_id}", {
          params: {
            path: { ticket_id: ticketId },
            header: { "If-Match": ifMatch(current.version) },
          },
          body: {
            ...(data.status !== current.status ? { status: data.status } : {}),
            priority: data.priority,
            assigned_to,
            personal_data_flagged: data.personal_data_flagged,
          },
        }),
      );
    },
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
  const assignee =
    data.assigned_to === null
      ? t("unassigned")
      : data.assigned_to === me?.operator_id
        ? t("assignedMe")
        : (data.assigned_to_name ?? data.assigned_to.slice(0, 8));

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={data.number}
        title={data.subject}
        description={nameOf(data.tenant_id)}
        breadcrumb={[
          { label: tn("dashboard"), href: "/platform" },
          { label: tn("support"), href: "/platform/support" },
          { label: data.number },
        ]}
        badge={
          <span className="flex flex-wrap items-center gap-2">
            <StatusBadge ticket={data} />
            <PriorityBadge priority={data.priority} />
          </span>
        }
      />
      <StudentDataWarning />
      {data.personal_data_flagged ? (
        <Alert tone="danger" title={t("flaggedTitle")}>
          {t("flaggedBody")}
        </Alert>
      ) : null}
      <div className="grid gap-6 xl:grid-cols-[2fr_1fr]">
        <Card title={t("thread")}>
          <TicketThread ticket={data} />
          {manage && data.status !== "closed" ? (
            <form
              noValidate
              onSubmit={reply.onSubmit}
              className="mt-6 space-y-3 border-t border-border pt-4"
            >
              <TextAreaField
                name="body"
                label={t("reply")}
                hint={t("replyHint")}
                error={reply.errors.body}
                maxLength={4000}
                rows={4}
              />
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" name="internal_note" className="size-4 accent-primary" />
                {t("internalNote")}
              </label>
              <ApiErrorAlert error={reply.error} />
              <div className="flex justify-end">
                <Button type="submit" disabled={reply.pending}>
                  {reply.pending ? tc("working") : t("send")}
                </Button>
              </div>
            </form>
          ) : null}
        </Card>
        <Card title={t("details")}>
          <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
            <dt className="text-ink-muted">{t("colPriority")}</dt>
            <dd>
              <PriorityBadge priority={data.priority} />
            </dd>
            <dt className="text-ink-muted">{t("category")}</dt>
            <dd>
              {(TICKET_CATEGORIES as readonly string[]).includes(data.category)
                ? tcat(data.category as (typeof TICKET_CATEGORIES)[number])
                : data.category}
            </dd>
            <dt className="text-ink-muted">{t("channel")}</dt>
            <dd>
              {(SHOWN_CHANNELS as readonly string[]).includes(data.channel)
                ? t(`channels.${data.channel as (typeof SHOWN_CHANNELS)[number]}`)
                : data.channel}
            </dd>
            <dt className="text-ink-muted">{t("assignee")}</dt>
            <dd>{assignee}</dd>
          </dl>
          <h3 className="mt-6 mb-3 font-semibold text-ink">{t("lifecycle.title")}</h3>
          <TicketLifecycle ticket={data} />
          {manage ? (
            <form
              // A reply, or someone else, can move the ticket on (open to in progress): the
              // fields then show the ticket as it is, not as it was when the page opened.
              key={data.version}
              noValidate
              onSubmit={update.onSubmit}
              className="mt-6 space-y-3 border-t border-border pt-4"
            >
              <SelectField
                name="status"
                label={t("colStatus")}
                defaultValue={data.status}
                error={update.errors.status}
                options={TICKET_STATUSES.map((value) => ({ value, label: tstatus(value) }))}
              />
              <SelectField
                name="priority"
                label={t("colPriority")}
                defaultValue={known(priorityTone, data.priority) ?? "p3"}
                error={update.errors.priority}
                options={TICKET_PRIORITIES.map((value) => ({ value, label: tprio(value) }))}
              />
              <SelectField
                name="assigned"
                label={t("assignee")}
                defaultValue="keep"
                options={[
                  { value: "keep", label: t("assignKeep", { name: assignee }) },
                  { value: "me", label: t("assignMe") },
                  { value: "none", label: t("unassigned") },
                ]}
              />
              <label className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox"
                  name="personal_data_flagged"
                  defaultChecked={data.personal_data_flagged}
                  className="mt-1 size-4 accent-primary"
                />
                {t("flagPersonalData")}
              </label>
              <ApiErrorAlert error={update.error} />
              <div className="flex justify-end">
                <Button type="submit" variant="secondary" disabled={update.pending}>
                  {update.pending ? tc("working") : tc("save")}
                </Button>
              </div>
            </form>
          ) : null}
        </Card>
      </div>
    </div>
  );
}

/**
 * Ticket lifecycle from its own timestamps: opened, first response (or when it is due),
 * resolved (or when it is due) and closed. SLA due times come from the API.
 */
function TicketLifecycle({ ticket }: { ticket: SupportTicket }) {
  const t = useTranslations("platform.support.lifecycle");
  const step = (id: string, title: string, at: string | null, due?: string): TimelineItem => ({
    id,
    title,
    status: at ? "done" : "pending",
    statusLabel: at ? t("done") : t("pending"),
    time: at ? (
      <MonoTime value={at} />
    ) : due ? (
      <span>
        {t("dueBy")} <MonoTime value={due} />
      </span>
    ) : undefined,
  });
  const items: TimelineItem[] = [
    step("opened", t("opened"), ticket.created_at),
    step("responded", t("responded"), ticket.first_responded_at, ticket.first_response_due_at),
    step("resolved", t("resolved"), ticket.resolved_at, ticket.resolution_due_at),
    step("closed", t("closed"), ticket.closed_at),
  ];
  const firstPending = items.findIndex((item) => item.status === "pending");
  const current = items[firstPending];
  if (current) {
    current.status = "current";
    current.statusLabel = t("next");
  }
  return <Timeline items={items} label={t("title")} />;
}
