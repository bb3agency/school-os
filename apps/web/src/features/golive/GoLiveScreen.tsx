"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Badge, type BadgeTone } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { Milestone } from "@/components/ui/Milestone";
import { PageHeader } from "@/components/ui/PageHeader";
import { ProgressRing } from "@/components/ui/ProgressRing";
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
          <ol className="grid gap-3">
            {data.steps.map((step) =>
              isStepKey(step.key) ? (
                <li key={step.key}>
                  <StepRow step={step} stepKey={step.key} />
                </li>
              ) : null,
            )}
          </ol>
        </section>
      ) : null}
    </div>
  );
}

function StepRow({ step, stepKey }: { step: GoLiveStep; stepKey: StepKey }) {
  const t = useTranslations("goLive");
  const title = t(`steps.${stepKey}.title`);
  const canAsk = useStaffCan()("support.ticket.create");
  // FR-WALK-014: fees and Ask wait for SchoolOS, not for the school.
  const waits = step.status === "not_applicable" && step.opened === false;
  return (
    <Card className="flex flex-wrap items-start justify-between gap-3 p-4">
      <div className="min-w-0 flex-[1_1_20rem] space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="font-semibold text-ink">{title}</h3>
          <Badge tone={TONE[step.status]}>
            {waits ? t("status.not_opened") : t(`status.${step.status}`)}
          </Badge>
        </div>
        {step.status === "done" || step.status === "todo" ? (
          <p className="num text-sm text-ink">{t(`steps.${stepKey}.counts`, countArgs(step))}</p>
        ) : null}
        <p className="text-sm text-ink-muted">
          {step.status === "not_applicable"
            ? waits
              ? t(`notOpenedBody.${stepKey === "fees" ? "fees" : "ask"}`)
              : t("notApplicableBody")
            : step.status === "restricted"
              ? t("restrictedBody")
              : t(`steps.${stepKey}.help`)}
        </p>
      </div>
      {waits && canAsk ? (
        <ButtonLink href="/support" variant="secondary" size="sm">
          {t("askSupport")}
          <span className="sr-only">: {title}</span>
        </ButtonLink>
      ) : null}
      {step.status === "todo" ? (
        <ButtonLink href={step.href} variant="secondary" size="sm">
          {t(`steps.${stepKey}.action`)}
        </ButtonLink>
      ) : step.status === "done" ? (
        <ButtonLink href={step.href} variant="ghost" size="sm">
          {t("view")}
          <span className="sr-only">: {title}</span>
        </ButtonLink>
      ) : null}
    </Card>
  );
}
