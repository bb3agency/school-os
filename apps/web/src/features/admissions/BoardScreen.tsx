"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { ApiErrorAlert } from "@/components/ui/ApiErrorAlert";
import { Card } from "@/components/ui/Card";
import { Link } from "@/i18n/navigation";
import { useBffClient } from "@/lib/bff/query";
import { useStaffMe } from "@/lib/bff/staff-me";
import { formatDate } from "@/lib/format";
import {
  ADMISSIONS_KEYS,
  EMPTY_FILTERS,
  OPEN_STAGES,
  fetchOverview,
  searchEnquiries,
  type Enquiry,
} from "./data";
import {
  AdmissionsHeader,
  AdmissionsTabs,
  FollowUpPill,
  HiddenNotice,
  Loading,
  NoPermission,
  isHidden,
  useAdmissionsCan,
} from "./parts";

const SHOWN_PER_STAGE = 12;

/**
 * The pipeline (FR-ENQ-006): open enquiries grouped by stage, the earliest follow-up first, with
 * the stage counts. Moving an enquiry happens on its page (one place for the rules).
 */
export function BoardScreen() {
  const t = useTranslations("admissions.board");
  const ta = useTranslations("admissions");
  const tst = useTranslations("admissions.stage");
  const api = useBffClient("staff");
  const access = useAdmissionsCan();
  const meLoaded = useStaffMe() !== undefined;
  const overview = useQuery({
    queryKey: ADMISSIONS_KEYS.overview(null),
    queryFn: () => fetchOverview(api, null),
    enabled: access.read,
    retry: false,
  });
  // The year the stage counts are for: every year's enquiries under one year's counts gave
  // columns with more names than the number above them.
  const filters = {
    ...EMPTY_FILTERS,
    open_only: true,
    academic_year_id: overview.data?.academic_year_id ?? null,
  };
  const list = useQuery({
    queryKey: [...ADMISSIONS_KEYS.search(filters), "board"],
    queryFn: () => searchEnquiries(api, filters, null, 200),
    enabled: access.read && overview.isSuccess,
    retry: false,
  });
  const header = (
    <AdmissionsHeader
      title={t("title")}
      description={t("description")}
      crumbs={[{ label: t("title") }]}
    />
  );
  if (!meLoaded || (access.read && overview.isPending)) {
    return (
      <div className="space-y-5">
        {header}
        <Loading />
      </div>
    );
  }
  if (!access.read) {
    return (
      <div className="space-y-5">
        {header}
        <NoPermission />
      </div>
    );
  }
  if (!overview.data) {
    return (
      <div className="space-y-5">
        {header}
        {isHidden(overview.error) ? <HiddenNotice /> : <ApiErrorAlert error={overview.error} />}
      </div>
    );
  }
  const counts = overview.data.stage_counts;
  const byStage = new Map<string, Enquiry[]>();
  for (const e of list.data?.data ?? []) {
    byStage.set(e.stage, [...(byStage.get(e.stage) ?? []), e]);
  }
  return (
    <div className="space-y-5">
      {header}
      <AdmissionsTabs active="board" />
      {list.error ? <ApiErrorAlert error={list.error} /> : null}
      <p className="text-sm text-ink-muted">
        {ta("board.closedLine", {
          year:
            overview.data.years.find((y) => y.id === overview.data.academic_year_id)?.label ?? "",
          admitted: counts["admitted"] ?? 0,
          lost: counts["closed_lost"] ?? 0,
        })}
      </p>
      <ol className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4" aria-label={t("title")}>
        {OPEN_STAGES.map((stage) => {
          const items = byStage.get(stage) ?? [];
          const total = counts[stage] ?? 0;
          return (
            <li key={stage}>
              <Card className="h-full">
                <h2 className="flex items-baseline justify-between gap-2 text-sm font-semibold text-ink">
                  <span>{tst(stage)}</span>
                  <span className="num text-ink-muted">{total}</span>
                </h2>
                {items.length ? (
                  <ul className="mt-3 space-y-2">
                    {items.slice(0, SHOWN_PER_STAGE).map((e) => (
                      <li key={e.id} className="text-sm">
                        <Link
                          href={`/admissions/enquiries/${e.id}`}
                          className="font-semibold break-words text-primary underline-offset-4 hover:underline"
                        >
                          {e.child_first_name}
                        </Link>
                        <span className="block text-xs text-ink-muted">
                          {[
                            e.class_label,
                            e.next_follow_up_on ? formatDate(e.next_follow_up_on) : null,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                        <FollowUpPill state={e.follow_up_state} />
                      </li>
                    ))}
                  </ul>
                ) : total === 0 ? (
                  <p className="mt-3 text-sm text-ink-muted">{t("empty")}</p>
                ) : null}
                {/* A busy season can hold more open enquiries than the board reads: a stage
                    whose names are all past them says how many, never "None" (FR-QA5-151). */}
                {total > Math.min(items.length, SHOWN_PER_STAGE) ? (
                  <p className="mt-2 text-xs text-ink-muted">
                    {t("more", { count: total - Math.min(items.length, SHOWN_PER_STAGE) })}
                  </p>
                ) : null}
              </Card>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
