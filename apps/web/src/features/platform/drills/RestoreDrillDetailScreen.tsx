"use client";

import { useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Link } from "@/i18n/navigation";
import { useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatDateTime } from "@/lib/format";
import { translateOr } from "@/lib/i18n-dynamic";
import { useOperatorAccess } from "../data";
import { OperatorAccessError } from "../OperatorAccessError";
import {
  DRILLS_READ,
  DRILL_KEYS,
  RESTORE_CHECKS,
  fetchRestoreDrill,
  type RestoreDrill,
} from "./data";

type CheckRow = { code: string; result: RestoreDrill["checks"][string] };

const CHECK_PILL = { pass: "done", fail: "negative", skipped: "tag" } as const;

/**
 * One restore drill (wave F13; FR-PLT-113, FR-PLT-114; docs/16 §5.15a): where it ran, the four
 * times, the achieved RPO and RTO against their targets, every check of the `drills.yaml`
 * checklist and the result. Read-only: restore drill records are append-only (FR-PLT-103).
 * Control-plane data only (labels, times and check codes); never school data.
 *
 * Asked for only once the operator's permissions are known and include `platform.drills.read`;
 * otherwise the page says so and calls nothing.
 */
export function RestoreDrillDetailScreen({ drillId }: { drillId: string }) {
  const t = useTranslations("platform.drills");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const api = useBffClient("operator");
  const access = useOperatorAccess();
  const me = access.me;
  const allowed = Boolean(me?.permissions.includes(DRILLS_READ));
  const drill = useApiQuery(
    DRILL_KEYS.restoreDetail(drillId),
    () => fetchRestoreDrill(api, drillId),
    {
      enabled: allowed,
    },
  );
  const crumbs = [
    { label: tn("dashboard"), href: "/platform" },
    { label: t("title"), href: "/platform/drills" },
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
  if (!me || drill.status === "loading") return <LoadingState label={tc("loading")} />;
  if (drill.status !== "ready") {
    const notFound = drill.status === "error" && drill.reason === "not_found";
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("detailTitle")} />
        <Alert
          tone={notFound ? "warning" : "danger"}
          title={notFound ? t("detailNotFoundTitle") : tc("loadErrorTitle")}
        >
          {notFound
            ? t("detailNotFoundBody")
            : drill.status === "error" && drill.reason
              ? te(`load.${drill.reason}`)
              : tc("loadErrorBody")}
        </Alert>
        <Link href="/platform/drills" className={buttonClasses("secondary")}>
          {t("backToDrills")}
        </Link>
      </div>
    );
  }

  const data = drill.data;
  const when = formatDateTime(data.restore_started_at) ?? "";
  const environment = data.host_label
    ? t("environmentWithHost", {
        environment: t(`environments.${data.environment}`),
        host: data.host_label,
      })
    : t(`environments.${data.environment}`);
  // The checklist in drills.yaml order, then any check this console does not know yet.
  const known: readonly string[] = RESTORE_CHECKS;
  const checks: CheckRow[] = [
    ...RESTORE_CHECKS.filter((code) => code in data.checks),
    ...Object.keys(data.checks).filter((code) => !known.includes(code)),
  ].map((code) => ({ code, result: data.checks[code] as CheckRow["result"] }));
  const columns: ColumnV2<CheckRow>[] = [
    {
      key: "check",
      stack: "title",
      header: t("colCheck"),
      cell: (row) => translateOr(t, `checks.${row.code}`, "checkUnknown", { code: row.code }),
    },
    {
      key: "result",
      header: t("colResult"),
      cell: (row) => (
        <Pill variant={CHECK_PILL[row.result]} size="sm">
          {t(`checkResults.${row.result}`)}
        </Pill>
      ),
    },
  ];
  const recordedBy =
    data.recorded_by === me.operator_id
      ? t("recordedByYou")
      : t("recordedByOperator", { id: data.recorded_by.slice(0, 8) });

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t("detailEyebrow")}
        breadcrumb={[...crumbs.slice(0, 2), { label: when }]}
        title={t("detailHeading", { when })}
        description={environment}
        badge={
          <Pill variant={data.result === "passed" ? "done" : "negative"}>
            {t(`results.${data.result}`)}
          </Pill>
        }
      />
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={t("detailFactsTitle")}>
          <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
            <dt className="text-ink-muted">{t("colEnvironment")}</dt>
            <dd>{environment}</dd>
            {(
              [
                "backup_point_at",
                "failure_at",
                "restore_started_at",
                "restore_finished_at",
              ] as const
            ).map((field) => (
              <Fact key={field} label={t(`fields.${field}`)} value={formatDateTime(data[field])} />
            ))}
            <dt className="text-ink-muted">{t("recordedLabel")}</dt>
            <dd>
              <span className="num">{formatDateTime(data.created_at) ?? t("notRecorded")}</span>
              {", "}
              <span>{recordedBy}</span>
            </dd>
          </dl>
        </Card>
        <Card title={t("detailObjectivesTitle")} description={t("detailObjectivesBody")}>
          <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
            <Objective
              label={t("colRpo")}
              minutes={data.rpo_minutes}
              target={data.rpo_target_minutes}
              met={data.rpo_met}
            />
            <Objective
              label={t("colRto")}
              minutes={data.rto_minutes}
              target={data.rto_target_minutes}
              met={data.rto_met}
            />
          </dl>
        </Card>
      </div>
      <section aria-labelledby="restore-drill-checks" className="space-y-3">
        <h2 id="restore-drill-checks" className="text-lg font-semibold">
          {t("checksLegend")}
        </h2>
        <DataTableV2
          id="platform.restore-drill.checks"
          stacked
          caption={t("checksLegend")}
          captionHidden
          columns={columns}
          state={{ status: "ready", data: checks }}
          rowKey={(row) => row.code}
          emptyTitle={t("checksEmptyTitle")}
          emptyBody={t("checksEmptyBody")}
        />
      </section>
    </div>
  );
}

function Fact({ label, value }: { label: string; value: string | null | undefined }) {
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="num">{value ?? ""}</dd>
    </>
  );
}

function Objective({
  label,
  minutes,
  target,
  met,
}: {
  label: string;
  minutes: number;
  target: number;
  met: boolean;
}) {
  const t = useTranslations("platform.drills");
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="flex flex-wrap items-center gap-2">
        <span className="num">{t("minutesOf", { minutes, target })}</span>
        <Pill variant={met ? "done" : "negative"} size="sm">
          {met ? t("met") : t("missed")}
        </Pill>
      </dd>
    </>
  );
}
