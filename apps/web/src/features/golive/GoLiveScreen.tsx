"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Checklist, type ChecklistItem, type ChecklistState } from "@/components/form/Checklist";
import { Alert } from "@/components/ui/Alert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { LoadingState } from "@/components/ui/LoadingState";
import { Milestone } from "@/components/ui/Milestone";
import { PageHeader } from "@/components/ui/PageHeader";
import { ProgressRing } from "@/components/ui/ProgressRing";
import { useShellPages } from "@/components/shell/shell-pages";
import { useBffClient } from "@/lib/bff/query";
import { useStaffCan, useStaffMeQuery } from "@/lib/bff/staff-me";
import { useJustDone } from "@/lib/use-feel";
import {
  GOLIVE_FRESH,
  GOLIVE_KEYS,
  GOLIVE_READ,
  countArgs,
  fetchGoLive,
  isStepKey,
  progressOf,
  type GoLiveStatus,
  type GoLiveStep,
  type StepKey,
} from "./data";

const TONE: Record<GoLiveStatus, BadgeTone> = {
  done: "success",
  todo: "warning",
  not_applicable: "neutral",
  restricted: "neutral",
};

/**
 * Go-live checklist (FA-11 school side; FR-ONB-001..020): one line per step, each counted live
 * from the school's records, with its status and the screen that fixes it. Counts only.
 */
export function GoLiveScreen() {
  const t = useTranslations("goLive");
  const tn = useTranslations("school.nav");
  const api = useBffClient("staff");
  const can = useStaffCan();
  const mePending = useStaffMeQuery().isPending;
  const readable = can(GOLIVE_READ);
  const checklist = useQuery({
    queryKey: GOLIVE_KEYS.checklist,
    queryFn: () => fetchGoLive(api),
    enabled: readable,
    retry: false,
    ...GOLIVE_FRESH,
  });
  const items = useItems(checklist.data?.steps ?? []);

  const data = checklist.data;
  const justComplete = useJustDone("go-live", data?.complete);

  const header = (
    <PageHeader
      title={t("title")}
      description={t("description")}
      breadcrumb={[{ label: tn("home"), href: "/" }, { label: t("title") }]}
    />
  );
  if (!mePending && !readable) {
    return (
      <div className="space-y-5">
        {header}
        <Alert tone="info" title={t("noPermissionTitle")}>
          {t("noPermissionBody")}
        </Alert>
      </div>
    );
  }

  const progress = data ? progressOf(data) : null;
  return (
    <div className="space-y-5">
      {header}
      {checklist.isPending ? <LoadingState label={t("loading")} rows={6} /> : null}
      {checklist.isError ? (
        <Alert tone="danger" title={t("loadErrorTitle")}>
          <Button size="sm" variant="secondary" onClick={() => void checklist.refetch()}>
            {t("retry")}
          </Button>
        </Alert>
      ) : null}
      {data && progress ? (
        <section aria-labelledby="golive-steps" className="space-y-3">
          {data.complete ? (
            <Milestone
              celebrate={justComplete}
              title={
                <span id="golive-steps" role="heading" aria-level={2}>
                  {t("progress", { done: progress.done, total: progress.total })}
                </span>
              }
            >
              {t("completeBody")}
            </Milestone>
          ) : (
            <div className="flex flex-wrap items-center gap-4">
              <ProgressRing value={progress.percent} label={t("progressLabel")} />
              <div className="min-w-0 space-y-1">
                <h2 id="golive-steps" className="text-lg font-semibold text-ink">
                  {t("progress", { done: progress.done, total: progress.total })}
                </h2>
                <p className="text-sm text-ink-muted">{t("progressBody")}</p>
              </div>
            </div>
          )}
          <Checklist labelledBy="golive-steps" items={items} />
        </section>
      ) : null}
    </div>
  );
}

const STATE: Record<GoLiveStatus, ChecklistState> = {
  done: "done",
  todo: "todo",
  not_applicable: "off",
  restricted: "locked",
};

/** The steps as checklist lines, in the school's words. */
function useItems(steps: readonly GoLiveStep[]): ChecklistItem[] {
  const t = useTranslations("goLive");
  const canAsk = useStaffCan()("support.ticket.create");
  // A step's button opens its screen only for someone who may open it: the owner's "View" of
  // the students step led to Imports and "no access" (FR-QA5-087). Outside the console (no menu
  // known) every screen counts as reachable.
  const pages = useShellPages();
  const reachable = (href: string) =>
    pages.length === 0 || pages.some((page) => page.href === href.split("?")[0]);
  return steps.flatMap((step) => {
    if (!isStepKey(step.key)) return [];
    const key: StepKey = step.key;
    const title = t(`steps.${key}.title`);
    // FR-WALK-014: fees and Ask wait for SchoolOS, not for the school.
    const waits = step.status === "not_applicable" && step.opened === false;
    const counted = step.status === "done" || step.status === "todo";
    return [
      {
        id: key,
        title,
        state: STATE[step.status],
        status: (
          <Badge tone={TONE[step.status]}>
            {waits ? t("status.not_opened") : t(`status.${step.status}`)}
          </Badge>
        ),
        detail: counted ? t(`steps.${key}.counts`, countArgs(step)) : undefined,
        help:
          step.status === "not_applicable"
            ? waits
              ? t(`notOpenedBody.${key === "fees" ? "fees" : "ask"}`)
              : t("notApplicableBody")
            : step.status === "restricted"
              ? t("restrictedBody")
              : t(`steps.${key}.help`),
        action:
          waits && canAsk ? (
            <ButtonLink href="/support" variant="secondary" size="sm">
              {t("askSupport")}
              <span className="sr-only">: {title}</span>
            </ButtonLink>
          ) : !reachable(step.href) ? undefined : step.status === "todo" ? (
            <ButtonLink href={step.href} variant="secondary" size="sm">
              {t(`steps.${key}.action`)}
            </ButtonLink>
          ) : step.status === "done" ? (
            <ButtonLink href={step.href} variant="ghost" size="sm">
              {t("view")}
              <span className="sr-only">: {title}</span>
            </ButtonLink>
          ) : undefined,
      },
    ];
  });
}
