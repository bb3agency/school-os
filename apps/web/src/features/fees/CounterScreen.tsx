"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type RefObject,
} from "react";
import { Combobox } from "@/components/form/Combobox";
import { DateField } from "@/components/form/DateField";
import { MoneyField } from "@/components/form/MoneyField";
import type { ChoiceOption } from "@/components/form/options";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, buttonClasses } from "@/components/ui/Button";
import { HeroFigure } from "@/components/ui/HeroFigure";
import { Card } from "@/components/ui/Card";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { Icon } from "@/components/ui/Icon";
import { TextField } from "@/components/ui/Input";
import { Kbd } from "@/components/ui/Kbd";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { ApiError, newIdempotencyKey, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate, formatInr } from "@/lib/format";
import { onPrintClick } from "@/lib/print-page";
import {
  BANK_NAMES,
  cashChange,
  FIRST_FIELD,
  quickAmounts,
  startAmount,
  stepAmount,
  type QuickAmount,
} from "./counter-amounts";
import {
  APPROVAL_CODE,
  BANK_REFERENCE,
  CHEQUE_NUMBER,
  COLLECT,
  defaultAllocation,
  fromPaise,
  KEYS,
  MODE_KEYS,
  PAY_IN_SLIP,
  printHref,
  toPaise,
  useAccount,
  useFeeStatus,
  UTR,
  type Account,
  type AccountSummary,
  type CounterMode,
  type DueLine,
  type Receipt,
} from "./data";
import { ReceiptWhatsApp } from "@/features/messaging/ReceiptWhatsApp";
import { useAccountAutopay } from "./autopay";
import { AddFeeButton } from "./CounterAddFee";
import { EarlierYearsPanel, type PlannedPart, type SplitPlan } from "./CounterYears";
import { FamilyPanel } from "./FamilyCounter";
import { Amount, CreditNote, FeesGate, NoAccess } from "./parts";
import { UpiCounterHelp } from "./UpiCounter";

const MODES: readonly CounterMode[] = ["cash", "cheque", "bank_transfer", "upi_qr", "card"];
const MNEMONIC: Record<CounterMode, string> = {
  cash: "C",
  cheque: "Q",
  bank_transfer: "B",
  upi_qr: "U",
  card: "D",
};

/** Keys are named only where there is a keyboard: never on a phone or a tablet. */
const KEYBOARD_ONLY = "max-sm:hidden pointer-coarse:hidden";

/** Fixed ids of the payment fields, so the error summary can link to each one. */
const FIELD_ID = {
  amount: "fee-amount",
  chequeNumber: "fee-cheque-number",
  bankName: "fee-bank-name",
  chequeDate: "fee-cheque-date",
  reference: "fee-reference",
  utr: "fee-utr",
  paidInOn: "fee-paid-in-on",
  approvalCode: "fee-approval-code",
  allocation: "fee-allocation",
} as const;

function lineKey(line: Pick<DueLine, "instalment_no" | "head_id">): string {
  return `${line.instalment_no}:${line.head_id ?? "late"}`;
}

/**
 * What a line came to: the fee, or on the line without a fee head the late fee with what was
 * waived and the bank's charge of a returned cheque (FR-QA5-043).
 */
function chargedOnLine(line: DueLine): string {
  if (line.head_id) return line.charged;
  return fromPaise((toPaise(line.late_fee) ?? 0) + (toPaise(line.adjustment) ?? 0));
}

/** The counter's keys, always on screen (docs/17 §5.8; report §2 "shown on screen"). */
function ShortcutHints() {
  const t = useTranslations("fees.counter");
  const item = "inline-flex items-center gap-1";
  return (
    <section aria-label={t("shortcutsLabel")} data-print="hide" className={KEYBOARD_ONLY}>
      <ul className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-ink-muted">
        <li className={item}>
          <Kbd>/</Kbd>
          <Kbd>F2</Kbd>
          {t("findTitle")}
        </li>
        <li className={item}>
          {MODES.map((mode) => (
            <Kbd key={mode}>{MNEMONIC[mode]}</Kbd>
          ))}
          {t("mode")}
        </li>
        <li className={item}>
          <Kbd>Ctrl</Kbd>+<Kbd>Enter</Kbd>
          {t("save")}
        </li>
        <li className={item}>
          <Kbd>P</Kbd>
          {t("print")}
        </li>
        <li className={item}>
          <Kbd>N</Kbd>
          {t("next")}
        </li>
      </ul>
    </section>
  );
}

interface FoundAccount extends ChoiceOption {
  account: AccountSummary;
}

/** The student whose fees are paid (FR-FEE-010): the name goes in a POST body, never in a URL. */
function StudentSearch({
  onPick,
  inputRef,
  showHint,
}: {
  onPick: (account: AccountSummary) => void;
  inputRef: RefObject<HTMLInputElement | null>;
  /** How to search: once a student is on the form it only takes room. */
  showHint: boolean;
}) {
  const t = useTranslations("fees.counter");
  const api = useBffClient("staff");

  async function search(query: string): Promise<FoundAccount[]> {
    const rows = await unwrap(api.POST("/api/v1/fees/accounts/search", { body: { query } }));
    return rows.slice(0, 8).map((m) => ({
      value: m.account_id,
      label: m.display_name ?? t("noName"),
      description: [
        m.admission_no,
        m.class_section,
        // FR-FIT-048: two children of one name are told apart by the parent.
        m.parent_name ? t("parentOf", { name: m.parent_name }) : null,
        // FR-FYR-005: no account this year, dues of an earlier one.
        m.earlier_year ? t("onlyEarlierYear", { year: m.academic_year_label ?? "" }) : null,
      ]
        .filter(Boolean)
        .join(" · "),
      meta: (
        <span className="shrink-0 text-end whitespace-nowrap">
          {t("balance")} <Amount value={m.balance} />
          {!m.earlier_year && (toPaise(m.earlier_years_due) ?? 0) > 0 ? (
            <span className="block text-xs text-ink-muted">
              {t("earlierYearsDue")} <Amount value={m.earlier_years_due} />
            </span>
          ) : null}
        </span>
      ),
      account: m,
    }));
  }

  return (
    <Combobox
      inputRef={inputRef}
      label={t("searchLabel")}
      hint={showHint ? t("searchHint") : undefined}
      listLabel={t("matchesLabel")}
      loadingText={t("searching")}
      emptyText={t("noMatches")}
      search={search}
      onPick={(option) => onPick(option.account)}
      renderError={(error) => <ApiErrorAlert error={error} namespace="fees" />}
    />
  );
}

function DuesTable({ account }: { account: Account }) {
  const t = useTranslations("fees.counter");
  const locale = useLocale() as Locale;
  const rows = account.lines.filter((line) => (toPaise(line.due) ?? 0) !== 0);
  if (rows.length === 0) return <p>{t("nothingDue")}</p>;
  return (
    <TableScroll label={t("duesTitle")}>
      <Table density="compact">
        <THead>
          <Tr>
            <Th>{t("columns.instalment")}</Th>
            <Th className="max-sm:hidden">{t("columns.head")}</Th>
            <Th>{t("columns.dueOn")}</Th>
            <Th numeric className="max-sm:hidden">
              {t("columns.charged")}
            </Th>
            <Th numeric className="max-sm:hidden">
              {t("columns.paid")}
            </Th>
            <Th numeric>{t("columns.due")}</Th>
          </Tr>
        </THead>
        <TBody>
          {rows.map((line) => (
            <Tr key={lineKey(line)}>
              <Td>
                {line.label}
                {/* On a phone the head stands under its instalment, so what is due fits. */}
                <span className="block text-xs text-ink-muted sm:hidden">
                  {line.head_name ?? t("lateFee")}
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
              {/* A late fee is a line of its own: one column, so that "Due" is never cut off. */}
              <Td numeric className="max-sm:hidden">
                {formatInr(chargedOnLine(line), locale)}
              </Td>
              <Td numeric className="max-sm:hidden">
                {formatInr(line.paid, locale)}
              </Td>
              <Td numeric className="font-semibold">
                {formatInr(line.due, locale)}
              </Td>
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

/** The chosen student, what is due and the total, left of (or above) the payment. */
function DuesPanel({ account, today }: { account: Account; today: string }) {
  const t = useTranslations("fees.counter");
  return (
    <Card
      padding="sm"
      title={
        <>
          {account.display_name ?? t("noName")}{" "}
          <span className="text-base font-normal text-ink-muted">
            {[account.admission_no, account.class_section].filter(Boolean).join(" · ")}
          </span>
        </>
      }
    >
      <div className="mt-3 space-y-3">
        <DuesTable account={account} />
        <CreditNote lines={account.lines} />
        <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
          <p className="flex flex-col">
            <span className="text-sm text-ink-muted">{t("totalDueNow")}</span>
            <Amount
              value={account.totals.collectable}
              className="num text-2xl font-semibold whitespace-nowrap text-ink"
            />
            {/* FR-LIVE-011: the total covers instalments whose due date is still ahead. */}
            <span className="text-sm text-ink-muted">
              {t("overdueNow")}{" "}
              <Amount value={account.totals.overdue} className="num font-semibold text-ink" />
            </span>
          </p>
          <span className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <AddFeeButton account={account} today={today} />
            <Link
              href={`/fees/accounts/${account.id}`}
              className="text-sm font-semibold text-primary underline underline-offset-4"
            >
              {t("openAccount")}
            </Link>
          </span>
        </div>
      </div>
    </Card>
  );
}

interface Form {
  amount: string;
  mode: CounterMode;
  chequeNumber: string;
  bankName: string;
  chequeDate: string;
  reference: string;
  utr: string;
  /** Cash the parent paid in at the school's bank: the day on the slip, else empty (FR-FIT-043). */
  paidInOn: string;
  approvalCode: string;
  /** Who brought the money, when not the parent, and a line for the receipt (FR-FIT-042). */
  paidByName: string;
  note: string;
}

type Errors = Partial<Record<keyof Form | "allocation", string>>;

function check(
  form: Form,
  collectable: number,
  custom: Map<string, string> | null,
  lines: readonly DueLine[],
  t: (key: string) => string,
): Errors {
  const errors: Errors = {};
  const paise = toPaise(form.amount);
  if (paise === null || paise <= 0) errors.amount = t("errors.amount");
  else if (paise > collectable) errors.amount = t("errors.amountAboveDue");
  if (form.mode === "cheque") {
    if (!CHEQUE_NUMBER.test(form.chequeNumber.trim()))
      errors.chequeNumber = t("errors.chequeNumber");
    if (!form.bankName.trim()) errors.bankName = t("errors.required");
    if (!form.chequeDate) errors.chequeDate = t("errors.required");
  }
  if (form.mode === "bank_transfer") {
    if (form.paidInOn) {
      if (!PAY_IN_SLIP.test(form.reference.trim())) errors.reference = t("errors.slip");
    } else if (!BANK_REFERENCE.test(form.reference.trim())) {
      errors.reference = t("errors.reference");
    }
  }
  if (form.mode === "card" && !APPROVAL_CODE.test(form.approvalCode.trim())) {
    errors.approvalCode = t("errors.approvalCode");
  }
  if (form.mode === "upi_qr" && !UTR.test(form.utr.trim())) errors.utr = t("errors.utr");
  if (custom && paise !== null) {
    let sum = 0;
    for (const value of custom.values()) {
      const p = toPaise(value || "0");
      if (p === null || p < 0) {
        errors.allocation = t("errors.allocation");
        return errors;
      }
      sum += p;
    }
    // XF-04: no line takes more than is due on it (the API answers 409 amount_exceeds_due,
    // whose message speaks of the whole amount, not the line).
    for (const line of lines) {
      const p = toPaise(custom.get(lineKey(line)) || "0") ?? 0;
      if (p > (toPaise(line.due) ?? 0)) {
        errors.allocation = t("errors.allocationAboveDue");
        return errors;
      }
    }
    if (sum !== paise) errors.allocation = t("errors.allocationSum");
  }
  return errors;
}

/** "Overdue ₹7,600.00", "Term 1 ₹12,000.00", "Everything ₹19,600.00": one press, no typing. */
function QuickAmounts({
  options,
  current,
  onChoose,
}: {
  options: readonly QuickAmount[];
  current: number | null;
  onChoose: (paise: number) => void;
}) {
  const t = useTranslations("fees.counter.quick");
  const locale = useLocale() as Locale;
  if (options.length === 0) return null;
  return (
    <div role="group" aria-label={t("label")} className="flex flex-wrap gap-2">
      {options.map((one) => (
        <button
          key={one.id}
          type="button"
          // One Tab from the amount to the mode: Up and Down in the amount reach the same sums
          // (its hint says so), as Down opens a date's calendar.
          tabIndex={-1}
          aria-pressed={one.paise === current}
          onClick={() => onChoose(one.paise)}
          className={cn(
            "pressable inline-flex min-h-8 items-center gap-1.5 rounded-md border border-border bg-surface px-2.5 text-sm text-ink-muted hover:bg-surface-muted",
            "aria-pressed:border-border-control aria-pressed:bg-surface-sunken aria-pressed:text-ink",
            "pointer-coarse:min-h-11",
          )}
        >
          {one.id === "instalment" ? one.label : t(one.id)}
          <span className="num font-semibold whitespace-nowrap text-ink">
            {formatInr(fromPaise(one.paise), locale)}
          </span>
        </button>
      ))}
    </div>
  );
}

/** The mode as it fits beside three others; screen readers hear the whole name. */
function ModeName({ mode }: { mode: CounterMode }) {
  const tf = useTranslations("fees.modes");
  const t = useTranslations("fees.counter.modeShort");
  if (mode === "cash" || mode === "cheque") return <>{tf(mode)}</>;
  return (
    <>
      <span aria-hidden="true">{t(mode)}</span>
      <span className="sr-only">{tf(mode)}</span>
    </>
  );
}

/** Optional: notes handed over and what goes back. The receipt is the same with or without it. */
function CashGiven({
  given,
  amount,
  onGiven,
}: {
  given: string;
  amount: string;
  onGiven: (value: string) => void;
}) {
  const t = useTranslations("fees.counter.cash");
  const locale = useLocale() as Locale;
  const change = cashChange(given, amount);
  return (
    <div className="grid grid-cols-2 items-end gap-3">
      <MoneyField label={t("given")} value={given} onValueChange={onGiven} className="min-w-0" />
      <p role="status" className="min-h-10 min-w-0 text-sm text-ink-muted">
        {change ? (
          change.kind === "exact" ? (
            t("exact")
          ) : (
            <>
              {t(change.kind)}{" "}
              <span className="num block text-xl font-semibold whitespace-nowrap text-ink">
                {formatInr(fromPaise(change.paise), locale)}
              </span>
            </>
          )
        ) : null}
      </p>
    </div>
  );
}

/** While the clerk shares the amount out by hand: how much of it has a place. */
function Placed({ custom, amount }: { custom: ReadonlyMap<string, string>; amount: string }) {
  const t = useTranslations("fees.counter");
  const locale = useLocale() as Locale;
  const placed = [...custom.values()].reduce((sum, value) => sum + (toPaise(value || "0") ?? 0), 0);
  return (
    <p className="num text-sm text-ink-muted" role="status">
      {t("placed", {
        placed: formatInr(fromPaise(placed), locale) ?? "",
        amount: formatInr(fromPaise(toPaise(amount) ?? 0), locale) ?? "",
      })}
    </p>
  );
}

/**
 * Taking one payment for one account. Keyed by the account, so a newly chosen student starts
 * from a fresh form (the amount pre-filled with what is due now and selected for typing).
 */
function PaymentForm({
  account,
  today,
  initialAmount,
  onSaved,
}: {
  account: Account;
  today: string;
  /** A part of an "oldest first" split (FR-FEE-037); otherwise what is due now. */
  initialAmount?: string | undefined;
  onSaved: (receipt: Receipt) => void;
}) {
  const t = useTranslations("fees.counter");
  const locale = useLocale() as Locale;
  const tf = useTranslations("fees");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const amountRef = useRef<HTMLInputElement | null>(null);
  const formRef = useRef<HTMLFormElement | null>(null);
  const collectable = toPaise(account.totals.collectable) ?? 0;
  // Until the clerk types or chooses an amount it follows the dues: another counter may have
  // taken this money since the account was last on the screen (FR-QA5-047).
  const suggested = fromPaise(startAmount(account.lines, collectable));
  const [typed, setForm] = useState<Omit<Form, "amount"> & { amount: string | null }>({
    amount: initialAmount ?? null,
    mode: "cash",
    chequeNumber: "",
    bankName: "",
    chequeDate: today,
    reference: "",
    utr: "",
    paidInOn: "",
    approvalCode: "",
    paidByName: "",
    note: "",
  });
  const form = useMemo<Form>(
    () => ({ ...typed, amount: typed.amount ?? suggested }),
    [typed, suggested],
  );
  const [custom, setCustom] = useState<Map<string, string> | null>(null);
  /** The field to go to once the chosen mode has drawn it. */
  const nextField = useRef<string | null>(null);
  /** Only to work out the change; never sent or kept. */
  const [given, setGiven] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState<unknown>(undefined);
  const [intentKey] = useState(newIdempotencyKey);
  /** Synchronous guard: React state is too late for a second Enter in the same frame (WD-06). */
  const busyRef = useRef(false);

  useEffect(() => {
    amountRef.current?.focus();
    amountRef.current?.select();
  }, []);

  const allocation = useMemo(() => {
    const paise = toPaise(form.amount) ?? 0;
    return defaultAllocation(account.lines, Math.min(Math.max(paise, 0), collectable));
  }, [account.lines, form.amount, collectable]);

  function update<K extends keyof Form>(key: K, value: Form[K]) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  const quick = useMemo(
    () => quickAmounts(account.lines, collectable),
    [account.lines, collectable],
  );

  /**
   * In the amount (digits only): a mode's letter chooses it and goes on to its first field, Up
   * and Down take one instalment more or less (FR-UI-070). The parent's answer is typed in the
   * order it is said: "seven thousand six hundred, by cheque".
   */
  function onAmountKey(event: KeyboardEvent<HTMLDivElement>) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const mode = MODE_KEYS[event.key.toLowerCase()];
    if (mode) {
      event.preventDefault();
      const field = FIRST_FIELD[mode] ?? null;
      if (mode === form.mode) {
        if (field) document.getElementById(field)?.focus();
      } else {
        nextField.current = field;
        update("mode", mode);
      }
      return;
    }
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      const now = toPaise(form.amount) ?? 0;
      const next = stepAmount(
        account.lines,
        collectable,
        now,
        event.key === "ArrowUp" ? "up" : "down",
      );
      if (next !== now) chooseAmount(next);
    }
  }

  function chooseAmount(paise: number) {
    update("amount", fromPaise(paise));
    amountRef.current?.focus();
  }

  useEffect(() => {
    if (nextField.current) document.getElementById(nextField.current)?.focus();
    nextField.current = null;
  }, [form.mode]);

  function onModeKey(event: KeyboardEvent<HTMLInputElement>) {
    // Enter on the mode records the payment, like Enter in any field of the form.
    if (event.key === "Enter" && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      formRef.current?.requestSubmit();
      return;
    }
    const mode = MODE_KEYS[event.key.toLowerCase()];
    if (mode && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      update("mode", mode);
      document.getElementById(`mode-${mode}`)?.focus();
    }
  }

  const save = useCallback(
    async (event?: FormEvent) => {
      event?.preventDefault();
      if (busyRef.current) return;
      const found = check(form, collectable, custom, account.lines, (k) => t(k as "errors.amount"));
      setErrors(found);
      if (Object.keys(found).length > 0) {
        setAttempt((n) => n + 1);
        return;
      }
      busyRef.current = true;
      // Sent is sent: a second try after a lost answer asks for the same amount.
      setForm((current) => ({ ...current, amount: form.amount }));
      setSaving(true);
      setFailure(undefined);
      const mode_details =
        form.mode === "cheque"
          ? {
              cheque_number: form.chequeNumber.trim(),
              bank_name: form.bankName.trim(),
              cheque_date: form.chequeDate,
            }
          : form.mode === "bank_transfer"
            ? {
                reference: form.reference.trim(),
                ...(form.paidInOn ? { paid_in_on: form.paidInOn } : {}),
              }
            : form.mode === "card"
              ? { approval_code: form.approvalCode.trim() }
              : {};
      const allocations = custom
        ? account.lines
            .filter((line) => (toPaise(custom.get(lineKey(line)) || "0") ?? 0) > 0)
            .map((line) => ({
              instalment_no: line.instalment_no,
              head_id: line.head_id,
              amount: fromPaise(toPaise(custom.get(lineKey(line)) || "0") ?? 0),
            }))
        : null;
      try {
        const receipt = await unwrap(
          api.POST("/api/v1/fees/receipts", {
            headers: { "Idempotency-Key": intentKey },
            body: {
              account_id: account.id,
              amount: fromPaise(toPaise(form.amount) ?? 0),
              mode: form.mode,
              mode_details,
              utr: form.mode === "upi_qr" ? form.utr.trim() : null,
              allocations,
              ...(form.paidByName.trim() ? { paid_by_name: form.paidByName.trim() } : {}),
              ...(form.note.trim() ? { note: form.note.trim() } : {}),
            },
          }),
        );
        // The receipt first: waiting for the lists to load again left the clerk on a spinner, or on
        // a new form for the rest of the dues where one more Enter made a second receipt.
        onSaved(receipt);
        void queryClient.invalidateQueries({ queryKey: KEYS.all });
      } catch (error) {
        setFailure(error);
        if (error instanceof ApiError && error.code === "utr_in_use") {
          const detail = error.problem.detail;
          setErrors({ utr: typeof detail === "string" ? detail : t("errors.utrInUse") });
        }
      } finally {
        busyRef.current = false;
        setSaving(false);
      }
    },
    [account, api, collectable, custom, form, intentKey, onSaved, queryClient, t],
  );

  // Ctrl+Enter saves from anywhere on the form (docs/17 §5.8).
  useEffect(() => {
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        // The family payment and the year split are forms of their own: Ctrl+Enter there must
        // not save this student's full amount.
        const other = event.target instanceof Element ? event.target.closest("form") : null;
        if (other && other !== formRef.current) return;
        event.preventDefault();
        void save();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [save]);

  if (collectable <= 0) {
    return (
      <Alert tone="info" title={t("nothingDueTitle")}>
        {t("nothingDue")}
      </Alert>
    );
  }

  const summary: SummaryError[] = (Object.keys(FIELD_ID) as (keyof typeof FIELD_ID)[]).flatMap(
    (key) => {
      const message = errors[key];
      return message ? [{ fieldId: FIELD_ID[key], message }] : [];
    },
  );

  return (
    <form
      ref={formRef}
      aria-label={t("paymentTitle")}
      onSubmit={(event) => void save(event)}
      noValidate
      className="space-y-4 rounded-xl border border-border bg-surface p-3 sm:p-4"
    >
      <ErrorSummary errors={summary} attempt={attempt} />
      {/* The keys work inside the amount only (WCAG 2.1.4). */}
      <div role="presentation" onKeyDown={onAmountKey} className="space-y-2">
        <MoneyField
          inputRef={amountRef}
          id={FIELD_ID.amount}
          name="amount"
          label={t("amount")}
          hint={
            <>
              {t("amountHint")} <span className={KEYBOARD_ONLY}>{t("amountKeys")}</span>
            </>
          }
          error={errors.amount}
          large
          value={form.amount}
          onValueChange={(value) => update("amount", value)}
        />
        <QuickAmounts
          options={quick}
          current={toPaise(form.amount)}
          onChoose={(paise) => chooseAmount(paise)}
        />
      </div>
      <fieldset className="min-w-0 space-y-1" aria-describedby="fee-mode-hint">
        <legend className="text-sm font-semibold text-ink">{t("mode")}</legend>
        <p id="fee-mode-hint" className="sr-only">
          {t("modeHint")}
        </p>
        <div className="grid w-full grid-cols-2 gap-1 rounded-lg bg-surface-sunken p-1 sm:grid-cols-5">
          {MODES.map((mode) => (
            <label
              key={mode}
              className={cn(
                "relative inline-flex min-h-9 min-w-0 cursor-pointer items-center justify-center gap-1 rounded-md border border-transparent px-1 text-sm font-semibold whitespace-nowrap text-ink-muted transition-colors",
                "hover:text-ink",
                "has-checked:border-border has-checked:bg-surface has-checked:text-ink has-checked:shadow-raised",
                "has-focus-visible:outline-3 has-focus-visible:outline-offset-2 has-focus-visible:outline-focus",
                "pointer-coarse:min-h-11",
              )}
            >
              <input
                id={`mode-${mode}`}
                type="radio"
                name="mode"
                value={mode}
                checked={form.mode === mode}
                onChange={() => update("mode", mode)}
                onKeyDown={onModeKey}
                aria-keyshortcuts={MNEMONIC[mode]}
                className="sr-only"
              />
              <ModeName mode={mode} /> <Kbd className={KEYBOARD_ONLY}>{MNEMONIC[mode]}</Kbd>
            </label>
          ))}
        </div>
      </fieldset>
      {form.mode === "cash" ? (
        <CashGiven given={given} amount={form.amount} onGiven={setGiven} />
      ) : null}
      {form.mode === "cheque" ? (
        <div className="grid gap-3 sm:grid-cols-2">
          <TextField
            id={FIELD_ID.chequeNumber}
            name="cheque_number"
            label={t("chequeNumber")}
            error={errors.chequeNumber}
            inputMode="numeric"
            maxLength={6}
            className="min-w-0 [&_input]:num"
            value={form.chequeNumber}
            onChange={(event) => update("chequeNumber", event.target.value)}
          />
          <TextField
            id={FIELD_ID.bankName}
            name="bank_name"
            label={t("bankName")}
            error={errors.bankName}
            maxLength={80}
            list="fee-bank-names"
            autoComplete="off"
            className="min-w-0"
            value={form.bankName}
            onChange={(event) => update("bankName", event.target.value)}
          />
          <datalist id="fee-bank-names">
            {BANK_NAMES.map((name) => (
              <option key={name} value={name} />
            ))}
          </datalist>
          {/* Last: it is today already, so Enter in the bank saves. */}
          <DateField
            id={FIELD_ID.chequeDate}
            name="cheque_date"
            label={t("chequeDate")}
            error={errors.chequeDate}
            className="min-w-0"
            value={form.chequeDate}
            onValueChange={(day) => update("chequeDate", day)}
          />
        </div>
      ) : null}
      {form.mode === "bank_transfer" ? (
        <div className="space-y-3">
          <TextField
            id={FIELD_ID.reference}
            name="reference"
            label={form.paidInOn ? t("slipNumber") : t("reference")}
            hint={form.paidInOn ? t("slipHint") : t("referenceHint")}
            error={errors.reference}
            maxLength={22}
            className="[&_input]:num"
            value={form.reference}
            onChange={(event) => update("reference", event.target.value)}
          />
          <label className="flex items-center gap-2 text-sm pointer-coarse:min-h-11">
            <input
              type="checkbox"
              className="size-5"
              checked={form.paidInOn !== ""}
              onChange={(event) => update("paidInOn", event.target.checked ? today : "")}
            />
            {t("paidIn")}
          </label>
          {form.paidInOn ? (
            <DateField
              id={FIELD_ID.paidInOn}
              name="paid_in_on"
              label={t("paidInOn")}
              max={today}
              className="max-w-48"
              value={form.paidInOn}
              // A half-typed day keeps the one on the screen.
              onValueChange={(day) => {
                if (day) update("paidInOn", day);
              }}
            />
          ) : null}
        </div>
      ) : null}
      {form.mode === "card" ? (
        <TextField
          id={FIELD_ID.approvalCode}
          name="approval_code"
          label={t("approvalCode")}
          hint={t("approvalCodeHint")}
          error={errors.approvalCode}
          maxLength={12}
          autoComplete="off"
          className="[&_input]:num"
          value={form.approvalCode}
          onChange={(event) => update("approvalCode", event.target.value)}
        />
      ) : null}
      {form.mode === "upi_qr" ? (
        <div className="space-y-2">
          <TextField
            id={FIELD_ID.utr}
            name="utr"
            label={t("utr")}
            hint={t("utrHint")}
            error={errors.utr}
            inputMode="numeric"
            maxLength={12}
            autoComplete="off"
            className="[&_input]:num"
            value={form.utr}
            onChange={(event) => update("utr", event.target.value)}
          />
          <UpiCounterHelp utr={form.utr} />
        </div>
      ) : null}
      <ApiErrorAlert error={failure} namespace="fees" />
      <div className="space-y-2">
        <Button
          type="submit"
          size="lg"
          className="w-full"
          loading={saving}
          aria-keyshortcuts="Control+Enter"
        >
          {t("save")} <Kbd className={KEYBOARD_ONLY}>Ctrl+Enter</Kbd>
        </Button>
        <p className="text-sm text-ink-muted">
          {t("receiptNote", {
            amount: formatInr(fromPaise(toPaise(form.amount) ?? 0), locale) ?? "",
            mode: tf(`modes.${form.mode}`),
            date: formatDate(today) ?? "",
          })}
        </p>
      </div>
      {/* Rare: an uncle brought the money, or a line the parent asks for. */}
      <details className="group border-t border-border pt-3">
        <summary className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-md text-sm font-semibold text-accent pointer-coarse:min-h-11">
          <Icon name="chevronRight" className="size-4 group-open:rotate-90" />
          {t("moreFields")}
        </summary>
        <div className="mt-2 grid gap-3 sm:grid-cols-2">
          <TextField
            name="paid_by_name"
            label={t("paidByName")}
            maxLength={80}
            autoComplete="off"
            className="min-w-0"
            value={form.paidByName}
            onChange={(event) => update("paidByName", event.target.value)}
          />
          <TextField
            name="note"
            label={t("note")}
            maxLength={120}
            autoComplete="off"
            className="min-w-0"
            value={form.note}
            onChange={(event) => update("note", event.target.value)}
          />
          <p className="text-sm text-ink-muted sm:col-span-2">{t("moreFieldsHint")}</p>
        </div>
      </details>
      <section
        aria-labelledby="fee-allocation-title"
        className="space-y-2 border-t border-border pt-3"
      >
        <h2 id="fee-allocation-title" className="text-sm font-semibold text-ink">
          {t("allocationTitle")}
        </h2>
        {custom ? (
          <div className="grid gap-2 sm:grid-cols-2">
            {account.lines
              .filter((line) => line.collectable && (toPaise(line.due) ?? 0) > 0)
              .map((line) => (
                <MoneyField
                  key={lineKey(line)}
                  name={`alloc-${lineKey(line)}`}
                  label={`${line.label} · ${line.head_name ?? t("lateFee")}`}
                  hint={t("upTo", { amount: formatInr(line.due, locale) ?? line.due })}
                  className="min-w-0"
                  value={custom.get(lineKey(line)) ?? ""}
                  onValueChange={(value) =>
                    setCustom((current) => {
                      const next = new Map(current ?? []);
                      next.set(lineKey(line), value);
                      return next;
                    })
                  }
                />
              ))}
          </div>
        ) : (
          <ul className="space-y-0.5 text-sm">
            {allocation.map(({ line, paise }) => (
              <li key={lineKey(line)} className="flex justify-between gap-4">
                <span className="min-w-0">
                  {line.label} · {line.head_name ?? t("lateFee")}
                </span>
                <Amount value={fromPaise(paise)} />
              </li>
            ))}
          </ul>
        )}
        {custom ? <Placed custom={custom} amount={form.amount} /> : null}
        {errors.allocation ? (
          <p id={FIELD_ID.allocation} tabIndex={-1} className="text-sm font-semibold text-danger">
            {errors.allocation}
          </p>
        ) : null}
        <Button
          variant="ghost"
          size="sm"
          onClick={() =>
            setCustom((current) =>
              current
                ? null
                : new Map(allocation.map(({ line, paise }) => [lineKey(line), fromPaise(paise)])),
            )
          }
        >
          {custom ? t("useOldestFirst") : t("changeAllocation")}
        </Button>
      </section>
    </form>
  );
}

/** After saving: the receipt number large, Print focused (P), Next student (N), and "Send on
 * WhatsApp" as a secondary button without a shortcut (FR-MSG-026). */
function SavedPanel({
  saved,
  printRef,
  onNext,
  nextPart,
  onNextPart,
}: {
  saved: Receipt;
  printRef: RefObject<HTMLAnchorElement | null>;
  onNext: () => void;
  /** The next part of an "oldest first" split still without a receipt (FR-FEE-037). */
  nextPart?: PlannedPart | null;
  onNextPart?: (part: PlannedPart) => void;
}) {
  const t = useTranslations("fees.counter");
  const tf = useTranslations("fees");
  return (
    <Card title={t("savedTitle")} className="max-w-2xl">
      <div role="status" className="mt-2 space-y-2">
        <HeroFigure size="md" label={t("receiptNumber")} value={saved.receipt_number} />
        <p className="flex flex-wrap items-baseline gap-x-2">
          <span>{saved.student_name}</span>
          <span aria-hidden="true">·</span>
          <Amount value={saved.amount} className="num text-xl font-semibold whitespace-nowrap" />
          <span aria-hidden="true">·</span>
          <span className="num">{formatDate(saved.receipt_date)}</span>
        </p>
      </div>
      <div className="mt-5 flex flex-wrap items-center gap-2">
        <a
          ref={printRef}
          href={printHref(`/api/v1/fees/receipts/${saved.id}/print`)}
          target="_blank"
          rel="noopener noreferrer"
          onClick={onPrintClick({ close: true })}
          className={buttonClasses("primary", "lg")}
          aria-keyshortcuts="P"
        >
          <Icon name="file" className="size-4" />
          {t("print")} <Kbd className={KEYBOARD_ONLY}>P</Kbd>
          <span className="sr-only"> ({tf("newTab")})</span>
        </a>
        {nextPart && onNextPart ? (
          <Button variant="secondary" size="lg" onClick={() => onNextPart(nextPart)}>
            {t("years.nextPart", { year: nextPart.label })}
          </Button>
        ) : null}
        <Button variant="secondary" size="lg" onClick={onNext} aria-keyshortcuts="N">
          {t("next")} <Kbd className={KEYBOARD_ONLY}>N</Kbd>
        </Button>
        <Link
          href={`/fees/receipts/${saved.id}`}
          className="inline-flex min-h-10 items-center px-2 font-semibold text-primary underline underline-offset-4"
        >
          {t("openReceipt")}
        </Link>
      </div>
      {/* FR-MSG-026: a secondary action after the receipt is saved; Print keeps the focus. */}
      <div className="mt-4">
        <ReceiptWhatsApp receiptId={saved.id} />
      </div>
    </Card>
  );
}

/**
 * FR-DDA-116: a debit the parent's bank was already told of collects by itself. Cash taken for
 * the same fee then makes the parent pay twice (FR-FEE-190), so the clerk hears of it first.
 */
function AutopayOnTheWay({ accountId }: { accountId: string }) {
  const t = useTranslations("fees.counter");
  const locale = useLocale() as Locale;
  const box = useAccountAutopay(accountId);
  const mandate = box.status === "ready" ? box.data.mandate : null;
  const next = mandate?.status === "active" || mandate?.status === "paused" ? mandate : null;
  const debit = next?.next_debit;
  if (debit?.status !== "notified") return null;
  return (
    <Alert tone="warning" title={t("autopayTitle")}>
      {t("autopayBody", {
        amount: formatInr(debit.amount, locale) ?? "",
        date: formatDate(debit.on) ?? "",
      })}
    </Alert>
  );
}

/** Under the empty search: the receipt just saved, to print again when the paper jammed. */
function LastReceipt({ receipt }: { receipt: Receipt | null }) {
  const t = useTranslations("fees.counter");
  const tf = useTranslations("fees");
  if (receipt === null) return null;
  return (
    <p className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1 text-sm text-ink-muted">
      <span>
        {t("lastReceipt")}{" "}
        <Link
          href={`/fees/receipts/${receipt.id}`}
          className="num font-semibold text-primary underline underline-offset-4"
        >
          {receipt.receipt_number}
        </Link>{" "}
        · <Amount value={receipt.amount} />
      </span>
      <a
        href={printHref(`/api/v1/fees/receipts/${receipt.id}/print`)}
        target="_blank"
        rel="noopener noreferrer"
        onClick={onPrintClick({ close: true })}
        className={buttonClasses("secondary", "sm")}
      >
        {t("printAgain")}
        <span className="sr-only"> ({tf("newTab")})</span>
      </a>
    </p>
  );
}

/**
 * The fee counter (US-2102; FR-FEE-010, FR-FEE-022; docs/17 §5.8): keyboard-only at 1366×768.
 * Focus starts in the search box (`/` or `F2` brings it back); Enter picks a student; the
 * amount is pre-filled with what is overdue (else the next instalment, FR-FIT-053) and selected;
 * C/Q/B/U/D choose the mode, in the amount or on the mode itself; Enter or Ctrl+Enter saves; after
 * saving P opens the print dialog (FR-FIT-054) and N starts the next student. Receipts are dated today (IST) by the server: there is no date field (no backdating).
 * From `lg` the dues sit left of the payment so a typical student fits without scrolling; the
 * order is search → dues → amount → mode → mode fields → save → where the money goes → earlier
 * years → family.
 */
export function CounterScreen({ initialAccountId = null }: { initialAccountId?: string | null }) {
  const t = useTranslations("fees.counter");
  const tc = useTranslations("common");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(COLLECT);
  const status = useFeeStatus(me !== undefined && allowed);
  const searchRef = useRef<HTMLInputElement | null>(null);
  const printRef = useRef<HTMLAnchorElement | null>(null);
  const [accountId, setAccountId] = useState<string | null>(initialAccountId);
  const account = useAccount(accountId, true);
  const [saved, setSaved] = useState<Receipt | null>(null);
  /** The receipt before this student: printed again without looking for it (a paper jam). */
  const [last, setLast] = useState<Receipt | null>(null);
  const loaded = account.status === "ready" ? account.data : null;
  // FM-01 (FR-FEE-037): the clerk's "oldest first" split and the part on the form now.
  const [plan, setPlan] = useState<SplitPlan | null>(null);
  const [preset, setPreset] = useState<{ accountId: string; amount: string } | null>(null);
  const nextPart = plan?.parts.find((part) => !plan.done.includes(part.account_id)) ?? null;
  const presetAmount = loaded && preset?.accountId === loaded.id ? preset.amount : undefined;

  const takePart = useCallback((part: PlannedPart) => {
    setSaved(null);
    setAccountId(part.account_id);
    setPreset({ accountId: part.account_id, amount: part.amount });
  }, []);
  const onSaved = useCallback(
    (receipt: Receipt) => {
      if (preset?.accountId === receipt.account_id) {
        setPlan((current) =>
          current ? { ...current, done: [...current.done, receipt.account_id] } : current,
        );
      }
      setPreset(null);
      setSaved(receipt);
      setLast(receipt);
    },
    [preset],
  );

  useEffect(() => {
    if (saved) printRef.current?.focus();
    else if (accountId === null) searchRef.current?.focus();
  }, [saved, accountId, status.status]);

  const nextStudent = useCallback(() => {
    setSaved(null);
    setAccountId(null);
    setPlan(null);
    setPreset(null);
  }, []);

  // `/` or F2 focuses the search from anywhere on the counter; P and N after saving.
  useEffect(() => {
    function onKey(event: globalThis.KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      const typing =
        target instanceof HTMLInputElement ||
        target instanceof HTMLTextAreaElement ||
        target instanceof HTMLSelectElement;
      if (event.key === "F2" || (event.key === "/" && !typing)) {
        event.preventDefault();
        if (saved) nextStudent();
        else searchRef.current?.focus();
        return;
      }
      if (saved && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
        if (event.key.toLowerCase() === "n") {
          event.preventDefault();
          nextStudent();
        } else if (event.key.toLowerCase() === "p") {
          event.preventDefault();
          printRef.current?.click();
        }
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [saved, nextStudent]);

  const collecting = status.status === "ready" && !status.data.day_closed && !saved;
  const header = (
    <PageHeader
      title={t("title")}
      // The keys sit beside the title: every row saved here keeps "Save" on a 768px screen.
      actions={collecting ? <ShortcutHints /> : undefined}
      className="mb-0 md:mb-0"
    />
  );
  if (me !== undefined && !allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoAccess />
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {header}
      <FeesGate data={status}>
        {(info) =>
          info.day_closed ? (
            <Alert tone="warning" title={t("dayClosedTitle")}>
              {t("dayClosedBody")}
            </Alert>
          ) : saved ? (
            <SavedPanel
              saved={saved}
              printRef={printRef}
              onNext={nextStudent}
              nextPart={nextPart}
              onNextPart={takePart}
            />
          ) : (
            // The payment comes right after the dues, on a phone too; earlier years and the
            // family follow it. From lg it stands beside them, its Save button on the screen.
            <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,27rem)] lg:grid-rows-[auto_1fr] lg:items-start">
              <div className="min-w-0 space-y-4">
                <Card padding="sm">
                  <StudentSearch
                    inputRef={searchRef}
                    showHint={accountId === null}
                    onPick={(m) => {
                      setAccountId(m.account_id);
                      setPreset(null);
                      if (plan?.studentId !== m.student_id) setPlan(null);
                    }}
                  />
                </Card>
                {accountId === null ? (
                  <LastReceipt receipt={last} />
                ) : account.status === "loading" ? (
                  <LoadingState label={tc("loading")} />
                ) : loaded ? (
                  <DuesPanel account={loaded} today={info.today} />
                ) : (
                  <FeesGate data={account}>{() => null}</FeesGate>
                )}
              </div>
              {loaded ? (
                <>
                  <div className="min-w-0 space-y-3 lg:row-span-2">
                    <AutopayOnTheWay accountId={loaded.id} />
                    <PaymentForm
                      key={`${loaded.id}:${loaded.version}:${presetAmount ?? ""}`}
                      account={loaded}
                      today={info.today}
                      initialAmount={presetAmount}
                      onSaved={onSaved}
                    />
                  </div>
                  <div className="min-w-0 space-y-4 empty:hidden">
                    <EarlierYearsPanel
                      studentId={loaded.student_id}
                      currentAccountId={loaded.id}
                      plan={plan}
                      onCollect={(id) => {
                        setAccountId(id);
                        setPreset(null);
                      }}
                      onSplit={setPlan}
                      onTakePart={takePart}
                    />
                    {/* FM-07 (FR-FEE-101..107): siblings and one payment for the family. */}
                    <FamilyPanel studentId={loaded.student_id} />
                  </div>
                </>
              ) : null}
            </div>
          )
        }
      </FeesGate>
    </div>
  );
}
