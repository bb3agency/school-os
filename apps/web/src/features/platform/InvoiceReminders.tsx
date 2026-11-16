"use client";

import type { components, Invoice } from "@schoolos/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { DataTableV2 } from "@/components/console/DataTableV2";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import type { Column } from "@/components/ui/Table";
import { Value } from "@/components/ui/Value";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatDate } from "@/lib/format";
import { reason } from "@/lib/validation";
import * as z from "@/lib/zod";
import { PK, useCan } from "./data";
import { MonoTime } from "./pills";
import { ReasonField } from "./SubscriptionActions";

type Schemas = components["schemas"];
export type InvoiceReminders = Schemas["InvoiceRemindersOut"];
export type InvoiceReminderStep = Schemas["InvoiceReminderStepOut"];
type StepStatus = InvoiceReminderStep["status"];

/** Step states as status pills (docs/17 §4): sent, maybe sent, refused, to come, not sent. */
const STEP_PILL: Record<StepStatus, PillVariant> = {
  sent: "done",
  outcome_unknown: "review",
  rejected: "negative",
  scheduled: "date",
  not_sent: "tag",
};

/** The steps of `billing.yaml` `billing_emails.invoice_reminders.schedule` with their own copy. */
const KNOWN_STEPS = ["issued", "due_soon", "due_today", "overdue_7", "overdue_14"] as const;

/** A 409 that means the card is stale: show the current state behind the message. */
const STALE = new Set(["invalid_state", "already_paused", "not_paused"]);

/**
 * FR-PLT-067, FR-PLT-068 (docs/16 §5.8b): the invoice's payment reminder e-mails to the school's
 * billing contact, every step with its day and what happened, whether e-mail is set up, and the
 * pause. Operators with `platform.invoices.manage` pause (with a reason) and resume one issued
 * invoice's reminders. No address, subject or body is ever shown: the API keeps none.
 */
export function InvoiceRemindersPanel({ invoice }: { invoice: Invoice }) {
  const t = useTranslations("platform.invoices.reminders");
  const api = useBffClient("operator");
  const queryClient = useQueryClient();
  const can = useCan();
  const manage = can("platform.invoices.manage");
  const key = [...PK.invoices, invoice.id, "reminders"] as const;
  const path = { invoice_id: invoice.id };
  const state = useApiQuery(key, () =>
    unwrap(api.GET("/api/v1/platform/invoices/{invoice_id}/reminders", { params: { path } })),
  );
  const data = state.status === "ready" ? state.data : null;
  const rows =
    state.status === "ready" ? { status: "ready" as const, data: state.data.steps } : state;

  async function act(kind: "pause" | "resume", why?: string): Promise<InvoiceReminders> {
    try {
      return kind === "pause"
        ? await unwrap(
            api.POST("/api/v1/platform/invoices/{invoice_id}/reminders/pause", {
              params: { path },
              body: { reason: why ?? "" },
            }),
          )
        : await unwrap(
            api.POST("/api/v1/platform/invoices/{invoice_id}/reminders/resume", {
              params: { path },
            }),
          );
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 409 && STALE.has(failure.code ?? "")) {
        // The invoice itself may have been paid or voided meanwhile: reload it and the card.
        await queryClient.invalidateQueries({ queryKey: [...PK.invoices, invoice.id] });
      }
      throw failure;
    }
  }

  const stepLabel = (step: InvoiceReminderStep) =>
    (KNOWN_STEPS as readonly string[]).includes(step.key)
      ? t(`step.${step.key as (typeof KNOWN_STEPS)[number]}`)
      : step.key;

  const columns: Column<InvoiceReminderStep>[] = [
    {
      key: "step",
      header: t("colStep"),
      cell: (row) => <span className="font-semibold">{stepLabel(row)}</span>,
    },
    {
      key: "day",
      header: t("colDay"),
      cell: (row) =>
        row.send_on ? (
          <span className="whitespace-nowrap">{formatDate(row.send_on)}</span>
        ) : (
          <span className="text-ink-muted">{t("noDay")}</span>
        ),
    },
    {
      key: "status",
      header: t("colStatus"),
      stack: "wide" as const,
      cell: (row) => (
        <span className="flex min-w-28 flex-col items-start gap-1 sm:max-w-64">
          <Pill variant={STEP_PILL[row.status]}>{t(`status.${row.status}`)}</Pill>
          {row.sent_at ? <MonoTime value={row.sent_at} /> : null}
          {row.status === "outcome_unknown" || row.status === "rejected" ? (
            <span className="text-xs [overflow-wrap:anywhere] text-ink-muted">
              {t(`statusNote.${row.status}`)}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "link",
      header: t("colLink"),
      cell: (row) =>
        row.status === "sent" || row.status === "outcome_unknown" ? (
          <span>{row.with_payment_link ? t("linkYes") : t("linkNo")}</span>
        ) : (
          <Value>{null}</Value>
        ),
    },
  ];

  const canPause = data !== null && !data.paused && invoice.status === "issued";
  const canResume = data !== null && data.paused;

  return (
    <div className="space-y-4">
      <p className="text-sm text-ink-muted">{t("description")}</p>
      {data && !data.enabled ? (
        <Alert tone="info" title={t("emailOffTitle")}>
          {t("emailOffBody")}
        </Alert>
      ) : null}
      {data?.paused ? (
        <Alert tone="warning" title={t("pausedTitle")}>
          <p>
            {t("pausedBy", {
              name: data.paused_by_name ?? t("unknownOperator"),
              date: formatDate(data.paused_at) ?? "",
            })}
          </p>
          {data.pause_reason ? (
            <p className="mt-1 [overflow-wrap:anywhere]">
              {t("pauseReason", { reason: data.pause_reason })}
            </p>
          ) : null}
          <p className="mt-1">{t("pausedNote")}</p>
        </Alert>
      ) : null}
      {manage && data ? (
        // Both dialogs stay mounted, so one that is open keeps its 409 message while the card
        // behind it reloads into the other state.
        <div className={canPause || canResume ? "flex flex-wrap gap-2" : "contents"}>
          <ActionDialog
            triggerLabel={t("pause")}
            triggerHidden={!canPause}
            title={t("pauseTitle")}
            description={t("pauseBody")}
            consequence={t("pauseConsequence")}
            confirmLabel={t("pause")}
            schema={z.object({ reason })}
            invalidate={[key]}
            errorNamespace="platform.invoices.reminders"
            submit={(input) => act("pause", input.reason)}
          >
            {(errors) => <ReasonField error={errors.reason} label={t("reason")} />}
          </ActionDialog>
          <ActionDialog
            triggerLabel={t("resume")}
            triggerHidden={!canResume}
            title={t("resumeTitle")}
            description={t("resumeBody")}
            consequence={t("resumeConsequence")}
            confirmLabel={t("resume")}
            schema={z.object({})}
            invalidate={[key]}
            errorNamespace="platform.invoices.reminders"
            submit={() => act("resume")}
          />
        </div>
      ) : null}
      <DataTableV2
        id="platform.invoice-reminders"
        caption={t("title")}
        captionHidden
        columns={columns}
        state={rows}
        density="compact"
        stacked
        rowKey={(row) => row.key}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
    </div>
  );
}
