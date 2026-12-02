"use client";

import type { ProvisionResult } from "@schoolos/api-client";
import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { SignInSlips } from "@/components/session/SignInSlips";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Button, ButtonLink } from "@/components/ui/Button";
import { cardClasses } from "@/components/ui/Card";
import { ErrorSummary } from "@/components/ui/ErrorSummary";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { SecretOnce } from "@/components/ui/SecretOnce";
import { SelectField } from "@/components/ui/Select";
import { Steps } from "@/components/ui/Steps";
import { useUnsavedChangesWarning } from "@/features/sheets/unsaved";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { cn } from "@/lib/cn";
import { formValues, useApiForm, zodErrorKeys } from "@/lib/forms";
import { useTeluguEnabled } from "@/i18n/LanguagesProvider";
import { translateOr } from "@/lib/i18n-dynamic";
import { BillingAccountFields } from "./BillingAccountFields";
import { PK, planLabel, usePlanDirectory } from "./data";
import {
  PROVISION_STEPS,
  firstStepWith,
  PROVISION_BOARDS,
  provisionSchema,
  stepErrors,
  type ProvisionBoard,
  type ProvisionStep,
} from "./provision-schema";

const fieldId = (field: string) => `provision-${field.replace(/\./g, "-")}`;

/**
 * FR-PLT-001..003 provision wizard (docs/16 §5.4): school → deployment → owner → plan →
 * billing account → review. One native <form>; inactive steps are hidden (not removed) so
 * every value submits. "Next" validates only its step; submit validates everything, then
 * POST /platform/tenants with one Idempotency-Key per attempt (a retry cannot create a
 * second school). The API asks for step-up MFA (428) if the last sign-in is too old.
 * A dedicated school's heartbeat key is shown ONCE, then dropped from memory.
 */
export function ProvisionSchoolForm() {
  const t = useTranslations("platform.provision");
  const telugu = useTeluguEnabled();
  const tv = useTranslations("validation");
  const tc = useTranslations("common");
  const tmode = useTranslations("deploymentMode");
  const api = useBffClient("operator");
  const { plans } = usePlanDirectory();

  const formRef = useRef<HTMLFormElement>(null);
  const stepHeadingRef = useRef<HTMLHeadingElement>(null);
  // A failed check moves focus to the error summary, not to the step heading.
  const summaryFocus = useRef(false);
  const [attempt, setAttempt] = useState(0);
  const [stepIndex, setStepIndex] = useState(0);
  const [stepOnlyErrors, setStepOnlyErrors] = useState<Record<string, string>>({});
  const [review, setReview] = useState<Record<string, string>>({});
  const [tier, setTier] = useState<"shared" | "dedicated">("shared");
  const [boards, setBoards] = useState<readonly ProvisionBoard[]>([]);
  const [done, setDone] = useState<ProvisionResult | null>(null);
  const [secretShown, setSecretShown] = useState(false);
  const [ownerName, setOwnerName] = useState("");
  const [schoolName, setSchoolName] = useState("");
  const [slipKept, setSlipKept] = useState(false);
  useUnsavedChangesWarning(
    done?.owner_credential?.one_time_password != null && !slipKept,
    t("ownerLeave"),
  );
  const hasNavigated = useRef(false);

  const form = useApiForm({
    schema: provisionSchema,
    fieldMap: (field) => field,
    focusInvalid: false,
    invalidate: [PK.tenants, PK.dashboard, PK.subscriptions, PK.deployments],
    submit: (data, key) =>
      unwrap(
        api.POST("/api/v1/platform/tenants", {
          params: { header: { "Idempotency-Key": key } },
          body: data,
        }),
      ),
    onSuccess: (result) => {
      const values = formRef.current ? formValues(formRef.current) : {};
      setOwnerName(values["owner.display_name"] ?? "");
      setSchoolName(values.school_name ?? "");
      setDone(result);
      setSecretShown(Boolean(result.heartbeat_key));
    },
    // After a failed submit (client or server), go to the first step with an error.
    onInvalid: (fields) => {
      summaryFocus.current = true;
      setAttempt((value) => value + 1);
      const target = firstStepWith(fields);
      if (!target) return;
      hasNavigated.current = true;
      setStepIndex(PROVISION_STEPS.indexOf(target));
    },
  });

  const errors = { ...form.errors, ...stepOnlyErrors };
  const step: ProvisionStep = PROVISION_STEPS[stepIndex] ?? "school";
  const errorFields = Object.keys(errors);

  useEffect(() => {
    // The ErrorSummary (a child) has already taken focus after a failed check.
    if (summaryFocus.current) {
      summaryFocus.current = false;
      return;
    }
    if (hasNavigated.current) stepHeadingRef.current?.focus();
  }, [stepIndex, attempt]);

  function goTo(index: number) {
    hasNavigated.current = true;
    setStepIndex(index);
  }

  function next() {
    const element = formRef.current;
    if (!element) return;
    const values = formValues(element);
    const result = provisionSchema.safeParse(values);
    const all = result.success ? {} : zodErrorKeys(result.error);
    const found = Object.fromEntries(
      Object.entries(stepErrors(step, all)).map(([field, key]) => [
        field,
        translateOr(tv, key, "invalid"),
      ]),
    );
    setStepOnlyErrors(found);
    if (Object.keys(found).length > 0) {
      summaryFocus.current = true;
      setAttempt((value) => value + 1);
      return;
    }
    if (PROVISION_STEPS[stepIndex + 1] === "review") setReview(values);
    goTo(stepIndex + 1);
  }

  function back() {
    setStepOnlyErrors({});
    goTo(Math.max(0, stepIndex - 1));
  }

  const stepLabels: Record<ProvisionStep, string> = {
    school: t("steps.school"),
    deployment: t("steps.deployment"),
    owner: t("steps.owner"),
    plan: t("steps.plan"),
    billing: t("steps.billing"),
    review: t("steps.review"),
  };

  if (done) {
    if (secretShown && done.heartbeat_key) {
      return (
        <div className={cn(cardClasses({ padding: "lg" }), "max-w-3xl space-y-4")}>
          <h2 className="text-xl font-semibold">{t("heartbeatTitle")}</h2>
          <p className="text-sm">{t("heartbeatBody")}</p>
          <SecretOnce
            label={t("heartbeatKey")}
            secret={done.heartbeat_key}
            keyId={done.heartbeat_key_id ?? null}
            doneLabel={tc("continue")}
            onDone={() => {
              // Drop the key from memory: keep only the non-secret facts.
              setDone({ ...done, heartbeat_key: null });
              setSecretShown(false);
              form.reset();
            }}
          />
        </div>
      );
    }
    const given = done.owner_credential;
    return (
      <div className={cn(cardClasses({ padding: "lg" }), "max-w-3xl space-y-4")}>
        <Alert tone="success" live title={t("doneTitle")}>
          <p>{done.tier === "dedicated" ? t("doneDedicated") : t("doneShared")}</p>
          <p>{t(`ownerInvite.${done.owner_invite}`)}</p>
          {given ? (
            <p>
              {given.one_time_password
                ? t("ownerSlip")
                : t("ownerLink", { name: given.sign_in_name })}
            </p>
          ) : null}
        </Alert>
        {given?.one_time_password ? (
          <SignInSlips
            people={[{ id: done.tenant_id, name: ownerName, credential: given, twoStep: true }]}
            schoolName={schoolName}
            onPrinted={() => setSlipKept(true)}
          />
        ) : null}
        <div className="relative flex flex-wrap gap-2" data-print="hide">
          <ButtonLink href={`/platform/schools/${done.tenant_id}`}>{t("openSchool")}</ButtonLink>
          <ButtonLink href="/platform/schools" variant="secondary">
            {t("backToSchools")}
          </ButtonLink>
        </div>
      </div>
    );
  }

  const planOptions = plans
    .filter((plan) => plan.status === "published" && plan.tier === tier)
    .map((plan) => ({ value: plan.id, label: planLabel(plan) }));

  const reviewGroups: Array<{
    step: ProvisionStep;
    rows: Array<{ label: string; value: string; mono?: boolean }>;
  }> = [
    {
      step: "school",
      rows: [
        { label: t("fields.schoolName"), value: review.school_name ?? "" },
        { label: t("fields.code"), value: review.code ?? "", mono: true },
        {
          label: t("fields.boards"),
          value: boards.map((code) => t(`fields.boardNames.${code}`)).join(", "),
        },
      ],
    },
    {
      step: "deployment",
      rows: [
        {
          label: t("fields.deploymentMode"),
          value: review.tier === "dedicated" || review.tier === "shared" ? tmode(review.tier) : "",
        },
        { label: t("fields.customDomain"), value: review.custom_domain ?? "", mono: true },
      ],
    },
    {
      step: "owner",
      rows: [
        { label: t("fields.ownerName"), value: review["owner.display_name"] ?? "" },
        { label: t("fields.ownerEmail"), value: review["owner.email"] ?? "" },
        {
          label: t("fields.ownerExisting"),
          value: review["owner.existing_sign_in_name"] ?? "",
          mono: true,
        },
      ],
    },
    {
      step: "plan",
      rows: [
        {
          label: t("fields.plan"),
          value: plans.find((plan) => plan.id === review.plan_id)?.name ?? "",
        },
        {
          label: t("fields.startAs"),
          value: review.start_as === "active" ? t("fields.startActive") : t("fields.startTrial"),
        },
        { label: t("fields.priceOverride"), value: review.price_override_inr ?? "", mono: true },
      ],
    },
    {
      step: "billing",
      rows: [
        { label: t("fields.legalName"), value: review["billing_account.legal_name"] ?? "" },
        {
          label: t("fields.gstin"),
          value: (review["billing_account.gstin"] ?? "").toUpperCase(),
          mono: true,
        },
        { label: t("fields.billingEmail"), value: review["billing_account.billing_email"] ?? "" },
        {
          // Printed on every invoice: the operator checks it here, before the school exists.
          label: t("reviewAddress"),
          value: ["address_line1", "address_line2", "city", "district", "postal_code"]
            .map((field) => (review[`billing_account.${field}`] ?? "").trim())
            .filter(Boolean)
            .join(", "),
        },
      ],
    },
  ];

  return (
    <div className="max-w-3xl space-y-6">
      <div className={cardClasses({ padding: "sm" })}>
        <Steps
          label={t("stepsLabel")}
          current={stepIndex}
          steps={PROVISION_STEPS.map((id) => ({ id, label: stepLabels[id] }))}
        />
      </div>

      <ErrorSummary
        title={t("errorSummary", { count: errorFields.length })}
        errors={errorFields.map((field) => ({
          fieldId: fieldId(field),
          message: errors[field] ?? "",
        }))}
        attempt={attempt}
      />

      <form
        ref={formRef}
        onSubmit={(event) => {
          setStepOnlyErrors({});
          form.onSubmit(event);
        }}
        noValidate
        className={cn(cardClasses({ padding: "lg" }), "space-y-6")}
      >
        <div className="space-y-1">
          <p className="eyebrow text-ink-muted">
            {t("stepOf", { current: stepIndex + 1, total: PROVISION_STEPS.length })}
          </p>
          <h2
            ref={stepHeadingRef}
            tabIndex={-1}
            className="text-xl font-semibold focus:outline-none"
          >
            {stepLabels[step]}
          </h2>
        </div>

        <fieldset hidden={step !== "school"} className="space-y-4">
          <legend className="sr-only">{stepLabels.school}</legend>
          <TextField
            id={fieldId("school_name")}
            name="school_name"
            label={t("fields.schoolName")}
            hint={t("fields.schoolNameHint")}
            error={errors.school_name}
            autoComplete="organization"
            maxLength={200}
          />
          <TextField
            id={fieldId("code")}
            name="code"
            label={t("fields.code")}
            hint={t("fields.codeHint")}
            error={errors.code}
            autoComplete="off"
            spellCheck={false}
            maxLength={32}
          />
          <fieldset className="space-y-2" aria-describedby={`${fieldId("boards")}-hint`}>
            <legend className="text-sm font-semibold">{t("fields.boards")}</legend>
            <p id={`${fieldId("boards")}-hint`} className="text-sm text-ink-muted">
              {t("fields.boardsHint")}
            </p>
            <div className="flex flex-wrap gap-2">
              {PROVISION_BOARDS.map((code) => (
                <label
                  key={code}
                  className="inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-md border border-border-soft bg-surface px-3 text-sm has-checked:border-platform has-checked:bg-platform-soft"
                >
                  <input
                    type="checkbox"
                    checked={boards.includes(code)}
                    onChange={(event) => {
                      const checked = event.currentTarget.checked;
                      setBoards((current) =>
                        PROVISION_BOARDS.filter((board) =>
                          board === code ? checked : current.includes(board),
                        ),
                      );
                    }}
                    className="size-4 accent-platform"
                  />
                  {t(`fields.boardNames.${code}`)}
                </label>
              ))}
            </div>
            <input type="hidden" name="boards" value={boards.join(",")} />
          </fieldset>
        </fieldset>

        <fieldset hidden={step !== "deployment"} className="space-y-4">
          <legend className="sr-only">{stepLabels.deployment}</legend>
          <fieldset
            className="space-y-2"
            aria-describedby={errors.tier ? `${fieldId("tier")}-error` : undefined}
          >
            <legend className="text-sm font-semibold">{t("fields.deploymentMode")}</legend>
            {(["shared", "dedicated"] as const).map((mode) => (
              <div
                key={mode}
                className="flex items-start gap-3 rounded-lg border border-border-soft bg-surface-muted p-4 has-[:checked]:border-platform has-[:checked]:bg-platform-soft"
              >
                <input
                  type="radio"
                  id={mode === "shared" ? fieldId("tier") : `${fieldId("tier")}-${mode}`}
                  name="tier"
                  value={mode}
                  checked={tier === mode}
                  onChange={(event) => {
                    setTier(mode);
                    // The domain is read-only on the shared tier: one typed before could not
                    // be taken out again, and "Next" refused it.
                    const domain = event.currentTarget.form?.elements.namedItem("custom_domain");
                    if (mode === "shared" && domain instanceof HTMLInputElement) domain.value = "";
                  }}
                  aria-describedby={`${fieldId("tier")}-${mode}-hint`}
                  className="mt-1 size-4 accent-primary"
                />
                <div>
                  <label
                    htmlFor={mode === "shared" ? fieldId("tier") : `${fieldId("tier")}-${mode}`}
                    className="font-semibold"
                  >
                    {tmode(mode)}
                  </label>
                  <p id={`${fieldId("tier")}-${mode}-hint`} className="text-sm text-ink-muted">
                    {mode === "shared" ? t("fields.sharedHint") : t("fields.dedicatedHint")}
                  </p>
                </div>
              </div>
            ))}
          </fieldset>
          <TextField
            id={fieldId("custom_domain")}
            name="custom_domain"
            label={t("fields.customDomain")}
            hint={t("fields.customDomainHint")}
            error={errors.custom_domain}
            autoComplete="off"
            spellCheck={false}
            readOnly={tier !== "dedicated"}
          />
        </fieldset>

        <fieldset hidden={step !== "owner"} className="space-y-4">
          <legend className="sr-only">{stepLabels.owner}</legend>
          <p className="text-sm text-ink-muted">
            {tier === "dedicated" ? t("fields.ownerHintDedicated") : t("fields.ownerHint")}
          </p>
          <TextField
            id={fieldId("owner.display_name")}
            name="owner.display_name"
            label={t("fields.ownerName")}
            error={errors["owner.display_name"]}
            autoComplete="off"
            maxLength={200}
          />
          <TextField
            id={fieldId("owner.email")}
            name="owner.email"
            type="email"
            label={t("fields.ownerEmail")}
            hint={t("fields.ownerEmailHint")}
            error={errors["owner.email"]}
            autoComplete="off"
          />
          <TextField
            id={fieldId("owner.existing_sign_in_name")}
            name="owner.existing_sign_in_name"
            label={t("fields.ownerExisting")}
            hint={t("fields.ownerExistingHint")}
            error={errors["owner.existing_sign_in_name"]}
            autoComplete="off"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={64}
          />
          {/* ADR-0036: the owner's language is asked for only while Telugu is switched on. */}
          {telugu ? (
            <SelectField
              id={fieldId("owner.language")}
              name="owner.language"
              label={t("fields.ownerLanguage")}
              defaultValue="en"
              options={[
                { value: "en", label: "English" },
                { value: "te", label: "తెలుగు" },
              ]}
            />
          ) : (
            <input type="hidden" name="owner.language" value="en" />
          )}
        </fieldset>

        <fieldset hidden={step !== "plan"} className="space-y-4">
          <legend className="sr-only">{stepLabels.plan}</legend>
          <SelectField
            id={fieldId("plan_id")}
            name="plan_id"
            label={t("fields.plan")}
            hint={planOptions.length === 0 ? t("fields.noPlans") : t("fields.planHint")}
            error={errors.plan_id}
            placeholder={t("fields.planPlaceholder")}
            options={planOptions}
            defaultValue=""
          />
          <SelectField
            id={fieldId("start_as")}
            name="start_as"
            label={t("fields.startAs")}
            defaultValue="trial"
            options={[
              { value: "trial", label: t("fields.startTrial") },
              { value: "active", label: t("fields.startActive") },
            ]}
          />
          <TextField
            id={fieldId("price_override_inr")}
            name="price_override_inr"
            label={t("fields.priceOverride")}
            hint={t("fields.priceOverrideHint")}
            error={errors.price_override_inr}
            inputMode="decimal"
            autoComplete="off"
          />
          <TextAreaField
            id={fieldId("override_reason")}
            name="override_reason"
            label={t("fields.overrideReason")}
            error={errors.override_reason}
            maxLength={500}
            rows={2}
          />
        </fieldset>

        <fieldset hidden={step !== "billing"} className="space-y-4">
          <legend className="sr-only">{stepLabels.billing}</legend>
          <BillingAccountFields
            errors={errors}
            prefix="billing_account."
            idPrefix="provision-billing_account"
          />
        </fieldset>

        {step === "review" ? (
          <section className="space-y-4">
            <p>{t("reviewIntro")}</p>
            <div className="grid gap-4 md:grid-cols-2">
              {reviewGroups.map((group) => (
                <div
                  key={group.step}
                  className={cn(cardClasses({ padding: "sm", tone: "muted" }), "space-y-3")}
                >
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-semibold text-ink">{stepLabels[group.step]}</h3>
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => goTo(PROVISION_STEPS.indexOf(group.step))}
                      disabled={form.pending}
                    >
                      {t("reviewEdit")}
                      <span className="sr-only">: {stepLabels[group.step]}</span>
                    </Button>
                  </div>
                  <dl className="space-y-2 text-sm">
                    {group.rows.map((row) => (
                      <div key={row.label}>
                        <dt className="text-ink-muted">{row.label}</dt>
                        <dd
                          className={cn(
                            "break-words text-ink",
                            row.mono && row.value ? "font-mono" : "",
                          )}
                        >
                          {row.value || t("notProvided")}
                        </dd>
                      </div>
                    ))}
                  </dl>
                </div>
              ))}
            </div>
            <p className="text-sm text-ink-muted">{tc("stepUpNote")}</p>
          </section>
        ) : null}

        <ApiErrorAlert error={form.error} />

        <div className="flex flex-wrap justify-between gap-2 border-t border-border pt-4">
          <Button variant="secondary" onClick={back} disabled={stepIndex === 0 || form.pending}>
            {tc("back")}
          </Button>
          {/* Distinct keys: React must not turn the clicked "Next" into the submit button
              while its click is handled, or the browser submits the form and the review step
              is skipped (journey Q3-1, D98). */}
          {step === "review" ? (
            <Button
              key="submit"
              type="submit"
              disabled={form.pending}
              aria-disabled={form.pending || undefined}
            >
              {form.pending ? t("submitting") : t("submit")}
            </Button>
          ) : (
            <Button key="next" onClick={next}>
              {tc("next")}
            </Button>
          )}
        </div>
      </form>
    </div>
  );
}
