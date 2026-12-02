"use client";

import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useRef, useState } from "react";
import * as z from "@/lib/zod";
import { DateField } from "@/components/form/DateField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextAreaField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatInr } from "@/lib/format";
import {
  CHEQUE_READERS,
  CHEQUE_STATUSES,
  depositable,
  DEPOSIT_SLIP_PATH,
  markDeposited,
  markReturned,
  returnable,
  useCheques,
  type Cheque,
  type ChequeStatus,
  type DepositOut,
} from "./cheques";
import { fromPaise, REASON_MAX, toPaise } from "./data";
import { FeesGate, NoAccess, PrintLink } from "./parts";

const STATUS_PILL: Record<ChequeStatus, PillVariant> = {
  received: "review",
  deposited: "progress",
  cleared: "done",
  returned: "sample",
};

const isoDate = z.string().regex(/^\d{4}-\d{2}-\d{2}$/, { error: "invalidDate" });

function DepositDialog({
  chosen,
  today,
  onDone,
}: {
  chosen: readonly Cheque[];
  today: string;
  onDone: (text: string) => void;
}) {
  const t = useTranslations("fees.cheques");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("markDeposited", { count: chosen.length })}
      triggerVariant="primary"
      triggerDisabled={chosen.length === 0}
      title={t("depositTitle", { count: chosen.length })}
      description={t("depositBody")}
      consequence={t("depositConsequence")}
      confirmLabel={t("markDeposited", { count: chosen.length })}
      schema={z.object({ deposited_on: isoDate })}
      invalidate={[["staff", "fees"]]}
      errorNamespace="fees"
      onSuccess={(out: DepositOut) =>
        onDone(t("depositDone", { count: out.deposited, skipped: out.skipped.length }))
      }
      submit={(input) =>
        markDeposited(
          api,
          chosen.map((c) => c.receipt_id),
          input.deposited_on,
        )
      }
    >
      {(errors) => (
        <DateField
          name="deposited_on"
          label={t("depositedOn")}
          defaultValue={today}
          max={today}
          error={errors.deposited_on}
        />
      )}
    </ActionDialog>
  );
}

function ReturnDialog({ cheque, today }: { cheque: Cheque; today: string }) {
  const t = useTranslations("fees.cheques");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("markReturned")}
      triggerSize="sm"
      triggerDescription={t("chequeLabel", { number: cheque.cheque_number })}
      title={t("returnTitle", { number: cheque.cheque_number })}
      description={t("returnBody")}
      consequence={t("returnConsequence")}
      confirmLabel={t("returnConfirm")}
      confirmVariant="danger"
      schema={z.object({
        returned_on: isoDate,
        reason: z
          .string()
          .trim()
          .min(1, { error: "required" })
          .max(REASON_MAX, { error: "tooLong" }),
      })}
      invalidate={[["staff", "fees"]]}
      errorNamespace="fees"
      submit={(input) => markReturned(api, cheque.receipt_id, input)}
    >
      {(errors) => (
        <>
          <DateField
            name="returned_on"
            label={t("returnedOn")}
            defaultValue={today}
            max={today}
            error={errors.returned_on}
          />
          <TextAreaField
            name="reason"
            label={t("returnReason")}
            hint={t("returnReasonHint")}
            defaultValue={t("returnReasonDefault")}
            error={errors.reason}
            maxLength={REASON_MAX}
            rows={3}
          />
        </>
      )}
    </ActionDialog>
  );
}

function ChequesTable({
  items,
  selected,
  onToggle,
  onToggleAll,
  canReturn,
  today,
}: {
  items: readonly Cheque[];
  selected: ReadonlySet<string>;
  onToggle: (id: string) => void;
  /** Every cheque at the school at once: the whole day's cheques go to the bank together. */
  onToggleAll: () => void;
  canReturn: boolean;
  today: string;
}) {
  const t = useTranslations("fees.cheques");
  const locale = useLocale() as Locale;
  const waiting = depositable(items);
  const ticked = waiting.filter((c) => selected.has(c.receipt_id)).length;
  const all = useRef<HTMLInputElement | null>(null);
  useEffect(() => {
    if (all.current) all.current.indeterminate = ticked > 0 && ticked < waiting.length;
  }, [ticked, waiting.length]);
  return (
    <TableScroll label={t("tableLabel")}>
      <Table>
        <caption className="sr-only">{t("tableCaption")}</caption>
        <THead>
          <Tr>
            <Th>
              {waiting.length > 1 ? (
                <input
                  ref={all}
                  type="checkbox"
                  className="size-5 align-middle"
                  checked={ticked === waiting.length}
                  onChange={onToggleAll}
                  aria-label={t("selectAll", { count: waiting.length })}
                />
              ) : (
                <span className="sr-only">{t("select")}</span>
              )}
            </Th>
            <Th>{t("chequeNo")}</Th>
            <Th numeric>{t("amount")}</Th>
            <Th>{t("bank")}</Th>
            <Th>{t("receipt")}</Th>
            <Th>{t("student")}</Th>
            <Th>{t("status")}</Th>
            <Th>
              <span className="sr-only">{t("actions")}</span>
            </Th>
          </Tr>
        </THead>
        <TBody>
          {items.map((c) => {
            const canDeposit = c.cheque_status === "received" && c.receipt_status === "issued";
            return (
              <Tr key={c.receipt_id}>
                <Td>
                  {canDeposit ? (
                    <input
                      type="checkbox"
                      className="size-5"
                      checked={selected.has(c.receipt_id)}
                      onChange={() => onToggle(c.receipt_id)}
                      aria-label={t("chequeLabel", { number: c.cheque_number })}
                    />
                  ) : null}
                </Td>
                <Td className="num">{c.cheque_number}</Td>
                <Td numeric>{formatInr(c.amount, locale)}</Td>
                <Td>{c.bank_name}</Td>
                <Td>
                  <Link href={`/fees/receipts/${c.receipt_id}`}>{c.receipt_number}</Link>
                  <span className="block text-sm text-ink-muted">{formatDate(c.receipt_date)}</span>
                </Td>
                <Td>
                  {c.student_name}
                  <span className="block text-sm text-ink-muted">{c.class_section}</span>
                </Td>
                <Td>
                  <Pill variant={STATUS_PILL[c.cheque_status]}>
                    {t(`statuses.${c.cheque_status}`)}
                  </Pill>
                  <span className="block text-sm text-ink-muted">
                    {c.cheque_status === "deposited" && c.deposited_on
                      ? t("depositedOnText", { date: formatDate(c.deposited_on) ?? "" })
                      : c.cheque_status === "cleared" && c.cleared_on
                        ? t("clearedOnText", { date: formatDate(c.cleared_on) ?? "" })
                        : c.cheque_status === "returned" && c.returned_on
                          ? t("returnedOnText", { date: formatDate(c.returned_on) ?? "" })
                          : c.deposit_overdue
                            ? t("overdue")
                            : null}
                  </span>
                  {c.receipt_status === "cancelled" ? (
                    <span className="block text-sm text-ink-muted">{t("receiptCancelled")}</span>
                  ) : null}
                </Td>
                <Td>
                  {canReturn && returnable(c) && c.cheque_status !== "returned" ? (
                    <ReturnDialog cheque={c} today={today} />
                  ) : null}
                </Td>
              </Tr>
            );
          })}
        </TBody>
      </Table>
    </TableScroll>
  );
}

/**
 * `/fees/cheques` (FM-08; FR-FEE-131..141): the cheques received at the counter and where each
 * one is. The counter ticks cheques and marks them deposited, prints the day's deposit list for
 * the bank's pay-in slip; a reconciler marks a returned cheque, which raises a
 * `cheque_dishonoured` cancellation request for a checker. Cleared comes only from a bank
 * statement a person confirmed (Reconcile UPI and bank).
 */
export function ChequesScreen() {
  const t = useTranslations("fees.cheques");
  const tn = useTranslations("school.nav");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = CHEQUE_READERS.some((p) => can(p));
  const [status, setStatus] = useState<ChequeStatus | "">("");
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [notice, setNotice] = useState<string | null>(null);
  const cheques = useCheques(status, me !== undefined && allowed);
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  const today = cheques.status === "ready" ? cheques.data.as_of : "";
  const chosen = useMemo(
    () =>
      cheques.status === "ready"
        ? depositable(cheques.data.items).filter((c) => selected.has(c.receipt_id))
        : [],
    [cheques, selected],
  );
  if (me === undefined) return header;
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }
  function toggle(id: string) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  return (
    <div className="space-y-5">
      {header}
      <FeesGate data={cheques}>
        {(list) => (
          <Card
            title={t("listTitle", {
              from: formatDate(list.date_from) ?? "",
              to: formatDate(list.date_to) ?? "",
            })}
            description={t("clearedNote")}
            actions={
              <div className="flex flex-wrap gap-2">
                {can("fee.collect") ? (
                  <DepositDialog
                    chosen={chosen}
                    today={list.as_of}
                    onDone={(text) => {
                      setNotice(text);
                      setSelected(new Set());
                    }}
                  />
                ) : null}
                <PrintLink path={`${DEPOSIT_SLIP_PATH}?day=${today}`} label={t("printSlip")} />
              </div>
            }
          >
            <div className="space-y-4">
              {notice ? (
                <Alert tone="success" live>
                  {notice}
                </Alert>
              ) : null}
              <SegmentedControl
                legend={t("filter")}
                value={status === "" ? "all" : status}
                onValueChange={(value) => {
                  setStatus(CHEQUE_STATUSES.find((s) => s === value) ?? "");
                  setSelected(new Set());
                }}
                options={[
                  { value: "all", label: t("allStatuses") },
                  ...CHEQUE_STATUSES.map((s) => ({
                    value: s,
                    label: t("statusCount", {
                      status: t(`statuses.${s}`),
                      count: formatCount(list.counts[s] ?? 0, locale) ?? "0",
                    }),
                  })),
                ]}
              />
              {chosen.length > 0 ? (
                <p role="status" className="num text-sm font-semibold text-ink">
                  {t("chosenTotal", {
                    count: chosen.length,
                    amount:
                      formatInr(
                        fromPaise(chosen.reduce((sum, c) => sum + (toPaise(c.amount) ?? 0), 0)),
                        locale,
                      ) ?? "",
                  })}
                </p>
              ) : null}
              {list.truncated ? <Alert tone="warning">{t("truncated")}</Alert> : null}
              {list.items.length === 0 ? (
                <p>{t("empty")}</p>
              ) : (
                <ChequesTable
                  items={list.items}
                  selected={selected}
                  onToggle={toggle}
                  onToggleAll={() => {
                    const waiting = depositable(list.items).map((c) => c.receipt_id);
                    setSelected(chosen.length === waiting.length ? new Set() : new Set(waiting));
                  }}
                  canReturn={can("fee.reconcile")}
                  today={list.as_of}
                />
              )}
            </div>
          </Card>
        )}
      </FeesGate>
    </div>
  );
}
