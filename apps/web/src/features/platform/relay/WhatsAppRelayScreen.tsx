"use client";

import { useLocale, useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { TextField } from "@/components/ui/Input";
import { PageHeader } from "@/components/ui/PageHeader";
import type { Locale } from "@/i18n/routing";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDateTime } from "@/lib/format";
import * as z from "@/lib/zod";
import { LIST_PAGE_SIZE, PK, useCan, usePagedList } from "../data";
import { ShowMore } from "../ShowMore";
import {
  RELAY_KEYS,
  RELAY_MANAGE,
  RELAY_READ,
  activateSchema,
  relayState,
  type RelayRoute,
  type RelayState,
} from "./data";

const STATE_PILL: Record<RelayState, PillVariant> = {
  off: "tag",
  waiting: "progress",
  stale: "negative",
  on: "done",
};

const INVALIDATE = [RELAY_KEYS.all, PK.deployments] as const;

function RelayStatePill({ row }: { row: RelayRoute }) {
  const t = useTranslations("platform.whatsappRelay.states");
  const state = relayState(row);
  return (
    <Pill
      variant={STATE_PILL[state]}
      size="sm"
      {...(state === "stale" ? { icon: "alert" as const } : {})}
    >
      {t(state)}
    </Pill>
  );
}

/** The callback URL shown once the relay is on: what the host's settings and Meta need. */
function CallbackResult({ route, onDone }: { route: RelayRoute; onDone: () => void }) {
  const t = useTranslations("platform.whatsappRelay");
  const tc = useTranslations("common");
  return (
    <div className="space-y-4">
      <p className="text-sm text-ink">{t("callbackIntro")}</p>
      <p className="rounded-md border border-border bg-surface-muted p-3 font-mono text-sm break-all text-ink">
        {route.callback_url}
      </p>
      <p className="text-sm text-ink-muted">{t("callbackNext")}</p>
      <div className="flex justify-end">
        <Button variant="primary" onClick={onDone}>
          {tc("done")}
        </Button>
      </div>
    </div>
  );
}

function RelayActions({ row }: { row: RelayRoute }) {
  const t = useTranslations("platform.whatsappRelay");
  const api = useBffClient("operator");
  const path = { deployment_id: row.deployment_id };
  const label = `${row.school_name} (${row.tenant_code})`;
  return (
    <div className="relative flex flex-wrap gap-2">
      <ActionDialog
        triggerLabel={row.enabled ? t("changeWaba") : t("activate")}
        triggerSize="sm"
        triggerVariant={row.enabled ? "secondary" : "primary"}
        triggerDescription={label}
        title={t("activateTitle", { school: row.school_name })}
        description={t("activateBody")}
        confirmLabel={t("activate")}
        stepUp
        consequence={t("activateConsequence")}
        schema={activateSchema}
        invalidate={INVALIDATE}
        errorNamespace="platform.whatsappRelay"
        submit={(data) =>
          unwrap(
            api.POST("/api/v1/platform/deployments/{deployment_id}/whatsapp-relay:activate", {
              params: { path },
              body: data,
            }),
          )
        }
        renderResult={(result, close) => (
          <CallbackResult route={{ ...row, ...result }} onDone={close} />
        )}
      >
        {(errors) => (
          <TextField
            name="waba_id"
            label={t("wabaId")}
            hint={t("wabaIdHint")}
            error={errors.waba_id}
            defaultValue={row.waba_id ?? ""}
            inputMode="numeric"
            spellCheck={false}
            autoComplete="off"
            maxLength={32}
          />
        )}
      </ActionDialog>
      {row.enabled ? (
        <ActionDialog
          triggerLabel={t("deactivate")}
          triggerSize="sm"
          triggerVariant="danger"
          triggerDescription={label}
          title={t("deactivateTitle", { school: row.school_name })}
          description={t("deactivateBody")}
          confirmLabel={t("deactivate")}
          confirmVariant="danger"
          stepUp
          consequence={t("deactivateConsequence", { count: row.pending })}
          schema={z.object({})}
          invalidate={INVALIDATE}
          errorNamespace="platform.whatsappRelay"
          submit={() =>
            unwrap(
              api.POST("/api/v1/platform/deployments/{deployment_id}/whatsapp-relay:deactivate", {
                params: { path },
              }),
            )
          }
        />
      ) : null}
    </div>
  );
}

/**
 * WhatsApp relay for dedicated schools (ADR-0070, ADR-0072; FR-DED-023..FR-DED-027): one row
 * per live dedicated deployment with the relay's state, the school's WhatsApp Business Account
 * id, the host's key fingerprint and its last pull. Switching needs `platform.fleet.manage`
 * and a fresh MFA sign-in; every switch is audited.
 */
export function WhatsAppRelayScreen() {
  const t = useTranslations("platform.whatsappRelay");
  const tn = useTranslations("platform.nav");
  const locale = useLocale() as Locale;
  const api = useBffClient("operator");
  const can = useCan();
  const list = usePagedList(RELAY_KEYS.list, (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/whatsapp-relay", {
        params: { query: { limit: LIST_PAGE_SIZE, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );

  if (!can(RELAY_READ)) {
    return (
      <div className="space-y-6">
        <PageHeader title={t("title")} />
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }

  const rows = list.state.status === "ready" ? list.state.data : [];
  const serverOff = rows.length > 0 && rows.every((row) => !row.server_enabled);
  const stale = rows.filter((row) => relayState(row) === "stale").length;

  const columns: ColumnV2<RelayRoute>[] = [
    {
      key: "school",
      stack: "title",
      header: t("colSchool"),
      cell: (row) => (
        <span className="flex flex-col">
          <span className="font-semibold break-words text-ink">{row.school_name}</span>
          <span className="font-mono text-sm text-ink-muted">{row.tenant_code}</span>
        </span>
      ),
    },
    { key: "state", header: t("colState"), cell: (row) => <RelayStatePill row={row} /> },
    {
      key: "waba",
      header: t("colWaba"),
      cell: (row) =>
        row.waba_id ? (
          <span className="font-mono text-sm break-all">{row.waba_id}</span>
        ) : (
          <span className="text-ink-muted">{t("none")}</span>
        ),
    },
    {
      key: "key",
      header: t("colKey"),
      cell: (row) =>
        row.host_key_fingerprint ? (
          <span className="font-mono text-sm whitespace-nowrap">{row.host_key_fingerprint}</span>
        ) : (
          <span className="text-ink-muted">{t("keyNotRegistered")}</span>
        ),
    },
    {
      key: "pull",
      header: t("colLastPull"),
      cell: (row) =>
        row.last_pull_at ? (
          <span className="tabular-nums">{formatDateTime(row.last_pull_at)}</span>
        ) : (
          <span className="text-ink-muted">{t("never")}</span>
        ),
    },
    {
      key: "pending",
      header: t("colPending"),
      numeric: true,
      cell: (row) => formatCount(row.pending, locale) ?? "0",
    },
  ];
  if (can(RELAY_MANAGE)) {
    columns.push({
      key: "actions",
      stack: "wide",
      header: t("colActions"),
      cell: (row) => <RelayActions row={row} />,
    });
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
      />
      {serverOff ? (
        <Alert tone="warning" title={t("serverOffTitle")}>
          {t("serverOffBody")}
        </Alert>
      ) : null}
      {stale > 0 ? (
        <Alert tone="danger" title={t("staleTitle", { count: stale })}>
          {t("staleBody")}
        </Alert>
      ) : null}
      <DataTableV2
        id="platform.whatsapp-relay"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={
          list.state.status === "ready"
            ? { status: "ready", data: [...list.state.data] }
            : list.state
        }
        rowKey={(row) => row.deployment_id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <ShowMore list={list} />
    </div>
  );
}
