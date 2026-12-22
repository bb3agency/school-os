"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useMemo } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate, formatInr } from "@/lib/format";
import { printPage } from "@/lib/print-page";
import {
  COLLECT,
  CONCESSION_APPROVE,
  CONCESSION_REQUEST,
  FINANCE_READ,
  fromPaise,
  KEYS,
  MANAGE,
  printHref,
  REASON_MAX,
  REASON_MIN,
  toPaise,
  useAccount,
  type Account,
  type DueLine,
  exactAmount,
} from "./data";
import { PaymentLinks } from "@/features/payments/PaymentLinks";
import { FeeRemindersDialog, useCanSendFeeReminders } from "@/features/messaging/FeeReminders";
import { MessageHistory } from "@/features/messaging/MessagesScreen";
import { AccountAutopayPanel } from "./AutopayScreen";
import { FinancingPanel } from "./FinancingPanel";
import { FollowupPanel } from "./FollowupPanel";
import { FOLLOWUP_READ } from "./followups";
import { SponsorshipPanel } from "./SponsorshipPanel";
import { TaxCertificatePanel } from "./TaxCertificates";
import { READ as MESSAGE_READ, type FeeReminderSelection } from "@/features/messaging/data";
import {
  Amount,
  CreditNote,
  DecisionNote,
  FeesGate,
  MoreActions,
  NoAccess,
  RequestStatusPill,
  type DialogControl,
  type MoreItem,
} from "./parts";

const reason = (z: Zod) =>
  z
    .string()
    .trim()
    .min(1, { error: "required" })
    .min(REASON_MIN, { error: "reasonTooShort" })
    .max(REASON_MAX, { error: "tooLong" });
const lineRef = (z: Zod) => z.string().min(1, { error: "required" });

/** A concession request; a percent above 100 is refused like the API (422 above_100_percent). */
export function concessionSchema(z: Zod) {
  return z
    .object({
      concession_type: z.enum(["sibling", "staff_ward", "merit", "hardship", "rte", "other"]),
      basis: z.enum(["amount", "percent"]),
      value: z
        .string()
        .trim()
        .refine((v) => (toPaise(v) ?? 0) > 0, { error: "invalidAmount" })
        .transform(exactAmount),
      target: lineRef(z),
      reason: reason(z),
    })
    .superRefine((data, context) => {
      if (data.basis === "percent" && (toPaise(data.value) ?? 0) > 100 * 100) {
        context.addIssue({ code: "custom", path: ["value"], message: "invalidPercent" });
      }
    });
}

/** The adjustment reasons in the order the form offers them. */
export const ADJUSTMENT_REASONS = [
  "correction",
  "late_fee_waiver",
  "write_off",
  "concession_reversal",
  "plan_change",
  "other",
] as const;

/**
 * An adjustment request, checked like the API (FR-FEE-009): the late-fee line takes only a
 * late-fee waiver, a waiver reduces (negative amount) and is at most the late fee left
 * (late fee plus waivers already approved on that line; 422 above_late_fee). A write-off
 * ("Written off by management", FM-01, FR-FEE-041) is a negative amount on a fee head of the
 * plan (422 write_off_reduces_due) and never more than the line's due (409
 * adjustment_exceeds_due).
 */
export function adjustmentSchema(z: Zod, lines: readonly DueLine[]) {
  return z
    .object({
      target: lineRef(z),
      amount: z
        .string()
        .trim()
        .refine((v) => (toPaise(v) ?? 0) !== 0, { error: "invalidAmount" })
        .transform(exactAmount),
      reason_code: z.enum(ADJUSTMENT_REASONS),
      reason: reason(z),
    })
    .superRefine((data, context) => {
      const target = parseTarget(data.target);
      const waiver = data.reason_code === "late_fee_waiver";
      if (target.head_id === null && !waiver) {
        context.addIssue({ code: "custom", path: ["reason_code"], message: "lateFeeWaiverOnly" });
        return;
      }
      if (data.reason_code === "write_off") {
        const amount = toPaise(data.amount) ?? 0;
        if (amount >= 0) {
          context.addIssue({ code: "custom", path: ["amount"], message: "writeOffReducesDue" });
          return;
        }
        const line = lines.find(
          (l) => l.head_id === target.head_id && l.instalment_no === target.instalment_no,
        );
        if (line && -amount > (toPaise(line.due) ?? 0)) {
          context.addIssue({ code: "custom", path: ["amount"], message: "writeOffAboveDue" });
        }
        return;
      }
      if (!waiver) return;
      if (target.head_id !== null) {
        context.addIssue({ code: "custom", path: ["target"], message: "waiverOnLateFee" });
        return;
      }
      const amount = toPaise(data.amount) ?? 0;
      if (amount >= 0) {
        context.addIssue({ code: "custom", path: ["amount"], message: "waiverReducesLateFee" });
        return;
      }
      const line = lines.find(
        (l) => l.head_id === null && l.instalment_no === target.instalment_no,
      );
      const left = line ? (toPaise(line.late_fee) ?? 0) + (toPaise(line.adjustment) ?? 0) : 0;
      if (-amount > left) {
        context.addIssue({ code: "custom", path: ["amount"], message: "aboveLateFee" });
      }
    });
}

type ConcessionLine = Pick<DueLine, "instalment_no" | "head_id" | "head_name" | "charged" | "due">;

/** Lines a concession can still lower: a fee head, something charged and something left to pay. */
const open = (lines: readonly ConcessionLine[]) =>
  lines.filter((l) => l.head_id && (toPaise(l.charged) ?? 0) > 0 && (toPaise(l.due) ?? 0) > 0);

/** Every head with two or more open instalments, and (head_id null) all heads together. */
export function wideTargets(
  lines: readonly ConcessionLine[],
): { head_id: string | null; head_name: string | null }[] {
  const rows = open(lines);
  const heads = [...new Map(rows.map((l) => [l.head_id, l.head_name])).entries()];
  return [
    ...(heads.length > 1 ? [{ head_id: null, head_name: null }] : []),
    ...heads
      .filter(([head]) => rows.filter((l) => l.head_id === head).length > 1)
      .map(([head_id, head_name]) => ({ head_id, head_name })),
  ];
}

/** "all", "all:<head>" or "<instalment>:<head>" as the API's targets (FR-FIT-055). */
export function concessionTargets(
  value: string,
  lines: readonly ConcessionLine[],
): { instalment_no: number; head_id: string }[] {
  if (value === "all" || value.startsWith("all:")) {
    const head = value.slice(4);
    return open(lines)
      .filter((l) => head === "" || l.head_id === head)
      .map((l) => ({ instalment_no: l.instalment_no, head_id: l.head_id ?? "" }));
  }
  const one = parseTarget(value);
  return [{ instalment_no: one.instalment_no, head_id: one.head_id ?? "" }];
}

function parseTarget(value: string): { instalment_no: number; head_id: string | null } {
  const [no, head] = value.split(":");
  return { instalment_no: Number(no), head_id: head && head !== "late" ? head : null };
}

/** Sticky last row of a ledger table: stays in view while the rows scroll. */
const TOTAL_CELL = "sticky bottom-0 z-[1] border-t border-border bg-surface-muted font-semibold";
/** Sticky header cells of a ledger that scrolls inside its own box. */
const HEAD_CELL = "sticky top-0 z-[1] bg-surface-muted";

function Statement({ accountId }: { accountId: string }) {
  const t = useTranslations("fees.account");
  const tk = useTranslations("fees.entryKinds");
  const tr = useTranslations("fees.adjustmentReasons");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const data = useApiQuery(KEYS.statement(accountId), () =>
    unwrap(
      api.GET("/api/v1/fees/accounts/{account_id}/statement", {
        params: { path: { account_id: accountId } },
      }),
    ),
  );
  return (
    <FeesGate data={data}>
      {(st) =>
        st.entries.length === 0 ? (
          <p>{t("none")}</p>
        ) : (
          <TableScroll label={t("statementTitle")} className="max-h-[65vh] overflow-y-auto">
            <Table density="compact">
              <THead>
                <Tr>
                  <Th className={HEAD_CELL}>{t("columns.date")}</Th>
                  <Th className={HEAD_CELL}>{t("columns.kind")}</Th>
                  <Th className={HEAD_CELL}>{t("columns.line")}</Th>
                  <Th className={HEAD_CELL}>{t("columns.receipt")}</Th>
                  <Th numeric className={HEAD_CELL}>
                    {t("columns.amount")}
                  </Th>
                  <Th numeric className={HEAD_CELL}>
                    {t("columns.balance")}
                  </Th>
                </Tr>
              </THead>
              <TBody>
                {st.entries.map((e) => (
                  <Tr key={e.id}>
                    <Td className="num whitespace-nowrap">{formatDate(e.entry_date)}</Td>
                    <Td>
                      {tk(e.entry_kind)}
                      {/* FR-FEE-042: a write-off reads "Written off by management". */}
                      {e.entry_kind === "adjustment" && e.reason_code ? (
                        <span className="block text-xs text-ink-muted">{tr(e.reason_code)}</span>
                      ) : null}
                      {/* FR-FEE-283: nights caught up later are dated the day they were posted. */}
                      {e.late_fee_for && e.late_fee_for !== e.entry_date ? (
                        <span className="num block text-xs text-ink-muted">
                          {t("lateFeeFor", { date: formatDate(e.late_fee_for) ?? "" })}
                        </span>
                      ) : null}
                    </Td>
                    <Td className="whitespace-nowrap">
                      {t("instalmentShort", { no: e.instalment_no })} {e.head_code ?? t("lateFee")}
                    </Td>
                    <Td className="whitespace-nowrap">
                      {e.receipt_id ? (
                        <Link
                          href={`/fees/receipts/${e.receipt_id}`}
                          className="num text-primary underline underline-offset-4"
                        >
                          {e.receipt_number}
                        </Link>
                      ) : (
                        "—"
                      )}
                    </Td>
                    <Td numeric>{formatInr(e.amount, locale)}</Td>
                    <Td numeric>{formatInr(e.balance, locale)}</Td>
                  </Tr>
                ))}
              </TBody>
              <tfoot>
                <Tr>
                  <Td colSpan={5} className={TOTAL_CELL}>
                    {t("closingBalance")}
                  </Td>
                  <Td numeric className={TOTAL_CELL}>
                    {formatInr(st.balance, locale)}
                  </Td>
                </Tr>
              </tfoot>
            </Table>
          </TableScroll>
        )
      }
    </FeesGate>
  );
}

const ALL_DUE_COLUMNS = [
  "charged",
  "concession",
  "late_fee",
  "adjustment",
  "paid",
  "refunded",
  "sponsored",
  "due",
] as const;
type DueColumn = (typeof ALL_DUE_COLUMNS)[number];
const DUE_HEADERS: Record<DueColumn, string> = {
  charged: "columns.charged",
  concession: "columns.concession",
  late_fee: "columns.lateFee",
  adjustment: "columns.adjustment",
  paid: "columns.paid",
  refunded: "columns.refunded",
  sponsored: "columns.sponsored",
  due: "columns.due",
};

/** Column totals added as whole paise (never floating-point rupees, FR-FEE-028). */
function sumLines(lines: readonly DueLine[], key: DueColumn): string {
  return fromPaise(lines.reduce((sum, line) => sum + (toPaise(line[key] ?? "0") ?? 0), 0));
}

/** Money given back and a sponsor's part have a column only when there is any: rows add up. */
function dueColumns(lines: readonly DueLine[]): readonly DueColumn[] {
  return ALL_DUE_COLUMNS.filter(
    (key) =>
      (key !== "refunded" && key !== "sponsored") ||
      lines.some((line) => (toPaise(line[key] ?? "0") ?? 0) !== 0),
  );
}

export function Dues({ account }: { account: Pick<Account, "lines"> }) {
  const DUE_COLUMNS = dueColumns(account.lines);
  const t = useTranslations("fees.counter");
  const tf = useTranslations("fees");
  const locale = useLocale() as Locale;
  return (
    <TableScroll label={t("duesTitle")} className="max-h-[65vh] overflow-y-auto">
      <Table density="compact">
        <THead>
          <Tr>
            <Th className={HEAD_CELL}>{t("columns.instalment")}</Th>
            <Th className={cn(HEAD_CELL, "max-sm:hidden")}>{t("columns.head")}</Th>
            <Th className={HEAD_CELL}>{t("columns.dueOn")}</Th>
            {DUE_COLUMNS.map((key) => (
              <Th key={key} numeric className={cn(HEAD_CELL, key !== "due" && "max-sm:hidden")}>
                {t(DUE_HEADERS[key] as "columns.due")}
              </Th>
            ))}
          </Tr>
        </THead>
        <TBody>
          {account.lines.map((line) => (
            <Tr key={`${line.instalment_no}:${line.head_id ?? "late"}`}>
              <Td>
                {line.label}
                {/* Phones: the head and how the due is made up, so the due itself fits. */}
                <span className="block text-xs text-ink-muted sm:hidden">
                  {line.head_name ?? t("lateFee")}
                  {DUE_COLUMNS.filter(
                    (key) => key !== "due" && (toPaise(line[key]) ?? 0) !== 0,
                  ).map((key) => (
                    <span key={key} className="num block">
                      {t(DUE_HEADERS[key] as "columns.due")} {formatInr(line[key], locale)}
                    </span>
                  ))}
                </span>
              </Td>
              <Td className="max-sm:hidden">
                {line.head_name ?? t("lateFee")}
                {!line.collectable ? (
                  <span className="block text-xs text-ink-muted">{t("taxable")}</span>
                ) : null}
              </Td>
              <Td className="whitespace-nowrap">
                <span className="num">{line.due_on ? formatDate(line.due_on) : "—"}</span>
                {line.overdue ? (
                  <span className="block text-xs font-semibold text-danger">{t("overdue")}</span>
                ) : null}
              </Td>
              {DUE_COLUMNS.map((key) => (
                <Td key={key} numeric className={key === "due" ? "font-semibold" : "max-sm:hidden"}>
                  {formatInr(line[key], locale)}
                </Td>
              ))}
            </Tr>
          ))}
        </TBody>
        <tfoot>
          <Tr>
            <Td colSpan={2} className={TOTAL_CELL}>
              {tf("receipt.total")}
            </Td>
            <Td className={cn(TOTAL_CELL, "max-sm:hidden")} />
            {DUE_COLUMNS.map((key) => (
              <Td key={key} numeric className={cn(TOTAL_CELL, key !== "due" && "max-sm:hidden")}>
                {formatInr(sumLines(account.lines, key), locale)}
              </Td>
            ))}
          </Tr>
        </tfoot>
      </Table>
    </TableScroll>
  );
}

function ConcessionDialog({ account, control }: { account: Account; control: DialogControl }) {
  const t = useTranslations("fees.account");
  const tf = useTranslations("fees");
  const api = useBffClient("staff");
  const path = { account_id: account.id };
  // FR-FIT-055: "10% off tuition for the year" is one request, not one per term.
  const wide = wideTargets(account.lines);
  const targets = [
    ...(wide.some((w) => w.head_id === null) ? [{ value: "all", label: t("everyLine") }] : []),
    ...wide
      .filter((w) => w.head_id !== null)
      .map((w) => ({
        value: `all:${w.head_id}`,
        label: t("everyInstalment", { head: w.head_name ?? "" }),
      })),
    ...account.lines
      .filter((line) => line.head_id !== null)
      .map((line) => ({
        value: `${line.instalment_no}:${line.head_id}`,
        label: `${line.label} · ${line.head_name ?? ""}`,
      })),
  ];
  return (
    <ActionDialog
      open={control.open}
      onOpenChange={control.onOpenChange}
      title={t("concessionTitle")}
      description={t("concessionBody")}
      confirmLabel={t("requestConcession")}
      consequence={t("needsApproval")}
      schema={(z) => concessionSchema(z)}
      invalidate={[KEYS.all]}
      errorNamespace="fees"
      submit={(input, key) =>
        unwrap(
          api.POST("/api/v1/fees/accounts/{account_id}/concessions", {
            params: { path },
            headers: { "Idempotency-Key": key },
            body: {
              concession_type: input.concession_type,
              basis: input.basis,
              value: input.value,
              targets: concessionTargets(input.target, account.lines),
              reason: input.reason,
            },
          }),
        )
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="concession_type"
            label={t("concessionType")}
            options={(["sibling", "staff_ward", "merit", "hardship", "rte", "other"] as const).map(
              (v) => ({
                value: v,
                label: tf(`concessionTypes.${v}`),
              }),
            )}
          />
          <SelectField
            name="basis"
            label={t("basis")}
            options={[
              { value: "amount", label: t("basisAmount") },
              { value: "percent", label: t("basisPercent") },
            ]}
          />
          <TextField name="value" label={t("value")} inputMode="decimal" error={errors.value} />
          <SelectField
            name="target"
            label={t("line")}
            hint={t("concessionLineHint")}
            placeholder={t("chooseLine")}
            error={errors.target}
            options={targets}
          />
          <TextAreaField
            name="reason"
            label={t("reason")}
            hint={t("concessionReasonHint")}
            error={errors.reason}
            maxLength={REASON_MAX}
            rows={3}
          />
        </>
      )}
    </ActionDialog>
  );
}

function AdjustmentDialog({ account, control }: { account: Account; control: DialogControl }) {
  const t = useTranslations("fees.account");
  const tf = useTranslations("fees");
  const api = useBffClient("staff");
  const path = { account_id: account.id };
  const allTargets = account.lines.map((line) => ({
    value: `${line.instalment_no}:${line.head_id ?? "late"}`,
    label: `${line.label} · ${line.head_name ?? t("lateFee")}`,
  }));
  return (
    <ActionDialog
      open={control.open}
      onOpenChange={control.onOpenChange}
      title={t("adjustmentTitle")}
      description={t("adjustmentBody")}
      confirmLabel={t("requestAdjustment")}
      consequence={t("needsApproval")}
      schema={(z) => adjustmentSchema(z, account.lines)}
      invalidate={[KEYS.all]}
      errorNamespace="fees"
      submit={(input, key) => {
        const target = parseTarget(input.target);
        return unwrap(
          api.POST("/api/v1/fees/accounts/{account_id}/adjustments", {
            params: { path },
            headers: { "Idempotency-Key": key },
            body: {
              instalment_no: target.instalment_no,
              head_id: target.head_id,
              amount: input.amount,
              reason_code: input.reason_code,
              reason: input.reason,
            },
          }),
        );
      }}
    >
      {(errors) => (
        <>
          <SelectField name="target" label={t("line")} error={errors.target} options={allTargets} />
          <TextField
            name="amount"
            label={t("adjustmentAmount")}
            hint={t("adjustmentAmountHint")}
            inputMode="decimal"
            error={errors.amount}
          />
          <SelectField
            name="reason_code"
            label={t("reasonCode")}
            error={errors.reason_code}
            options={ADJUSTMENT_REASONS.map((v) => ({
              value: v,
              label: tf(`adjustmentReasons.${v}`),
            }))}
          />
          <p className="text-sm text-ink-muted">{t("writeOffNote")}</p>
          <TextAreaField
            name="reason"
            label={t("reason")}
            hint={t("reasonHint")}
            error={errors.reason}
            maxLength={REASON_MAX}
            rows={3}
          />
        </>
      )}
    </ActionDialog>
  );
}

function Requests({ account }: { account: Account }) {
  const t = useTranslations("fees.account");
  const tf = useTranslations("fees");
  const can = useStaffCan();
  const api = useBffClient("staff");
  const path = { account_id: account.id };
  const concessions = useApiQuery(
    KEYS.concessions(account.id),
    () => unwrap(api.GET("/api/v1/fees/accounts/{account_id}/concessions", { params: { path } })),
    { enabled: can([FINANCE_READ, CONCESSION_REQUEST, CONCESSION_APPROVE]) },
  );
  const adjustments = useApiQuery(
    KEYS.adjustments(account.id),
    () => unwrap(api.GET("/api/v1/fees/accounts/{account_id}/adjustments", { params: { path } })),
    { enabled: can([FINANCE_READ, MANAGE, CONCESSION_APPROVE]) },
  );
  return (
    <div className="grid gap-5 lg:grid-cols-2">
      <Card title={t("concessionsTitle")} headingLevel={3} padding="sm">
        <div className="mt-2">
          <FeesGate data={concessions}>
            {(rows) =>
              rows.length === 0 ? (
                <p className="text-ink-muted">{t("none")}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {rows.map((x) => (
                    <li key={x.id} className="space-y-1 py-2">
                      <p className="flex flex-wrap items-center justify-between gap-2">
                        <span className="inline-flex flex-wrap items-center gap-2">
                          <RequestStatusPill status={x.status} />
                          {tf(`concessionTypes.${x.concession_type}`)}
                        </span>
                        <span className="font-semibold">
                          {x.basis === "percent" ? (
                            <span className="num">{`${x.value}%`}</span>
                          ) : (
                            <Amount value={x.value} />
                          )}
                          {x.total_amount ? (
                            <>
                              {" → "}
                              <Amount value={x.total_amount} />
                            </>
                          ) : null}
                        </span>
                      </p>
                      <p className="text-sm text-ink-muted">{x.reason}</p>
                      <DecisionNote request={x} />
                    </li>
                  ))}
                </ul>
              )
            }
          </FeesGate>
        </div>
      </Card>
      <Card title={t("adjustmentsTitle")} headingLevel={3} padding="sm">
        <div className="mt-2">
          <FeesGate data={adjustments}>
            {(rows) =>
              rows.length === 0 ? (
                <p className="text-ink-muted">{t("none")}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {rows.map((x) => (
                    <li key={x.id} className="space-y-1 py-2">
                      <p className="flex flex-wrap items-center justify-between gap-2">
                        <span className="inline-flex flex-wrap items-center gap-2">
                          <RequestStatusPill status={x.status} />
                          {tf(`adjustmentReasons.${x.reason_code}`)}
                        </span>
                        <Amount value={x.amount} className="num font-semibold whitespace-nowrap" />
                      </p>
                      <p className="text-sm text-ink-muted">{x.reason}</p>
                      <DecisionNote request={x} />
                    </li>
                  ))}
                </ul>
              )
            }
          </FeesGate>
        </div>
      </Card>
    </div>
  );
}

/** A student's fee account (FR-FEE-021): dues, statement with running balance, requests. */
export function AccountScreen({ accountId }: { accountId: string }) {
  const t = useTranslations("fees.account");
  const tf = useTranslations("fees");
  const tn = useTranslations("school.nav");
  const tc = useTranslations("common");
  const tu = useTranslations("ui");
  const tp = useTranslations("payments.links");
  const tt = useTranslations("fees.taxCertificate");
  const ta = useTranslations("fees.autopay");
  const tfin = useTranslations("fees.financing");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can([COLLECT, FINANCE_READ]);
  const account = useAccount(me !== undefined && allowed ? accountId : null);
  // FR-MSG-027 / US-2108: this account's dues page on WhatsApp ("Pay online" on it).
  const canSendLink = useCanSendFeeReminders() && can(FINANCE_READ);
  const payLink = useMemo<FeeReminderSelection>(
    () => ({ account_ids: [accountId], all_matching: false, kind: "payment_link" }),
    [accountId],
  );
  const header = (a: Account | null) => {
    const items: MoreItem[] = [];
    if (a) {
      // FR-FIT-050, FR-FIT-051: papers for the parent.
      items.push({
        id: "print-statement",
        label: t("printStatement"),
        onSelect: () => printPage(printHref(`/api/v1/fees/accounts/${a.id}/statement/print`)),
      });
      if (can(FINANCE_READ)) {
        items.push({
          id: "print-due-slip",
          label: t("printDueSlip"),
          onSelect: () => printPage(printHref(`/api/v1/fees/dues/slips/print?account_id=${a.id}`)),
        });
      }
    }
    if (a && can(CONCESSION_REQUEST)) {
      items.push({
        id: "concession",
        label: t("requestConcession"),
        dialog: (control) => <ConcessionDialog account={a} control={control} />,
      });
    }
    if (a && canSendLink) {
      items.push({
        id: "send-payment-link",
        label: t("sendPaymentLink"),
        dialog: (control) => (
          <FeeRemindersDialog
            selection={control.open ? payLink : null}
            open={control.open}
            onOpenChange={control.onOpenChange}
          />
        ),
      });
    }
    if (a && can(MANAGE)) {
      items.push({
        id: "adjustment",
        label: t("requestAdjustment"),
        dialog: (control) => <AdjustmentDialog account={a} control={control} />,
      });
    }
    return (
      <PageHeader
        sticky={Boolean(a)}
        title={a?.display_name ?? t("title")}
        description={
          a ? [a.admission_no, a.class_section, a.plan_name].filter(Boolean).join(" · ") : undefined
        }
        breadcrumb={[
          { label: tn("home"), href: "/" },
          { label: tf("nav.receipts"), href: "/fees/receipts" },
          { label: t("title") },
        ]}
        actions={
          a ? (
            <>
              {can(COLLECT) ? (
                <ButtonLink href={`/fees/collect?account=${a.id}`}>{t("collect")}</ButtonLink>
              ) : null}
              <MoreActions label={tu("moreActions")} items={items} />
            </>
          ) : null
        }
      />
    );
  };
  if (me !== undefined && !allowed) {
    return (
      <div className="space-y-5">
        {header(null)}
        <NoAccess />
      </div>
    );
  }
  return (
    <FeesGate data={account}>
      {(a) => (
        <div className="space-y-5">
          {header(a)}
          <MetricRow
            label={tc("keyNumbers")}
            unavailableLabel={tc("notAvailable")}
            items={[
              { id: "overdue", label: t("overdue"), value: formatInr(a.totals.overdue, locale) },
              { id: "balance", label: t("balance"), value: formatInr(a.totals.balance, locale) },
              { id: "paid", label: t("paid"), value: formatInr(a.totals.paid, locale) },
              { id: "charged", label: t("charged"), value: formatInr(a.totals.charged, locale) },
            ]}
          />
          <CreditNote lines={a.lines} />
          {a.pending_requests > 0 ? (
            <p>
              <Link
                href="/fees/approvals"
                className="font-semibold text-primary underline underline-offset-4"
              >
                {t("pending", { count: a.pending_requests })}
              </Link>
            </p>
          ) : null}
          <Tabs
            label={t("tabsLabel")}
            items={[
              { id: "dues", label: t("tabDues"), panel: <Dues account={a} /> },
              { id: "statement", label: t("tabStatement"), panel: <Statement accountId={a.id} /> },
              { id: "requests", label: t("tabRequests"), panel: <Requests account={a} /> },
              // FM-09 (FR-FEE-250, FR-FEE-264): calls, promises to pay and reminder pauses.
              ...(can(FOLLOWUP_READ)
                ? [
                    {
                      id: "followups",
                      label: t("tabFollowups"),
                      panel: <FollowupPanel accountId={a.id} />,
                    },
                  ]
                : []),
              { id: "links", label: tp("tab"), panel: <PaymentLinks account={a} /> },
              // ADR-0064 (FR-FEE-182): UPI Autopay for this account.
              {
                id: "autopay",
                label: ta("tab"),
                panel: <AccountAutopayPanel accountId={a.id} studentId={a.student_id} />,
              },
              // FM-06 (FR-FEE-049): the tuition fee certificate for income tax.
              { id: "tax", label: tt("tab"), panel: <TaxCertificatePanel account={a} /> },
              // ADR-0063 (FR-FEE-163..166): fees a financing partner settles for this account.
              { id: "financing", label: tfin("tab"), panel: <FinancingPanel account={a} /> },
              // FM-11 (FR-FEE-203..209): sponsors who pay part of this student's fees.
              { id: "sponsors", label: t("tabSponsors"), panel: <SponsorshipPanel account={a} /> },
              // FR-MSG-028: the messages about this student (metadata only, message.read).
              ...(can(MESSAGE_READ)
                ? [
                    {
                      id: "messages",
                      label: t("tabMessages"),
                      panel: (
                        <div className="space-y-4">
                          <MessageHistory studentId={a.student_id} tableId="fee-account-messages" />
                        </div>
                      ),
                    },
                  ]
                : []),
            ]}
          />
        </div>
      )}
    </FeesGate>
  );
}
