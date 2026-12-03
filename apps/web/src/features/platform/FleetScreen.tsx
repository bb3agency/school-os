"use client";

import type { Deployment } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { BarList } from "@/components/charts/BarList";
import { Alert } from "@/components/ui/Alert";
import { Badge } from "@/components/ui/Badge";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { SelectField } from "@/components/ui/Select";
import { DataTableV2, type ColumnV2 } from "@/components/console/DataTableV2";
import { Value } from "@/components/ui/Value";
import { deploymentTone, known } from "@/features/status";
import { Link } from "@/i18n/navigation";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import { RetryFailed } from "@/lib/bff/retry-failed";
import { formatCount } from "@/lib/format";
import { LIST_PAGE_SIZE, PK, usePagedList } from "./data";
import { DeploymentActions } from "./DeploymentActions";
import { FilterCard, activeFilters, knownLabel } from "./FilterCard";
import { HeartbeatPill } from "./HeartbeatPill";
import { MonoTime, TierTag } from "./pills";
import { ShowMore } from "./ShowMore";

/** The fleet list's status filter values. */
const DEPLOYMENT_STATUSES = [
  "provisioning",
  "healthy",
  "degraded",
  "unreachable",
  "decommissioned",
] as const;

/** FR-PLT-023..025 (docs/16 §5.12): deployments, versions, last heartbeat, actions. */
export function FleetScreen({ status = "" }: { status?: string }) {
  const t = useTranslations("platform.fleet");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const tstatus = useTranslations("status.deployment");
  const locale = useLocale();
  const api = useBffClient("operator");
  const query = status ? { status } : {};
  const deploymentList = usePagedList([...PK.deployments, "list", query], (cursor) =>
    unwrap(
      api.GET("/api/v1/platform/deployments", {
        params: { query: { ...query, limit: LIST_PAGE_SIZE, ...(cursor ? { cursor } : {}) } },
      }),
    ),
  );
  const deployments = deploymentList.state;
  const versions = useApiQuery(PK.versions, () =>
    unwrap(api.GET("/api/v1/platform/fleet/versions")),
  );
  // Is it up, since when and which version; its address is under "Columns" and on its page.
  const columns: ColumnV2<Deployment>[] = [
    {
      key: "school",
      header: t("colSchool"),
      cell: (row) => (
        <span className="flex min-w-40 flex-col gap-0.5">
          <Link
            href={`/platform/schools/${row.tenant_id}?tab=deployment`}
            className="font-semibold text-primary underline-offset-4 hover:underline"
          >
            {row.school_name}
          </Link>
          <code className="font-mono text-xs text-ink-muted">{row.tenant_code}</code>
          {/* FR-PLT-115: the deployment page (health, versions, keys, WhatsApp relay). */}
          <Link
            href={`/platform/fleet/${row.id}`}
            aria-label={t("openDeploymentOf", { school: row.school_name })}
            className="text-xs text-primary underline underline-offset-4"
          >
            {t("openDeployment")}
          </Link>
        </span>
      ),
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (row) => {
        const value = known(deploymentTone, row.status);
        return value ? (
          <Badge tone={deploymentTone[value]}>{tstatus(value)}</Badge>
        ) : (
          <Badge>{row.status}</Badge>
        );
      },
    },
    {
      key: "heartbeat",
      header: t("colHeartbeat"),
      cell: (row) => (
        <span className="relative flex flex-col items-start gap-1">
          <HeartbeatPill at={row.last_heartbeat_at} status={row.status} />
          <MonoTime value={row.last_heartbeat_at} />
        </span>
      ),
    },
    {
      key: "version",
      header: t("colVersion"),
      cell: (row) => (
        <span className="font-mono text-xs">
          <Value>{row.app_version}</Value>
          {row.target_version && row.target_version !== row.app_version ? (
            <span className="block text-xs text-ink-muted">
              {t("targetValue", { version: row.target_version })}
            </span>
          ) : null}
        </span>
      ),
    },
    { key: "mode", header: t("colMode"), cell: (row) => <TierTag tier={row.mode} /> },
    {
      key: "actions",
      header: tc("actions"),
      stack: "actions",
      cell: (row) => <DeploymentActions deployment={row} />,
    },
    {
      key: "region",
      defaultHidden: true,
      header: t("colRegion"),
      cell: (row) => <span className="font-mono text-xs whitespace-nowrap">{row.region}</span>,
    },
    {
      key: "host",
      defaultHidden: true,
      header: t("colHost"),
      cell: (row) => (
        <span className="font-mono text-xs whitespace-nowrap">
          <Value>{row.hostname ?? row.host_ref}</Value>
        </span>
      ),
    },
    {
      key: "domain",
      defaultHidden: true,
      header: t("colDomain"),
      cell: (row) => (
        <span className="font-mono text-xs whitespace-nowrap">
          <Value>{row.custom_domain}</Value>
        </span>
      ),
    },
  ];
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        description={t("description")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }]}
      />
      <FilterCard
        clearHref={status ? "/platform/fleet" : undefined}
        path="/platform/fleet"
        active={activeFilters([
          {
            param: "status",
            raw: status,
            label: t("colStatus"),
            value: knownLabel(DEPLOYMENT_STATUSES, status, tstatus),
          },
        ])}
      >
        <SelectField
          name="status"
          label={t("colStatus")}
          placeholder={tc("all")}
          defaultValue={status}
          options={DEPLOYMENT_STATUSES.map((value) => ({ value, label: tstatus(value) }))}
          className="w-52"
        />
      </FilterCard>
      <Card title={t("deploymentsTitle")}>
        <DataTableV2
          id="platform.fleet-deployments"
          // Phones: one card per row (docs/17 §5.7).
          stacked
          caption={t("deploymentsTitle")}
          captionHidden
          columns={columns}
          state={deployments}
          rowKey={(row) => row.id}
          emptyTitle={t("emptyTitle")}
          emptyBody={t("emptyBody")}
        />
        <ShowMore list={deploymentList} />
      </Card>
      <Card title={t("versionsTitle")}>
        {versions.status === "loading" ? (
          <LoadingState label={tc("loading")} rows={3} />
        ) : versions.status === "ready" ? (
          <BarList
            caption={t("versionsTitle")}
            nameHeader={t("colVersion")}
            valueHeader={t("colDeployments")}
            share
            empty={t("versionsEmptyTitle")}
            rows={versions.data.map((row) => ({
              id: row.version,
              name: <code className="font-mono text-xs">{row.version}</code>,
              value: row.deployments,
              text: formatCount(row.deployments, locale),
            }))}
          />
        ) : (
          <Alert tone="danger" title={tc("loadErrorTitle")}>
            <RetryFailed />
          </Alert>
        )}
      </Card>
    </div>
  );
}
