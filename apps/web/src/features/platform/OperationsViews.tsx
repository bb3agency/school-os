"use client";

import type { BreakGlassRequest, FeatureFlag } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { useId } from "react";
import * as z from "@/lib/zod";
import { NumberField } from "@/components/form/NumberField";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Badge, Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { TextAreaField, TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { Toggle } from "@/components/ui/Toggle";
import { DataTableV2 } from "@/components/console/DataTableV2";
import type { Column } from "@/components/ui/Table";
import { Value } from "@/components/ui/Value";
import { breakGlassTone, known } from "@/features/status";
import { ApiError, unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDateTime } from "@/lib/format";
import { ready, type Loadable } from "@/lib/loadable";
import {
  FLAG_KEY_PATTERN,
  checkbox,
  optionalInt,
  optionalText,
  reason,
  requiredInt,
  uuid,
} from "@/lib/validation";
import {
  LIST_PAGE_SIZE,
  PK,
  ifMatch,
  useCan,
  useOperatorMe,
  usePagedList,
  useSchoolDirectory,
} from "./data";
import { FlagSwitch } from "./FlagSwitch";
import { Figure, MonoTime } from "./pills";
import { ShowMore } from "./ShowMore";
import { SchoolField } from "./SchoolField";

/* ------------------------------------------------------------------ flags */

const flagSchema = z.object({
  key: z
    .string()
    .trim()
    .max(100, { error: "tooLong" })
    .regex(FLAG_KEY_PATTERN, { error: "invalidFlagKey" }),
  description: optionalText(300),
  enabled: checkbox,
  rollout_percent: z
    .string()
    .trim()
    .refine((value) => value === "" || (/^\d+$/.test(value) && Number(value) <= 100), {
      error: "invalidPercent",
    })
    .transform((value) => (value === "" ? null : Number(value))),
  /** The flag's `version` when the dialog opened, for If-Match; empty for a new flag (AA-13). */
  version: optionalInt(2_147_483_647),
});

const clearOverrideSchema = z.object({ version: requiredInt(1, 2_147_483_647) });
const overrideSchema = z.object({ tenant_id: uuid, enabled: z.enum(["on", "off"]) });

function FlagForm({ errors, flag }: { errors: Record<string, string>; flag?: FeatureFlag }) {
  const t = useTranslations("platform.flags");
  return (
    <>
      {/* Read once, when the dialog opens: a background reload must not move it (If-Match). */}
      <input type="hidden" name="version" defaultValue={flag?.version ?? ""} />
      <TextField
        name="key"
        label={t("colKey")}
        hint={flag ? undefined : t("keyHint")}
        error={errors.key}
        defaultValue={flag?.key ?? ""}
        readOnly={flag !== undefined}
        spellCheck={false}
        autoComplete="off"
      />
      <TextAreaField
        name="description"
        label={t("colDescription")}
        error={errors.description}
        defaultValue={flag?.description ?? ""}
        maxLength={300}
        rows={2}
      />
      <Toggle name="enabled" label={t("enabledLabel")} defaultChecked={flag?.enabled ?? false} />
      <NumberField
        name="rollout_percent"
        label={t("colRollout")}
        hint={t("rolloutHint")}
        error={errors.rollout_percent}
        defaultValue={flag?.rollout_percent?.toString() ?? ""}
        unit="%"
      />
    </>
  );
}

/** FR-PLT-022 (docs/16 §5.11): global flags with % rollout and per-school overrides. */
export function FlagsScreen() {
  const t = useTranslations("platform.flags");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const locale = useLocale();
  const api = useBffClient("operator");
  const can = useCan();
  const manage = can("platform.flags.manage");
  const { nameOf, schools } = useSchoolDirectory();
  const flags = useApiQuery(
    [...PK.flags, "list"],
    async () => (await unwrap(api.GET("/api/v1/platform/flags"))).data,
  );
  const all = flags.status === "ready" ? flags.data : [];
  const globals: Loadable<readonly FeatureFlag[]> =
    flags.status === "ready" ? ready(all.filter((flag) => flag.tenant_id === null)) : flags;
  const overrides: Loadable<readonly FeatureFlag[]> =
    flags.status === "ready" ? ready(all.filter((flag) => flag.tenant_id !== null)) : flags;

  const save = (data: z.output<typeof flagSchema>) =>
    unwrap(
      api.PUT("/api/v1/platform/flags/{key}", {
        params: {
          path: { key: data.key },
          ...(data.version === null ? {} : { header: { "If-Match": ifMatch(data.version) } }),
        },
        body: {
          enabled: data.enabled,
          description: data.description,
          rollout_percent: data.rollout_percent,
        },
      }),
    );

  const columns: Column<FeatureFlag>[] = [
    {
      key: "key",
      header: t("colKey"),
      cell: (row) => <code className="font-mono text-xs">{row.key}</code>,
    },
    {
      key: "description",
      header: t("colDescription"),
      cell: (row) => <Value>{row.description}</Value>,
    },
    {
      key: "global",
      header: t("colGlobal"),
      cell: (row) => <FlagSwitch flag={row} manage={manage} />,
    },
    {
      key: "rollout",
      header: t("colRollout"),
      numeric: true,
      cell: (row) =>
        row.rollout_percent === null ? (
          <Value>{null}</Value>
        ) : (
          <Figure>{t("rolloutValue", { percent: row.rollout_percent })}</Figure>
        ),
    },
    {
      key: "overrides",
      header: t("colOverrides"),
      numeric: true,
      cell: (row) => (
        <Value>
          {formatCount(
            all.filter((flag) => flag.key === row.key && flag.tenant_id !== null).length,
            locale,
          )}
        </Value>
      ),
    },
    ...(manage
      ? [
          {
            key: "actions",
            header: tc("actions"),
            cell: (row: FeatureFlag) => (
              <div className="relative flex flex-wrap gap-2">
                <ActionDialog
                  triggerLabel={tc("edit")}
                  triggerSize="sm"
                  triggerDescription={row.key}
                  title={t("editTitle", { key: row.key })}
                  confirmLabel={tc("save")}
                  stepUp
                  schema={flagSchema}
                  invalidate={[PK.flags]}
                  submit={save}
                >
                  {(errors) => <FlagForm errors={errors} flag={row} />}
                </ActionDialog>
                <ActionDialog
                  triggerLabel={t("addOverride")}
                  triggerSize="sm"
                  triggerVariant="ghost"
                  triggerDescription={row.key}
                  title={t("addOverrideTitle", { key: row.key })}
                  confirmLabel={tc("save")}
                  stepUp
                  schema={overrideSchema}
                  invalidate={[PK.flags, PK.tenants]}
                  submit={(data) => {
                    // An existing override is replaced only with its ETag (AA-13).
                    const current = all.find(
                      (flag) => flag.key === row.key && flag.tenant_id === data.tenant_id,
                    );
                    return unwrap(
                      api.PUT("/api/v1/platform/flags/{key}/tenants/{tenant_id}", {
                        params: {
                          path: { key: row.key, tenant_id: data.tenant_id },
                          ...(current ? { header: { "If-Match": ifMatch(current.version) } } : {}),
                        },
                        body: { enabled: data.enabled === "on" },
                      }),
                    );
                  }}
                >
                  {(errors) => (
                    <>
                      <SchoolField
                        name="tenant_id"
                        label={t("colSchool")}
                        error={errors.tenant_id}
                        schools={schools}
                      />
                      <SelectField
                        name="enabled"
                        label={t("overrideValue")}
                        defaultValue="on"
                        options={[
                          { value: "on", label: t("forcedOn") },
                          { value: "off", label: t("forcedOff") },
                        ]}
                      />
                    </>
                  )}
                </ActionDialog>
              </div>
            ),
          },
        ]
      : []),
  ];

  const overrideColumns: Column<FeatureFlag>[] = [
    {
      key: "key",
      header: t("colKey"),
      cell: (row) => <code className="font-mono text-xs">{row.key}</code>,
    },
    { key: "school", header: t("colSchool"), cell: (row) => nameOf(row.tenant_id) },
    {
      key: "value",
      header: t("overrideValue"),
      cell: (row) => (
        <Pill variant={row.enabled ? "positive" : "tag"}>
          {row.enabled ? t("forcedOn") : t("forcedOff")}
        </Pill>
      ),
    },
    ...(manage
      ? [
          {
            key: "actions",
            header: tc("actions"),
            cell: (row: FeatureFlag) => (
              <ActionDialog
                triggerLabel={t("clearOverride")}
                triggerSize="sm"
                triggerVariant="ghost"
                triggerDescription={`${row.key} · ${nameOf(row.tenant_id)}`}
                title={t("clearOverrideTitle", { key: row.key })}
                confirmLabel={t("clearOverride")}
                stepUp
                schema={clearOverrideSchema}
                invalidate={[PK.flags, PK.tenants]}
                submit={(data) =>
                  unwrap(
                    api.DELETE("/api/v1/platform/flags/{key}/tenants/{tenant_id}", {
                      params: {
                        path: { key: row.key, tenant_id: row.tenant_id ?? "" },
                        header: { "If-Match": ifMatch(data.version) },
                      },
                    }),
                  )
                }
              >
                {/* Read when the dialog opens (FR-PLT-140). */}
                {() => <input type="hidden" name="version" defaultValue={row.version} />}
              </ActionDialog>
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
        actions={
          manage ? (
            <ActionDialog
              triggerLabel={t("newFlag")}
              triggerVariant="primary"
              title={t("newFlag")}
              confirmLabel={tc("save")}
              stepUp
              schema={flagSchema}
              invalidate={[PK.flags]}
              // Saving over an existing flag needs its version (400 without it, "something went
              // wrong"): say that the flag exists; it is changed from its own row.
              submit={(data) =>
                all.some((flag) => flag.key === data.key && flag.tenant_id === null)
                  ? Promise.reject(new ApiError(409, "duplicate"))
                  : save(data)
              }
            >
              {(errors) => <FlagForm errors={errors} />}
            </ActionDialog>
          ) : undefined
        }
      />
      <Card title={t("globalTitle")} description={manage ? t("switchHint") : undefined}>
        <DataTableV2
          id="platform.flags-global"
          caption={t("globalTitle")}
          captionHidden
          columns={columns}
          state={globals}
          rowKey={(row) => row.key}
          emptyTitle={t("emptyTitle")}
          emptyBody={t("emptyBody")}
        />
      </Card>
      <Card title={t("overridesTitle")}>
        <DataTableV2
          id="platform.flags-overrides"
          caption={t("overridesTitle")}
          captionHidden
          columns={overrideColumns}
          state={overrides}
          rowKey={(row) => `${row.key}:${row.tenant_id ?? ""}`}
          emptyTitle={t("overridesEmptyTitle")}
          emptyBody={t("overridesEmptyBody")}
        />
      </Card>
    </div>
  );
}

/* ------------------------------------------------------------ break-glass */

/** ADR-0023: sign in to the school app with the support client for one approved request. */
export function supportSignInUrl(row: Pick<BreakGlassRequest, "id" | "tenant_id">): string {
  const params = new URLSearchParams({ request: row.id, tenant: row.tenant_id });
  return `/bff/auth/support/login?${params.toString()}`;
}

const breakGlassSchema = z
  .object({
    tenant_id: uuid,
    reason_code: z.enum(["support_request", "security_incident", "legal_obligation"], {
      error: "chooseOption",
    }),
    reason,
    duration_minutes: requiredInt(15, 480),
    emergency: checkbox,
  })
  // A-13: emergency access (no school approval) only for an incident or a legal obligation.
  .refine((data) => !data.emergency || data.reason_code !== "support_request", {
    path: ["reason_code"],
    error: "emergencyReason",
  });

/**
 * Break-glass requests (docs/16 §5.15; 07 §6.4): status list for every operator, request
 * form (M1 workflow), and the second confirmation of an emergency request — which must come
 * from a different operator (409 same_operator otherwise). An active request links to the
 * support sign-in of the school app (ADR-0023): a plain link, because the BFF route starts an
 * OIDC redirect; the API lets only the requesting operator in.
 */
export function BreakGlassScreen() {
  const t = useTranslations("platform.breakGlass");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.breakGlass");
  const api = useBffClient("operator");
  const can = useCan();
  // Only the operator who asked may withdraw (the API answers 404 to anyone else).
  const meId = useOperatorMe()?.operator_id;
  const hintId = useId();
  const { nameOf, schools } = useSchoolDirectory();
  const requestList = usePagedList([...PK.breakGlass, "list"], (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/break-glass-requests", {
        params: { query: { limit: LIST_PAGE_SIZE, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );
  const requests = requestList.state;
  const columns: Column<BreakGlassRequest>[] = [
    { key: "school", header: t("colSchool"), cell: (row) => nameOf(row.tenant_id) },
    {
      key: "reason",
      header: t("colReason"),
      cell: (row) => (
        <span>
          <span className="block font-semibold">
            {t(`reasonCodes.${row.reason_code as "support_request"}`)}
          </span>
          <span className="text-ink-muted">{row.reason}</span>
        </span>
      ),
    },
    {
      key: "duration",
      header: t("colDuration"),
      cell: (row) => t("durationMinutes", { minutes: row.duration_minutes }),
    },
    {
      key: "emergency",
      header: t("colEmergency"),
      cell: (row) => (row.emergency ? <EmergencyConfirmations request={row} /> : tc("no")),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => {
        const value = known(breakGlassTone, row.status);
        return value ? (
          <Badge tone={breakGlassTone[value]}>{tstatus(value)}</Badge>
        ) : (
          <Badge>{row.status}</Badge>
        );
      },
    },
    {
      key: "created",
      header: t("colCreated"),
      cell: (row) => <MonoTime value={row.created_at} />,
    },
    {
      key: "actions",
      header: tc("actions"),
      cell: (row) => (
        <span className="flex flex-wrap items-start gap-2">
          {breakGlassAction(row)}
          {row.status === "requested" &&
          row.requested_by === meId &&
          can("platform.breakglass.request") ? (
            <ActionDialog
              triggerLabel={t("withdraw")}
              triggerSize="sm"
              triggerVariant="ghost"
              triggerDescription={nameOf(row.tenant_id)}
              title={t("withdrawTitle")}
              description={t("withdrawBody")}
              confirmLabel={t("withdraw")}
              schema={z.object({})}
              invalidate={[PK.breakGlass]}
              submit={() =>
                unwrap(
                  api.POST("/api/v1/platform/break-glass-requests/{request_id}/withdraw", {
                    params: { path: { request_id: row.id } },
                  }),
                )
              }
            />
          ) : null}
        </span>
      ),
    },
  ];
  function breakGlassAction(row: BreakGlassRequest) {
    return row.status === "active" ? (
      <span className="flex flex-col gap-1">
        <a
          href={supportSignInUrl(row)}
          className={buttonClasses("secondary", "sm")}
          aria-describedby={`${hintId}-${row.id}`}
        >
          {t("openSchool")}
        </a>
        <span id={`${hintId}-${row.id}`} className="text-xs text-ink-muted">
          {t("openSchoolHint")}
        </span>
      </span>
    ) : row.emergency &&
      row.status === "requested" &&
      row.emergency_confirmed_by_2 === null &&
      // SEC-029 (WP-01): the first confirmer cannot give the second confirmation.
      meId !== undefined &&
      row.emergency_confirmed_by_1 !== meId &&
      can("platform.breakglass.emergency") ? (
      <ActionDialog
        triggerLabel={t("confirmEmergency")}
        triggerSize="sm"
        triggerVariant="danger"
        triggerDescription={nameOf(row.tenant_id)}
        title={t(
          row.emergency_confirmed_by_1 === null
            ? "confirmEmergencyFirstTitle"
            : "confirmEmergencyTitle",
        )}
        description={t(
          row.emergency_confirmed_by_1 === null
            ? "confirmEmergencyFirstBody"
            : "confirmEmergencyBody",
        )}
        note={t("twoPersonNote")}
        confirmLabel={t("confirmEmergency")}
        confirmVariant="danger"
        stepUp
        schema={z.object({})}
        invalidate={[PK.breakGlass]}
        submit={() =>
          unwrap(
            api.POST("/api/v1/platform/break-glass-requests/{request_id}/emergency-confirm", {
              params: { path: { request_id: row.id } },
            }),
          )
        }
      />
    ) : null;
  }
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
        actions={
          can("platform.breakglass.request") ? (
            <ActionDialog
              triggerLabel={t("request")}
              triggerVariant="primary"
              title={t("requestTitle")}
              description={t("requestBody")}
              confirmLabel={t("request")}
              schema={breakGlassSchema}
              invalidate={[PK.breakGlass]}
              submit={(data, key) =>
                unwrap(
                  api.POST("/api/v1/platform/break-glass-requests", {
                    // A retry after a lost response never opens a second request.
                    params: { header: { "Idempotency-Key": key } },
                    // DL-10: only section_id/class_id narrow a grant; the panel asks for the
                    // whole school and says so (requestBody).
                    body: { ...data, scope: {} },
                  }),
                )
              }
            >
              {(errors) => (
                <>
                  <SelectField
                    name="tenant_id"
                    label={t("colSchool")}
                    placeholder={tc("chooseOne")}
                    error={errors.tenant_id}
                    defaultValue=""
                    options={schools.map((school) => ({
                      value: school.tenant_id,
                      label: `${school.school_name} (${school.code})`,
                    }))}
                  />
                  <SelectField
                    name="reason_code"
                    label={t("reasonCode")}
                    error={errors.reason_code}
                    defaultValue="support_request"
                    options={(
                      ["support_request", "security_incident", "legal_obligation"] as const
                    ).map((value) => ({ value, label: t(`reasonCodes.${value}`) }))}
                  />
                  <TextAreaField
                    name="reason"
                    label={t("colReason")}
                    hint={tc("reasonHint")}
                    error={errors.reason}
                    maxLength={500}
                    rows={3}
                  />
                  <TextField
                    name="duration_minutes"
                    label={t("durationLabel")}
                    hint={t("durationHint")}
                    inputMode="numeric"
                    defaultValue="60"
                    error={errors.duration_minutes}
                  />
                  <label className="flex items-start gap-2 rounded-lg border border-danger/30 bg-danger-soft p-3 text-sm text-danger">
                    <input
                      type="checkbox"
                      name="emergency"
                      className="mt-1 size-4 accent-primary"
                    />
                    {t("emergencyLabel")}
                  </label>
                </>
              )}
            </ActionDialog>
          ) : undefined
        }
      />
      <Alert tone="info">{t("m1Note")}</Alert>
      <DataTableV2
        id="platform.break-glass"
        // Phones: one card per row (docs/17 §5.7).
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={requests}
        rowKey={(row) => row.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <ShowMore list={requestList} />
    </div>
  );
}

/** Two-person rule for an emergency request, spelled out: who has confirmed so far. */
function EmergencyConfirmations({ request }: { request: BreakGlassRequest }) {
  const t = useTranslations("platform.breakGlass");
  const confirmed = [request.emergency_confirmed_by_1, request.emergency_confirmed_by_2].filter(
    Boolean,
  ).length;
  return (
    <span className="relative flex flex-col items-start gap-1">
      <Badge tone="danger">{t("emergency")}</Badge>
      <Pill variant={confirmed >= 2 ? "done" : "review"}>
        {t("confirmations", { count: confirmed })}
      </Pill>
      {confirmed < 2 ? (
        <span className="text-xs text-ink-muted">
          {t(confirmed === 0 ? "needsTwoOperators" : "needsSecondOperator")}
        </span>
      ) : null}
      {request.confirm_by ? (
        <span className="text-xs text-ink-muted">
          {t("confirmBy", { date: formatDateTime(request.confirm_by) ?? "" })}
        </span>
      ) : null}
    </span>
  );
}
