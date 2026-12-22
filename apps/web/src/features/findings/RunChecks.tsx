"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useRef, type ReactNode } from "react";
import { ActionDialog } from "@/components/ui/ActionDialog";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { JobProgress } from "@/components/ui/JobProgress";
import { MetricRow } from "@/components/ui/MetricRow";
import { SelectField } from "@/components/ui/Select";
import { Link } from "@/i18n/navigation";
import type { Locale } from "@/i18n/routing";
import { pollHeaders } from "@/lib/bff/poll";
import { pollFailed, unwrap, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDateTime } from "@/lib/format";
import { formList, type Zod, type Validation } from "@/lib/forms";
import { DQ_KEYS, DQ_WRITE_INVALIDATES, useProfiles, useSectionOptions } from "./data";
import { runPollDelay } from "@/lib/poll-delay";
import type { DqRun, RunStatus } from "./types";

export { runPollDelay };

export function isRunFinished(status: RunStatus): boolean {
  return status === "completed" || status === "failed";
}

function stat(run: DqRun, name: string): number | null {
  const value = run.stats?.[name];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

/**
 * Status of one check run (POST /dq/runs answers 202; GET /dq/runs/{id} until it finishes).
 * Announced politely to screen readers; when it finishes the findings and summary reload.
 */
export function RunProgress({
  runId,
  initial,
  detailed = false,
}: {
  runId: string;
  initial?: DqRun;
  /** The run's own page: the status as a pill and each result count as a figure. */
  detailed?: boolean;
}) {
  const t = useTranslations("findings.run");
  const tc = useTranslations("common");
  const locale = useLocale() as Locale;
  const api = useBffClient("staff");
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: DQ_KEYS.run(runId),
    queryFn: (context) =>
      unwrap(
        api.GET("/api/v1/dq/runs/{run_id}", {
          // The status polls are passive (XB-07).
          headers: pollHeaders(context),
          params: { path: { run_id: runId } },
        }),
      ),
    ...(initial ? { initialData: initial } : {}),
    refetchInterval: (current) => {
      const data = current.state.data;
      if (data && isRunFinished(data.status)) return false;
      // A transient failure keeps polling; any other stops it (XO-08).
      if (pollFailed(current.state)) return false;
      return runPollDelay(current.state.dataUpdateCount);
    },
    retry: 1,
  });
  const run = query.data;
  const finished = run ? isRunFinished(run.status) : false;
  const announced = useRef(false);
  useEffect(() => {
    if (!finished || announced.current) return;
    announced.current = true;
    for (const queryKey of DQ_WRITE_INVALIDATES) {
      void queryClient.invalidateQueries({ queryKey });
    }
  }, [finished, queryClient]);

  const count = (value: number | null) => formatCount(value ?? 0, locale) ?? "0";

  let body: ReactNode;
  if (!run) {
    body = query.isError ? (
      <Alert tone="danger" title={t("loadErrorTitle")}>
        {t("loadErrorBody")}
      </Alert>
    ) : (
      <JobProgress state="waiting" title={t("starting")} />
    );
  } else if (run.status === "queued" || run.status === "running") {
    body = (
      <JobProgress
        state={run.status === "queued" ? "waiting" : "running"}
        title={t(run.status === "queued" ? "queuedTitle" : "runningTitle")}
      >
        {t("backgroundNote")}
      </JobProgress>
    );
  } else if (run.status === "failed") {
    body = (
      <Alert tone="danger" title={t("failedTitle")}>
        <p>{t("failedBody")}</p>
        {run.error_code ? (
          <p className="mt-1 text-xs">{t("errorCode", { code: run.error_code })}</p>
        ) : null}
      </Alert>
    );
  } else {
    body = (
      <Alert tone="success" title={t("completedTitle")}>
        <p>
          {t("completedBody", {
            students: count(stat(run, "students")),
            blockers: stat(run, "blockers") ?? 0,
            warnings: stat(run, "warnings") ?? 0,
          })}
        </p>
        <p className="mt-1">
          {t("changes", {
            new: stat(run, "new") ?? 0,
            reopened: stat(run, "reopened") ?? 0,
            cleared: stat(run, "cleared") ?? 0,
          })}
        </p>
        {run.finished_at ? (
          <p className="mt-1 text-xs">
            {t("finishedAt", { time: formatDateTime(run.finished_at) ?? "" })}
          </p>
        ) : null}
      </Alert>
    );
  }
  const figures =
    detailed && run && run.status === "completed"
      ? (["students", "blockers", "warnings", "new", "reopened", "cleared"] as const).map(
          (name) => ({ name, value: stat(run, name) }),
        )
      : [];
  return (
    <div className="space-y-4">
      {detailed && run ? (
        <p className="flex flex-wrap items-center gap-2 text-sm text-ink-muted">
          <span>{t("statusLabel")}</span>
          <Pill
            variant={
              run.status === "completed"
                ? "done"
                : run.status === "failed"
                  ? "negative"
                  : "progress"
            }
          >
            {t(`statusValue.${run.status}`)}
          </Pill>
        </p>
      ) : null}
      <div role="status" aria-live="polite" aria-atomic="true" className="space-y-3">
        {body}
      </div>
      {figures.length > 0 ? (
        <MetricRow
          label={t("resultsLabel")}
          unavailableLabel={tc("notAvailable")}
          items={figures.map((figure) => ({
            id: figure.name,
            label: t(`stat.${figure.name}`),
            value: figure.value === null ? null : count(figure.value),
          }))}
        />
      ) : null}
    </div>
  );
}

const runSchema = (z: Zod, v: Validation) =>
  z.object({
    profile_key: z
      .string()
      .trim()
      .transform((value) => (value === "" ? null : value)),
    section_ids: z.array(v.uuid).max(100, { error: "invalid" }),
  });

/**
 * "Check now" (FR-DQ-002, US-501): pick sections (none = every student you can see) and,
 * optionally, an export profile such as CISCE registration. Small scopes finish at once; big
 * ones are queued and the bell says when they are done.
 */
export function RunChecksDialog({ defaultProfile }: { defaultProfile?: string | null }) {
  const t = useTranslations("findings.run");
  const tc = useTranslations("common");
  const locale = useLocale();
  const api = useBffClient("staff");
  const profiles = useProfiles();
  const { sections, loading, failed } = useSectionOptions();
  const byClass = new Map<string, typeof sections>();
  for (const section of sections) {
    const list = byClass.get(section.classLabel) ?? [];
    byClass.set(section.classLabel, [...list, section]);
  }
  return (
    <ActionDialog
      triggerLabel={t("open")}
      triggerVariant="primary"
      title={t("title")}
      description={t("description")}
      confirmLabel={t("start")}
      schema={runSchema}
      extra={(form) => ({ section_ids: formList(form, "section_ids") })}
      errorNamespace="findings"
      submit={(data, key) =>
        unwrap(
          api.POST("/api/v1/dq/runs", {
            headers: { "Idempotency-Key": key },
            body: {
              scope: data.section_ids.length > 0 ? { section_ids: data.section_ids } : {},
              profile_key: data.profile_key,
            },
          }),
        )
      }
      renderResult={(run, close) => (
        <>
          <RunProgress runId={run.id} initial={run} />
          <div className="flex flex-wrap justify-end gap-2">
            <Link
              href={`/findings/runs/${run.id}`}
              className="self-center text-sm text-primary underline"
            >
              {t("openRun")}
            </Link>
            <Button variant="secondary" onClick={close}>
              {tc("close")}
            </Button>
          </div>
        </>
      )}
    >
      {(errors) => (
        <>
          <SelectField
            name="profile_key"
            label={t("profile")}
            hint={t("profileHint")}
            error={errors.profile_key}
            defaultValue={defaultProfile ?? ""}
            options={[
              { value: "", label: t("noProfile") },
              ...(profiles.data ?? []).map((profile) => ({
                value: profile.key,
                label: locale === "te" && profile.label_te ? profile.label_te : profile.label_en,
              })),
            ]}
          />
          <fieldset className="space-y-2">
            <legend className="text-sm font-semibold text-ink">{t("sections")}</legend>
            <p className="text-sm text-ink-muted">{t("sectionsHint")}</p>
            {loading ? (
              <p className="text-sm">{tc("loading")}</p>
            ) : failed ? (
              <Alert tone="warning">{tc("classesNotLoaded")}</Alert>
            ) : sections.length === 0 ? (
              <p className="text-sm text-ink-muted">{t("noSections")}</p>
            ) : (
              [...byClass.entries()].map(([classLabel, list]) => (
                <div key={classLabel || "none"} className="flex flex-wrap gap-x-4 gap-y-1">
                  {list.map((section) => (
                    <label
                      key={section.id}
                      className="inline-flex min-h-8 items-center gap-2 text-sm"
                    >
                      <input
                        type="checkbox"
                        name="section_ids"
                        value={section.id}
                        className="size-4"
                      />
                      {section.label}
                    </label>
                  ))}
                </div>
              ))
            )}
          </fieldset>
        </>
      )}
    </ActionDialog>
  );
}
