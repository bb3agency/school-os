"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { EmptyState } from "@/components/ui/EmptyState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SecretOnce } from "@/components/ui/SecretOnce";
import { SegmentedControl } from "@/components/ui/SegmentedControl";
import { SelectField } from "@/components/ui/Select";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { Toggle } from "@/components/ui/Toggle";
import { CursorPagination } from "@/features/students/paging";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiMutation, useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate, formatInr } from "@/lib/format";
import {
  AUTOPAY_KEYS,
  AUTOPAY_READERS,
  CANCEL_REASONS,
  MANDATE_PAGE_SIZE,
  officeActions,
  STATUS_PILL,
  useAccountAutopay,
  useAutopayMandates,
  useAutopaySettings,
  type AutopayMandate,
  type AutopaySettings,
  type MandateStatus,
} from "./autopay";
import { COLLECT, ifMatch, MANAGE } from "./data";
import { FeesGate, NoAccess } from "./parts";

const FILTERS = ["all", "active", "paused", "created", "cancelled"] as const;
type Filter = (typeof FILTERS)[number];

/** The school switch and the per-plan switches (FR-FEE-180, FR-FEE-181; `fee.manage`). */
function SwitchesCard({ settings }: { settings: AutopaySettings }) {
  const t = useTranslations("fees.autopay");
  const locale = useLocale() as Locale;
  const can = useStaffCan();
  const api = useBffClient("staff");
  const manage = can(MANAGE);
  // Settings > Online payments opens for these; the counter reads autopay but not that page.
  const canPayments = can(["payments.configure", "finance.read"]);
  const school = useApiMutation(
    (enabled: boolean) =>
      unwrap(
        api.PUT("/api/v1/fees/autopay/settings", {
          body: { enabled },
          headers: settings.version ? { "If-Match": ifMatch(settings.version) } : {},
        }),
      ),
    { invalidate: [AUTOPAY_KEYS.all] },
  );
  const plan = useApiMutation(
    ({ planId, enabled }: { planId: string; enabled: boolean }) =>
      unwrap(
        api.PUT("/api/v1/fees/plans/{plan_id}/autopay", {
          params: { path: { plan_id: planId } },
          body: { enabled },
        }),
      ),
    { invalidate: [AUTOPAY_KEYS.all] },
  );
  const limit = formatInr(settings.limit, locale) ?? "";
  return (
    <Card title={t("switchesTitle")} description={t("switchesBody", { limit })}>
      <div className="space-y-4">
        {!settings.payments_connected ? (
          <Alert tone="warning" title={t("notConnectedTitle")}>
            {t("notConnectedBody")}{" "}
            {canPayments ? (
              <Link
                href="/settings/payments"
                className="font-semibold underline underline-offset-4"
              >
                {t("notConnectedLink")}
              </Link>
            ) : (
              t("notConnectedOwner")
            )}
          </Alert>
        ) : null}
        <Toggle
          label={t("schoolSwitch")}
          description={t("schoolSwitchHint", {
            hours: settings.min_notice_hours,
            days: settings.notify_days_before_due,
            attempts: settings.max_attempts,
          })}
          labelFirst
          checked={settings.enabled}
          disabled={
            !manage || school.isPending || (!settings.enabled && !settings.payments_connected)
          }
          onCheckedChange={(next) => school.mutate(next)}
        />
        <ApiErrorAlert error={school.error ?? undefined} namespace="fees" />
        <fieldset className="space-y-3 border-t border-border pt-4">
          <legend className="text-sm font-semibold text-ink">{t("plansTitle")}</legend>
          {settings.plans.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("noPlans")}</p>
          ) : (
            settings.plans.map((p) => (
              <Toggle
                key={p.plan_id}
                label={p.name}
                description={
                  p.monthly
                    ? t("planHint", {
                        count: p.instalments,
                        largest: formatInr(p.largest_instalment, locale) ?? "",
                      })
                    : t("planNotMonthly")
                }
                labelFirst
                checked={p.enabled}
                disabled={!manage || plan.isPending || (!p.enabled && !p.monthly)}
                onCheckedChange={(enabled) => plan.mutate({ planId: p.plan_id, enabled })}
              />
            ))
          )}
          <ApiErrorAlert error={plan.error ?? undefined} namespace="fees" />
        </fieldset>
      </div>
    </Card>
  );
}

function MandateActions({ mandate }: { mandate: AutopayMandate }) {
  const t = useTranslations("fees.autopay");
  const api = useBffClient("staff");
  const actions = officeActions(mandate);
  const name = mandate.student_name ?? mandate.mandate_code;
  const headers = { "If-Match": ifMatch(mandate.version) };
  const path = { mandate_id: mandate.id };
  return (
    <div className="flex flex-wrap gap-2">
      {actions.pause ? (
        <ActionDialog
          triggerLabel={t("pause")}
          triggerSize="sm"
          triggerVariant="secondary"
          triggerDescription={t("rowLabel", { name })}
          title={t("pauseTitle", { name })}
          description={t("pauseBody")}
          consequence={t("pauseConsequence")}
          confirmLabel={t("pause")}
          schema={(z) => z.object({})}
          invalidate={[AUTOPAY_KEYS.all]}
          errorNamespace="fees"
          submit={() =>
            unwrap(
              api.POST("/api/v1/fees/autopay/mandates/{mandate_id}/pause", {
                params: { path },
                headers,
              }),
            )
          }
        />
      ) : null}
      {actions.resume ? (
        <ActionDialog
          triggerLabel={t("resume")}
          triggerSize="sm"
          triggerVariant="secondary"
          triggerDescription={t("rowLabel", { name })}
          title={t("resumeTitle", { name })}
          description={t("resumeBody")}
          confirmLabel={t("resume")}
          schema={(z) => z.object({})}
          invalidate={[AUTOPAY_KEYS.all]}
          errorNamespace="fees"
          submit={() =>
            unwrap(
              api.POST("/api/v1/fees/autopay/mandates/{mandate_id}/resume", {
                params: { path },
                headers,
              }),
            )
          }
        />
      ) : null}
      {actions.cancel ? (
        <ActionDialog
          triggerLabel={t("cancel")}
          triggerSize="sm"
          triggerVariant="ghost"
          triggerDescription={t("rowLabel", { name })}
          title={t("cancelTitle", { name })}
          description={t("cancelBody")}
          consequence={t("cancelConsequence")}
          confirmLabel={t("cancelConfirm")}
          confirmVariant="danger"
          schema={(z) => z.object({ reason: z.enum(CANCEL_REASONS as [string, ...string[]]) })}
          invalidate={[AUTOPAY_KEYS.all]}
          errorNamespace="fees"
          submit={(input) =>
            unwrap(
              api.POST("/api/v1/fees/autopay/mandates/{mandate_id}/cancel", {
                params: { path },
                headers,
                body: { reason: input.reason as (typeof CANCEL_REASONS)[number] },
              }),
            )
          }
        >
          {(errors) => (
            <SelectField
              name="reason"
              label={t("cancelReason")}
              defaultValue="parent_request"
              error={errors.reason}
              options={CANCEL_REASONS.map((r) => ({ value: r, label: t(`reasons.${r}`) }))}
            />
          )}
        </ActionDialog>
      ) : null}
    </div>
  );
}

function NextDebit({ mandate }: { mandate: AutopayMandate }) {
  const t = useTranslations("fees.autopay");
  const locale = useLocale() as Locale;
  const next = mandate.next_debit;
  if (!next) return <span className="text-ink-muted">{t("noNextDebit")}</span>;
  return (
    <>
      <span className="num">{formatInr(next.amount, locale)}</span>
      <span className="block text-sm text-ink-muted">
        {t(`next.${next.status}`, { date: formatDate(next.on) ?? "" })}
      </span>
    </>
  );
}

function MandateTable({ items, manage }: { items: readonly AutopayMandate[]; manage: boolean }) {
  const t = useTranslations("fees.autopay");
  const columns: ColumnV2<AutopayMandate>[] = [
    {
      key: "student",
      header: t("student"),
      cell: (m) => (
        <>
          <Link href={`/fees/accounts/${m.account_id}`}>
            {m.student_name ?? t("unknownStudent")}
          </Link>
          <span className="block text-sm text-ink-muted">
            {[m.class_section, m.admission_no, m.mandate_code].filter(Boolean).join(" · ")}
          </span>
        </>
      ),
    },
    {
      key: "status",
      header: t("status"),
      cell: (m) => (
        <>
          <Pill variant={STATUS_PILL[m.status]}>{t(`statuses.${m.status}`)}</Pill>
          <span className="block text-sm text-ink-muted">
            {m.status === "paused" && m.pause_source
              ? t(`pausedBy.${m.pause_source}`)
              : m.status === "cancelled" && m.cancel_source
                ? t(`cancelledBy.${m.cancel_source}`, {
                    date: formatDate(m.cancelled_at) ?? "",
                  })
                : m.activated_at
                  ? t("activeSince", { date: formatDate(m.activated_at) ?? "" })
                  : null}
          </span>
        </>
      ),
    },
    { key: "next", header: t("nextDebit"), cell: (m) => <NextDebit mandate={m} /> },
    {
      key: "failures",
      header: t("failures"),
      numeric: true,
      cell: (m) => (
        <>
          <span className="num">{m.failed_debits}</span>
          {m.last_failure_code ? (
            <span className="block text-sm text-ink-muted">{t("lastFailed")}</span>
          ) : null}
        </>
      ),
    },
    ...(manage
      ? [
          {
            key: "actions",
            header: <span className="sr-only">{t("actions")}</span>,
            name: t("actions"),
            hideable: false,
            cell: (m: AutopayMandate) => <MandateActions mandate={m} />,
          },
        ]
      : []),
  ];
  // The scroll region keeps its name ("Autopay mandates"); the caption is read with the table.
  return (
    <DataTableV2
      id="fees-autopay"
      caption={t("tableLabel")}
      captionHidden
      columns={columns}
      state={{ status: "ready", data: items }}
      rowKey={(m) => m.id}
      emptyTitle={t("empty")}
      stacked
    />
  );
}

function Mandates() {
  const t = useTranslations("fees.autopay");
  const can = useStaffCan();
  const [filter, setFilter] = useState<Filter>("all");
  // FR-DDA-353: every mandate can be reached, not only the first page of them.
  const { rows: mandates, pager } = useAutopayMandates(filter);
  return (
    <Card title={t("mandatesTitle")} description={t("mandatesBody")}>
      <div className="space-y-4">
        <SegmentedControl
          legend={t("filter")}
          options={FILTERS.map((f) => ({ value: f, label: t(`filters.${f}`) }))}
          value={filter}
          onValueChange={(value) => setFilter(value as Filter)}
        />
        <FeesGate data={mandates}>
          {(items) =>
            items.length === 0 ? (
              <EmptyState icon="calendar" title={t("empty")} body={t("emptyBody")} />
            ) : (
              <MandateTable items={items} manage={can(MANAGE)} />
            )
          }
        </FeesGate>
        <CursorPagination {...pager} label={t("pagesLabel")} pageSize={MANDATE_PAGE_SIZE} />
      </div>
    </Card>
  );
}

/**
 * `/fees/autopay` (ADR-0064; FR-FEE-180, FR-FEE-181, FR-FEE-193): the school's Autopay switch
 * and per-plan switches, then every mandate with its status, next debit and failures; the
 * office pauses, resumes or cancels one (audited). Readers: `fee.collect`, `fee.manage`,
 * `finance.read`; changes: `fee.manage`.
 */
export function AutopayScreen() {
  const t = useTranslations("fees.autopay");
  const tn = useTranslations("school.nav");
  const can = useStaffCan();
  const me = useStaffMe();
  const allowed = can(AUTOPAY_READERS);
  const settings = useAutopaySettings(me !== undefined && allowed);
  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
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
      <Alert tone="info" title={t("moneyTitle")}>
        {t("moneyBody")}
      </Alert>
      <FeesGate data={settings}>
        {(s) => (
          <div className="space-y-5">
            <SwitchesCard settings={s} />
            <Mandates />
          </div>
        )}
      </FeesGate>
    </div>
  );
}

// --- the fee account's Autopay tab (FR-FEE-182) ---------------------------------------------------

type Guardian = { id: string; full_name: string | null; relationship?: string | null };

function InviteDialog({ accountId, studentId }: { accountId: string; studentId: string }) {
  const t = useTranslations("fees.autopay");
  const api = useBffClient("staff");
  const guardians = useQuery({
    queryKey: ["staff", "students", studentId, "guardians"],
    queryFn: () =>
      unwrap(
        api.GET("/api/v1/students/{student_id}/guardians", {
          params: { path: { student_id: studentId } },
        }),
      ),
    retry: false,
  });
  const options = ((guardians.data ?? []) as Guardian[]).map((g) => ({
    value: g.id,
    label: [g.full_name, g.relationship].filter(Boolean).join(" · ") || t("guardian"),
  }));
  return (
    <ActionDialog
      triggerLabel={t("invite")}
      title={t("inviteTitle")}
      description={t("inviteBody")}
      confirmLabel={t("inviteConfirm")}
      confirmDisabled={options.length === 0}
      schema={(z) => z.object({ guardian_id: z.string().uuid() })}
      invalidate={[AUTOPAY_KEYS.all]}
      errorNamespace="fees"
      submit={(input) =>
        unwrap(
          api.POST("/api/v1/fees/accounts/{account_id}/autopay/invite", {
            params: { path: { account_id: accountId } },
            body: { guardian_id: input.guardian_id },
          }),
        )
      }
      renderResult={(result, close) => (
        <SecretOnce
          label={t("inviteLink", { date: formatDate(result.expires_at) ?? "" })}
          secret={result.url}
          onDone={close}
          doneLabel={t("inviteDone")}
        />
      )}
    >
      {(errors) =>
        options.length === 0 ? (
          <p className="text-sm text-ink-muted">{t("noGuardian")}</p>
        ) : (
          <SelectField
            name="guardian_id"
            label={t("guardian")}
            hint={t("guardianHint")}
            error={errors.guardian_id}
            options={options}
          />
        )
      }
    </ActionDialog>
  );
}

/** The Autopay tab of a fee account: the newest mandate and "Make Autopay link". */
export function AccountAutopayPanel({
  accountId,
  studentId,
}: {
  accountId: string;
  studentId: string;
}) {
  const t = useTranslations("fees.autopay");
  const can = useStaffCan();
  const box = useAccountAutopay(accountId);
  return (
    <FeesGate data={box}>
      {(b) => {
        const m = b.mandate;
        const live = m
          ? (["created", "active", "paused"] as MandateStatus[]).includes(m.status)
          : false;
        return (
          <div className="space-y-4">
            {m ? (
              <MandateTable items={[m]} manage={can(MANAGE)} />
            ) : (
              <EmptyState icon="calendar" title={t("noMandate")} body={t("noMandateBody")} />
            )}
            {!b.available ? (
              <p className="text-sm text-ink-muted">{t("unavailable")}</p>
            ) : can(COLLECT) && !(live && m?.status !== "created") ? (
              <InviteDialog accountId={accountId} studentId={studentId} />
            ) : null}
          </div>
        );
      }}
    </FeesGate>
  );
}
