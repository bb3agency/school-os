"use client";

import { useTranslations } from "next-intl";
import { Suspense, lazy, useState } from "react";
import { DataTableV2, type ColumnV2 } from "@/components/console";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Link } from "@/i18n/navigation";
import { useStaffCan, useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import type { Loadable } from "@/lib/loadable";
import { PTM_PERM, formatSlot, totals, usePtmEvents, type PtmEvent } from "./data";

/** Once a term, and for the office only: it comes with its button. */
const PlanDialog = lazy(() =>
  import("./PlanDialog").then((module) => ({ default: module.PlanDialog })),
);

function items(state: Loadable<{ items: PtmEvent[] }>): Loadable<readonly PtmEvent[]> {
  return state.status === "ready" ? { status: "ready", data: state.data.items } : state;
}

/**
 * Parent-teacher meetings (wave F7; FR-PTM-005, FR-PTM-030): this year's meetings with the
 * sections you reach, how many families have a slot and how many came. The office plans a
 * meeting; class teachers see their own sections.
 */
export function PtmScreen() {
  const t = useTranslations("ptm");
  const tc = useTranslations("common");
  const tn = useTranslations("school.nav");
  const tp = useTranslations("ptm.periods");
  const can = useStaffCan();
  const meLoaded = useStaffMe() !== undefined;
  const allowed = can(PTM_PERM.read);
  const manage = can(PTM_PERM.manage);
  const [planning, setPlanning] = useState(false);
  const events = usePtmEvents(allowed);

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
      actions={
        manage ? (
          <Button variant="primary" onClick={() => setPlanning(true)}>
            {t("planButton")}
          </Button>
        ) : undefined
      }
    />
  );
  if (!meLoaded) {
    return (
      <div className="space-y-5">
        {header}
        <LoadingState label={tc("loading")} />
      </div>
    );
  }
  if (!allowed) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }

  const columns: ColumnV2<PtmEvent>[] = [
    {
      key: "meeting",
      stack: "title",
      header: t("colMeeting"),
      cell: (e) => (
        <Link
          href={`/ptm/${e.id}`}
          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
        >
          {e.title}
        </Link>
      ),
    },
    {
      key: "when",
      header: t("colWhen"),
      cell: (e) => (
        <span className="num text-sm whitespace-nowrap">
          {formatDate(e.held_on)}, {formatSlot(e.starts_at)} – {formatSlot(e.ends_at)}
        </span>
      ),
    },
    { key: "period", header: t("colPeriod"), cell: (e) => tp(e.period as "T1") },
    {
      key: "families",
      header: t("colFamilies"),
      numeric: true,
      cell: (e) => {
        const sum = totals(e.sections);
        return (
          <span className="num text-sm whitespace-nowrap">
            {t("familiesValue", { slots: sum.slots, students: sum.students, came: sum.came })}
          </span>
        );
      },
    },
    {
      key: "status",
      header: t("colStatus"),
      cell: (e) =>
        e.status === "cancelled" ? (
          <Pill variant="tag">{t("status.cancelled")}</Pill>
        ) : (
          <Pill variant="progress">{t("status.planned")}</Pill>
        ),
    },
  ];

  return (
    <div className="space-y-5">
      {header}
      <DataTableV2
        id="ptm-events"
        stacked
        caption={t("title")}
        captionHidden
        columns={columns}
        state={items(events)}
        rowKey={(e) => e.id}
        emptyTitle={t("emptyTitle")}
        emptyBody={manage ? t("emptyBodyManage") : t("emptyBody")}
      />
      {planning ? (
        <Suspense fallback={null}>
          <PlanDialog onClose={() => setPlanning(false)} />
        </Suspense>
      ) : null}
    </div>
  );
}
