"use client";

import type { Deployment } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Alert } from "@/components/ui/Alert";
import { Badge, Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Value } from "@/components/ui/Value";
import { deploymentTone, known, schoolTone } from "@/features/status";
import { Link } from "@/i18n/navigation";
import { formatCount } from "@/lib/format";
import { useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";
import { useOperatorAccess } from "../data";
import { OperatorAccessError } from "../OperatorAccessError";
import { DeploymentActions } from "../DeploymentActions";
import { HeartbeatPill } from "../HeartbeatPill";
import { MonoTime, TierTag } from "../pills";
import { RelayStatePill } from "../relay/RelayStatePill";
import {
  DEPLOYMENT_KEYS,
  FLEET_READ,
  fetchDeployment,
  fetchDeploymentRelay,
  type RelayRouteDetail,
} from "./data";

/**
 * One deployment (wave F14; FR-PLT-115..117; docs/16 §5.12): its health and last heartbeat,
 * running and target version, where it runs, the heartbeat key ids and, for a dedicated host,
 * the WhatsApp relay (on or off, WABA id, host key, last pull, waiting deliveries as a count).
 * The fleet actions (`platform.fleet.manage`, step-up) are the same dialogs as on the list.
 * Control-plane data only; never school data.
 *
 * Asked for only once the operator's permissions are known and include `platform.fleet.read`
 * (both reads need it); otherwise the page says so and calls nothing.
 */
export function DeploymentDetailScreen({ deploymentId }: { deploymentId: string }) {
  const t = useTranslations("platform.fleet");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const api = useBffClient("operator");
  const access = useOperatorAccess();
  const me = access.me;
  const allowed = Boolean(me?.permissions.includes(FLEET_READ));
  const deployment = useApiQuery(
    DEPLOYMENT_KEYS.detail(deploymentId),
    () => fetchDeployment(api, deploymentId),
    { enabled: allowed },
  );
  const dedicated = deployment.status === "ready" && deployment.data.mode === "dedicated";
  // The relay serves dedicated hosts only (ADR-0070); a shared deployment asks nothing.
  const relay = useApiQuery(
    DEPLOYMENT_KEYS.relay(deploymentId),
    () => fetchDeploymentRelay(api, deploymentId),
    { enabled: allowed && dedicated },
  );
  const crumbs = [
    { label: tn("dashboard"), href: "/platform" },
    { label: t("title"), href: "/platform/fleet" },
    { label: t("detailTitle") },
  ];

  if (me && !allowed) {
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("detailTitle")} />
        <Alert tone="info" title={t("detailNoPermissionTitle")}>
          {t("detailNoPermissionBody")}
        </Alert>
      </div>
    );
  }
  if (access.failed) {
    return <OperatorAccessError access={access} title={t("detailTitle")} breadcrumb={crumbs} />;
  }
  if (!me || deployment.status === "loading") return <LoadingState label={tc("loading")} />;
  if (deployment.status !== "ready") {
    const notFound = deployment.status === "error" && deployment.reason === "not_found";
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("detailTitle")} />
        <Alert
          tone={notFound ? "warning" : "danger"}
          title={notFound ? t("detailNotFoundTitle") : tc("loadErrorTitle")}
        >
          {notFound
            ? t("detailNotFoundBody")
            : deployment.status === "error" && deployment.reason
              ? te(`load.${deployment.reason}`)
              : tc("loadErrorBody")}
        </Alert>
        <Link href="/platform/fleet" className={buttonClasses("secondary")}>
          {t("backToFleet")}
        </Link>
      </div>
    );
  }

  const data = deployment.data;
  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t("detailEyebrow")}
        breadcrumb={[...crumbs.slice(0, 2), { label: data.school_name }]}
        title={data.school_name}
        description={<code className="font-mono text-sm">{data.tenant_code}</code>}
        badge={<DeploymentStatusBadge status={data.status} />}
        actions={<DeploymentActions deployment={data} />}
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <HealthCard data={data} />
        <VersionCard data={data} />
        <HostCard data={data} />
        <KeyCard data={data} />
      </div>
      <RelayCard dedicated={data.mode === "dedicated"} relay={relay} />
    </div>
  );
}

function DeploymentStatusBadge({ status }: { status: string }) {
  const tstatus = useTranslations("status.deployment");
  const value = known(deploymentTone, status);
  return value ? (
    <Badge tone={deploymentTone[value]}>{tstatus(value)}</Badge>
  ) : (
    <Badge>{status}</Badge>
  );
}

/** One label and value row of a card's definition list. */
function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="min-w-0 break-words">{children}</dd>
    </>
  );
}

function Facts({ children }: { children: ReactNode }) {
  return <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">{children}</dl>;
}

function Code({ value }: { value: string | null | undefined }) {
  return (
    <span className="font-mono text-sm break-all">
      <Value>{value}</Value>
    </span>
  );
}

function HealthCard({ data }: { data: Deployment }) {
  const t = useTranslations("platform.fleet");
  const tschool = useTranslations("status.school");
  const school = known(schoolTone, data.tenant_status);
  return (
    <Card title={t("detailHealthTitle")} description={t("detailHealthBody")}>
      <Facts>
        <Fact label={t("colStatus")}>
          <DeploymentStatusBadge status={data.status} />
        </Fact>
        <Fact label={t("colHeartbeat")}>
          <span className="flex flex-wrap items-center gap-2">
            <HeartbeatPill at={data.last_heartbeat_at} status={data.status} />
            <MonoTime value={data.last_heartbeat_at} />
          </span>
        </Fact>
        <Fact label={t("schoolStatus")}>
          {school ? (
            <Badge tone={schoolTone[school]}>{tschool(school)}</Badge>
          ) : (
            <Badge>{data.tenant_status}</Badge>
          )}
        </Fact>
        <Fact label={t("colSchool")}>
          <Link
            href={`/platform/schools/${data.tenant_id}?tab=deployment`}
            className="font-semibold text-primary underline-offset-4 hover:underline"
          >
            {data.school_name}
          </Link>
        </Fact>
      </Facts>
    </Card>
  );
}

function VersionCard({ data }: { data: Deployment }) {
  const t = useTranslations("platform.fleet");
  const behind = Boolean(data.target_version && data.target_version !== data.app_version);
  return (
    <Card title={t("detailVersionTitle")}>
      <Facts>
        <Fact label={t("runningVersion")}>
          <Code value={data.app_version} />
        </Fact>
        <Fact label={t("targetVersion")}>
          <span className="flex flex-wrap items-center gap-2">
            <Code value={data.target_version} />
            {behind ? (
              <Pill variant="progress" size="sm" wrap>
                {t("upgradePending")}
              </Pill>
            ) : null}
          </span>
        </Fact>
        <Fact label={t("ignoredFields")}>
          <IgnoredFields count={data.ignored_field_count} />
        </Fact>
      </Facts>
    </Card>
  );
}

/**
 * Fields of the last heartbeat this control plane did not know (FR-PLT-130..132): a count only,
 * the names are in the log line. More than none means the host runs a newer release than the
 * control plane, which upgrades first (docs/10 §15.5).
 */
function IgnoredFields({ count }: { count: number | null | undefined }) {
  const t = useTranslations("platform.fleet");
  const locale = useLocale();
  if (count === null || count === undefined) {
    return <span className="text-ink-muted">{t("ignoredFieldsUnknown")}</span>;
  }
  if (count === 0) return <span>{t("ignoredFieldsNone")}</span>;
  return (
    <span className="flex flex-wrap items-center gap-2">
      <span className="num">{formatCount(count, locale)}</span>
      <Pill variant="progress" size="sm" wrap>
        {t("ignoredFieldsNewerHost")}
      </Pill>
    </span>
  );
}

function HostCard({ data }: { data: Deployment }) {
  const t = useTranslations("platform.fleet");
  return (
    <Card title={t("detailHostTitle")}>
      <Facts>
        <Fact label={t("colMode")}>
          <TierTag tier={data.mode} />
        </Fact>
        <Fact label={t("colRegion")}>
          <Code value={data.region} />
        </Fact>
        <Fact label={t("backupRegionLabel")}>
          <Code value={data.backup_region} />
        </Fact>
        <Fact label={t("hostname")}>
          <Code value={data.hostname} />
        </Fact>
        <Fact label={t("colDomain")}>
          <Code value={data.custom_domain} />
        </Fact>
        <Fact label={t("hostRef")}>
          <Code value={data.host_ref} />
        </Fact>
      </Facts>
    </Card>
  );
}

function KeyCard({ data }: { data: Deployment }) {
  const t = useTranslations("platform.fleet");
  return (
    <Card title={t("detailKeyTitle")} description={t("detailKeyBody")}>
      <Facts>
        <Fact label={t("keyCurrent")}>
          <Code value={data.heartbeat_key_id} />
        </Fact>
        <Fact label={t("keyNext")}>
          {data.heartbeat_next_key_id ? (
            <span className="flex flex-col items-start gap-1">
              <Code value={data.heartbeat_next_key_id} />
              <Pill variant="progress" size="sm" wrap>
                {t("keyRotationPending")}
              </Pill>
            </span>
          ) : (
            <Code value={null} />
          )}
        </Fact>
      </Facts>
    </Card>
  );
}

function RelayCard({
  dedicated,
  relay,
}: {
  dedicated: boolean;
  relay: Loadable<RelayRouteDetail>;
}) {
  const t = useTranslations("platform.fleet");
  const tr = useTranslations("platform.whatsappRelay");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const locale = useLocale();
  const manage = (
    <Link href="/platform/whatsapp-relay" className={buttonClasses("secondary", "sm")}>
      {t("relayOpenList")}
    </Link>
  );
  if (!dedicated) {
    return (
      <Card title={t("relayTitle")}>
        <p className="text-sm text-ink-muted">{t("relaySharedBody")}</p>
      </Card>
    );
  }
  if (relay.status === "loading") {
    return (
      <Card title={t("relayTitle")}>
        <LoadingState label={tc("loading")} />
      </Card>
    );
  }
  if (relay.status !== "ready") {
    return (
      <Card title={t("relayTitle")} actions={manage}>
        <Alert tone="danger" title={tc("loadErrorTitle")}>
          {relay.status === "error" && relay.reason
            ? te(`load.${relay.reason}`)
            : tc("loadErrorBody")}
        </Alert>
      </Card>
    );
  }
  const r = relay.data;
  return (
    <Card title={t("relayTitle")} description={t("relayBody")} actions={manage}>
      <div className="space-y-4">
        {!r.server_enabled ? (
          <Alert tone="info" title={tr("serverOffTitle")}>
            {tr("serverOffBody")}
          </Alert>
        ) : null}
        {r.stale ? (
          <Alert tone="warning" title={t("relayStaleTitle")}>
            {tr("staleBody")}
          </Alert>
        ) : null}
        <Facts>
          <Fact label={t("relayState")}>
            <RelayStatePill row={r} />
          </Fact>
          <Fact label={tr("colWaba")}>
            <Code value={r.waba_id} />
          </Fact>
          <Fact label={t("relayCallback")}>
            <Code value={r.enabled ? r.callback_url : null} />
          </Fact>
          <Fact label={tr("colKey")}>
            {r.host_key_fingerprint ? (
              <span className="flex flex-col items-start gap-1">
                <Code value={r.host_key_fingerprint} />
                <MonoTime value={r.host_key_registered_at} />
              </span>
            ) : (
              <span className="text-ink-muted">{tr("keyNotRegistered")}</span>
            )}
          </Fact>
          <Fact label={tr("colLastPull")}>
            {r.last_pull_at ? (
              <MonoTime value={r.last_pull_at} />
            ) : (
              <span className="text-ink-muted">{tr("never")}</span>
            )}
          </Fact>
          <Fact label={tr("colPending")}>
            <span className="flex flex-col items-start gap-1">
              <span className="num">{formatCount(r.pending, locale)}</span>
              {r.pending > 0 && r.oldest_pending_at ? (
                <span className="text-xs text-ink-muted">
                  {t("relayOldest")} <MonoTime value={r.oldest_pending_at} />
                </span>
              ) : null}
            </span>
          </Fact>
        </Facts>
      </div>
    </Card>
  );
}
