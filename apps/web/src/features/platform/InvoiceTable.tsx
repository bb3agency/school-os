"use client";

import type { ReactNode } from "react";

import { PAYMENT_METHODS, type Invoice } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import * as z from "@/lib/zod";
import { DateField } from "@/components/form/DateField";
import { MoneyField } from "@/components/form/MoneyField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { SelectField } from "@/components/ui/Select";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { Value } from "@/components/ui/Value";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { todayInIndia } from "@/lib/days";
import { formatDate, formatInr, formatLastDay } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { PAYMENT_REFERENCE_PATTERN } from "@/lib/patterns";
import { isoDate, money, optionalMoney, optionalText, reason, requiredInt } from "@/lib/validation";
import { Link } from "@/i18n/navigation";
import { PK, ifMatch, useCan } from "./data";
import { GROUP_KEYS } from "./groups/data";
import { InvoiceDownload } from "./InvoiceDownload";
import { Figure } from "./pills";
import { ReasonField } from "./SubscriptionActions";

// A payment or reversal re-settles the invoice and can move the subscription in or out of
// past due (billing._settle), so the subscriptions list reloads too.
// Discarding or voiding a school group's invoice frees its schools for the next one.
const INVALIDATE = [
  PK.invoices,
  PK.subscriptions,
  PK.tenants,
  PK.dashboard,
  GROUP_KEYS.all,
] as const;

/** Invoice workflow as pills: draft, issued (awaiting payment), paid, void. */
const INVOICE_PILL: Record<Invoice["status"], PillVariant> = {
  draft: "tag",
  issued: "review",
  paid: "done",
  void: "negative",
};

export function InvoiceStatusPill({ status }: { status: Invoice["status"] }) {
  const t = useTranslations("status.invoice");
  return <Pill variant={INVOICE_PILL[status]}>{t(status)}</Pill>;
}

const paymentSchema = z.object({
  method: z.enum(PAYMENT_METHODS, { error: "chooseOption" }),
  amount_inr: money,
  tds_inr: optionalMoney,
  received_on: isoDate,
  reference: z.string().trim().regex(PAYMENT_REFERENCE_PATTERN, { error: "invalidReference" }),
  notes: optionalText(500),
});

/** Invoice number, or "Draft" until it is issued (numbers are assigned on issue). */
export function InvoiceNumber({ invoice }: { invoice: Invoice }) {
  const t = useTranslations("platform.invoices");
  return invoice.invoice_number ? (
    <span className="inline-block max-w-44 min-w-36 font-mono text-xs break-anywhere">
      {invoice.invoice_number}
    </span>
  ) : (
    <span className="text-ink-muted">{t("draftNumber")}</span>
  );
}

/** The draft's `version` when the dialog opened: only the draft that was read is issued (a number
 * is used for good) or discarded; one changed meanwhile answers 412 (FR-PLT-140). */
const draftSchema = z.object({ version: requiredInt(1, 2_147_483_647) });
const versionField = (row: Invoice) => (
  <input type="hidden" name="version" defaultValue={row.version} />
);

/**
 * FR-PLT-015..019 (docs/16 §5.8–5.9): invoices with issue, record payment (incl. TDS),
 * void with reason and discard draft. Money is shown exactly as the API sends it.
 */
export function InvoiceTable({
  invoices,
  schoolName,
  caption,
  toolbar,
}: {
  invoices: Loadable<readonly Invoice[]>;
  /** Omit on a single school's page. */
  schoolName?: (tenantId: string) => string;
  caption: string;
  /** Filters above the rows, inside the table card (docs/17 §4.3). */
  toolbar?: ReactNode;
}) {
  const t = useTranslations("platform.invoices");
  const tm = useTranslations("platform.invoices.methods");
  const locale = useLocale();
  const api = useBffClient("operator");
  const can = useCan();
  const manage = can("platform.invoices.manage");
  // A support agent sees a school's invoices on its page but may not open one (FR-QA5-089).
  const open = can("platform.invoices.read");
  const money = (value: string) => (
    <Figure>
      <Value>{formatInr(value, locale)}</Value>
    </Figure>
  );

  function actions(row: Invoice) {
    const path = { invoice_id: row.id };
    const label = row.invoice_number ?? `${t("draftNumber")} ${formatDate(row.period_start) ?? ""}`;
    if (!manage) return <InvoiceDownload invoice={row} label={label} />;
    return (
      <div className="relative flex flex-wrap items-start gap-2">
        <InvoiceDownload invoice={row} label={label} />
        {row.status === "draft" ? (
          <>
            <ActionDialog
              triggerLabel={t("issue")}
              triggerSize="sm"
              triggerDescription={label}
              title={t("issueTitle")}
              description={t("issueBody")}
              confirmLabel={t("issue")}
              schema={draftSchema}
              invalidate={INVALIDATE}
              submit={(data) =>
                unwrap(
                  api.POST("/api/v1/platform/invoices/{invoice_id}/issue", {
                    params: { path, header: { "If-Match": ifMatch(data.version) } },
                  }),
                )
              }
            >
              {() => versionField(row)}
            </ActionDialog>
            <ActionDialog
              triggerLabel={t("discard")}
              triggerSize="sm"
              triggerVariant="ghost"
              triggerDescription={label}
              title={t("discardTitle")}
              description={t("discardBody")}
              confirmLabel={t("discard")}
              confirmVariant="danger"
              schema={draftSchema}
              invalidate={INVALIDATE}
              submit={(data) =>
                unwrap(
                  api.DELETE("/api/v1/platform/invoices/{invoice_id}", {
                    params: { path, header: { "If-Match": ifMatch(data.version) } },
                  }),
                )
              }
            >
              {() => versionField(row)}
            </ActionDialog>
          </>
        ) : null}
        {row.status === "issued" ? (
          <>
            <ActionDialog
              triggerLabel={t("recordPayment")}
              triggerSize="sm"
              triggerDescription={label}
              title={t("recordPaymentTitle")}
              description={t("recordPaymentBody", {
                balance: formatInr(row.balance_due_inr, locale) ?? "",
              })}
              confirmLabel={t("recordPayment")}
              schema={paymentSchema}
              invalidate={INVALIDATE}
              submit={(data, key) =>
                unwrap(
                  api.POST("/api/v1/platform/invoices/{invoice_id}/payments", {
                    params: { path, header: { "Idempotency-Key": key } },
                    body: {
                      method: data.method,
                      amount_inr: data.amount_inr,
                      tds_inr: data.tds_inr ?? "0",
                      received_on: data.received_on,
                      reference: data.reference,
                      notes: data.notes,
                    },
                  }),
                )
              }
            >
              {(errors) => (
                <>
                  <SelectField
                    name="method"
                    label={t("method")}
                    error={errors.method}
                    defaultValue="bank_transfer"
                    options={PAYMENT_METHODS.map((value) => ({ value, label: tm(value) }))}
                  />
                  <div className="grid gap-4 md:grid-cols-2">
                    <MoneyField
                      name="amount_inr"
                      label={t("amount")}
                      hint={t("amountHint")}
                      error={errors.amount_inr}
                      defaultValue={row.balance_due_inr}
                    />
                    <MoneyField
                      name="tds_inr"
                      label={t("tds")}
                      hint={t("tdsHint")}
                      error={errors.tds_inr}
                    />
                    <DateField
                      name="received_on"
                      label={t("receivedOn")}
                      error={errors.received_on}
                      defaultValue={todayInIndia()}
                      max={todayInIndia()}
                    />
                    <TextField
                      name="reference"
                      label={t("reference")}
                      hint={t("referenceHint")}
                      error={errors.reference}
                      maxLength={64}
                      autoComplete="off"
                    />
                  </div>
                  <TextAreaField
                    name="notes"
                    label={t("notes")}
                    error={errors.notes}
                    maxLength={500}
                    rows={2}
                  />
                </>
              )}
            </ActionDialog>
            {row.amount_paid_inr === "0.00" || Number(row.amount_paid_inr) === 0 ? (
              <ActionDialog
                triggerLabel={t("void")}
                triggerSize="sm"
                triggerVariant="ghost"
                triggerDescription={label}
                title={t("voidTitle")}
                description={t("voidBody")}
                confirmLabel={t("void")}
                confirmVariant="danger"
                schema={z.object({ reason })}
                invalidate={INVALIDATE}
                submit={(data) =>
                  unwrap(
                    api.POST("/api/v1/platform/invoices/{invoice_id}/void", {
                      params: { path },
                      body: { reason: data.reason },
                    }),
                  )
                }
              >
                {(errors) => <ReasonField error={errors.reason} />}
              </ActionDialog>
            ) : null}
          </>
        ) : null}
      </div>
    );
  }

  // What is asked of the person first, on the screen without scrolling; how the tax is made up
  // is on the invoice's own page and one press away under "Columns".
  const columns: ColumnV2<Invoice>[] = [
    {
      key: "number",
      header: t("colNumber"),
      cell: (row) =>
        !open ? (
          <InvoiceNumber invoice={row} />
        ) : (
          <Link
            href={`/platform/invoices/${row.id}`}
            className="text-primary underline-offset-4 hover:underline"
            aria-label={t("openInvoice", {
              number:
                row.invoice_number ?? `${t("draftNumber")} ${formatDate(row.period_start) ?? ""}`,
            })}
          >
            <InvoiceNumber invoice={row} />
          </Link>
        ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <InvoiceStatusPill status={row.status} />,
    },
    ...(schoolName
      ? [
          {
            key: "school",
            header: t("colSchool"),
            cell: (row: Invoice) => (
              <span className="block min-w-44">
                {row.tenant_id ? schoolName(row.tenant_id) : t("groupInvoice")}
              </span>
            ),
          },
        ]
      : []),
    {
      key: "balance",
      header: t("colBalance"),
      numeric: true,
      stack: "aside",
      cell: (row) => <strong className="font-semibold">{money(row.balance_due_inr)}</strong>,
    },
    {
      key: "due",
      header: t("colDue"),
      cell: (row) => (
        <span className="num whitespace-nowrap">
          <Value>{formatDate(row.due_date)}</Value>
          {row.status === "issued" && row.due_date && row.due_date < todayInIndia() ? (
            <span className="block text-xs font-semibold text-danger">{t("overdue")}</span>
          ) : null}
        </span>
      ),
    },
    // Nothing to press for an operator who may neither change nor download one (FR-SHW-013).
    ...(open || manage
      ? [{ key: "actions", header: t("colActions"), cell: actions, stack: "actions" as const }]
      : []),
    {
      key: "total",
      header: t("colTotal"),
      numeric: true,
      cell: (row) => money(row.total_inr),
    },
    {
      key: "period",
      defaultHidden: true,
      header: t("colPeriod"),
      cell: (row) => (
        <span className="num whitespace-nowrap">
          {t("periodValue", {
            from: formatDate(row.period_start) ?? "",
            to: formatLastDay(row.period_end) ?? "",
          })}
        </span>
      ),
    },
    {
      key: "issued",
      defaultHidden: true,
      header: t("colIssued"),
      cell: (row) => <Value>{formatDate(row.issue_date)}</Value>,
    },
    {
      key: "taxable",
      defaultHidden: true,
      header: t("colSubtotal"),
      numeric: true,
      cell: (row) => money(row.taxable_value_inr),
    },
    {
      key: "gst",
      defaultHidden: true,
      header: t("colGst"),
      numeric: true,
      cell: (row) => (
        <span className="flex flex-col items-end">
          {money((Number(row.cgst_inr) + Number(row.sgst_inr) + Number(row.igst_inr)).toFixed(2))}
          {Number(row.igst_inr) > 0 ? (
            <span className="text-xs whitespace-nowrap text-ink-muted">
              {t("gstSplitInter", { igst: formatInr(row.igst_inr, locale) ?? "" })}
            </span>
          ) : Number(row.cgst_inr) + Number(row.sgst_inr) > 0 ? (
            <span className="text-xs whitespace-nowrap text-ink-muted">
              {t("gstSplitIntra", {
                cgst: formatInr(row.cgst_inr, locale) ?? "",
                sgst: formatInr(row.sgst_inr, locale) ?? "",
              })}
            </span>
          ) : null}
        </span>
      ),
    },
  ];

  return (
    <DataTableV2
      id="platform.invoices"
      toolbar={toolbar}
      stacked
      caption={caption}
      captionHidden
      columns={columns}
      state={invoices}
      rowKey={(row) => row.id}
      emptyTitle={t("emptyTitle")}
      emptyBody={t("emptyBody")}
    />
  );
}
