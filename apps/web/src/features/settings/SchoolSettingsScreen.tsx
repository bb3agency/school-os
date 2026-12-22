"use client";

import type { TenantProfile } from "@schoolos/api-client";
import { useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useId, useState, type ReactNode } from "react";
import { MoneyField } from "@/components/form/MoneyField";
import { SettingsLayout } from "@/components/form/SettingRow";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { TextField } from "@/components/ui/Input";
import { Toggle } from "@/components/ui/Toggle";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { Value } from "@/components/ui/Value";
import { CertificateFormatCard } from "@/features/certificates/CertificateFormatCard";
import {
  CertificatePaperCard,
  SerialNumbersCard,
} from "@/features/certificates/CertificatePaperCard";
import { LetterheadCard } from "@/features/certificates/LetterheadCard";
import { CERT_APPROVE, CERT_ISSUE, CERT_READ } from "@/features/certificates/types";
import { RemarkDraftsCard } from "@/features/report-cards/RemarkDraftsCard";
import { BoardsCard } from "./BoardsCard";
import { FeesSwitchCard } from "./FeesSwitchCard";
import { ParentLanguageCard } from "./ParentLanguageCard";
import { useFormDirty } from "./useFormDirty";
import { known, schoolTone } from "@/features/status";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { refreshSessionInfo } from "@/lib/bff/session-client";
import { STAFF_ME_KEY, useStaffCan, useStaffMe, useStaffMeQuery } from "@/lib/bff/staff-me";
import { formatInr } from "@/lib/format";
import { formList, useApiForm } from "@/lib/forms";
import { useTeluguEnabled } from "@/i18n/LanguagesProvider";
import type { Locale } from "@/i18n/routing";
import {
  DATE_FORMATS,
  LANGUAGES,
  SETTINGS_MANAGE,
  TENANT_KEY,
  changedSettings,
  ifMatch,
  type SchoolSettings,
} from "./data";
import { settingsSchema } from "./schemas";

/**
 * School profile and settings (FR-TEN-012). Everyone in the school can read them; holders of
 * `tenant.settings.manage` can change languages, date format, idle timeout and the AI switch
 * and budget. Saving sends only what changed, with If-Match (412 → reload) and may ask for
 * step-up (428 is handled globally). Name, code and state are set by SchoolOS when the school
 * is provisioned; the boards and the operating mode are chosen in the boards card (US-203).
 */
export function SchoolSettingsScreen() {
  const t = useTranslations("schoolSettings");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const tn = useTranslations("school.nav");
  const tl = useTranslations("certificates.letterhead");
  const tf = useTranslations("certificates.format");
  const tr = useTranslations("reportCards.draftSetting");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  // Wait for /me before choosing between the editors and the read-only view, so a manager
  // never sees the read-only page flash first (WEB-16). A failed /me shows the read-only view.
  const mePending = useStaffMeQuery().isPending;
  const manage = can(SETTINGS_MANAGE);
  const tenant = useApiQuery(TENANT_KEY, () => unwrap(api.GET("/api/v1/tenant")));
  // The boards card remounts when its saved values change; this keeps its "saved".
  const [boardsSaved, setBoardsSaved] = useState<number | null>(null);

  let body: ReactNode;
  if (tenant.status === "loading" || mePending) body = <LoadingState label={tc("loading")} />;
  else if (tenant.status === "unavailable") {
    body = (
      <Alert tone="info" title={tc("notAvailableYetTitle")}>
        {tc("notAvailableYetBody")}
      </Alert>
    );
  } else if (tenant.status === "error") {
    body = (
      <Alert tone="danger" title={tc("loadErrorTitle")}>
        {tenant.reason ? te(`load.${tenant.reason}`) : tc("loadErrorBody")}
      </Alert>
    );
  } else {
    body = (
      <SettingsLayout
        label={t("contents")}
        sections={[
          {
            id: "school",
            label: t("profile.title"),
            content: <ProfileCard tenant={tenant.data} />,
          },
          {
            id: "general",
            label: t("settings.title"),
            content: manage ? (
              <SettingsEditor tenant={tenant.data} />
            ) : (
              <Card title={t("settings.title")} description={t("settings.description")}>
                {meLoaded ? (
                  <Alert tone="info" className="mb-4">
                    {t("readOnlyNote")}
                  </Alert>
                ) : null}
                <SettingsList settings={tenant.data.settings} />
              </Card>
            ),
          },
          // US-203, US-204 (FR-TEN-020..022): boards, class boards and the operating mode.
          {
            id: "boards",
            label: t("boards.title"),
            content: (
              <BoardsCard
                key={boardsKey(tenant.data)}
                tenant={tenant.data}
                manage={manage}
                tenantKey={TENANT_KEY}
                saved={boardsSaved === tenant.data.version}
                onSaved={setBoardsSaved}
              />
            ),
          },
          // FR-FEE-001: the school's own switch for fees and receipts.
          {
            id: "fees",
            label: t("feesSwitch.title"),
            content: <FeesSwitchCard tenant={tenant.data} manage={manage} tenantKey={TENANT_KEY} />,
          },
          // US-2301, FR-LANG-001 (ADR-0044): the language parents receive.
          {
            id: "parent-language",
            label: t("parentLanguage.title"),
            content: (
              <ParentLanguageCard tenant={tenant.data} manage={manage} tenantKey={TENANT_KEY} />
            ),
          },
          // US-1108, FR-CERT-013: what certificates print at the top and at the signature.
          {
            id: "letterhead",
            label: tl("title"),
            content: <LetterheadCard tenant={tenant.data} manage={manage} tenantKey={TENANT_KEY} />,
          },
          // US-2001, FR-CERT-015, FR-CERT-018 (ADR-0045): the TC format, religion and caste.
          // Only for those who work with certificates: the API refuses the formats and the
          // numbers to everyone else, and the card then said numbers start "once an academic
          // year is marked as current" in a school whose year is current (FR-QA5-088).
          ...(can([CERT_READ, CERT_ISSUE, CERT_APPROVE])
            ? [
                {
                  id: "certificates",
                  label: tf("title"),
                  content: (
                    <div className="space-y-5">
                      <CertificateFormatCard
                        tenant={tenant.data}
                        manage={manage}
                        tenantKey={TENANT_KEY}
                      />
                      <CertificatePaperCard
                        tenant={tenant.data}
                        manage={manage}
                        tenantKey={TENANT_KEY}
                      />
                      <SerialNumbersCard manage={manage} />
                    </div>
                  ),
                },
              ]
            : []),
          // ADR-0065, FR-RC-031: Draft remarks on report cards (off by default).
          {
            id: "remark-drafts",
            label: tr("title"),
            content: (
              <RemarkDraftsCard tenant={tenant.data} manage={manage} tenantKey={TENANT_KEY} />
            ),
          },
        ]}
      />
    );
  }

  return (
    <div className="space-y-5">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      />
      {body}
    </div>
  );
}

function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="grid gap-1 py-3 sm:grid-cols-[16rem_1fr] sm:gap-4">
      <dt className="text-sm text-ink-muted">{label}</dt>
      <dd className="text-ink">{children}</dd>
    </div>
  );
}

function ProfileCard({ tenant }: { tenant: TenantProfile }) {
  const t = useTranslations("schoolSettings.profile");
  const tstatus = useTranslations("status.school");
  const tmode = useTranslations("deploymentMode");
  const status = known(schoolTone, tenant.status);
  return (
    <Card title={t("title")} description={t("description")}>
      {/* Read-only facts: a plain list. A grey box looks like a field that will not open. */}
      <dl className="divide-y divide-border">
        <Row label={t("name")}>{tenant.name}</Row>
        <Row label={t("code")}>
          <span className="font-mono text-sm">{tenant.code}</span>
        </Row>
        <Row label={t("stateCode")}>{tenant.state_code}</Row>
        <Row label={t("status")}>
          {status ? <Badge tone={schoolTone[status]}>{tstatus(status)}</Badge> : tenant.status}
        </Row>
        <Row label={t("tier")}>{tmode(tenant.plan_tier)}</Row>
      </dl>
    </Card>
  );
}

function useSettingsText() {
  const t = useTranslations("schoolSettings");
  const tl = useTranslations("language");
  const locale = useLocale() as Locale;
  return {
    languages: (settings: SchoolSettings) =>
      (settings.languages ?? []).map((code) => tl(code)).join(", "),
    idle: (minutes: number) => t("minutes", { count: minutes }),
    ai: (on: boolean) => (on ? t("aiOn") : t("aiOff")),
    budget: (amount: number) => formatInr(amount, locale),
  };
}

function SettingsList({ settings }: { settings: SchoolSettings }) {
  const t = useTranslations("schoolSettings.form");
  const text = useSettingsText();
  const telugu = useTeluguEnabled();
  return (
    <dl className="divide-y divide-border">
      {/* ADR-0036: English is the only language while Telugu is switched off. */}
      {telugu ? (
        <Row label={t("languagesField")}>
          <Value>{text.languages(settings)}</Value>
        </Row>
      ) : null}
      <Row label={t("dateFormatField")}>
        <Value>{settings.date_format}</Value>
      </Row>
      <Row label={t("idleField")}>
        <Value>
          {settings.idle_timeout_minutes === undefined
            ? null
            : text.idle(settings.idle_timeout_minutes)}
        </Value>
      </Row>
      <Row label={t("aiField")}>
        <Value>
          {settings.ai_features_enabled === undefined
            ? null
            : text.ai(settings.ai_features_enabled)}
        </Value>
      </Row>
      <Row label={t("memoryField")}>
        <Value>
          {settings.ai_memory_enabled === undefined ? null : text.ai(settings.ai_memory_enabled)}
        </Value>
      </Row>
      <Row label={t("budgetField")}>
        <Value>
          {settings.ai_monthly_budget_inr === undefined
            ? null
            : text.budget(settings.ai_monthly_budget_inr)}
        </Value>
      </Row>
    </dl>
  );
}

/*
 * Every card of this page saves the same record, so each save raises the school's version.
 * A card starts again only when the values it edits changed: otherwise saving one card threw
 * away what was typed and not saved yet in the others. If-Match always uses the live version.
 */
function settingsKey(settings: SchoolSettings): string {
  return JSON.stringify([
    settings.languages,
    settings.date_format,
    settings.idle_timeout_minutes,
    settings.ai_features_enabled,
    settings.ai_memory_enabled,
    settings.ai_monthly_budget_inr,
  ]);
}

function boardsKey(tenant: TenantProfile): string {
  const { class_boards, operating_mode, current_erp_name } = tenant.settings;
  return JSON.stringify([tenant.boards, class_boards, operating_mode, current_erp_name]);
}

/** Remounts the form after "load the latest", so every field shows the reloaded values. */
function SettingsEditor({ tenant }: { tenant: TenantProfile }) {
  const [generation, setGeneration] = useState(0);
  // Kept here so "Settings saved" survives the remount after the saved version reloads.
  const [outcome, setOutcome] = useState<Outcome>(null);
  const queryClient = useQueryClient();
  const reload = async () => {
    setOutcome(null);
    await queryClient.invalidateQueries({ queryKey: TENANT_KEY });
    setGeneration((value) => value + 1);
  };
  // Discard: remount the form so every field shows the loaded values again.
  const discard = () => {
    setOutcome(null);
    setGeneration((value) => value + 1);
  };
  return (
    <SettingsForm
      key={`${settingsKey(tenant.settings)}:${generation}`}
      tenant={tenant}
      onReload={reload}
      onDiscard={discard}
      outcome={outcome}
      setOutcome={setOutcome}
    />
  );
}

type Outcome = "saved" | "unchanged" | null;

function SettingsForm({
  tenant,
  onReload,
  onDiscard,
  outcome,
  setOutcome,
}: {
  tenant: TenantProfile;
  onReload: () => Promise<void>;
  onDiscard: () => void;
  outcome: Outcome;
  setOutcome: (outcome: Outcome) => void;
}) {
  const t = useTranslations("schoolSettings");
  const tc = useTranslations("common");
  const tl = useTranslations("language");
  const api = useBffClient("staff");
  const languagesId = useId();
  const dateId = useId();
  const fieldId = useId();
  const idleId = `${fieldId}-idle`;
  const budgetId = `${fieldId}-budget`;
  const [reloading, setReloading] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const settings = tenant.settings;
  const queryClient = useQueryClient();
  const telugu = useTeluguEnabled();
  const { ref: formRef, dirty, onChange: onFormChange } = useFormDirty();
  // The switches are controlled here so the save bar sees them change.
  const [aiOn, setAiOn] = useState(settings.ai_features_enabled ?? true);
  const [memoryOn, setMemoryOn] = useState(settings.ai_memory_enabled ?? true);

  /**
   * A saved setting applies without a reload (FR-TEN-012): GET /me through the BFF sets the
   * session's idle timeout from the school's settings (and the date format for the screens),
   * then the idle warning re-reads the session facts. The server enforces the timeout on
   * every request whether or not this runs.
   */
  const applyToSession = async () => {
    try {
      await queryClient.invalidateQueries({ queryKey: STAFF_ME_KEY });
      await refreshSessionInfo("staff");
    } catch {
      // The next page load applies it anyway.
    }
  };

  const form = useApiForm({
    schema: settingsSchema,
    // ADR-0036: while Telugu is switched off the languages are not asked for; the stored
    // choice is kept (English when none is stored).
    extra: (element) => ({
      languages: telugu
        ? formList(element, "languages")
        : settings.languages?.length
          ? [...settings.languages]
          : ["en"],
    }),
    invalidate: [TENANT_KEY],
    onInvalid: () => setAttempt((value) => value + 1),
    submit: async (data): Promise<TenantProfile | null> => {
      setOutcome(null);
      const patch = changedSettings(settings, data);
      if (Object.keys(patch).length === 0) return null;
      return unwrap(
        api.PATCH("/api/v1/tenant", {
          headers: { "If-Match": ifMatch(tenant.version) },
          body: patch,
        }),
      );
    },
    onSuccess: (result) => {
      setOutcome(result === null ? "unchanged" : "saved");
      if (result !== null) void applyToSession();
    },
  });

  const stale = form.error instanceof ApiError && form.error.status === 412;
  const errors = form.errors;
  const languagesError = errors.languages;
  const dateError = errors.date_format;
  const firstLanguageId = `${languagesId}-${LANGUAGES[0]}`;
  const firstDateId = `${dateId}-${DATE_FORMATS[0]}`;
  const summary: SummaryError[] = [
    telugu && languagesError ? { fieldId: firstLanguageId, message: languagesError } : null,
    dateError ? { fieldId: firstDateId, message: dateError } : null,
    errors.idle_timeout_minutes ? { fieldId: idleId, message: errors.idle_timeout_minutes } : null,
    errors.ai_monthly_budget_inr
      ? { fieldId: budgetId, message: errors.ai_monthly_budget_inr }
      : null,
  ].filter((item): item is SummaryError => item !== null);

  // Checkbox and radio "chips": the native input stays (keyboard, form value); the label
  // around it gets a soft outline, and a blue fill when checked (`:has()`, Baseline).
  const chip =
    "inline-flex min-h-10 cursor-pointer items-center gap-2 rounded-md border border-border-soft bg-surface px-3 text-sm has-checked:border-primary has-checked:bg-primary-soft";

  return (
    <form
      ref={formRef}
      noValidate
      onSubmit={form.onSubmit}
      onChange={onFormChange}
      className="space-y-5"
    >
      <ErrorSummary errors={summary} attempt={attempt} />
      <Card title={t("groups.languages.title")} description={t("groups.languages.description")}>
        <div className="space-y-6">
          {telugu ? (
            <fieldset
              className="space-y-2"
              aria-describedby={languagesError ? `${languagesId}-error` : `${languagesId}-hint`}
            >
              <legend className="text-sm font-semibold text-ink">{t("form.languagesField")}</legend>
              <p id={`${languagesId}-hint`} className="text-sm text-ink-muted">
                {t("form.languagesHint")}
              </p>
              <div className="flex flex-wrap gap-2">
                {LANGUAGES.map((code) => (
                  <label key={code} className={chip}>
                    <input
                      id={`${languagesId}-${code}`}
                      type="checkbox"
                      name="languages"
                      value={code}
                      defaultChecked={(settings.languages ?? []).includes(code)}
                      aria-invalid={languagesError ? true : undefined}
                      className="size-4 accent-primary"
                    />
                    <span lang={code}>{tl(code)}</span>
                  </label>
                ))}
              </div>
              {languagesError ? (
                <p id={`${languagesId}-error`} className="text-sm font-semibold text-danger">
                  {languagesError}
                </p>
              ) : null}
            </fieldset>
          ) : null}

          <fieldset
            className="space-y-2"
            aria-describedby={dateError ? `${dateId}-error` : undefined}
          >
            <legend className="text-sm font-semibold text-ink">{t("form.dateFormatField")}</legend>
            <div className="flex flex-wrap gap-2">
              {DATE_FORMATS.map((format) => (
                <label key={format} className={chip}>
                  <input
                    id={`${dateId}-${format}`}
                    type="radio"
                    name="date_format"
                    value={format}
                    defaultChecked={settings.date_format === format}
                    className="size-4 accent-primary"
                  />
                  <span className="font-mono">{format}</span>
                </label>
              ))}
            </div>
            {dateError ? (
              <p id={`${dateId}-error`} className="text-sm font-semibold text-danger">
                {dateError}
              </p>
            ) : null}
          </fieldset>
        </div>
      </Card>

      <Card title={t("groups.session.title")} description={t("groups.session.description")}>
        <TextField
          id={idleId}
          name="idle_timeout_minutes"
          label={t("form.idleField")}
          hint={t("form.idleHint")}
          error={errors.idle_timeout_minutes}
          defaultValue={String(settings.idle_timeout_minutes ?? 15)}
          inputMode="numeric"
          maxLength={2}
          className="max-w-sm"
          required
        />
      </Card>

      <Card title={t("groups.ai.title")} description={t("groups.ai.description")}>
        <div className="max-w-2xl divide-y divide-border *:py-4 *:first:pt-0 *:last:pb-0">
          <div>
            {/* Submitted with the form ("on"/"off"); it applies when the settings are saved. */}
            <Toggle
              name="ai_features_enabled"
              label={t("form.aiToggle")}
              description={t("form.aiHint")}
              checked={aiOn}
              onCheckedChange={setAiOn}
              labelFirst
            />
          </div>
          <div>
            {/* Ask memory for everyone (ADR-0034); each person can also turn their own off. */}
            <Toggle
              name="ai_memory_enabled"
              label={t("form.memoryToggle")}
              description={t("form.memoryHint")}
              checked={memoryOn}
              onCheckedChange={setMemoryOn}
              labelFirst
            />
          </div>
          <MoneyField
            id={budgetId}
            name="ai_monthly_budget_inr"
            label={t("form.budgetField")}
            hint={t("form.budgetHint")}
            error={errors.ai_monthly_budget_inr}
            defaultValue={String(settings.ai_monthly_budget_inr ?? 5000)}
            wholeRupees
            className="[&_input]:max-w-48"
            required
          />
        </div>
      </Card>

      <div className="space-y-3 print:hidden">
        <div className="space-y-1 text-sm text-ink-muted">
          <p>{t("saveBar.body")}</p>
          <p>{tc("stepUpNote")}</p>
        </div>
        <ApiErrorAlert error={form.error} namespace="schoolSettings" />
        {stale ? (
          <Button
            variant="secondary"
            disabled={reloading}
            onClick={() => {
              setReloading(true);
              void onReload().finally(() => setReloading(false));
            }}
          >
            {t("form.reload")}
          </Button>
        ) : null}
        {outcome === "saved" ? (
          <Alert tone="success" live focusOnMount>
            {t("form.saved")}
          </Alert>
        ) : null}
        {outcome === "unchanged" ? (
          <Alert tone="info" live>
            {t("form.nothingChanged")}
          </Alert>
        ) : null}
      </div>
      <SaveBar dirty={dirty}>
        <Button variant="secondary" disabled={!dirty || form.pending} onClick={onDiscard}>
          {t("discard")}
        </Button>
        <Button type="submit" disabled={form.pending} aria-disabled={form.pending || undefined}>
          {form.pending ? tc("working") : t("form.save")}
        </Button>
      </SaveBar>
    </form>
  );
}
