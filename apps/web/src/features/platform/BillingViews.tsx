"use client";

import {
  INVOICE_STATUSES,
  SUBSCRIPTION_STATUSES,
  type AiBundle,
  type Plan,
  type PlanInput,
  type PlanPatch,
  type Subscription,
} from "@schoolos/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import * as z from "@/lib/zod";
import { InfoTip } from "@/components/form/InfoTip";
import { MoneyField } from "@/components/form/MoneyField";
import { NumberField } from "@/components/form/NumberField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Button, buttonClasses } from "@/components/ui/Button";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { DataTableV2 } from "@/components/console/DataTableV2";
import type { Column } from "@/components/ui/Table";
import type { ColumnV2 } from "@/components/console/DataTableV2";
import { Value } from "@/components/ui/Value";
import { planTone, subscriptionTone } from "@/features/status";
import { CursorPagination, usePagedList } from "@/features/students/paging";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { FieldErrors } from "@/lib/forms";
import { formatCount, formatDate, formatInr, formatLastDay } from "@/lib/format";
import { PLAN_CODE_PATTERN } from "@/lib/patterns";
import {
  money,
  optionalInt,
  optionalMoney,
  optionalText,
  requiredInt,
  text,
} from "@/lib/validation";
import { Link } from "@/i18n/navigation";
import {
  PK,
  ifMatch,
  readyOr,
  useAiBundles,
  useCan,
  usePlanDirectory,
  useSchoolDirectory,
} from "./data";
import { InvoiceTable } from "./InvoiceTable";
import { jobHref } from "./jobs/data";
import { FilterCard, activeFilters, knownLabel } from "./FilterCard";
import { Figure, Mono, TierTag } from "./pills";
import { SchoolField } from "./SchoolField";
import { SubscriptionActions } from "./SubscriptionActions";

/* ------------------------------------------------------------------ plans */

const planSchema = z
  .object({
    code: z.string().trim().toLowerCase().regex(PLAN_CODE_PATTERN, { error: "invalidCode" }),
    name: text(100),
    tier: z.enum(["shared", "dedicated"], { error: "chooseOption" }),
    billing_period: z.enum(["monthly", "annual"], { error: "chooseOption" }),
    pricing_model: z.enum(["flat", "per_student"], { error: "chooseOption" }),
    base_price_inr: money,
    per_student_price_inr: optionalMoney,
    included_students: optionalInt(10_000_000),
    gst_rate: z.enum(["0", "5", "12", "18", "28"], { error: "chooseOption" }),
    sac_code: z
      .string()
      .trim()
      .refine((value) => value === "" || /^[0-9]{6}$/.test(value), { error: "invalidSac" })
      .transform((value) => (value === "" ? null : value)),
    trial_days: optionalInt(365),
    one_time_fee_inr: optionalMoney,
    description: optionalText(300),
    "limits.students": optionalInt(10_000_000),
    "limits.staff_users": optionalInt(1_000_000),
    "limits.storage_gb": optionalInt(1_000_000),
    "limits.documents": optionalInt(100_000_000),
    "limits.ai_tokens_month": optionalInt(1_000_000_000_000),
    "limits.ai_budget_inr": optionalMoney,
  })
  .superRefine((value, ctx) => {
    if (value.pricing_model === "per_student" && value.per_student_price_inr === null) {
      ctx.addIssue({ code: "custom", path: ["per_student_price_inr"], message: "required" });
    }
  })
  .transform((value): PlanInput => ({
    code: value.code,
    name: value.name,
    tier: value.tier,
    billing_period: value.billing_period,
    pricing_model: value.pricing_model,
    base_price_inr: value.base_price_inr,
    per_student_price_inr: value.per_student_price_inr,
    included_students: value.included_students,
    gst_rate: value.gst_rate,
    sac_code: value.sac_code,
    trial_days: value.trial_days ?? 30,
    one_time_fee_inr: value.one_time_fee_inr ?? "0",
    description: value.description,
    limits: {
      students: value["limits.students"],
      staff_users: value["limits.staff_users"],
      storage_gb: value["limits.storage_gb"],
      documents: value["limits.documents"],
      ai_tokens_month: value["limits.ai_tokens_month"],
      ai_budget_inr: value["limits.ai_budget_inr"],
    },
  }));

const LIMIT_KEYS = [
  "students",
  "staff_users",
  "storage_gb",
  "documents",
  "ai_tokens_month",
  "ai_budget_inr",
] as const;

function limitOf(plan: Plan | undefined, key: (typeof LIMIT_KEYS)[number]): string {
  const value = plan?.limits[key];
  return value === null || value === undefined ? "" : String(value);
}

function PlanFields({ errors, base }: { errors: FieldErrors; base?: Plan | undefined }) {
  const t = useTranslations("platform.plans");
  const tmode = useTranslations("deploymentMode");
  const decimals = (value: string | null | undefined) => value ?? "";
  return (
    <>
      <div className="grid gap-4 md:grid-cols-2">
        <TextField
          name="code"
          label={t("code")}
          hint={base ? t("codeNewVersionHint") : t("codeHint")}
          error={errors.code}
          defaultValue={base?.code ?? ""}
          readOnly={base !== undefined}
          spellCheck={false}
          autoComplete="off"
        />
        <TextField
          name="name"
          label={t("colName")}
          error={errors.name}
          defaultValue={base?.name ?? ""}
        />
        <SelectField
          name="tier"
          label={t("colTier")}
          error={errors.tier}
          defaultValue={base?.tier ?? "shared"}
          options={(["shared", "dedicated"] as const).map((value) => ({
            value,
            label: tmode(value),
          }))}
        />
        <SelectField
          name="billing_period"
          label={t("billingPeriod")}
          error={errors.billing_period}
          defaultValue={base?.billing_period ?? "monthly"}
          options={[
            { value: "monthly", label: t("monthly") },
            { value: "annual", label: t("annual") },
          ]}
        />
        <SelectField
          name="pricing_model"
          label={t("pricingModel")}
          error={errors.pricing_model}
          defaultValue={base?.pricing_model ?? "flat"}
          options={[
            { value: "flat", label: t("flat") },
            { value: "per_student", label: t("perStudent") },
          ]}
        />
        <MoneyField
          name="base_price_inr"
          label={t("basePrice")}
          hint={t("priceHint")}
          error={errors.base_price_inr}
          defaultValue={decimals(base?.base_price_inr)}
        />
        <MoneyField
          name="per_student_price_inr"
          label={t("perStudentPrice")}
          error={errors.per_student_price_inr}
          defaultValue={decimals(base?.per_student_price_inr)}
        />
        <NumberField
          name="included_students"
          label={t("includedStudents")}
          error={errors.included_students}
          defaultValue={base?.included_students?.toString() ?? ""}
        />
        <SelectField
          name="gst_rate"
          label={t("gstRate")}
          error={errors.gst_rate}
          defaultValue={base ? String(Number(base.gst_rate)) : "18"}
          options={["0", "5", "12", "18", "28"].map((value) => ({ value, label: `${value}%` }))}
        />
        <TextField
          name="sac_code"
          label={t("sacCode")}
          hint={t("sacHint")}
          inputMode="numeric"
          maxLength={6}
          error={errors.sac_code}
          defaultValue={base?.sac_code ?? ""}
        />
        <NumberField
          name="trial_days"
          label={t("trialDays")}
          error={errors.trial_days}
          defaultValue={base?.trial_days?.toString() ?? "30"}
          unit={t("daysUnit")}
        />
        <MoneyField
          name="one_time_fee_inr"
          label={t("oneTimeFee")}
          hint={t("oneTimeFeeHint")}
          error={errors.one_time_fee_inr}
          defaultValue={base ? base.one_time_fee_inr : ""}
        />
      </div>
      <TextAreaField
        name="description"
        label={t("planDescription")}
        hint={t("planDescriptionHint")}
        error={errors.description}
        maxLength={300}
        rows={2}
        defaultValue={base?.description ?? ""}
      />
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold">{t("limitsTitle")}</legend>
        <p className="text-sm text-ink-muted">{t("limitsHint")}</p>
        <div className="grid gap-4 md:grid-cols-3">
          {LIMIT_KEYS.map((key) => (
            <TextField
              key={key}
              name={`limits.${key}`}
              label={t(`limits.${key}`)}
              inputMode={key === "ai_budget_inr" ? "decimal" : "numeric"}
              error={errors[`limits.${key}`]}
              defaultValue={limitOf(base, key)}
            />
          ))}
        </div>
      </fieldset>
    </>
  );
}

/**
 * PATCH body for a draft plan (FR-PLT-010; `PlanPatch`). Only these fields can change on a
 * draft; code, tier, billing period, pricing model, GST rate and SAC code are fixed once
 * created (a new version changes them). Every editable field is sent: emptied optional
 * fields go as null (no limit, no description), so what the form shows is what is saved.
 * `row_version` comes from a hidden field filled when the dialog opened and goes in If-Match,
 * so a change saved by someone else meanwhile answers 412 instead of being overwritten.
 */
function planPatchSchema(plan: Plan) {
  const perStudent = plan.pricing_model === "per_student";
  return z
    .object({
      row_version: requiredInt(1, 2_147_483_647),
      name: text(100),
      base_price_inr: money,
      per_student_price_inr: perStudent ? money : z.undefined().optional(),
      included_students: optionalInt(10_000_000),
      trial_days: requiredInt(0, 365),
      one_time_fee_inr: optionalMoney,
      description: optionalText(300),
      "limits.students": optionalInt(10_000_000),
      "limits.staff_users": optionalInt(1_000_000),
      "limits.storage_gb": optionalInt(1_000_000),
      "limits.documents": optionalInt(100_000_000),
      "limits.ai_tokens_month": optionalInt(1_000_000_000_000),
      "limits.ai_budget_inr": optionalMoney,
    })
    .transform((value): { rowVersion: number; patch: PlanPatch } => ({
      rowVersion: value.row_version,
      patch: {
        name: value.name,
        base_price_inr: value.base_price_inr,
        ...(perStudent ? { per_student_price_inr: value.per_student_price_inr ?? null } : {}),
        included_students: value.included_students,
        trial_days: value.trial_days,
        // Null means "keep" on the API, so an emptied fee is sent as 0 (no fee).
        one_time_fee_inr: value.one_time_fee_inr ?? "0",
        description: value.description,
        limits: {
          students: value["limits.students"],
          staff_users: value["limits.staff_users"],
          storage_gb: value["limits.storage_gb"],
          documents: value["limits.documents"],
          ai_tokens_month: value["limits.ai_tokens_month"],
          ai_budget_inr: value["limits.ai_budget_inr"],
        },
      },
    }));
}

/** The editable fields of a draft, prefilled, with the fixed ones listed read-only. */
function PlanEditFields({ errors, plan }: { errors: FieldErrors; plan: Plan }) {
  const t = useTranslations("platform.plans");
  const tmode = useTranslations("deploymentMode");
  const fixed: Array<[string, string]> = [
    [t("code"), plan.code],
    [t("colTier"), tmode(plan.tier)],
    [t("billingPeriod"), plan.billing_period === "annual" ? t("annual") : t("monthly")],
    [t("pricingModel"), plan.pricing_model === "per_student" ? t("perStudent") : t("flat")],
    [t("gstRate"), `${Number(plan.gst_rate)}%`],
    [t("sacCode"), plan.sac_code],
  ];
  return (
    <>
      {/* Read once, when the dialog opens: a background reload must not move it (If-Match). */}
      <input type="hidden" name="row_version" defaultValue={plan.row_version} />
      <div className="space-y-2 rounded-lg border border-border bg-surface-muted p-3">
        <p className="text-sm text-ink-muted">{t("fixedFieldsNote")}</p>
        <dl className="grid grid-cols-label-value gap-x-6 gap-y-1 text-sm">
          {fixed.map(([label, value]) => (
            <div key={label} className="contents">
              <dt className="text-ink-muted">{label}</dt>
              <dd className="font-mono">{value}</dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <TextField
          name="name"
          label={t("colName")}
          error={errors.name}
          defaultValue={plan.name}
          required
        />
        <MoneyField
          name="base_price_inr"
          label={t("basePrice")}
          hint={t("priceHint")}
          error={errors.base_price_inr}
          defaultValue={plan.base_price_inr}
          required
        />
        {plan.pricing_model === "per_student" ? (
          <MoneyField
            name="per_student_price_inr"
            label={t("perStudentPrice")}
            error={errors.per_student_price_inr}
            defaultValue={plan.per_student_price_inr ?? ""}
            required
          />
        ) : null}
        <NumberField
          name="included_students"
          label={t("includedStudents")}
          error={errors.included_students}
          defaultValue={plan.included_students?.toString() ?? ""}
        />
        <NumberField
          name="trial_days"
          label={t("trialDays")}
          error={errors.trial_days}
          defaultValue={plan.trial_days.toString()}
          required
          unit={t("daysUnit")}
        />
        <MoneyField
          name="one_time_fee_inr"
          label={t("oneTimeFee")}
          hint={t("oneTimeFeeHint")}
          error={errors.one_time_fee_inr}
          defaultValue={plan.one_time_fee_inr}
        />
      </div>
      <TextAreaField
        name="description"
        label={t("planDescription")}
        hint={t("planDescriptionHint")}
        error={errors.description}
        maxLength={300}
        rows={2}
        defaultValue={plan.description ?? ""}
      />
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold">{t("limitsTitle")}</legend>
        <p className="text-sm text-ink-muted">{t("limitsHint")}</p>
        <div className="grid gap-4 md:grid-cols-3">
          {LIMIT_KEYS.map((key) => (
            <TextField
              key={key}
              name={`limits.${key}`}
              label={t(`limits.${key}`)}
              inputMode={key === "ai_budget_inr" ? "decimal" : "numeric"}
              error={errors[`limits.${key}`]}
              defaultValue={limitOf(plan, key)}
            />
          ))}
        </div>
      </fieldset>
    </>
  );
}

/** FR-PLT-010..011 (docs/16 §5.6): versioned plans; a published plan never changes. */
export function PlansScreen({ status = "" }: { status?: string }) {
  const t = useTranslations("platform.plans");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.plan");
  const locale = useLocale();
  const api = useBffClient("operator");
  const can = useCan();
  const queryClient = useQueryClient();
  const manage = can("platform.plans.manage");
  const query = status ? { status } : {};
  const plans = useApiQuery(
    [...PK.plans, "list", query],
    async () => (await unwrap(api.GET("/api/v1/platform/plans", { params: { query } }))).data,
  );

  const createDialog = (base?: Plan) => (
    <ActionDialog
      triggerLabel={base ? t("newVersion") : t("newPlan")}
      triggerVariant={base ? "secondary" : "primary"}
      triggerSize={base ? "sm" : "md"}
      {...(base ? { triggerDescription: base.name } : {})}
      title={base ? t("newVersionTitle", { code: base.code }) : t("newPlanTitle")}
      description={t("draftNote")}
      confirmLabel={t("saveDraft")}
      stepUp
      errorSummary
      schema={planSchema}
      fieldMap={(field) => field}
      invalidate={[PK.plans]}
      submit={(data, key) =>
        unwrap(
          api.POST("/api/v1/platform/plans", {
            params: { header: { "Idempotency-Key": key } },
            body: data,
          }),
        )
      }
    >
      {(errors) => <PlanFields errors={errors} base={base} />}
    </ActionDialog>
  );

  const columns: ColumnV2<Plan>[] = [
    {
      key: "name",
      header: t("colName"),
      cell: (row) => (
        // The other columns keep to one line: without a width of its own this one became a ribbon.
        <span className="flex min-w-52 flex-col">
          <span>{row.name}</span>
          {row.description ? (
            <span className="max-w-xs text-xs text-ink-muted">{row.description}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "code",
      header: t("code"),
      defaultHidden: true,
      cell: (row) => <code className="font-mono text-xs">{row.code}</code>,
    },
    {
      key: "version",
      header: t("colVersion"),
      className: "tabular-nums",
      cell: (row) => <Mono>v{row.version}</Mono>,
    },
    { key: "tier", header: t("colTier"), cell: (row) => <TierTag tier={row.tier} /> },
    {
      key: "price",
      header: t("colPrice"),
      numeric: true,
      cell: (row) => (
        <span className="whitespace-nowrap">
          <Figure>{formatInr(row.base_price_inr, locale)}</Figure>
          <span className="text-ink-muted">
            {" "}
            / {row.billing_period === "annual" ? t("perYear") : t("perMonth")}
          </span>
        </span>
      ),
    },
    {
      key: "fee",
      header: t("colOneTimeFee"),
      numeric: true,
      cell: (row) => (
        <Figure>
          <Value>
            {Number(row.one_time_fee_inr) > 0 ? formatInr(row.one_time_fee_inr, locale) : null}
          </Value>
        </Figure>
      ),
    },
    {
      key: "gst",
      header: t("gstRate"),
      className: "tabular-nums",
      cell: (row) => (
        <span className="flex flex-col">
          <Figure>{`${Number(row.gst_rate)}%`}</Figure>
          <span className="text-xs whitespace-nowrap text-ink-muted">
            {t("sacCode")}: <span className="font-mono">{row.sac_code}</span>
          </span>
        </span>
      ),
    },
    {
      key: "students",
      header: t("colStudents"),
      numeric: true,
      cell: (row) => {
        const value = row.limits.students;
        return (
          <Figure>
            <Value>{typeof value === "number" ? formatCount(value, locale) : null}</Value>
          </Figure>
        );
      },
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <Badge tone={planTone[row.status]}>{tstatus(row.status)}</Badge>,
    },
    ...(manage
      ? [
          {
            key: "actions",
            header: tc("actions"),
            cell: (row: Plan) => (
              <div className="relative flex flex-wrap gap-2">
                {row.status === "draft" ? (
                  <ActionDialog
                    triggerLabel={t("edit")}
                    triggerSize="sm"
                    triggerDescription={row.name}
                    title={t("editTitle", { name: row.name, version: row.version })}
                    description={t("editBody")}
                    confirmLabel={t("saveChanges")}
                    stepUp
                    errorSummary
                    unsavedStatus
                    schema={planPatchSchema(row)}
                    fieldMap={(field) => field}
                    invalidate={[PK.plans]}
                    submit={async ({ rowVersion, patch }) => {
                      try {
                        return await unwrap(
                          api.PATCH("/api/v1/platform/plans/{plan_id}", {
                            params: {
                              path: { plan_id: row.id },
                              header: { "If-Match": ifMatch(rowVersion) },
                            },
                            body: patch,
                          }),
                        );
                      } catch (error) {
                        // Stale (412): reload so the next Edit starts from the saved draft.
                        if (error instanceof ApiError && error.status === 412) {
                          await queryClient.invalidateQueries({ queryKey: PK.plans });
                        }
                        throw error;
                      }
                    }}
                  >
                    {(errors) => <PlanEditFields errors={errors} plan={row} />}
                  </ActionDialog>
                ) : null}
                {row.status === "draft" ? (
                  <ActionDialog
                    triggerLabel={t("publish")}
                    triggerSize="sm"
                    triggerDescription={row.name}
                    title={t("publishTitle", { name: row.name, version: row.version })}
                    description={t("publishBody")}
                    confirmLabel={t("publish")}
                    stepUp
                    schema={z.object({})}
                    invalidate={[PK.plans]}
                    submit={() =>
                      unwrap(
                        api.POST("/api/v1/platform/plans/{plan_id}/publish", {
                          params: { path: { plan_id: row.id } },
                        }),
                      )
                    }
                  />
                ) : null}
                {row.status === "published" ? (
                  <ActionDialog
                    triggerLabel={t("retire")}
                    triggerSize="sm"
                    triggerVariant="ghost"
                    triggerDescription={row.name}
                    title={t("retireTitle", { name: row.name, version: row.version })}
                    description={t("retireBody")}
                    confirmLabel={t("retire")}
                    confirmVariant="danger"
                    stepUp
                    schema={z.object({})}
                    invalidate={[PK.plans]}
                    submit={() =>
                      unwrap(
                        api.POST("/api/v1/platform/plans/{plan_id}/retire", {
                          params: { path: { plan_id: row.id } },
                        }),
                      )
                    }
                  />
                ) : null}
                {createDialog(row)}
              </div>
            ),
          },
        ]
      : []),
  ];

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={manage ? createDialog() : undefined}
      />
      <DataTableV2
        toolbar={
          <FilterCard
            bare
            clearHref={status ? "/platform/plans" : undefined}
            path="/platform/plans"
            active={activeFilters([
              {
                param: "status",
                raw: status,
                label: t("colStatus"),
                value: knownLabel(["draft", "published", "retired"] as const, status, tstatus),
              },
            ])}
          >
            <SelectField
              name="status"
              label={t("colStatus")}
              placeholder={tc("all")}
              defaultValue={status}
              options={(["draft", "published", "retired"] as const).map((value) => ({
                value,
                label: tstatus(value),
              }))}
              className="w-52"
            />
          </FilterCard>
        }
        id="platform.plans"
        caption={t("title")}
        captionHidden
        columns={columns}
        state={plans}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <AiBundlesTable />
    </div>
  );
}

/** ADR-0038 (docs/16 §5.6): AI answer bundles, a monthly add-on with an answer quota. */
function AiBundlesTable() {
  const t = useTranslations("platform.plans");
  const tstatus = useTranslations("status.plan");
  const locale = useLocale();
  const bundles = useAiBundles();
  const columns: Column<AiBundle>[] = [
    { key: "name", header: t("colBundle"), cell: (row) => row.name },
    {
      key: "answers",
      header: t("colIncluded"),
      numeric: true,
      cell: (row) => <Figure>{formatCount(row.included_answers, locale)}</Figure>,
    },
    {
      key: "price",
      header: t("colBundlePrice"),
      numeric: true,
      cell: (row) => <Figure>{formatInr(row.price_inr, locale)}</Figure>,
    },
    {
      key: "extra",
      header: t("colExtra"),
      numeric: true,
      cell: (row) => <Figure>{formatInr(row.overage_rate_inr, locale)}</Figure>,
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => <Badge tone={planTone[row.status]}>{tstatus(row.status)}</Badge>,
    },
  ];
  return (
    <section className="space-y-2" aria-labelledby="ai-bundles-title">
      <h2 id="ai-bundles-title" className="text-lg font-semibold">
        {t("bundlesTitle")}
      </h2>
      <p className="max-w-3xl text-sm text-ink-muted">{t("bundlesBody")}</p>
      <DataTableV2
        id="platform.ai-bundles"
        caption={t("bundlesTitle")}
        captionHidden
        columns={columns}
        state={bundles}
        rowKey={(row) => row.id}
        emptyTitle={t("bundlesEmptyTitle")}
        emptyBody={t("bundlesEmptyBody")}
      />
    </section>
  );
}

/* ---------------------------------------------------------- subscriptions */

/** FR-PLT-012..014 (docs/16 §5.7): subscriptions with status filter and actions. */
export function SubscriptionsScreen({ status = "" }: { status?: string }) {
  const t = useTranslations("platform.subscriptions");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.subscription");
  const api = useBffClient("operator");
  const { nameOf: schoolName } = useSchoolDirectory();
  const { nameOf: planName, plans } = usePlanDirectory();
  const bundles = readyOr(useAiBundles(), []);
  const locale = useLocale();
  const feeOf = (planId: string): string | null => {
    const plan = plans.find((row) => row.id === planId);
    return plan && Number(plan.one_time_fee_inr) > 0
      ? formatInr(plan.one_time_fee_inr, locale)
      : null;
  };
  const query = { limit: 200, ...(status ? { status } : {}) };
  const { rows: subscriptions, pager } = usePagedList(
    [...PK.subscriptions, "list", query],
    (cursor) =>
      unwrap(
        api.GET("/api/v1/platform/subscriptions", {
          params: { query: { ...query, ...(cursor ? { cursor } : {}) } },
        }),
      ),
  );
  const columns: Column<Subscription>[] = [
    {
      key: "school",
      header: t("colSchool"),
      // A long school name keeps room when the table is wider than the screen (FR-QA5-242).
      className: "min-w-48",
      cell: (row) => (
        <Link
          href={`/platform/schools/${row.tenant_id}?tab=subscription`}
          className="inline-block min-w-40 font-semibold text-primary underline-offset-4 hover:underline"
        >
          {schoolName(row.tenant_id)}
        </Link>
      ),
    },
    {
      key: "plan",
      header: t("colPlan"),
      cell: (row) => (
        <span>
          {/* FR-PLT-120: each subscription opens its own page. */}
          <Link
            href={`/platform/subscriptions/${row.id}`}
            className="inline-flex min-h-6 items-center text-primary underline underline-offset-4"
            aria-label={t("openSubscription", {
              plan: planName(row.plan_id),
              school: schoolName(row.tenant_id),
            })}
          >
            {planName(row.plan_id)}
          </Link>
          {row.pending_plan_id ? (
            <span className="block text-xs text-ink-muted">
              {t("pendingPlanValue", { plan: planName(row.pending_plan_id) })}
            </span>
          ) : null}
          {row.price_override_inr !== null ? (
            <span className="block text-xs text-ink-muted">
              {t("overrideValue", { amount: formatInr(row.price_override_inr, locale) ?? "" })}
            </span>
          ) : null}
          {feeOf(row.plan_id) ? (
            <span className="block text-xs text-ink-muted">
              {t("oneTimeFeeValue", { amount: feeOf(row.plan_id) ?? "" })}
            </span>
          ) : null}
        </span>
      ),
    },
    {
      key: "ai",
      header: t("colAiBundle"),
      cell: (row) => {
        if (!row.ai_bundle_id) return <span className="text-ink-muted">{t("noAiBundle")}</span>;
        const bundle = bundles.find((item) => item.id === row.ai_bundle_id);
        return (
          <span className="flex flex-col">
            <span>
              {bundle
                ? t("aiBundleValue", {
                    name: bundle.name,
                    answers: formatCount(bundle.included_answers, locale) ?? "",
                  })
                : row.ai_bundle_id.slice(0, 8)}
            </span>
            <span className="text-xs text-ink-muted">
              {t("aiBundleFrom", { date: formatDate(row.ai_bundle_from) ?? "" })}
            </span>
          </span>
        );
      },
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => (
        <span className="flex flex-col items-start gap-1">
          <Badge tone={subscriptionTone[row.status]}>{tstatus(row.status)}</Badge>
          {row.cancel_at_period_end ? (
            <span className="text-xs text-ink-muted">{t("cancelsAtPeriodEnd")}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "period",
      header: t("colPeriodEnd"),
      cell: (row) => (
        <Figure>
          <Value>{formatLastDay(row.current_period_end)}</Value>
        </Figure>
      ),
    },
    {
      key: "trial",
      header: t("colTrialEnds"),
      cell: (row) => (
        <Figure>
          <Value>{row.status === "trial" ? formatDate(row.trial_ends_at) : null}</Value>
        </Figure>
      ),
    },
    {
      key: "actions",
      header: tc("actions"),
      cell: (row) => <SubscriptionActions subscription={row} label={schoolName(row.tenant_id)} />,
    },
  ];
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
      />
      <DataTableV2
        toolbar={
          <FilterCard
            bare
            clearHref={status ? "/platform/subscriptions" : undefined}
            path="/platform/subscriptions"
            active={activeFilters([
              {
                param: "status",
                raw: status,
                label: t("filterStatus"),
                value: knownLabel(SUBSCRIPTION_STATUSES, status, tstatus),
              },
            ])}
          >
            <SelectField
              name="status"
              label={t("filterStatus")}
              placeholder={t("allStatuses")}
              defaultValue={status}
              options={SUBSCRIPTION_STATUSES.map((value) => ({ value, label: tstatus(value) }))}
              className="w-64"
            />
          </FilterCard>
        }
        id="platform.subscriptions"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={subscriptions}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <CursorPagination label={t("pagesLabel")} pageSize={query.limit} {...pager} />
    </div>
  );
}

/* --------------------------------------------------------------- invoices */

export interface InvoiceFilters {
  status?: string;
  financialYear?: string;
  tenantId?: string;
  overdue?: boolean;
}

const FY = /^[0-9]{4}-[0-9]{2}$/;

/** FR-PLT-015..019 (docs/16 §5.8–5.10): list, filter, monthly run, issue, pay, void. */
export function InvoicesScreen({ filters = {} }: { filters?: InvoiceFilters }) {
  const t = useTranslations("platform.invoices");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.invoice");
  const api = useBffClient("operator");
  const can = useCan();
  const { nameOf, schools } = useSchoolDirectory();
  const query = {
    limit: 200,
    ...(filters.status ? { status: filters.status } : {}),
    ...(filters.financialYear && FY.test(filters.financialYear)
      ? { financial_year: filters.financialYear }
      : {}),
    ...(filters.tenantId ? { tenant_id: filters.tenantId } : {}),
    ...(filters.overdue ? { overdue: true } : {}),
  };
  const { rows: invoices, pager } = usePagedList([...PK.invoices, "list", query], (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/invoices", {
        params: { query: { ...query, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={
          <>
            {t("description")}{" "}
            <InfoTip about={t("gstNoteTitle")}>
              <span className="block">{t("numberingNote")}</span>
              <span className="mt-2 block">{t("gstNote")}</span>
              <span className="mt-2 block">{t("manualPaymentNote")}</span>
            </InfoTip>
          </>
        }
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={
          can("platform.invoices.manage") ? (
            <ActionDialog
              triggerLabel={t("runTitle")}
              triggerVariant="primary"
              title={t("runTitle")}
              description={t("runBody")}
              confirmLabel={t("run")}
              schema={z.object({
                month: z
                  .string()
                  .trim()
                  .regex(/^[0-9]{4}-(0[1-9]|1[0-2])$/, { error: "invalidMonth" }),
              })}
              invalidate={[PK.invoices]}
              submit={(data) =>
                unwrap(api.POST("/api/v1/platform/invoice-runs", { body: { month: data.month } }))
              }
              renderResult={(job, close) => (
                <>
                  <Alert tone="success" live title={t("runStarted")}>
                    {t("runStartedBody", { status: job.status })}
                  </Alert>
                  <div className="flex justify-end gap-3">
                    {/* FR-PLT-119: the run's own page (counts, error, times). */}
                    <Link href={jobHref(job.id)} className={buttonClasses("secondary")}>
                      {t("viewJob")}
                    </Link>
                    <Button onClick={close}>{tc("done")}</Button>
                  </div>
                </>
              )}
            >
              {(errors) => (
                <TextField
                  name="month"
                  type="month"
                  label={t("month")}
                  hint={t("monthHint")}
                  error={errors.month}
                />
              )}
            </ActionDialog>
          ) : undefined
        }
      />
      <InvoiceTable
        toolbar={
          <FilterCard
            bare
            clearHref={
              filters.status || filters.financialYear || filters.tenantId || filters.overdue
                ? "/platform/invoices"
                : undefined
            }
            path="/platform/invoices"
            active={activeFilters([
              {
                param: "status",
                raw: filters.status ?? "",
                label: t("colStatus"),
                value: knownLabel(INVOICE_STATUSES, filters.status ?? "", tstatus),
              },
              {
                param: "fy",
                raw: filters.financialYear ?? "",
                label: t("financialYear"),
                value: filters.financialYear ?? "",
              },
              {
                param: "school",
                raw: filters.tenantId ?? "",
                label: t("colSchool"),
                value: nameOf(filters.tenantId),
              },
              filters.overdue && {
                param: "overdue",
                raw: "true",
                label: t("filterOverdue"),
                value: tc("yes"),
              },
            ])}
          >
            <SelectField
              name="status"
              label={t("colStatus")}
              placeholder={tc("all")}
              defaultValue={filters.status ?? ""}
              options={INVOICE_STATUSES.map((value) => ({ value, label: tstatus(value) }))}
              className="w-44"
            />
            <TextField
              name="fy"
              label={t("financialYear")}
              hint={t("financialYearHint")}
              defaultValue={filters.financialYear ?? ""}
              pattern="[0-9]{4}-[0-9]{2}"
              className="w-44"
            />
            <SchoolField
              name="school"
              label={t("colSchool")}
              placeholder={tc("all")}
              defaultValue={filters.tenantId ?? ""}
              schools={schools}
              className="w-72"
            />
            <label className="flex min-h-10 items-center gap-2 text-sm">
              <input
                type="checkbox"
                name="overdue"
                value="true"
                defaultChecked={filters.overdue ?? false}
                className="size-4 accent-primary"
              />
              {t("filterOverdue")}
            </label>
          </FilterCard>
        }
        invoices={invoices}
        caption={t("title")}
        schoolName={nameOf}
      />
      <CursorPagination label={t("pagesLabel")} pageSize={query.limit} {...pager} />
    </div>
  );
}
