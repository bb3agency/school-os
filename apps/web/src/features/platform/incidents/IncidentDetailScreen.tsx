"use client";

import { useLocale, useTranslations } from "next-intl";
import { useState } from "react";
import * as z from "@/lib/zod";
import { NumberField } from "@/components/form/NumberField";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Value } from "@/components/ui/Value";
import { BREACH_CATEGORIES } from "@/features/breaches/types";
import type { Locale } from "@/i18n/routing";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDateTime } from "@/lib/format";
import { formList } from "@/lib/forms";
import { translateOr } from "@/lib/i18n-dynamic";
import { requiredInt } from "@/lib/validation";
import { NowField } from "@/features/breaches/NowField";
import { ifMatch, useCan, useOperatorMe, useSchoolDirectory } from "../data";
import { DrillReportCard } from "../drills/DrillReportCard";
import { CertInClock, IncidentStatusPill, useClockText, useMinuteTick } from "./IncidentsScreen";
import {
  INCIDENTS_MANAGE,
  INCIDENT_KEYS,
  INCIDENT_STATUSES,
  clockFor,
  confirmationOf,
  reopenOf,
  reopenTellPending,
  REOPEN_TOLD_CHANNELS,
  type IncidentDetail,
  type IncidentSchool,
  type ReopenToldBody,
} from "./data";
import { addSchoolSchema, reopenSchema, reopenToldSchema, reportedSchema } from "./schemas";

/**
 * One incident (docs/16, ADR-0050; FR-DPDP-030, FR-DPDP-031, SEC-029): the CERT-In clock, the
 * affected schools with their notice clocks, the two-person confirmation before any school is
 * told (a second, different operator confirms), recording schools told by phone or e-mail
 * (dedicated hosts have no pull), and the status. Categories and counts only. A closed incident
 * is read-only (D48): reopening it is asked for by one operator and confirmed by another.
 * Closing is refused while CERT-In or a school is still owed a notice (D49); the status dialog
 * says so before submit. A reopen reaches each shared-tier school on its next pull (D49); for a
 * dedicated-host school the operator records that it was told by phone or e-mail.
 */
export function IncidentDetailScreen({ incidentId }: { incidentId: string }) {
  const t = useTranslations("platform.incidents");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const can = useCan();
  const incident = useApiQuery(INCIDENT_KEYS.detail(incidentId), () =>
    unwrap(
      api.GET("/api/v1/platform/incidents/{incident_id}", {
        params: { path: { incident_id: incidentId } },
      }),
    ),
  );
  const crumbs = [
    { label: tn("dashboard"), href: "/platform" },
    { label: t("title"), href: "/platform/incidents" },
    { label: t("detailTitle") },
  ];
  if (incident.status === "loading") return <LoadingState label={tc("loading")} />;
  if (incident.status !== "ready") {
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("detailTitle")} />
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          {tc("loadErrorBody")}
        </Alert>
      </div>
    );
  }
  const data = incident.data;
  const closed = data.status === "closed";
  const manage = can(INCIDENTS_MANAGE) && !closed;

  return (
    <div className="space-y-6">
      <PageHeader
        breadcrumb={crumbs}
        title={t("detailHeading", { when: formatDateTime(data.opened_at) ?? "" })}
        badge={
          <span className="flex flex-wrap gap-2">
            <IncidentStatusPill status={data.status} />
            {data.is_drill ? (
              <Pill variant="tag" icon={null}>
                {t("drill")}
              </Pill>
            ) : null}
          </span>
        }
        description={data.summary}
        actions={manage ? <StatusDialog incident={data} /> : undefined}
      />
      {data.is_drill ? (
        <Alert tone="info" title={t("drillTitle")}>
          {t("drillBody")}
        </Alert>
      ) : null}
      {closed ? <ReopenCard incident={data} manage={can(INCIDENTS_MANAGE)} /> : null}
      <Card title={t("certInTitle")} description={t("certInDescription")}>
        <div className="flex flex-wrap items-center gap-3">
          <CertInClock incident={data} />
          {manage && data.cert_in_required && !data.cert_in_reported_at ? (
            <ReportedDialog incident={data} />
          ) : null}
        </div>
      </Card>
      <ConfirmationCard incident={data} manage={manage} />
      <Schools incident={data} manage={manage} />
      {data.is_drill ? (
        <DrillReportCard incidentId={data.id} manage={can(INCIDENTS_MANAGE)} />
      ) : null}
    </div>
  );
}

/** The incident's `version` for If-Match (AA-13). */
const openedVersion = requiredInt(1, 2_147_483_647);

/**
 * The incident's version when the dialog opened (dialog bodies mount on open): a background
 * reload must not move it, so a change saved by someone else meanwhile answers 412.
 */
function OpenedVersion({ version }: { version: number }) {
  const [opened] = useState(version);
  return <input type="hidden" name="version" value={opened} readOnly />;
}

function StatusDialog({ incident }: { incident: IncidentDetail }) {
  const t = useTranslations("platform.incidents");
  const api = useBffClient("operator");
  const blockers = incident.close_blocked_by;
  return (
    <ActionDialog
      triggerLabel={t("changeStatus")}
      triggerVariant="secondary"
      title={t("changeStatusTitle")}
      confirmLabel={t("changeStatus")}
      consequence={t("changeStatusConsequence")}
      stepUp
      schema={z.object({
        status: z.enum(INCIDENT_STATUSES, { error: "chooseOption" }),
        version: openedVersion,
      })}
      invalidate={[INCIDENT_KEYS.all]}
      errorNamespace="platform.incidents"
      submit={(data) =>
        unwrap(
          api.PATCH("/api/v1/platform/incidents/{incident_id}", {
            params: { path: { incident_id: incident.id } },
            headers: { "If-Match": ifMatch(data.version) },
            body: { status: data.status },
          }),
        )
      }
    >
      {(errors) => (
        <>
          <OpenedVersion version={incident.version} />
          {blockers.length > 0 ? (
            <Alert tone="warning" title={t("closeBlockedTitle")}>
              <ul className="list-disc space-y-1 ps-5">
                {blockers.map((code) => (
                  <li key={code}>{t(`closeBlocked.${code}`)}</li>
                ))}
              </ul>
            </Alert>
          ) : null}
          <SelectField
            name="status"
            label={t("colStatus")}
            error={errors.status}
            defaultValue={incident.status}
            options={INCIDENT_STATUSES.map((value) => ({ value, label: t(`status.${value}`) }))}
          />
        </>
      )}
    </ActionDialog>
  );
}

function ReportedDialog({ incident }: { incident: IncidentDetail }) {
  const t = useTranslations("platform.incidents");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  return (
    <ActionDialog
      triggerLabel={t("recordReport")}
      triggerVariant="primary"
      triggerSize="sm"
      title={t("recordReportTitle")}
      description={t("recordReportBody")}
      confirmLabel={t("recordReport")}
      stepUp
      schema={reportedSchema.extend({ version: openedVersion })}
      invalidate={[INCIDENT_KEYS.all]}
      errorNamespace="platform.incidents"
      submit={(data) =>
        unwrap(
          api.PATCH("/api/v1/platform/incidents/{incident_id}", {
            params: { path: { incident_id: incident.id } },
            headers: { "If-Match": ifMatch(data.version) },
            body: { cert_in_reported_at: data.cert_in_reported_at },
          }),
        )
      }
    >
      {(errors) => (
        <>
          <OpenedVersion version={incident.version} />
          <NowField
            name="cert_in_reported_at"
            label={t("reportedAt")}
            hint={tc("istHint")}
            error={errors.cert_in_reported_at}
            className="max-w-xs"
          />
        </>
      )}
    </ActionDialog>
  );
}

/** Two-person rule (SEC-029), spelled out: who confirmed, what is still needed, by when. */
function ConfirmationCard({ incident, manage }: { incident: IncidentDetail; manage: boolean }) {
  const t = useTranslations("platform.incidents");
  const api = useBffClient("operator");
  const me = useOperatorMe();
  const state = confirmationOf(incident, me?.operator_id);
  return (
    <Card title={t("confirmTitle")} description={t("confirmDescription")}>
      <div className="space-y-3 text-sm">
        {state.state === "confirmed" ? (
          <Pill variant="done" wrap>
            <span className="num">
              {t("confirmedAt", { when: formatDateTime(state.at) ?? "" })}
            </span>
          </Pill>
        ) : state.state === "waiting" ? (
          <>
            <Pill variant="review" wrap>
              <span className="num">
                {state.by ? t("waitingBy", { when: formatDateTime(state.by) ?? "" }) : t("waiting")}
              </span>
            </Pill>
            {state.mine ? <p className="text-ink-muted">{t("youConfirmed")}</p> : null}
          </>
        ) : (
          <>
            {state.state === "expired" ? (
              <p className="num">
                {t("confirmationExpired", { when: formatDateTime(state.by) ?? "" })}
              </p>
            ) : null}
            <p>{incident.schools_count === 0 ? t("addSchoolsFirst") : t("notConfirmed")}</p>
          </>
        )}
        {manage && state.state === "waiting" && state.mine ? (
          <ActionDialog
            triggerLabel={t("withdrawConfirmation")}
            triggerVariant="ghost"
            triggerSize="sm"
            title={t("withdrawConfirmationTitle")}
            confirmLabel={t("withdrawConfirmation")}
            consequence={t("withdrawConfirmationConsequence")}
            stepUp
            schema={z.object({})}
            invalidate={[INCIDENT_KEYS.all]}
            errorNamespace="platform.incidents"
            submit={() =>
              unwrap(
                api.POST("/api/v1/platform/incidents/{incident_id}/confirm:withdraw", {
                  params: { path: { incident_id: incident.id } },
                }),
              )
            }
          />
        ) : null}
        {manage &&
        state.state !== "confirmed" &&
        !(state.state === "waiting" && state.mine) &&
        incident.schools_count > 0 ? (
          <ActionDialog
            triggerLabel={state.state === "waiting" ? t("confirmSecond") : t("confirm")}
            triggerVariant="primary"
            triggerSize="sm"
            title={state.state === "waiting" ? t("confirmSecondTitle") : t("confirmTitle")}
            description={t("confirmBody", {
              count: incident.schools_count,
            })}
            note={t("twoPersonNote")}
            confirmLabel={state.state === "waiting" ? t("confirmSecond") : t("confirm")}
            consequence={
              state.state === "waiting" ? t("confirmSecondConsequence") : t("confirmConsequence")
            }
            stepUp
            schema={z.object({ version: openedVersion })}
            invalidate={[INCIDENT_KEYS.all]}
            errorNamespace="platform.incidents"
            submit={(data) =>
              unwrap(
                api.POST("/api/v1/platform/incidents/{incident_id}/confirm", {
                  params: { path: { incident_id: incident.id } },
                  // The schools on screen (FR-QA5-123): one added since answers 412.
                  headers: { "If-Match": ifMatch(data.version) },
                }),
              )
            }
          >
            {() => <OpenedVersion version={incident.version} />}
          </ActionDialog>
        ) : null}
      </div>
    </Card>
  );
}

/**
 * A closed incident is locked (D48). Reopening follows the two-person rule (SEC-029): one
 * operator asks with a reason (categories and counts only), a different operator confirms; the
 * person who asked sees no confirm button and may withdraw the request.
 */
function ReopenCard({ incident, manage }: { incident: IncidentDetail; manage: boolean }) {
  const t = useTranslations("platform.incidents");
  const api = useBffClient("operator");
  const me = useOperatorMe();
  const state = reopenOf(incident, me?.operator_id);
  const path = { params: { path: { incident_id: incident.id } } };
  return (
    <Card title={t("reopenTitle")} description={t("closedLocked")}>
      <div className="space-y-3 text-sm">
        {state.state === "waiting" ? (
          <>
            <Pill variant="review" wrap>
              <span className="num">
                {state.by
                  ? t("reopenWaitingBy", { when: formatDateTime(state.by) ?? "" })
                  : t("reopenWaiting")}
              </span>
            </Pill>
            {state.reason ? (
              <p className="break-words">{t("reopenReasonShown", { reason: state.reason })}</p>
            ) : null}
            {state.mine ? <p className="text-ink-muted">{t("youRequestedReopen")}</p> : null}
          </>
        ) : null}
        {state.state === "expired" ? (
          <p className="num">{t("reopenExpired", { when: formatDateTime(state.by) ?? "" })}</p>
        ) : null}
        {manage ? (
          <div className="flex flex-wrap gap-2">
            {state.state !== "waiting" ? (
              <ActionDialog
                triggerLabel={t("requestReopen")}
                triggerVariant="secondary"
                triggerSize="sm"
                title={t("requestReopenTitle")}
                description={t("requestReopenBody")}
                note={t("reopenTwoPersonNote")}
                confirmLabel={t("requestReopen")}
                consequence={t("requestReopenConsequence")}
                stepUp
                schema={reopenSchema}
                invalidate={[INCIDENT_KEYS.all]}
                errorNamespace="platform.incidents"
                submit={(data) =>
                  unwrap(
                    api.POST("/api/v1/platform/incidents/{incident_id}/reopen", {
                      ...path,
                      body: { reason: data.reason },
                    }),
                  )
                }
              >
                {(errors) => (
                  <TextAreaField
                    name="reason"
                    label={t("reopenReasonLabel")}
                    hint={t("reopenReasonHint")}
                    error={errors.reason}
                    maxLength={500}
                    rows={3}
                  />
                )}
              </ActionDialog>
            ) : null}
            {state.state === "waiting" && !state.mine ? (
              <ActionDialog
                triggerLabel={t("confirmReopen")}
                triggerVariant="primary"
                triggerSize="sm"
                title={t("confirmReopenTitle")}
                description={t("confirmReopenBody")}
                note={t("reopenTwoPersonNote")}
                confirmLabel={t("confirmReopen")}
                consequence={t("confirmReopenConsequence")}
                stepUp
                schema={z.object({})}
                invalidate={[INCIDENT_KEYS.all]}
                errorNamespace="platform.incidents"
                submit={() =>
                  unwrap(
                    api.POST("/api/v1/platform/incidents/{incident_id}/reopen:confirm", {
                      ...path,
                      // The request on screen (FR-QA5-168): one asked again meanwhile answers 409.
                      body: { requested_at: incident.reopen_requested_at ?? "" },
                    }),
                  )
                }
              />
            ) : null}
            {state.state === "waiting" ? (
              <ActionDialog
                triggerLabel={t("withdrawReopen")}
                triggerVariant="ghost"
                triggerSize="sm"
                title={t("withdrawReopenTitle")}
                confirmLabel={t("withdrawReopen")}
                consequence={t("withdrawReopenConsequence")}
                stepUp
                schema={z.object({})}
                invalidate={[INCIDENT_KEYS.all]}
                errorNamespace="platform.incidents"
                submit={() =>
                  unwrap(api.POST("/api/v1/platform/incidents/{incident_id}/reopen:withdraw", path))
                }
              />
            ) : null}
          </div>
        ) : null}
      </div>
    </Card>
  );
}

function Schools({ incident, manage }: { incident: IncidentDetail; manage: boolean }) {
  const t = useTranslations("platform.incidents");
  // Recording a phone-told reopen stays possible after the incident is closed again (D49).
  const canManage = useCan()(INCIDENTS_MANAGE);
  const tcat = useTranslations("breaches.categories");
  const locale = useLocale() as Locale;
  const clockText = useClockText();
  // The notice clocks below are worked out from the current time.
  useMinuteTick();
  const columns: ColumnV2<IncidentSchool>[] = [
    {
      key: "school",
      stack: "title",
      header: t("colSchool"),
      // The school's name and the notice time keep room when the table is wider than the
      // screen, instead of a few letters a line (FR-QA5-242).
      className: "min-w-40",
      cell: (row) => (
        <span className="flex min-w-40 flex-col gap-0.5">
          <span className="font-semibold break-anywhere">
            <Value>{row.school_name}</Value>
          </span>
          {row.tenant_code ? (
            <span className="font-mono text-xs text-ink-muted">{row.tenant_code}</span>
          ) : null}
        </span>
      ),
    },
    {
      key: "mode",
      header: t("colMode"),
      cell: (row) => (
        <Value>{row.mode ? translateOr(t, `modes.${row.mode}`, "modes.other") : null}</Value>
      ),
    },
    {
      key: "categories",
      header: t("colCategories"),
      cell: (row) => (
        <span className="block max-w-xs text-sm">
          {row.categories.map((code) => translateOr(tcat, code, "other")).join(", ")}
        </span>
      ),
    },
    {
      key: "people",
      header: t("colPeople"),
      numeric: true,
      cell: (row) => formatCount(row.approx_people, locale),
    },
    {
      key: "window",
      header: t("colWindow"),
      cell: (row) => (
        <span className="num inline-block min-w-36 text-sm">
          {row.window_from || row.window_to
            ? t("window", {
                from: formatDateTime(row.window_from) ?? "—",
                to: formatDateTime(row.window_to) ?? "—",
              })
            : t("windowUnknown")}
        </span>
      ),
    },
    {
      key: "notice",
      header: t("colNotice"),
      className: "min-w-36",
      cell: (row) => {
        if (row.school_notified_at) {
          return (
            <Pill variant="done" size="sm" wrap>
              <span className="num">
                {t("notifiedAt", { when: formatDateTime(row.school_notified_at) ?? "" })}
              </span>
            </Pill>
          );
        }
        const clock = row.notice_due_at ? clockFor(row.notice_due_at) : null;
        return clock ? (
          <Pill variant={clock.state === "overdue" ? "negative" : "review"} size="sm" wrap>
            <span className="num">{t("noticeClock", { clock: clockText(clock) })}</span>
          </Pill>
        ) : (
          <span className="text-sm text-ink-muted">{t("noticeAfterConfirm")}</span>
        );
      },
    },
    {
      key: "pulled",
      header: t("colPulled"),
      cell: (row) => (
        <span className="flex min-w-36 flex-col gap-0.5">
          <span className="num text-sm">
            <Value>{row.pulled_at ? formatDateTime(row.pulled_at) : null}</Value>
          </span>
          {incident.reopen_count > 0 ? (
            <span className="num text-xs text-ink-muted">
              {row.reopen_pulled >= incident.reopen_count
                ? t("reopenPulledAt", { when: formatDateTime(row.reopen_pulled_at) ?? "" })
                : t("reopenNotPulled")}
            </span>
          ) : null}
          {canManage && reopenTellPending(row, incident) ? (
            <ReopenToldDialog incident={incident} school={row} />
          ) : null}
        </span>
      ),
    },
  ];
  const confirmed = Boolean(incident.confirmed_at);
  const waiting = incident.schools.filter((row) => !row.school_notified_at);
  return (
    <section aria-labelledby="incident-schools" className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="incident-schools" className="text-lg font-semibold text-ink">
            {t("schoolsTitle")}
          </h2>
          <p className="num text-sm text-ink-muted">
            {t("notifiedOf", {
              notified: formatCount(incident.schools_notified, locale) ?? "0",
              total: formatCount(incident.schools_count, locale) ?? "0",
            })}
          </p>
        </div>
        {manage ? (
          <div className="flex flex-wrap gap-2">
            {!confirmed ? <AddSchoolDialog incident={incident} /> : null}
            {confirmed && waiting.length > 0 ? (
              <NotifiedDialog incident={incident} schools={waiting} />
            ) : null}
          </div>
        ) : null}
      </div>
      <DataTableV2
        id="platform.incident-schools"
        stacked
        caption={t("schoolsTitle")}
        captionHidden
        columns={columns}
        state={{ status: "ready", data: [...incident.schools] }}
        rowKey={(row) => row.tenant_id}
        emptyTitle={t("schoolsEmptyTitle")}
        emptyBody={t("schoolsEmptyBody")}
      />
    </section>
  );
}

function AddSchoolDialog({ incident }: { incident: IncidentDetail }) {
  const t = useTranslations("platform.incidents");
  const tcat = useTranslations("breaches.categories");
  const tc = useTranslations("common");
  const api = useBffClient("operator");
  const { schools } = useSchoolDirectory();
  const listed = new Set(incident.schools.map((row) => row.tenant_id));
  return (
    <ActionDialog
      triggerLabel={t("addSchool")}
      triggerVariant="secondary"
      title={t("addSchoolTitle")}
      description={t("addSchoolBody")}
      confirmLabel={t("addSchool")}
      consequence={incident.confirmed_by ? t("addSchoolClears") : undefined}
      schema={addSchoolSchema}
      extra={(form) => ({ categories: formList(form, "categories") })}
      invalidate={[INCIDENT_KEYS.all]}
      errorNamespace="platform.incidents"
      submit={(data) =>
        unwrap(
          api.POST("/api/v1/platform/incidents/{incident_id}/schools", {
            params: { path: { incident_id: incident.id } },
            body: data,
          }),
        )
      }
    >
      {(errors) => (
        <>
          <SelectField
            name="tenant_id"
            label={t("colSchool")}
            error={errors.tenant_id}
            defaultValue=""
            placeholder={tc("chooseOne")}
            options={schools
              .filter((school) => !listed.has(school.tenant_id))
              .map((school) => ({
                value: school.tenant_id,
                label: `${school.school_name} (${school.code})`,
              }))}
          />
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("colCategories")}</legend>
            {errors.categories ? (
              <p className="text-sm font-semibold text-danger">{errors.categories}</p>
            ) : null}
            <div className="grid gap-1 sm:grid-cols-2">
              {BREACH_CATEGORIES.map((category) => (
                <label
                  key={category}
                  className="flex min-h-10 items-start gap-2 py-1 text-sm pointer-coarse:min-h-11"
                >
                  <input
                    type="checkbox"
                    name="categories"
                    value={category}
                    aria-invalid={errors.categories ? true : undefined}
                    className="mt-0.5 size-4 shrink-0 accent-primary"
                  />
                  <span>{tcat(category)}</span>
                </label>
              ))}
            </div>
          </fieldset>
          <NumberField
            name="approx_people"
            label={t("approxPeople")}
            hint={t("approxPeopleHint")}
            error={errors.approx_people}
            className="max-w-xs"
          />
          <TextField
            name="window_from"
            type="datetime-local"
            label={t("windowFrom")}
            hint={tc("istHint")}
            error={errors.window_from}
            className="max-w-xs"
          />
          <TextField
            name="window_to"
            type="datetime-local"
            label={t("windowTo")}
            hint={tc("istHint")}
            error={errors.window_to}
            className="max-w-xs"
          />
        </>
      )}
    </ActionDialog>
  );
}

function NotifiedDialog({
  incident,
  schools,
}: {
  incident: IncidentDetail;
  schools: IncidentSchool[];
}) {
  const t = useTranslations("platform.incidents");
  const api = useBffClient("operator");
  return (
    <ActionDialog
      triggerLabel={t("recordNotified")}
      triggerVariant="secondary"
      title={t("recordNotifiedTitle")}
      description={t("recordNotifiedBody")}
      confirmLabel={t("recordNotified")}
      consequence={t("recordNotifiedConsequence")}
      stepUp
      schema={z.object({
        tenant_ids: z
          .array(z.string())
          .default([])
          .refine((values) => values.length > 0, { error: "chooseSchools" }),
        version: openedVersion,
      })}
      extra={(form) => ({ tenant_ids: formList(form, "tenant_ids") })}
      invalidate={[INCIDENT_KEYS.all]}
      errorNamespace="platform.incidents"
      submit={(data) =>
        unwrap(
          api.PATCH("/api/v1/platform/incidents/{incident_id}", {
            params: { path: { incident_id: incident.id } },
            headers: { "If-Match": ifMatch(data.version) },
            body: { notified_tenant_ids: data.tenant_ids },
          }),
        )
      }
    >
      {(errors) => (
        <>
          <OpenedVersion version={incident.version} />
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("colSchool")}</legend>
            {errors.tenant_ids ? (
              <p className="text-sm font-semibold text-danger">{errors.tenant_ids}</p>
            ) : null}
            {schools.map((school) => (
              <label
                key={school.tenant_id}
                className="flex min-h-10 items-start gap-2 py-1 text-sm pointer-coarse:min-h-11"
              >
                <input
                  type="checkbox"
                  name="tenant_ids"
                  value={school.tenant_id}
                  aria-invalid={errors.tenant_ids ? true : undefined}
                  className="mt-0.5 size-4 shrink-0 accent-primary"
                />
                <span className="break-anywhere">
                  {school.school_name ?? school.tenant_id}
                  {school.tenant_code ? ` (${school.tenant_code})` : ""}
                </span>
              </label>
            ))}
          </fieldset>
        </>
      )}
    </ActionDialog>
  );
}

/**
 * A dedicated-host school has no pull: after a reopen the operator tells it by phone, e-mail or
 * in person and records that here (D49), which counts as the school's pull. Step-up; the record
 * keeps the channel only, never free text (D56).
 */
function ReopenToldDialog({
  incident,
  school,
}: {
  incident: IncidentDetail;
  school: IncidentSchool;
}) {
  const t = useTranslations("platform.incidents");
  const api = useBffClient("operator");
  const name = school.school_name ?? school.tenant_code ?? school.tenant_id;
  return (
    <ActionDialog
      triggerLabel={t("reopenTold")}
      triggerVariant="secondary"
      title={t("reopenToldTitle", { school: name })}
      description={t("reopenToldBody", { count: incident.reopen_count })}
      confirmLabel={t("reopenTold")}
      consequence={t("reopenToldConsequence")}
      stepUp
      schema={reopenToldSchema}
      invalidate={[INCIDENT_KEYS.all]}
      errorNamespace="platform.incidents"
      submit={(data) => {
        const body: ReopenToldBody = {
          tenant_id: school.tenant_id,
          reopen_seq: incident.reopen_count,
          channel: data.channel,
        };
        return unwrap(
          api.POST("/api/v1/platform/incidents/{incident_id}/reopen:told", {
            params: { path: { incident_id: incident.id } },
            body,
          }),
        );
      }}
    >
      {(errors) => (
        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-ink">{t("reopenToldChannel")}</legend>
          {errors.channel ? (
            <p id="reopen-told-channel-error" className="text-sm font-semibold text-danger">
              {errors.channel}
            </p>
          ) : null}
          <div className="grid gap-1">
            {REOPEN_TOLD_CHANNELS.map((channel) => (
              <label
                key={channel}
                className="flex min-h-10 items-center gap-2 py-1 text-sm pointer-coarse:min-h-11"
              >
                <input
                  type="radio"
                  name="channel"
                  value={channel}
                  aria-describedby={errors.channel ? "reopen-told-channel-error" : undefined}
                  className="size-4 shrink-0 accent-primary"
                />
                <span>{t(`reopenToldChannels.${channel}`)}</span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </ActionDialog>
  );
}
