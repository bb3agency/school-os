"use client";

import { useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { useApiQuery, useBffClient } from "@/lib/bff/query";
import { Link } from "@/i18n/navigation";
import { formatDateTime } from "@/lib/format";
import { NowField } from "@/features/breaches/NowField";
import { useCan, useOperatorAccess, usePagedList } from "../data";
import { OperatorAccessError } from "../OperatorAccessError";
import { ShowMore } from "../ShowMore";
import {
  CERT_IN_CONTACT,
  CHECK_RESULTS,
  DRILLS_MANAGE,
  DRILLS_READ,
  DRILL_KEYS,
  ENVIRONMENTS,
  RESTORE_CHECKS,
  RESULTS,
  designateCertInContact,
  fetchCertInContact,
  fetchRestoreDrills,
  recordRestoreDrill,
  type RestoreDrill,
} from "./data";
import { contactDialogSchema, restoreDrillSchema } from "./schemas";

const INCIDENTS_READ = "platform.incidents.read";

/**
 * Drills (F11-E; FR-PLT-097..105; docs/runbooks/drills.md): SchoolOS's CERT-In point of contact
 * (name and role only; platform owners designate) and the restore drills operators record, with
 * the RPO and RTO SchoolOS works out against the targets. Incident drills live on the incidents
 * screen (an incident opened as a drill).
 */
export function DrillsScreen() {
  const t = useTranslations("platform.drills");
  const tn = useTranslations("platform.nav");
  const can = useCan();
  // Sections ask the API only once the role is known (useCan is optimistic while loading).
  const access = useOperatorAccess();
  const me = access.me;
  const has = (permission: string) => Boolean(me?.permissions.includes(permission));
  if (!can(DRILLS_READ) && !can(INCIDENTS_READ)) {
    return (
      <div className="space-y-6">
        <PageHeader title={t("title")} />
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
      />
      <OperatorAccessError access={access} />
      {has(INCIDENTS_READ) ? <ContactCard designate={has(CERT_IN_CONTACT)} /> : null}
      {has(DRILLS_READ) ? <RestoreDrills manage={has(DRILLS_MANAGE)} /> : null}
    </div>
  );
}

function ContactCard({ designate }: { designate: boolean }) {
  const t = useTranslations("platform.drills");
  const api = useBffClient("operator");
  const state = useApiQuery(DRILL_KEYS.contact, () => fetchCertInContact(api));
  const current = state.status === "ready" ? state.data.current : null;
  return (
    <Card
      title={t("contactTitle")}
      description={t("contactDescription")}
      actions={
        designate ? (
          <ActionDialog
            triggerLabel={current ? t("contactReplace") : t("contactDesignate")}
            triggerVariant={current ? "secondary" : "primary"}
            title={t("contactDialogTitle")}
            description={t("contactDialogBody")}
            confirmLabel={t("contactDesignate")}
            stepUp
            schema={contactDialogSchema}
            invalidate={[DRILL_KEYS.contact]}
            errorNamespace="platform.drills"
            submit={(data) => designateCertInContact(api, data)}
          >
            {(errors) => (
              <>
                <input
                  type="hidden"
                  name="version"
                  defaultValue={state.status === "ready" ? state.data.version : ""}
                />
                <TextField
                  name="name"
                  label={t("contactName")}
                  error={errors.name}
                  maxLength={120}
                  defaultValue={current?.name ?? ""}
                />
                <TextField
                  name="role_title"
                  label={t("contactRole")}
                  hint={t("contactRoleHint")}
                  error={errors.role_title}
                  maxLength={80}
                  defaultValue={current?.role_title ?? ""}
                />
              </>
            )}
          </ActionDialog>
        ) : undefined
      }
    >
      {state.status === "ready" ? (
        current ? (
          <p className="text-sm">
            {t("contactCurrent", {
              name: current.name,
              role: current.role_title,
              when: formatDateTime(current.designated_at) ?? "",
            })}
          </p>
        ) : (
          <Alert tone="warning" title={t("contactNoneTitle")}>
            {t("contactNoneBody")}
          </Alert>
        )
      ) : state.status === "loading" ? (
        <p className="text-sm text-muted">{t("loading")}</p>
      ) : (
        <Alert tone="danger" title={t("loadErrorTitle")}>
          {t("loadErrorBody")}
        </Alert>
      )}
    </Card>
  );
}

function MetPill({ met, minutes, target }: { met: boolean; minutes: number; target: number }) {
  const t = useTranslations("platform.drills");
  return (
    <Pill variant={met ? "done" : "negative"} size="sm">
      <span className="num">{t("minutesOf", { minutes, target })}</span>
    </Pill>
  );
}

function RestoreDrills({ manage }: { manage: boolean }) {
  const t = useTranslations("platform.drills");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  // FR-PLT-114: cursor-paged like the other operator lists (R-14).
  const list = usePagedList(DRILL_KEYS.restoreList, (cursor) => fetchRestoreDrills(api, cursor));
  const columns: ColumnV2<RestoreDrill>[] = [
    {
      key: "when",
      stack: "title",
      header: t("colRestoreStarted"),
      // FR-PLT-113: each drill opens its own page.
      cell: (row) => (
        <Link
          href={`/platform/drills/restore/${row.id}`}
          className="num font-semibold whitespace-nowrap text-primary underline-offset-4 after:absolute after:inset-0 hover:underline"
          aria-label={t("openDrill", { when: formatDateTime(row.restore_started_at) ?? "" })}
        >
          {formatDateTime(row.restore_started_at)}
        </Link>
      ),
    },
    {
      key: "environment",
      header: t("colEnvironment"),
      cell: (row) =>
        row.host_label
          ? t("environmentWithHost", {
              environment: t(`environments.${row.environment}`),
              host: row.host_label,
            })
          : t(`environments.${row.environment}`),
    },
    {
      key: "rpo",
      header: t("colRpo"),
      cell: (row) => (
        <MetPill met={row.rpo_met} minutes={row.rpo_minutes} target={row.rpo_target_minutes} />
      ),
    },
    {
      key: "rto",
      header: t("colRto"),
      cell: (row) => (
        <MetPill met={row.rto_met} minutes={row.rto_minutes} target={row.rto_target_minutes} />
      ),
    },
    {
      key: "checks",
      header: t("colChecks"),
      cell: (row) =>
        t("checksSummary", {
          pass: Object.values(row.checks).filter((v) => v === "pass").length,
          fail: Object.values(row.checks).filter((v) => v === "fail").length,
          skipped: Object.values(row.checks).filter((v) => v === "skipped").length,
        }),
    },
    {
      key: "result",
      header: t("colResult"),
      cell: (row) => (
        <Pill variant={row.result === "passed" ? "done" : "negative"} size="sm">
          {t(`results.${row.result}`)}
        </Pill>
      ),
    },
  ];
  return (
    <section aria-labelledby="restore-drills" className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 id="restore-drills" className="text-lg font-semibold">
            {t("restoreTitle")}
          </h2>
          <p className="max-w-prose text-sm text-muted">{t("restoreDescription")}</p>
        </div>
        {manage ? (
          <ActionDialog
            triggerLabel={t("record")}
            triggerVariant="primary"
            title={t("recordTitle")}
            description={t("recordBody")}
            confirmLabel={t("record")}
            consequence={t("recordConsequence")}
            stepUp
            schema={restoreDrillSchema}
            invalidate={[DRILL_KEYS.restore]}
            errorNamespace="platform.drills"
            submit={(data, idempotencyKey) => recordRestoreDrill(api, data, idempotencyKey)}
          >
            {(errors) => (
              <>
                <SelectField
                  name="environment"
                  label={t("environmentLabel")}
                  error={errors.environment}
                  defaultValue=""
                  placeholder={tc("chooseOne")}
                  options={ENVIRONMENTS.map((value) => ({
                    value,
                    label: t(`environments.${value}`),
                  }))}
                />
                <TextField
                  name="host_label"
                  label={t("hostLabel")}
                  hint={t("hostLabelHint")}
                  error={errors.host_label}
                  maxLength={63}
                  className="max-w-xs"
                />
                {(
                  [
                    "backup_point_at",
                    "failure_at",
                    "restore_started_at",
                    "restore_finished_at",
                  ] as const
                ).map((field) => (
                  <NowField
                    prefill={false}
                    key={field}
                    name={field}
                    label={t(`fields.${field}`)}
                    hint={t(`hints.${field}`)}
                    error={errors[field]}
                    className="max-w-xs"
                  />
                ))}
                <fieldset className="space-y-2">
                  <legend className="text-sm font-semibold text-ink">{t("checksLegend")}</legend>
                  {RESTORE_CHECKS.map((code) => (
                    <SelectField
                      key={code}
                      name={`check_${code}`}
                      label={t(`checks.${code}`)}
                      error={errors[`check_${code}`]}
                      defaultValue=""
                      placeholder={tc("chooseOne")}
                      options={CHECK_RESULTS.map((value) => ({
                        value,
                        label: t(`checkResults.${value}`),
                      }))}
                    />
                  ))}
                </fieldset>
                <SelectField
                  name="result"
                  label={t("resultLabel")}
                  error={errors.result}
                  defaultValue=""
                  placeholder={tc("chooseOne")}
                  options={RESULTS.map((value) => ({ value, label: t(`results.${value}`) }))}
                />
              </>
            )}
          </ActionDialog>
        ) : null}
      </div>
      <DataTableV2
        id="platform.restore-drills"
        stacked
        caption={t("restoreTitle")}
        captionHidden
        columns={columns}
        state={list.state}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <ShowMore list={list} />
    </section>
  );
}
