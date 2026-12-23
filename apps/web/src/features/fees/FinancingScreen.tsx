"use client";

import type { Zod } from "@/lib/forms";
import { useLocale, useTranslations } from "next-intl";
import { useRef, useState, type FormEvent } from "react";
import { DateField } from "@/components/form/DateField";
import { FileField } from "@/components/form/FileField";
import { MoneyField } from "@/components/form/MoneyField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { MetricRow } from "@/components/ui/MetricRow";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import {
  UploadError,
  uploadDocument,
  extensionOf,
  useUploadKeys,
  type UploadProgress,
} from "@/features/imports/upload";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatCount, formatDate, formatDateTime, formatInr, formatMonth } from "@/lib/format";
import { translateOr } from "@/lib/i18n-dynamic";
import { REASON_MAX } from "./data";
import {
  clawback,
  FINANCING_READERS,
  FINANCING_REPORT_READERS,
  IGNORE_REASONS,
  ignoreLine,
  importSettlements,
  matchLine,
  SETTLEMENT_MAX_BYTES,
  settleFinanced,
  useFinanced,
  useFinancingReport,
  useFinancingSettings,
  useImports,
  usePartners,
  useReview,
  withdrawFinanced,
  WITHDRAW_REASONS,
  type FinancedPayment,
  type SettlementDetail,
  type SettlementLine,
} from "./financing";
import { FeesGate, NoAccess } from "./parts";
import { useCsvDownload } from "./report-parts";

const FINANCED_PILL: Record<string, PillVariant> = {
  awaiting: "review",
  settled: "done",
  withdrawn: "sample",
  clawed_back: "sample",
};
const LINE_PILL: Record<string, PillVariant> = {
  posted: "done",
  needs_review: "review",
  ignored: "sample",
};
const isoDate = (z: Zod) => z.string().regex(/^\d{4}-\d{2}-\d{2}$/, { error: "invalidDate" });
const money = (z: Zod) =>
  z
    .string()
    .trim()
    .regex(/^\d{1,11}(\.\d{1,2})?$/, { error: "invalidAmount" });
/** Said as soon as the file is chosen, and again before it is sent. */
function settlementFileProblem(file: File): "fileType" | "fileTooLarge" | null {
  if (!["xlsx", "csv"].includes(extensionOf(file.name))) return "fileType";
  return file.size > SETTLEMENT_MAX_BYTES ? "fileTooLarge" : null;
}

/** Today in India (IST) as YYYY-MM-DD: the latest settlement date a person may type. */
export function istToday(now: Date = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata" }).format(now);
}

/** A settlement posts a receipt: the account, its statement, the receipts, dues and reports. */
const INVALIDATE = [["staff", "fees"]];

export function FinancedStatusPill({ status }: { status: string }) {
  const t = useTranslations("fees.financing.status");
  return <Pill variant={FINANCED_PILL[status] ?? "tag"}>{translateOr(t, status, "awaiting")}</Pill>;
}

/** "Record settlement": the partner's settlement typed from its advice (FR-FEE-168, 170). */
export function SettleDialog({ financed, today }: { financed: FinancedPayment; today: string }) {
  const t = useTranslations("fees.financing");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("settle")}
      triggerSize="sm"
      triggerDescription={financed.student_name ?? ""}
      title={t("settleTitle", { amount: formatInr(financed.amount, locale) ?? "" })}
      description={t("settleBody", { partner: financed.partner_name })}
      consequence={t("settleConsequence")}
      confirmLabel={t("settleConfirm")}
      schema={(z) =>
        z.object({
          settlement_date: isoDate(z),
          reference: z
            .string()
            .trim()
            .regex(/^[A-Za-z0-9][A-Za-z0-9/_.-]{0,39}$/, { error: "invalidReference" }),
          amount: money(z),
          deduction: money(z),
        })
      }
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) => settleFinanced(api, financed.id, input)}
    >
      {(errors) => (
        <>
          <DateField
            name="settlement_date"
            label={t("settlementDate")}
            defaultValue={today}
            max={today}
            error={errors.settlement_date}
          />
          <TextField
            name="reference"
            label={t("reference")}
            hint={t("referenceHint")}
            error={errors.reference}
            maxLength={40}
          />
          <MoneyField
            name="amount"
            label={t("received")}
            hint={t("receivedHint")}
            defaultValue={financed.amount}
            error={errors.amount}
          />
          <MoneyField
            name="deduction"
            label={t("deduction")}
            hint={t("deductionHint", { amount: formatInr(financed.amount, locale) ?? "" })}
            defaultValue="0.00"
            error={errors.deduction}
          />
        </>
      )}
    </ActionDialog>
  );
}

export function WithdrawDialog({ financed }: { financed: FinancedPayment }) {
  const t = useTranslations("fees.financing");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("withdraw")}
      triggerSize="sm"
      triggerVariant="secondary"
      triggerDescription={financed.student_name ?? ""}
      title={t("withdrawTitle")}
      description={t("withdrawBody")}
      confirmLabel={t("withdraw")}
      schema={(z) => z.object({ reason_code: z.enum(WITHDRAW_REASONS) })}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) => withdrawFinanced(api, financed.id, input.reason_code)}
    >
      {(errors) => (
        <SelectField
          name="reason_code"
          label={t("withdrawReason")}
          error={errors.reason_code}
          options={WITHDRAW_REASONS.map((r) => ({ value: r, label: t(`withdrawReasons.${r}`) }))}
        />
      )}
    </ActionDialog>
  );
}

export function ClawbackDialog({ financed }: { financed: FinancedPayment }) {
  const t = useTranslations("fees.financing");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("clawback")}
      triggerSize="sm"
      triggerVariant="secondary"
      triggerDescription={financed.receipt_number ?? ""}
      title={t("clawbackTitle", { number: financed.receipt_number ?? "" })}
      description={t("clawbackBody")}
      consequence={t("clawbackConsequence")}
      confirmLabel={t("clawbackConfirm")}
      confirmVariant="danger"
      schema={(z) =>
        z.object({
          reason: z
            .string()
            .trim()
            .min(10, { error: "tooShort" })
            .max(REASON_MAX, { error: "tooLong" }),
        })
      }
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) => clawback(api, financed.id, input.reason)}
    >
      {(errors) => (
        <TextAreaField
          name="reason"
          label={t("clawbackReason")}
          defaultValue={t("clawbackReasonDefault")}
          error={errors.reason}
          maxLength={REASON_MAX}
          rows={3}
        />
      )}
    </ActionDialog>
  );
}

function MatchDialog({ line }: { line: SettlementLine }) {
  const t = useTranslations("fees.financing");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("match")}
      triggerSize="sm"
      triggerDisabled={(line.candidates ?? []).length === 0}
      triggerDescription={line.reference}
      title={t("matchTitle", { reference: line.reference })}
      description={t("matchBody", { amount: formatInr(line.gross_amount, locale) ?? "" })}
      consequence={t("matchConsequence")}
      confirmLabel={t("matchConfirm")}
      schema={(z) => z.object({ financed_payment_id: z.string().uuid() })}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) => matchLine(api, line.id, input.financed_payment_id)}
    >
      {(errors) => (
        <SelectField
          name="financed_payment_id"
          label={t("matchWith")}
          error={errors.financed_payment_id}
          options={(line.candidates ?? []).map((c) => ({
            value: c.financed_payment_id,
            label: t("candidate", {
              name: c.student_name ?? "—",
              admission: c.admission_no ?? "—",
              amount: formatInr(c.amount, locale) ?? "",
            }),
          }))}
        />
      )}
    </ActionDialog>
  );
}

function IgnoreDialog({ line }: { line: SettlementLine }) {
  const t = useTranslations("fees.financing");
  const api = useBffClient("staff");
  return (
    <ActionDialog
      triggerLabel={t("ignore")}
      triggerSize="sm"
      triggerVariant="ghost"
      triggerDescription={line.reference}
      title={t("ignoreTitle", { reference: line.reference })}
      description={t("ignoreBody")}
      confirmLabel={t("ignore")}
      schema={(z) => z.object({ reason: z.enum(IGNORE_REASONS) })}
      invalidate={INVALIDATE}
      errorNamespace="fees"
      submit={(input) => ignoreLine(api, line.id, input.reason)}
    >
      {(errors) => (
        <SelectField
          name="reason"
          label={t("ignoreReason")}
          error={errors.reason}
          options={IGNORE_REASONS.map((r) => ({ value: r, label: t(`ignoreReasons.${r}`) }))}
        />
      )}
    </ActionDialog>
  );
}

function LinesTable({ lines, actions }: { lines: readonly SettlementLine[]; actions: boolean }) {
  const t = useTranslations("fees.financing");
  const locale = useLocale() as Locale;
  return (
    <TableScroll label={t("linesLabel")}>
      <Table>
        <caption className="sr-only">{t("linesLabel")}</caption>
        <THead>
          <Tr>
            <Th>{t("settlementDate")}</Th>
            <Th>{t("reference")}</Th>
            <Th>{t("student")}</Th>
            <Th numeric>{t("received")}</Th>
            <Th numeric>{t("deduction")}</Th>
            <Th>{t("lineStatus")}</Th>
            {actions ? (
              <Th>
                <span className="sr-only">{t("actions")}</span>
              </Th>
            ) : null}
          </Tr>
        </THead>
        <TBody>
          {lines.map((l) => (
            <Tr key={l.id}>
              <Td className="num whitespace-nowrap">{formatDate(l.settlement_date)}</Td>
              <Td className="num">
                {l.reference}
                <span className="block text-sm text-ink-muted">{l.partner_name}</span>
              </Td>
              <Td className="num">{l.admission_no ?? l.partner_student_ref ?? "—"}</Td>
              <Td numeric>{formatInr(l.amount, locale)}</Td>
              <Td numeric>{formatInr(l.deduction, locale)}</Td>
              <Td>
                <Pill variant={LINE_PILL[l.status] ?? "tag"}>{t(`lineStatuses.${l.status}`)}</Pill>
                {l.review_reason ? (
                  <span className="block text-sm text-ink-muted">
                    {t(`reviewReasons.${l.review_reason}`)}
                  </span>
                ) : null}
                {l.receipt_id && l.receipt_number ? (
                  <Link className="block text-sm" href={`/fees/receipts/${l.receipt_id}`}>
                    {l.receipt_number}
                  </Link>
                ) : null}
              </Td>
              {actions ? (
                <Td>
                  {l.status === "needs_review" ? (
                    <div className="flex flex-wrap gap-2">
                      <MatchDialog line={l} />
                      <IgnoreDialog line={l} />
                    </div>
                  ) : null}
                </Td>
              ) : null}
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

function ReviewTab() {
  const t = useTranslations("fees.financing");
  const review = useReview();
  return (
    <FeesGate data={review}>
      {(r) => (
        <Card title={t("reviewTitle", { count: r.total })} description={t("reviewBody")}>
          {r.lines.length === 0 ? (
            <p>{t("reviewEmpty")}</p>
          ) : (
            <LinesTable lines={r.lines} actions />
          )}
        </Card>
      )}
    </FeesGate>
  );
}

function UploadTab() {
  const t = useTranslations("fees.financing");
  const ts = useTranslations("insights.sheet");
  const api = useBffClient("staff");
  const me = useStaffMe();
  const partners = usePartners();
  const fileRef = useRef<HTMLInputElement>(null);
  const [partner, setPartner] = useState("");
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [result, setResult] = useState<SettlementDetail | null>(null);
  const uploadKeys = useUploadKeys();
  const imports = useImports();
  const read = useApiMutation((documentId: string) => importSettlements(api, partner, documentId), {
    invalidate: INVALIDATE,
  });
  const active = partners.status === "ready" ? partners.data.filter((p) => p.active) : [];

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file = fileRef.current?.files?.[0];
    setProblem(null);
    setError(undefined);
    setResult(null);
    if (!partner) return setProblem("partnerRequired");
    if (!file) return setProblem("fileRequired");
    const unfit = settlementFileProblem(file);
    if (unfit) return setProblem(unfit);
    try {
      const documentId = await uploadDocument(api, file, "import_file", {
        onProgress: setProgress,
        // Only the uploader may read it; the API deletes it once read (FR-FEE-167).
        acl: me ? [{ principal_type: "membership", principal_ref: me.membership_id }] : [],
        keys: uploadKeys.keys({ file, preset: partner }),
      });
      setProgress(null);
      const out = await read.mutateAsync(documentId);
      uploadKeys.succeeded();
      if (fileRef.current) fileRef.current.value = "";
      setResult(out);
    } catch (failure) {
      uploadKeys.failed(failure);
      if (failure instanceof UploadError) setProblem(`upload.${failure.code}`);
      else setError(failure);
    } finally {
      // After a failure the file stays chosen: one click tries again.
      setProgress(null);
    }
  }

  return (
    <div className="space-y-5">
      <Card title={t("uploadTitle")} description={t("uploadBody")}>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-3">
          <Alert tone="info">{t("deletedNote")}</Alert>
          <SelectField
            name="partner"
            label={t("partner")}
            value={partner}
            onChange={(e) => setPartner(e.target.value)}
            options={[
              { value: "", label: t("choosePartner") },
              ...active.map((p) => ({ value: p.id, label: p.display_name })),
            ]}
          />
          <FileField
            name="file"
            inputRef={fileRef}
            label={t("file")}
            title={t("fileTitle")}
            accept=".xlsx,.csv"
            icon="upload"
            check={(files) => {
              const found = files[0] ? settlementFileProblem(files[0]) : null;
              return found ? translateOr(ts, `fileProblem.${found}`, "fileProblem.fileType") : null;
            }}
            onFiles={() => setProblem(null)}
          />
          <Button type="submit" disabled={progress !== null || read.isPending}>
            {t("read")}
          </Button>
          {progress ? (
            <p className="text-sm text-ink-muted" role="status">
              {ts(`stage.${progress.stage}`)}
            </p>
          ) : read.isPending ? (
            <p className="text-sm text-ink-muted" role="status">
              {t("reading")}
            </p>
          ) : null}
        </form>
        {problem ? (
          <Alert tone="danger" live className="mt-3">
            {problem === "partnerRequired"
              ? t("partnerRequired")
              : translateOr(ts, `fileProblem.${problem}`, "fileProblem.fileType")}
          </Alert>
        ) : null}
        <ApiErrorAlert error={error} namespace="fees" className="mt-3" />
        {result ? (
          <div className="mt-4 space-y-3">
            <Alert tone="success" live>
              {t("readDone", {
                posted: result.settlement.posted_count,
                review: result.settlement.review_count,
                duplicates: result.settlement.duplicate_count,
              })}
            </Alert>
            {result.skipped_cells ? (
              <Alert tone="warning">{ts("aadhaarSkipped", { count: result.skipped_cells })}</Alert>
            ) : null}
            {result.lines.length > 0 ? <LinesTable lines={result.lines} actions={false} /> : null}
          </div>
        ) : null}
      </Card>
      <FeesGate data={imports}>
        {(rows) => (
          <Card title={t("importsTitle")}>
            {rows.length === 0 ? (
              <p>{t("importsEmpty")}</p>
            ) : (
              <TableScroll label={t("importsTitle")}>
                <Table>
                  <THead>
                    <Tr>
                      <Th>{t("importedAt")}</Th>
                      <Th>{t("partner")}</Th>
                      <Th numeric>{t("posted")}</Th>
                      <Th numeric>{t("toReview")}</Th>
                      <Th numeric>{t("duplicates")}</Th>
                    </Tr>
                  </THead>
                  <TBody>
                    {rows.map((r) => (
                      <Tr key={r.id}>
                        <Td className="num whitespace-nowrap">
                          {formatDateTime(r.imported_at)}
                          <span className="block text-sm text-ink-muted">
                            {t(`sources.${r.source}`)} · {r.imported_by_name ?? "—"}
                          </span>
                        </Td>
                        <Td>{r.partner_name}</Td>
                        <Td numeric>{r.posted_count}</Td>
                        <Td numeric>{r.review_count}</Td>
                        <Td numeric>{r.duplicate_count}</Td>
                      </Tr>
                    ))}
                  </TBody>
                </Table>
              </TableScroll>
            )}
          </Card>
        )}
      </FeesGate>
    </div>
  );
}

export function FinancedTable({
  rows,
  today,
  showStudent,
}: {
  rows: readonly FinancedPayment[];
  today: string;
  showStudent: boolean;
}) {
  const t = useTranslations("fees.financing");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  return (
    <TableScroll label={t("financedLabel")}>
      <Table>
        <caption className="sr-only">{t("financedLabel")}</caption>
        <THead>
          <Tr>
            {showStudent ? <Th>{t("student")}</Th> : null}
            <Th>{t("partner")}</Th>
            <Th>{t("covers")}</Th>
            <Th numeric>{t("amount")}</Th>
            <Th>{t("lineStatus")}</Th>
            <Th>
              <span className="sr-only">{t("actions")}</span>
            </Th>
          </Tr>
        </THead>
        <TBody>
          {rows.map((f) => (
            <Tr key={f.id}>
              {showStudent ? (
                <Td>
                  <Link href={`/fees/accounts/${f.account_id}`}>{f.student_name ?? "—"}</Link>
                  <span className="block text-sm text-ink-muted">
                    {[f.admission_no, f.class_section].filter(Boolean).join(" · ")}
                  </span>
                </Td>
              ) : null}
              <Td>
                {f.partner_name}
                {f.partner_ref ? (
                  <span className="num block text-sm text-ink-muted">{f.partner_ref}</span>
                ) : null}
              </Td>
              <Td>
                <ul className="text-sm">
                  {f.allocations.map((a) => (
                    <li key={`${a.instalment_no}-${a.head_id ?? "late"}`}>
                      {a.label}: {a.head_name}{" "}
                      <span className="num">{formatInr(a.amount, locale)}</span>
                    </li>
                  ))}
                </ul>
              </Td>
              <Td numeric>{formatInr(f.amount, locale)}</Td>
              <Td>
                <FinancedStatusPill status={f.status} />
                {f.receipt_id && f.receipt_number ? (
                  <Link className="block text-sm" href={`/fees/receipts/${f.receipt_id}`}>
                    {f.receipt_number}
                  </Link>
                ) : null}
                {f.received !== null && f.deduction !== null ? (
                  <span className="block text-sm text-ink-muted">
                    {t("settledText", {
                      received: formatInr(f.received, locale) ?? "",
                      deduction: formatInr(f.deduction, locale) ?? "",
                      date: formatDate(f.settled_on) ?? "",
                    })}
                  </span>
                ) : null}
              </Td>
              <Td>
                <div className="flex flex-wrap gap-2">
                  {f.status === "awaiting" && can("fee.reconcile") ? (
                    <SettleDialog financed={f} today={today} />
                  ) : null}
                  {f.status === "awaiting" && can("fee.collect") ? (
                    <WithdrawDialog financed={f} />
                  ) : null}
                  {f.status === "settled" && can("fee.reconcile") ? (
                    <ClawbackDialog financed={f} />
                  ) : null}
                </div>
              </Td>
            </Tr>
          ))}
        </TBody>
      </Table>
    </TableScroll>
  );
}

function FinancedTab({ today }: { today: string }) {
  const t = useTranslations("fees.financing");
  const [status, setStatus] = useState<"awaiting" | "settled" | "withdrawn" | "">("awaiting");
  const rows = useFinanced(status);
  return (
    <Card title={t("financedTitle")} description={t("financedBody")}>
      <div className="space-y-4">
        <SelectField
          name="status"
          label={t("filter")}
          value={status}
          onChange={(e) => setStatus(e.target.value as typeof status)}
          options={[
            { value: "awaiting", label: t("status.awaiting") },
            { value: "settled", label: t("status.settled") },
            { value: "withdrawn", label: t("status.withdrawn") },
            { value: "", label: t("allStatuses") },
          ]}
        />
        <FeesGate data={rows}>
          {(list) =>
            list.length === 0 ? (
              <p>{t("financedEmpty")}</p>
            ) : (
              <FinancedTable rows={list} today={today} showStudent />
            )
          }
        </FeesGate>
      </div>
    </Card>
  );
}

function ReportTab() {
  const t = useTranslations("fees.financing");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const report = useFinancingReport();
  const api = useBffClient("staff");
  const csv = useCsvDownload(async () => ({
    name: "fee-financing.csv",
    text: await unwrap(api.GET("/api/v1/fees/reports/financing.csv", { parseAs: "text" })),
  }));
  return (
    <FeesGate data={report}>
      {(r) => (
        <div className="space-y-5">
          <MetricRow
            label={tc("keyNumbers")}
            unavailableLabel={tc("notAvailable")}
            items={[
              {
                id: "reportFinanced",
                label: t("reportFinanced"),
                value: formatInr(r.financed, locale),
              },
              { id: "reportCost", label: t("reportCost"), value: formatInr(r.subvention, locale) },
              {
                id: "reportUnmatched",
                label: t("reportUnmatched", { count: r.unmatched_count }),
                value: formatInr(r.unmatched_total, locale),
              },
              {
                id: "reportAwaiting",
                label: t("reportAwaiting", { count: r.awaiting_count }),
                value: formatInr(r.awaiting_total, locale),
              },
            ]}
          />
          <Card
            title={t("reportTitle", {
              from: formatDate(r.date_from) ?? "",
              to: formatDate(r.date_to) ?? "",
            })}
            actions={
              can("fee.report") ? (
                <Button variant="secondary" disabled={csv.pending} onClick={csv.run}>
                  {csv.pending ? tc("working") : t("download")}
                </Button>
              ) : null
            }
          >
            <ApiErrorAlert error={csv.error} namespace="fees" className="mb-3" />
            <TableScroll label={t("reportTitle", { from: "", to: "" })}>
              <Table>
                <THead>
                  <Tr>
                    <Th>{t("month")}</Th>
                    <Th numeric>{t("settledCount")}</Th>
                    <Th numeric>{t("reportFinanced")}</Th>
                    <Th numeric>{t("received")}</Th>
                    <Th numeric>{t("reportCost")}</Th>
                    <Th numeric>{t("clawedBack")}</Th>
                  </Tr>
                </THead>
                <TBody>
                  {r.months.map((m) => (
                    <Tr key={m.month}>
                      <Td>{formatMonth(m.month, locale)}</Td>
                      <Td numeric>{formatCount(m.settled_count, locale)}</Td>
                      <Td numeric>{formatInr(m.financed, locale)}</Td>
                      <Td numeric>{formatInr(m.received, locale)}</Td>
                      <Td numeric>{formatInr(m.subvention, locale)}</Td>
                      <Td numeric>{formatInr(m.clawed_back, locale)}</Td>
                    </Tr>
                  ))}
                </TBody>
              </Table>
            </TableScroll>
          </Card>
        </div>
      )}
    </FeesGate>
  );
}

/**
 * `/fees/financing` (ADR-0063; FR-FEE-160..179): settlements of fee financing partners. The
 * review queue (lines that did not match, never forced), the partner's settlement report upload,
 * the financed payments still awaited (record a settlement, withdraw, clawback) and the report.
 * SchoolOS only records what the partner paid the school; the EMI is the partner's.
 */
export function FinancingScreen() {
  const t = useTranslations("fees.financing");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = FINANCING_READERS.some((p) => can(p));
  const settings = useFinancingSettings(me !== undefined && allowed);
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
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
  const today = istToday();
  const reconcile = can("fee.reconcile");
  return (
    <div className="space-y-5">
      {header}
      <FeesGate data={settings}>
        {(s) => (
          <div className="space-y-5">
            {!s.enabled ? (
              <Alert tone="info">
                {t("off")}{" "}
                {can("fee.manage") ? (
                  <Link href="/settings/fees/financing">{t("offLink")}</Link>
                ) : null}
              </Alert>
            ) : null}
            <Alert tone="info">{t("partnerNote")}</Alert>
            <Tabs
              label={t("tabsLabel")}
              items={[
                ...(reconcile
                  ? [
                      { id: "review", label: t("tabReview"), panel: <ReviewTab /> },
                      { id: "upload", label: t("tabUpload"), panel: <UploadTab /> },
                    ]
                  : []),
                { id: "financed", label: t("tabFinanced"), panel: <FinancedTab today={today} /> },
                ...(FINANCING_REPORT_READERS.some((p) => can(p))
                  ? [{ id: "report", label: t("tabReport"), panel: <ReportTab /> }]
                  : []),
              ]}
            />
          </div>
        )}
      </FeesGate>
    </div>
  );
}
