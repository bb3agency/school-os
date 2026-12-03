"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useId, useMemo, useRef, useState } from "react";
import * as z from "@/lib/zod";
import { DateField } from "@/components/form/DateField";
import { MoneyField } from "@/components/form/MoneyField";
import { NumberField } from "@/components/form/NumberField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge, Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { Icon } from "@/components/ui/Icon";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { Input, TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { SelectField } from "@/components/ui/Select";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { useSchoolDays } from "@/features/school-calendar/days";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { addMonths } from "@/lib/days";
import { formatDate, formatInr } from "@/lib/format";
import { useIntentKey } from "@/lib/forms";
import {
  FINANCE_READ,
  fromPaise,
  ifMatch,
  KEYS,
  MANAGE,
  toPaise,
  useHeads,
  type Head,
  type Plan,
  type PlanApply,
} from "./data";
import { istDay } from "./followups";
import { FeesGate, NoAccess } from "./parts";
import { StructureNoticeCard } from "./StructureNotice";

const headSchema = z.object({
  code: z
    .string()
    .trim()
    .regex(/^[A-Za-z0-9][A-Za-z0-9_-]{0,19}$/, { error: "invalidHeadCode" }),
  name: z.string().trim().min(1, { error: "required" }).max(80, { error: "tooLong" }),
  kind: z.enum(["tuition", "admission", "exam", "books", "transport", "other"]),
  taxable: z
    .string()
    .optional()
    .transform((v) => v === "on"),
  tax_tuition: z
    .string()
    .optional()
    .transform((v) => v === "on"),
});

const HEAD_KINDS = ["tuition", "admission", "exam", "books", "transport", "other"] as const;
type HeadKind = (typeof HEAD_KINDS)[number];

/** FM-06 (FR-FEE-047): change whether a head counts as tuition on the tax certificate. */
const headTaxSchema = z.object({
  tax_tuition: z
    .string()
    .optional()
    .transform((v) => v === "on"),
});

/**
 * The head's kind and "counts as tuition for tax" (FR-FEE-047): the box follows the kind (on
 * for tuition, off otherwise, as the API's default) until the person ticks or clears it.
 */
function HeadKindAndTax() {
  const t = useTranslations("fees.setup");
  const tf = useTranslations("fees");
  const tt = useTranslations("fees.taxCertificate");
  const hintId = useId();
  const [kind, setKind] = useState<HeadKind>("tuition");
  const [taxTuition, setTaxTuition] = useState<boolean | null>(null);
  return (
    <>
      <SelectField
        name="kind"
        label={t("headKind")}
        value={kind}
        onChange={(e) => setKind(e.target.value as HeadKind)}
        options={HEAD_KINDS.map((k) => ({ value: k, label: tf(`headKinds.${k}`) }))}
      />
      <div>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            name="tax_tuition"
            aria-describedby={hintId}
            checked={taxTuition ?? kind === "tuition"}
            onChange={(e) => setTaxTuition(e.target.checked)}
          />
          {tt("headToggle")}
        </label>
        <p id={hintId} className="text-sm text-ink-muted">
          {tt("headToggleHint")}
        </p>
      </div>
    </>
  );
}

/** Edit a head's "counts as tuition for tax" (`fee.manage`, If-Match; FR-FEE-047). */
function HeadTaxDialog({ head }: { head: Head }) {
  const tt = useTranslations("fees.taxCertificate");
  const api = useBffClient("staff");
  const hintId = useId();
  return (
    <ActionDialog
      triggerLabel={tt("editHead")}
      triggerSize="sm"
      triggerVariant="ghost"
      triggerDescription={head.name}
      title={tt("editHeadTitle", { name: head.name })}
      confirmLabel={tt("save")}
      consequence={tt("editHeadConsequence")}
      schema={headTaxSchema}
      invalidate={[KEYS.heads]}
      errorNamespace="fees"
      submit={(input) =>
        unwrap(
          api.PATCH("/api/v1/fees/heads/{head_id}", {
            params: { path: { head_id: head.id } },
            headers: { "If-Match": ifMatch(head.version) },
            body: { tax_tuition: input.tax_tuition },
          }),
        )
      }
    >
      {() => (
        <div>
          <label className="flex items-center gap-2">
            <input
              type="checkbox"
              name="tax_tuition"
              aria-describedby={hintId}
              defaultChecked={head.tax_tuition}
            />
            {tt("headToggle")}
          </label>
          <p id={hintId} className="text-sm text-ink-muted">
            {tt("headToggleHint")}
          </p>
        </div>
      )}
    </ActionDialog>
  );
}

interface Column {
  label: string;
  due_on: string;
}

/** Grace days: a whole number (the API takes 0..90). */
const GRACE_DAYS = /^\d{1,3}$/;

type LateKind = "none" | "flat_per_instalment" | "per_day";

/** A plan's late-fee rule (the API's own shape) as the editor's and the card's fields. */
function lateRuleOf(plan: Plan): { kind: LateKind; amount: string; grace: string; cap: string } {
  const rule = plan.late_fee_rule as Partial<
    Record<"kind" | "amount" | "grace_days" | "cap", string | number | null>
  >;
  const kind = rule.kind === "flat_per_instalment" || rule.kind === "per_day" ? rule.kind : "none";
  return {
    kind,
    amount: String(rule.amount ?? ""),
    grace: String(rule.grace_days ?? 0),
    cap: String(rule.cap ?? ""),
  };
}

/** A draft's amounts as the editor's grid: `<head id>:<instalment index>` → rupees. */
function cellsOf(plan: Plan): Record<string, string> {
  return Object.fromEntries(
    plan.instalments.flatMap((instalment, i) =>
      Object.entries(instalment.amounts).map(([headId, amount]) => [`${headId}:${i}`, amount]),
    ),
  );
}

/**
 * The plan editor (docs/17 §5.8): a grid of heads × instalments with live totals; each head's
 * annual amount is the sum of its row (so instalments always add up, FR-FEE-003). Saves a draft:
 * a new one, or the changes to `plan` (a draft, also the copy "New version" makes; FR-FEE-004,
 * FR-LIVE-009). A draft keeps its year, class and category.
 */
function PlanEditor({
  plan,
  heads,
  years,
  classes,
  onSaved,
  onCancel,
}: {
  plan?: Plan | undefined;
  heads: Head[];
  years: { id: string; label: string; starts_on: string; ends_on: string; is_current: boolean }[];
  classes: { id: string; display_en: string }[];
  onSaved: () => void;
  onCancel: () => void;
}) {
  const t = useTranslations("fees.setup");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const current = years.find((y) => y.is_current) ?? years[0];
  const [yearId, setYearId] = useState(plan?.academic_year_id ?? current?.id ?? "");
  const [classId, setClassId] = useState(plan?.class_id ?? classes[0]?.id ?? "");
  const [name, setName] = useState(plan?.name ?? "");
  const [category, setCategory] = useState(plan?.category_code ?? "");
  const [columns, setColumns] = useState<Column[]>(
    () =>
      plan?.instalments.map(({ label, due_on }) => ({ label, due_on })) ?? [
        { label: t("term", { no: 1 }), due_on: current?.starts_on ?? "" },
      ],
  );
  // A draft made from an older version may still charge a head that is no longer in use.
  const planned = new Set(plan?.lines.map((line) => line.head_id));
  const active = heads.filter((h) => h.active || planned.has(h.id));
  const [cells, setCells] = useState<Record<string, string>>(() => (plan ? cellsOf(plan) : {}));
  const late = plan ? lateRuleOf(plan) : { kind: "none", amount: "", grace: "0", cap: "" };
  const [lateKind, setLateKind] = useState<string>(late.kind);
  const [lateAmount, setLateAmount] = useState(late.amount);
  const [lateGrace, setLateGrace] = useState(late.grace);
  const [lateCap, setLateCap] = useState(late.cap);
  const [error, setError] = useState<unknown>(undefined);
  const [problems, setProblems] = useState<SummaryError[]>([]);
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);
  const intent = useIntentKey();
  /** Holidays in the due dates' calendars: nobody pays at the counter on one. */
  const schoolDays = useSchoolDays();
  /** Synchronous guard: React state is too late for a second Enter in the same frame (WD-06). */
  const busyRef = useRef(false);
  const formId = useId();
  const fieldId = (part: string) => `${formId}-${part}`;
  useEffect(() => {
    document.getElementById(`${formId}-name`)?.focus();
  }, [formId]);
  const invalid = (part: string) => problems.some((p) => p.fieldId === fieldId(part));
  const typed = JSON.stringify([name, cells, columns, lateKind, lateAmount, lateGrace, lateCap]);
  const [loaded] = useState(typed);
  const dirty = plan
    ? typed !== loaded
    : name.trim() !== "" ||
      category.trim() !== "" ||
      Object.values(cells).some((v) => v !== "") ||
      columns.length > 1 ||
      lateKind !== "none";
  const title = plan ? t("editTitle", { name: plan.name }) : t("editorTitle");
  const cell = (headId: string, col: number) => cells[`${headId}:${col}`] ?? "";
  const rowTotal = (headId: string) =>
    columns.reduce((sum, _, i) => sum + (toPaise(cell(headId, i) || "0") ?? 0), 0);
  const colTotal = (col: number) =>
    active.reduce((sum, h) => sum + (toPaise(cell(h.id, col) || "0") ?? 0), 0);

  /** What is missing, each linked to the field to fix (ErrorSummary, docs/17 §4.4). */
  function check(lineCount: number): SummaryError[] {
    const found: SummaryError[] = [];
    if (!name.trim()) found.push({ fieldId: fieldId("name"), message: t("check.name") });
    const badCell = Object.entries(cells).find(
      ([, v]) => v !== "" && (toPaise(v) === null || (toPaise(v) ?? 0) < 0),
    );
    if (badCell) {
      const [headId, col] = badCell[0].split(":");
      found.push({ fieldId: fieldId(`cell-${headId}-${col}`), message: t("check.badAmount") });
    } else if (lineCount === 0 && active[0]) {
      found.push({ fieldId: fieldId(`cell-${active[0].id}-0`), message: t("check.amounts") });
    }
    columns.forEach((c, i) => {
      if (!c.label.trim()) {
        found.push({
          fieldId: fieldId(`label-${i}`),
          message: t("check.instalmentName", { no: i + 1 }),
        });
      }
      if (!c.due_on) {
        found.push({
          fieldId: fieldId(`due-${i}`),
          message: t("check.instalmentDue", { no: i + 1 }),
        });
      }
    });
    // The late fee as the API checks it (FR-FEE-009; WD-01): a positive amount, 0..90 grace
    // days and, per day, a cap not below the amount. Otherwise the API's 422 named no field.
    if (lateKind !== "none") {
      const amount = toPaise(lateAmount);
      if (amount === null || amount <= 0) {
        found.push({ fieldId: fieldId("late-amount"), message: t("check.lateAmount") });
      }
      const grace = lateGrace.trim() || "0";
      if (!GRACE_DAYS.test(grace) || Number(grace) > 90) {
        found.push({ fieldId: fieldId("late-grace"), message: t("check.lateGrace") });
      }
      if (lateKind === "per_day") {
        const cap = toPaise(lateCap);
        if (cap === null || cap <= 0 || (amount !== null && amount > 0 && cap < amount)) {
          found.push({ fieldId: fieldId("late-cap"), message: t("check.lateCap") });
        }
      }
    }
    return found;
  }

  async function save() {
    if (busyRef.current) return;
    setError(undefined);
    const lines = active
      .filter((h) => rowTotal(h.id) > 0)
      .map((h) => ({ head_id: h.id, annual_amount: fromPaise(rowTotal(h.id)) }));
    const found = check(lines.length);
    setProblems(found);
    if (found.length > 0) {
      setAttempt((n) => n + 1);
      return;
    }
    busyRef.current = true;
    setSaving(true);
    // The same key when the same plan is saved again after a lost answer (WD-02).
    const key = intent.next({
      ...{ yearId, classId, category, name, cells, columns },
      ...{ lateKind, lateAmount, lateGrace, lateCap },
    });
    const content = {
      name: name.trim(),
      lines,
      instalments: columns.map((c, i) => ({
        instalment_no: i + 1,
        label: c.label.trim(),
        due_on: c.due_on,
        amounts: Object.fromEntries(
          active
            .filter((h) => (toPaise(cell(h.id, i) || "0") ?? 0) > 0)
            .map((h) => [h.id, fromPaise(toPaise(cell(h.id, i)) ?? 0)]),
        ),
      })),
      late_fee_rule:
        lateKind === "none"
          ? { kind: "none" as const, grace_days: 0 }
          : {
              kind: lateKind as "flat_per_instalment" | "per_day",
              amount: fromPaise(toPaise(lateAmount) ?? 0),
              grace_days: Number(lateGrace.trim() || "0"),
              cap: lateKind === "per_day" ? fromPaise(toPaise(lateCap) ?? 0) : null,
            },
    };
    try {
      await unwrap(
        plan
          ? api.PATCH("/api/v1/fees/plans/{plan_id}", {
              params: { path: { plan_id: plan.id } },
              headers: { "If-Match": ifMatch(plan.version) },
              body: content,
            })
          : api.POST("/api/v1/fees/plans", {
              headers: { "Idempotency-Key": key },
              body: {
                academic_year_id: yearId,
                class_id: classId,
                category_code: category.trim() || null,
                ...content,
              },
            }),
      );
      intent.succeeded();
      onSaved();
    } catch (failure) {
      intent.failed(failure);
      setError(failure);
    } finally {
      busyRef.current = false;
      setSaving(false);
    }
  }

  return (
    <Card title={title} description={t("editorBody")}>
      <form
        noValidate
        aria-label={title}
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        {problems.length > 0 ? (
          <ErrorSummary
            errors={problems}
            title={t("editorIncomplete")}
            attempt={attempt}
            className="mb-4"
          />
        ) : null}
        <div className="grid gap-4 md:grid-cols-4">
          <SelectField
            name="year"
            label={t("year")}
            value={yearId}
            disabled={plan !== undefined}
            onChange={(e) => setYearId(e.target.value)}
            options={years.map((y) => ({ value: y.id, label: y.label }))}
          />
          <SelectField
            name="class"
            label={t("class")}
            value={classId}
            disabled={plan !== undefined}
            onChange={(e) => setClassId(e.target.value)}
            options={classes.map((c) => ({ value: c.id, label: c.display_en }))}
          />
          <TextField
            id={fieldId("name")}
            name="name"
            label={t("planName")}
            error={invalid("name") ? t("check.name") : undefined}
            value={name}
            maxLength={80}
            onChange={(e) => setName(e.target.value)}
          />
          <TextField
            name="category"
            label={t("category")}
            hint={t("categoryHint")}
            value={category}
            disabled={plan !== undefined}
            maxLength={32}
            onChange={(e) => setCategory(e.target.value.toLowerCase())}
          />
        </div>
        <fieldset className="mt-4 min-w-0 space-y-3 border-t border-border pt-4">
          <legend className="sr-only">{t("instalments")}</legend>
          <ol className="grid gap-3 lg:grid-cols-2">
            {columns.map((c, i) => (
              <li key={i} className="grid grid-cols-2 items-end gap-2">
                <TextField
                  id={fieldId(`label-${i}`)}
                  label={t("instalmentLabel", { no: i + 1 })}
                  error={
                    invalid(`label-${i}`) ? t("check.instalmentName", { no: i + 1 }) : undefined
                  }
                  className="min-w-0"
                  value={c.label}
                  maxLength={40}
                  onChange={(e) =>
                    setColumns((all) =>
                      all.map((x, j) => (j === i ? { ...x, label: e.target.value } : x)),
                    )
                  }
                />
                <DateField
                  id={fieldId(`due-${i}`)}
                  label={t("instalmentDue", { no: i + 1 })}
                  error={invalid(`due-${i}`) ? t("check.instalmentDue", { no: i + 1 }) : undefined}
                  className="min-w-0"
                  value={c.due_on}
                  onValueChange={(day) =>
                    setColumns((all) => all.map((x, j) => (j === i ? { ...x, due_on: day } : x)))
                  }
                  {...schoolDays}
                />
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap gap-2">
            <Button
              variant="secondary"
              size="sm"
              disabled={columns.length >= 24}
              onClick={() =>
                setColumns((all) => [
                  ...all,
                  { label: t("term", { no: all.length + 1 }), due_on: "" },
                ])
              }
            >
              {t("addInstalment")}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={columns.length <= 1}
              onClick={() => {
                // Its amounts go with it: a bad one left behind was an error on no field.
                const last = columns.length - 1;
                setCells((all) =>
                  Object.fromEntries(
                    Object.entries(all).filter(([key]) => !key.endsWith(`:${last}`)),
                  ),
                );
                setColumns((all) => all.slice(0, -1));
              }}
            >
              {t("removeInstalment")}
            </Button>
            {columns.length > 1 && columns[0]?.due_on
              ? ([1, 3] as const).map((months) => (
                  <Button
                    key={months}
                    variant="ghost"
                    size="sm"
                    onClick={() =>
                      setColumns((all) =>
                        all.map((x, i) => ({
                          ...x,
                          due_on: i === 0 ? x.due_on : addMonths(all[0]?.due_on ?? "", i * months),
                        })),
                      )
                    }
                  >
                    {t("everyMonths", { months })}
                  </Button>
                ))
              : null}
          </div>
        </fieldset>
        <TableScroll label={t("gridLabel")} className="mt-4">
          <Table density="compact">
            <THead>
              <Tr>
                <Th>{t("head")}</Th>
                {columns.map((c, i) => (
                  <Th key={i} numeric>
                    {c.label || t("instalmentNo", { no: i + 1 })}
                    <span className="num block font-normal">{formatDate(c.due_on) ?? "—"}</span>
                  </Th>
                ))}
                <Th numeric>{t("annual")}</Th>
              </Tr>
            </THead>
            <TBody>
              {active.map((h) => (
                <Tr key={h.id}>
                  <Td>
                    {h.name} <span className="font-mono text-xs text-ink-muted">{h.code}</span>
                    {!h.gst_exempt ? <span className="block text-xs">{t("taxable")}</span> : null}
                    {columns.length > 1 && cell(h.id, 0) !== "" ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="-ms-3"
                        onClick={() =>
                          setCells((all) => ({
                            ...all,
                            ...Object.fromEntries(
                              columns.map((_, i) => [`${h.id}:${i}`, cell(h.id, 0)]),
                            ),
                          }))
                        }
                      >
                        {t("sameInEach")}
                        <span className="sr-only"> {h.name}</span>
                      </Button>
                    ) : null}
                  </Td>
                  {columns.map((_, i) => (
                    <Td key={i}>
                      <Input
                        id={fieldId(`cell-${h.id}-${i}`)}
                        inputMode="decimal"
                        className="num min-w-24 text-end"
                        aria-label={t("cellLabel", { head: h.name, no: i + 1 })}
                        aria-invalid={invalid(`cell-${h.id}-${i}`) || undefined}
                        value={cell(h.id, i)}
                        onChange={(e) =>
                          setCells((all) => ({ ...all, [`${h.id}:${i}`]: e.target.value }))
                        }
                      />
                    </Td>
                  ))}
                  <Td numeric className="num">
                    {formatInr(fromPaise(rowTotal(h.id)), locale)}
                  </Td>
                </Tr>
              ))}
              <Tr>
                <Td className="font-semibold">{t("instalmentTotal")}</Td>
                {columns.map((_, i) => (
                  <Td key={i} numeric className="font-semibold">
                    {formatInr(fromPaise(colTotal(i)), locale)}
                  </Td>
                ))}
                <Td numeric className="font-semibold">
                  {formatInr(fromPaise(columns.reduce((s, _, i) => s + colTotal(i), 0)), locale)}
                </Td>
              </Tr>
            </TBody>
          </Table>
        </TableScroll>
        <div className="mt-4 grid gap-4 md:grid-cols-4">
          <SelectField
            name="late_kind"
            label={t("lateRule")}
            value={lateKind}
            onChange={(e) => setLateKind(e.target.value)}
            options={[
              { value: "none", label: t("lateNone") },
              { value: "flat_per_instalment", label: t("lateFlat") },
              { value: "per_day", label: t("latePerDay") },
            ]}
          />
          {lateKind !== "none" ? (
            <>
              <MoneyField
                id={fieldId("late-amount")}
                name="late_amount"
                label={t("lateAmount")}
                error={invalid("late-amount") ? t("check.lateAmount") : undefined}
                value={lateAmount}
                onValueChange={setLateAmount}
              />
              <NumberField
                id={fieldId("late-grace")}
                name="late_grace"
                label={t("lateGrace")}
                error={invalid("late-grace") ? t("check.lateGrace") : undefined}
                value={lateGrace}
                onValueChange={setLateGrace}
                unit={t("daysUnit")}
              />
            </>
          ) : null}
          {lateKind === "per_day" ? (
            <MoneyField
              id={fieldId("late-cap")}
              name="late_cap"
              label={t("lateCap")}
              error={invalid("late-cap") ? t("check.lateCap") : undefined}
              value={lateCap}
              onValueChange={setLateCap}
            />
          ) : null}
        </div>
        <p className="mt-4 text-sm text-ink-muted">{t("editorIncompleteBody")}</p>
        <ApiErrorAlert error={error} namespace="fees" className="mt-4" />
        <SaveBar dirty={dirty}>
          <Button type="submit" loading={saving}>
            {t("saveDraft")}
          </Button>
          <Button variant="secondary" onClick={onCancel} disabled={saving}>
            {plan ? t("stopEditing") : t("discard")}
          </Button>
        </SaveBar>
      </form>
    </Card>
  );
}

function PlanRow({
  plan,
  classes,
  onEdit,
}: {
  plan: Plan;
  classes: Map<string, string>;
  onEdit: () => void;
}) {
  const t = useTranslations("fees.setup");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const [summary, setSummary] = useState<PlanApply | null>(null);
  const [error, setError] = useState<unknown>(undefined);
  const [applying, setApplying] = useState(false);
  const invalidate = [KEYS.all] as const;
  const manage = can(MANAGE);
  const late = lateRuleOf(plan);
  async function apply(dryRun: boolean) {
    setError(undefined);
    setApplying(true);
    try {
      const out = await unwrap(
        api.POST("/api/v1/fees/plans/{plan_id}/apply", {
          params: { path: { plan_id: plan.id } },
          body: { dry_run: dryRun, include_past_instalments: false },
        }),
      );
      setSummary(out);
      if (!dryRun) await queryClient.invalidateQueries({ queryKey: KEYS.all });
    } catch (failure) {
      setError(failure);
    } finally {
      setApplying(false);
    }
  }
  return (
    <li className="min-w-0 space-y-3 py-4 first:pt-0 last:pb-0">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <h3 className="font-semibold">{plan.name}</h3>
        <span className="text-sm text-ink-muted">
          {classes.get(plan.class_id) ?? ""}
          {plan.category_code ? ` · ${plan.category_code}` : ""} ·{" "}
          <span className="num">{t("version", { no: plan.plan_version })}</span>
        </span>
        <Pill
          size="sm"
          variant={plan.status === "active" ? "done" : plan.status === "draft" ? "progress" : "tag"}
        >
          {t(`status.${plan.status}`)}
        </Pill>
      </div>
      <p className="num text-sm">
        {t("planSummary", {
          total: formatInr(plan.annual_total, locale) ?? "",
          count: plan.instalments.length,
          accounts: plan.accounts,
        })}
      </p>
      <TableScroll label={t("instalmentsOf", { name: plan.name })}>
        <Table density="compact">
          <THead>
            <Tr>
              <Th>{t("instalment")}</Th>
              <Th>{t("dueOn")}</Th>
              <Th numeric>{t("amountInr")}</Th>
            </Tr>
          </THead>
          <TBody>
            {plan.instalments.map((i) => (
              <Tr key={i.instalment_no}>
                <Td>{i.label}</Td>
                <Td>
                  <span className="num whitespace-nowrap">{formatDate(i.due_on)}</span>
                </Td>
                <Td numeric className="num">
                  {formatInr(i.total, locale)}
                </Td>
              </Tr>
            ))}
          </TBody>
        </Table>
      </TableScroll>
      <p className="num text-sm text-ink-muted">
        {late.kind === "none"
          ? t("lateNone")
          : t(late.kind === "per_day" ? "latePerDayRule" : "lateFlatRule", {
              amount: formatInr(late.amount, locale) ?? "",
              cap: formatInr(late.cap, locale) ?? "",
              days: Number(late.grace),
            })}
      </p>
      {manage ? (
        <div className="flex flex-wrap gap-2">
          {plan.status === "draft" ? (
            <Button variant="secondary" onClick={onEdit}>
              {t("editDraft")}
              <span className="sr-only">: {plan.name}</span>
            </Button>
          ) : null}
          {plan.status === "draft" ? (
            <ActionDialog
              triggerLabel={t("activate")}
              title={t("activateTitle")}
              confirmLabel={t("activate")}
              consequence={
                plan.previous_plan_id ? t("activateNewVersion") : t("activateConsequence")
              }
              schema={z.object({})}
              invalidate={invalidate}
              errorNamespace="fees"
              submit={() =>
                unwrap(
                  api.POST("/api/v1/fees/plans/{plan_id}/activate", {
                    params: { path: { plan_id: plan.id } },
                    headers: { "If-Match": ifMatch(plan.version) },
                  }),
                )
              }
            />
          ) : null}
          {plan.status === "active" ? (
            <>
              <Button variant="secondary" loading={applying} onClick={() => void apply(true)}>
                {t("applyPreview")}
              </Button>
              <ActionDialog
                triggerLabel={t("newVersion")}
                title={t("newVersionTitle")}
                description={t("newVersionBody")}
                confirmLabel={t("newVersion")}
                schema={z.object({})}
                invalidate={invalidate}
                errorNamespace="fees"
                submit={(_input, key) =>
                  unwrap(
                    api.POST("/api/v1/fees/plans/{plan_id}/new-version", {
                      params: { path: { plan_id: plan.id } },
                      headers: { "Idempotency-Key": key },
                    }),
                  )
                }
              />
              {plan.previous_plan_id ? (
                <ActionDialog
                  triggerLabel={t("proposeDifferences")}
                  title={t("proposeTitle")}
                  description={t("proposeBody")}
                  confirmLabel={t("proposeDifferences")}
                  consequence={t("proposeConsequence")}
                  schema={z.object({
                    reason: z
                      .string()
                      .trim()
                      .min(10, { error: "reasonTooShort" })
                      .max(1000, { error: "tooLong" }),
                  })}
                  invalidate={invalidate}
                  errorNamespace="fees"
                  submit={(input) =>
                    unwrap(
                      api.POST("/api/v1/fees/plans/{plan_id}/adjustments", {
                        params: { path: { plan_id: plan.id } },
                        body: input,
                      }),
                    )
                  }
                >
                  {(errors) => (
                    <TextField name="reason" label={t("proposeReason")} error={errors.reason} />
                  )}
                </ActionDialog>
              ) : null}
            </>
          ) : null}
        </div>
      ) : null}
      {summary ? (
        <Alert
          tone={summary.dry_run ? "info" : "success"}
          live
          title={summary.dry_run ? t("previewTitle") : t("appliedTitle")}
        >
          <p>
            {t("applySummary", {
              students: summary.students,
              created: summary.accounts_created,
              present: summary.already_present,
              charges: summary.charges_posted,
              skipped: summary.skipped.length,
            })}
          </p>
          {summary.dry_run &&
          summary.charges_posted > 0 &&
          late.kind !== "none" &&
          plan.instalments.some((i) => i.due_on < istDay()) ? (
            // FR-WALK-005: nobody could have paid before the plan was applied.
            <p className="mt-1">{t(`applyLate.${late.kind}`)}</p>
          ) : null}
          {summary.dry_run ? (
            <Button className="mt-2" loading={applying} onClick={() => void apply(false)}>
              {t("applyNow")}
            </Button>
          ) : null}
        </Alert>
      ) : null}
      <ApiErrorAlert error={error} namespace="fees" />
    </li>
  );
}

/** Fee setup (US-2101; FR-FEE-002..005): heads, plans, activation, applying to a class. */
export function SetupScreen() {
  const t = useTranslations("fees.setup");
  const tf = useTranslations("fees");
  const tt = useTranslations("fees.taxCertificate");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can([FINANCE_READ, MANAGE]);
  const enabled = me !== undefined && allowed;
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const heads = useHeads(enabled);
  const plans = useApiQuery(KEYS.plans, () => unwrap(api.GET("/api/v1/fees/plans")), { enabled });
  const years = useApiQuery(
    KEYS.years,
    () => unwrap(api.GET("/api/v1/academic-years", { params: { query: { limit: 200 } } })),
    { enabled },
  );
  const classes = useApiQuery(
    KEYS.classes,
    () => unwrap(api.GET("/api/v1/classes", { params: { query: { limit: 200 } } })),
    { enabled },
  );
  const classNames = useMemo(
    () =>
      new Map(
        classes.status === "ready"
          ? classes.data.data.map((c) => [c.id, c.display_en] as const)
          : [],
      ),
    [classes],
  );
  const [editing, setEditing] = useState<"new" | Plan | null>(null);
  const canNewPlan = can(MANAGE) && !editing && heads.status === "ready" && heads.data.length > 0;
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        canNewPlan ? (
          <Button onClick={() => setEditing("new")}>
            <Icon name="plus" className="size-4" />
            {t("newPlan")}
          </Button>
        ) : null
      }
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
    <div className="space-y-5">
      {header}
      <FeesGate data={heads}>
        {(rows) => (
          <>
            {/* Right under the button that opens it: at the foot of the page nobody saw it open. */}
            {editing && years.status === "ready" && classes.status === "ready" ? (
              <PlanEditor
                key={editing === "new" ? "new" : `${editing.id}:${editing.version}`}
                plan={editing === "new" ? undefined : editing}
                heads={rows}
                years={years.data.data}
                classes={classes.data.data}
                onSaved={() => {
                  setEditing(null);
                  void queryClient.invalidateQueries({ queryKey: KEYS.plans });
                }}
                onCancel={() => setEditing(null)}
              />
            ) : null}
            <Card
              title={t("headsTitle")}
              description={t("headsBody")}
              actions={
                can(MANAGE) ? (
                  <ActionDialog
                    triggerLabel={t("addHead")}
                    triggerSize="sm"
                    title={t("addHeadTitle")}
                    confirmLabel={t("addHead")}
                    schema={headSchema}
                    invalidate={[KEYS.heads]}
                    errorNamespace="fees"
                    submit={(input, key) =>
                      unwrap(
                        api.POST("/api/v1/fees/heads", {
                          headers: { "Idempotency-Key": key },
                          body: {
                            code: input.code.toUpperCase(),
                            name: input.name,
                            kind: input.kind,
                            gst_exempt: !input.taxable,
                            tax_tuition: input.tax_tuition,
                            sort_order: 100,
                          },
                        }),
                      )
                    }
                  >
                    {(errors) => (
                      <>
                        <TextField
                          name="code"
                          label={t("headCode")}
                          hint={t("headCodeHint")}
                          error={errors.code}
                          maxLength={20}
                        />
                        <TextField
                          name="name"
                          label={t("headName")}
                          error={errors.name}
                          maxLength={80}
                        />
                        <HeadKindAndTax />
                        <label className="flex items-center gap-2">
                          <input type="checkbox" name="taxable" />
                          {t("headTaxable")}
                        </label>
                        <p className="text-sm text-ink-muted">{t("headTaxableHint")}</p>
                      </>
                    )}
                  </ActionDialog>
                ) : null
              }
            >
              {rows.length === 0 ? (
                <EmptyState icon="receipt" title={t("noHeadsTitle")} body={t("noHeads")} />
              ) : (
                <TableScroll label={t("headsTitle")}>
                  <Table density="compact">
                    <THead>
                      <Tr>
                        <Th>{t("headCode")}</Th>
                        <Th>{t("headName")}</Th>
                        <Th>{t("headKind")}</Th>
                        <Th>{t("headTax")}</Th>
                        <Th>{tt("headColumn")}</Th>
                        <Th>{t("headInUse")}</Th>
                      </Tr>
                    </THead>
                    <TBody>
                      {rows.map((h) => (
                        <Tr key={h.id}>
                          <Td>
                            <span className="font-mono whitespace-nowrap">{h.code}</span>
                          </Td>
                          <Td>{h.name}</Td>
                          <Td>{tf(`headKinds.${h.kind}`)}</Td>
                          <Td>{h.gst_exempt ? t("exempt") : t("taxable")}</Td>
                          <Td>
                            <span className="inline-flex flex-wrap items-center gap-2">
                              {h.tax_tuition ? tt("yes") : tt("no")}
                              {can(MANAGE) ? <HeadTaxDialog head={h} /> : null}
                            </span>
                          </Td>
                          <Td>
                            {h.active ? (
                              <Badge tone="success">{t("inUse")}</Badge>
                            ) : (
                              <Badge tone="neutral">{t("inactive")}</Badge>
                            )}
                          </Td>
                        </Tr>
                      ))}
                    </TBody>
                  </Table>
                </TableScroll>
              )}
            </Card>
            <Card title={t("plansTitle")}>
              <FeesGate data={plans}>
                {(list) =>
                  list.length === 0 ? (
                    <EmptyState
                      icon="layers"
                      title={t("noPlans")}
                      body={rows.length === 0 ? t("noHeads") : t("noPlansBody")}
                    />
                  ) : (
                    <ul className="divide-y divide-border">
                      {list.map((p) => (
                        <PlanRow
                          key={p.id}
                          plan={p}
                          classes={classNames}
                          onEdit={() => setEditing(p)}
                        />
                      ))}
                    </ul>
                  )
                }
              </FeesGate>
            </Card>
            {/* FM-10 (FR-FEE-113..124): the year's fee structure notice and the change. */}
            {years.status === "ready" && classes.status === "ready" ? (
              <StructureNoticeCard years={years.data.data} classes={classes.data.data} />
            ) : null}
          </>
        )}
      </FeesGate>
    </div>
  );
}
