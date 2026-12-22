"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useId, useMemo, useState, type FormEvent, type ReactNode } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { ErrorSummary, type SummaryError } from "@/components/ui/ErrorSummary";
import { TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SaveBar } from "@/components/ui/SaveBar";
import { useFormDirty } from "@/features/settings/useFormDirty";
import { ApiError, unwrap, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDateTime } from "@/lib/format";
import { formValues, useApiForm } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import * as z from "@/lib/zod";
import {
  ADMIN_KEYS,
  SETTINGS_MANAGE,
  ifMatch,
  orderedCategories,
  retentionRules,
  sameRetention,
  shortenedCategories,
  useRetention,
  type RetentionCategory,
  type RetentionSettings,
} from "./data";
import { retentionSchema } from "./schemas";

type Outcome = "saved" | "unchanged" | "defaults" | null;

function CategoryName({ category }: { category: RetentionCategory }) {
  const t = useTranslations("admin.retention.categories");
  return <>{translateOr(t, `${category.key}.name`, "other.name")}</>;
}

function CategoryAbout({ category }: { category: RetentionCategory }) {
  const t = useTranslations("admin.retention.categories");
  return <>{translateOr(t, `${category.key}.about`, "other.about")}</>;
}

/** A category SchoolOS fixes (law, security or a feature): shown, never editable here. */
function FixedRow({ category }: { category: RetentionCategory }) {
  const t = useTranslations("admin.retention");
  return (
    <li className="grid gap-2 py-4 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-start sm:gap-6">
      <div className="min-w-0 space-y-1">
        <p className="font-semibold text-ink">
          <CategoryName category={category} />
        </p>
        <p className="text-sm text-ink-muted">
          <CategoryAbout category={category} />
        </p>
        {!category.enforced ? <p className="text-sm text-ink-muted">{t("notEnforced")}</p> : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-ink">{t("days", { count: category.days })}</span>
        <Pill variant="tag">{t("fixed")}</Pill>
      </div>
    </li>
  );
}

function RetentionForm({
  settings,
  onReload,
  onDiscard,
  outcome,
  setOutcome,
}: {
  settings: RetentionSettings;
  onReload: () => Promise<void>;
  onDiscard: () => void;
  outcome: Outcome;
  setOutcome: (outcome: Outcome) => void;
}) {
  const t = useTranslations("admin.retention");
  const tc = useTranslations("common");
  const ts = useTranslations("schoolSettings");
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const fieldId = useId();
  const [attempt, setAttempt] = useState(0);
  const { ref: formRef, dirty, onChange: onFormChange } = useFormDirty();
  const [reloading, setReloading] = useState(false);
  const [resetError, setResetError] = useState<unknown>(undefined);
  const [resetting, setResetting] = useState(false);
  /** The values waiting for "Shorten and delete older data" (XP-03), or null. */
  const [shortening, setShortening] = useState<Record<string, number> | null>(null);
  const [confirmError, setConfirmError] = useState<unknown>(undefined);
  const categories = useMemo(() => orderedCategories(settings.categories), [settings.categories]);
  const editable = categories.filter((c) => c.configurable);
  const fixed = categories.filter((c) => !c.configurable);
  const schema = useMemo(() => retentionSchema(categories), [categories]);

  const form = useApiForm({
    schema,
    invalidate: [ADMIN_KEYS.retention],
    onInvalid: () => setAttempt((value) => value + 1),
    submit: async (data): Promise<RetentionSettings | null> => {
      setOutcome(null);
      const values = data as Record<string, number>;
      if (sameRetention(categories, values)) return null;
      return unwrap(
        api.PUT("/api/v1/admin/retention", {
          headers: { "If-Match": ifMatch(settings.version) },
          body: { rules: retentionRules(categories, values) },
        }),
      );
    },
    onSuccess: (result) => setOutcome(result === null ? "unchanged" : "saved"),
  });

  async function restoreDefaults() {
    setOutcome(null);
    setResetError(undefined);
    setResetting(true);
    try {
      await unwrap(
        api.PUT("/api/v1/admin/retention", {
          headers: { "If-Match": ifMatch(settings.version) },
          body: { rules: {} },
        }),
      );
      await queryClient.invalidateQueries({ queryKey: ADMIN_KEYS.retention });
      setOutcome("defaults");
    } catch (failure) {
      setResetError(failure);
    } finally {
      setResetting(false);
    }
  }

  /**
   * A shorter period deletes data at the next daily clean-up, so it is confirmed in a dialog
   * first (XP-03); a save that only keeps data longer goes straight through.
   */
  function onSubmit(event: FormEvent<HTMLFormElement>) {
    const parsed = schema.safeParse(formValues(event.currentTarget));
    if (parsed.success && !form.pending) {
      const values = parsed.data as Record<string, number>;
      if (shortenedCategories(categories, values).length > 0) {
        event.preventDefault();
        setOutcome(null);
        setConfirmError(undefined);
        setShortening(values);
        return;
      }
    }
    form.onSubmit(event);
  }

  const stale = [form.error, resetError, confirmError].some(
    (failure) => failure instanceof ApiError && failure.status === 412,
  );
  const allDefault = categories.every((c) => c.is_default);
  const inputId = (key: string) => `${fieldId}-${key}`;
  const summary: SummaryError[] = editable.flatMap((category) => {
    const message = form.errors[category.key];
    return message ? [{ fieldId: inputId(category.key), message }] : [];
  });

  const shorter = shortening ? shortenedCategories(categories, shortening) : [];

  return (
    <>
      <form
        ref={formRef}
        noValidate
        onSubmit={onSubmit}
        onChange={onFormChange}
        className="space-y-5"
      >
        <ErrorSummary errors={summary} attempt={attempt} />
        <Card title={t("editableTitle")} description={t("editableDescription")}>
          <ul className="grid items-end gap-x-8 gap-y-6 md:grid-cols-2">
            {editable.map((category) => (
              <li key={category.key} className="space-y-2">
                {/* The label is the category (unique per field); the hint says what and how long. */}
                <TextField
                  id={inputId(category.key)}
                  name={category.key}
                  label={<CategoryName category={category} />}
                  hint={
                    <>
                      <CategoryAbout category={category} />{" "}
                      {t("range", {
                        min: category.min_days,
                        max: category.max_days,
                        default: category.default_days,
                      })}
                    </>
                  }
                  error={form.errors[category.key]}
                  defaultValue={String(category.days)}
                  inputMode="numeric"
                  maxLength={4}
                  className="[&_input]:max-w-28 [&_input]:text-end"
                  required
                />
                {!category.is_default ? <Pill variant="tag">{t("changed")}</Pill> : null}
              </li>
            ))}
          </ul>
        </Card>

        <Card title={t("fixedTitle")} description={t("fixedDescription")}>
          <ul className="divide-y divide-border">
            {fixed.map((category) => (
              <FixedRow key={category.key} category={category} />
            ))}
          </ul>
          <p className="mt-2 text-sm text-ink-muted">{t("recordsNote")}</p>
        </Card>

        <div className="space-y-3 print:hidden">
          <div className="space-y-1 text-sm text-ink-muted">
            <p>{t("saveBody")}</p>
            <p>{tc("stepUpNote")}</p>
            {settings.updated_at ? (
              <p>
                {t("lastChanged", {
                  when: formatDateTime(settings.updated_at) ?? "",
                  who: settings.updated_by?.display_name ?? t("formerStaff"),
                })}
              </p>
            ) : null}
          </div>
          {stale || !allDefault ? (
            <div className="flex flex-wrap items-center gap-2">
              {stale ? (
                <Button
                  variant="secondary"
                  disabled={reloading}
                  onClick={() => {
                    setReloading(true);
                    void onReload().finally(() => setReloading(false));
                  }}
                >
                  {t("reload")}
                </Button>
              ) : null}
              {!allDefault ? (
                <Button
                  variant="secondary"
                  disabled={resetting || form.pending}
                  aria-disabled={resetting || form.pending || undefined}
                  onClick={() => void restoreDefaults()}
                >
                  {resetting ? tc("working") : t("restoreDefaults")}
                </Button>
              ) : null}
            </div>
          ) : null}
          <ApiErrorAlert error={form.error ?? resetError} namespace="admin" />
          {outcome ? (
            <Alert tone={outcome === "unchanged" ? "info" : "success"} live focusOnMount>
              {t(`outcome.${outcome}`)}
            </Alert>
          ) : null}
        </div>
        <SaveBar dirty={dirty}>
          <Button variant="secondary" disabled={!dirty || form.pending} onClick={onDiscard}>
            {ts("discard")}
          </Button>
          <Button type="submit" disabled={form.pending} aria-disabled={form.pending || undefined}>
            {form.pending ? tc("working") : t("save")}
          </Button>
        </SaveBar>
      </form>
      {/* Outside the form: the dialog has its own form, and forms must not nest. */}
      <ActionDialog
        open={shortening !== null}
        onOpenChange={(open) => {
          if (!open) setShortening(null);
        }}
        title={t("shortenTitle")}
        description={t("shortenBody")}
        confirmLabel={t("shortenConfirm")}
        confirmVariant="danger"
        stepUp
        consequence={t("shortenConsequence")}
        schema={z.object({})}
        invalidate={[ADMIN_KEYS.retention]}
        errorNamespace="admin"
        submit={async () => {
          setConfirmError(undefined);
          try {
            return await unwrap(
              api.PUT("/api/v1/admin/retention", {
                headers: { "If-Match": ifMatch(settings.version) },
                body: { rules: retentionRules(categories, shortening ?? {}) },
              }),
            );
          } catch (failure) {
            setConfirmError(failure);
            throw failure;
          }
        }}
        onSuccess={() => setOutcome("saved")}
      >
        {() => (
          <ul className="list-disc space-y-1 ps-5">
            {shorter.map(({ category, from, to }) => (
              <li key={category.key}>
                <CategoryName category={category} />: {t("shortenRow", { from, to })}
              </li>
            ))}
          </ul>
        )}
      </ActionDialog>
    </>
  );
}

/** Remounts the form after a save or "load the latest", so the fields show saved values. */
function RetentionEditor({ settings }: { settings: RetentionSettings }) {
  const [generation, setGeneration] = useState(0);
  const [outcome, setOutcome] = useState<Outcome>(null);
  const queryClient = useQueryClient();
  const reload = async () => {
    setOutcome(null);
    await queryClient.invalidateQueries({ queryKey: ADMIN_KEYS.retention });
    setGeneration((value) => value + 1);
  };
  return (
    <RetentionForm
      key={`${settings.version}:${generation}`}
      settings={settings}
      onReload={reload}
      onDiscard={() => {
        setOutcome(null);
        setGeneration((value) => value + 1);
      }}
      outcome={outcome}
      setOutcome={setOutcome}
    />
  );
}

/**
 * Retention settings (US-1201, FR-ADM-002): how long the school keeps each kind of working
 * data, within the bounds SchoolOS allows; fixed categories (audit log, the full export) are
 * shown with their period. Holders of `tenant.settings.manage` (owner, principal) change them
 * with a fresh MFA sign-in; the change is recorded in the audit log.
 */
export function RetentionScreen() {
  const t = useTranslations("admin.retention");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(SETTINGS_MANAGE);
  const retention = useRetention(allowed);

  let body: ReactNode;
  if (!meLoaded) body = <LoadingState label={tc("loading")} />;
  else if (!allowed) {
    body = (
      <Alert tone="info" title={t("notAllowedTitle")}>
        {t("notAllowedBody")}
      </Alert>
    );
  } else if (retention.status === "loading") body = <LoadingState label={tc("loading")} />;
  else if (retention.status === "unavailable") {
    body = (
      <Alert tone="info" title={tc("notAvailableYetTitle")}>
        {tc("notAvailableYetBody")}
      </Alert>
    );
  } else if (retention.status === "error") {
    body = (
      <Alert tone="danger" title={tc("loadErrorTitle")}>
        {retention.reason ? te(`load.${retention.reason}`) : tc("loadErrorBody")}
      </Alert>
    );
  } else {
    body = <RetentionEditor settings={retention.data} />;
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
