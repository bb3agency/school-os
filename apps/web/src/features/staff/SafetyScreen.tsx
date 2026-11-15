"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Alert } from "@/components/ui/Alert";
import { Link } from "@/i18n/navigation";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import { STAFF_KEYS, STAFF_PERM, fetchSafety, type SafetyOverview } from "./data";
import { Loading, NoPermission, QueryGate, SafetyPill, StaffHeader, StaffTabs } from "./parts";

type Row = SafetyOverview["items"][number];

/**
 * Staff safety checks (FC-04; FR-STF-017, FR-STF-039): every working person's required checks
 * (police verification and psychometric evaluation by default), the worst first, and how many
 * people working with children have no current clear result. Restricted (`staff.safety.read`);
 * the API audits every view. Status and dates only, never a report's content.
 */
export function SafetyScreen() {
  const t = useTranslations("staffRegister.safety");
  const tk = useTranslations("staffRegister.kind");
  const tc = useTranslations("staffRegister.category");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(STAFF_PERM.safetyRead);
  const overview = useQuery({
    queryKey: STAFF_KEYS.safety,
    queryFn: () => fetchSafety(api),
    enabled: allowed,
    retry: false,
  });
  const header = (
    <StaffHeader
      title={t("title")}
      description={t("description")}
      crumbs={[{ label: t("title") }]}
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  const gate = QueryGate({ query: overview });
  if (gate || !overview.data) {
    return (
      <div className="space-y-5">
        {header}
        {gate}
      </div>
    );
  }
  const data = overview.data;
  const columns: ColumnV2<Row>[] = [
    {
      key: "name",
      stack: "title",
      header: t("colName"),
      cell: (r) => (
        <Link
          href={`/staff-register/${r.staff.id}`}
          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
        >
          {r.staff.full_name}
        </Link>
      ),
    },
    {
      key: "designation",
      header: t("colDesignation"),
      cell: (r) => (
        <span className="break-words">
          {r.staff.designation}
          <span className="block text-xs text-ink-muted">
            {tc(r.staff.category)}
            {r.works_with_children ? ` · ${t("withChildren")}` : ""}
          </span>
        </span>
      ),
    },
    ...data.required_kinds.map((kind) => ({
      key: kind.value,
      header: tk(kind.value as Row["checks"][number]["kind"]),
      cell: (r: Row) => {
        const check = r.checks.find((c) => c.kind === kind.value);
        if (!check) return null;
        return (
          <span className="space-y-1">
            <SafetyPill state={check.state} />
            {check.valid_until ? (
              <span className="num block text-xs text-ink-muted">
                {t("until", { date: formatDate(check.valid_until) ?? "" })}
              </span>
            ) : null}
          </span>
        );
      },
    })),
  ];
  const missing = data.counts.without_clear_checks;
  return (
    <div className="space-y-5">
      {header}
      <StaffTabs active="safety" />
      {missing > 0 ? (
        <Alert tone="warning" title={t("gapTitle", { count: missing })}>
          {t("gapBody")}
        </Alert>
      ) : data.counts.working_with_children > 0 ? (
        <Alert tone="success" title={t("allClearTitle")}>
          {t("allClearBody")}
        </Alert>
      ) : null}
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {(
          [
            ["dueSoon", data.counts.due_soon],
            ["lapsed", data.counts.lapsed],
            ["pending", data.counts.pending],
            ["adverse", data.counts.adverse],
          ] as const
        ).map(([key, value]) => (
          <div key={key} className="rounded-lg border border-line bg-surface p-3">
            <dt className="text-sm text-ink-muted">{t(`counts.${key}`)}</dt>
            <dd className="num mt-1 text-xl font-semibold text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <DataTableV2
        id="staff-safety"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={{ status: "ready", data: data.items }}
        rowKey={(r) => r.staff.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={t("emptyBody")}
      />
      <p className="text-sm text-ink-muted">{t("policyNote", { days: data.due_soon_days })}</p>
    </div>
  );
}
