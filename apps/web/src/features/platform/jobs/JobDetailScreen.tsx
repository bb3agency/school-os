"use client";

import type { Job } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { Alert } from "@/components/ui/Alert";
import { Pill } from "@/components/ui/Badge";
import { buttonClasses } from "@/components/ui/Button";
import { Card } from "@/components/ui/Card";
import { LoadingState } from "@/components/ui/LoadingState";
import { PageHeader } from "@/components/ui/PageHeader";
import { Value } from "@/components/ui/Value";
import { Link } from "@/i18n/navigation";
import { useApiQuery, useBffClient } from "@/lib/bff/query";
import { formatCount, formatDateTime } from "@/lib/format";
import { translateOr } from "@/lib/i18n-dynamic";
import { MonoTime } from "../pills";
import { JOB_KEYS, JOB_POLL_MS, PROGRESS_FIELDS, fetchJob, jobIsStale, jobTask } from "./data";

const STATUS_PILL = { running: "progress", succeeded: "done", failed: "negative" } as const;

/**
 * One platform job (wave F15; FR-PLT-118..119; docs/16 §8.1): what ran (the monthly invoice
 * run or the audit chain check), its status, when it started and finished, the counts it
 * recorded and its error. A running job is polled until it finishes. Read-only.
 *
 * Any operator may ask; the API shows the job only to the operator who started it and to
 * holders of `platform.audit.read`, and answers 404 otherwise, which the page shows as "not
 * found" with who can open a job. Control-plane data only (task names, counts, times).
 */
export function JobDetailScreen({ jobId }: { jobId: string }) {
  const t = useTranslations("platform.jobs");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const te = useTranslations("errors");
  const api = useBffClient("operator");
  // The polls of a running job are passive (XB-07): a job stuck in running never keeps an
  // unattended operator session signed in.
  const job = useApiQuery(JOB_KEYS.detail(jobId), (context) => fetchJob(api, jobId, context), {
    refetchInterval: (data) =>
      data?.status === "running" && !jobIsStale(data) ? JOB_POLL_MS : false,
  });
  const crumbs = [{ label: tn("dashboard"), href: "/platform" }, { label: t("title") }];

  if (job.status === "loading") return <LoadingState label={tc("loading")} />;
  if (job.status !== "ready") {
    const notFound = job.status === "error" && job.reason === "not_found";
    return (
      <div className="space-y-6">
        <PageHeader breadcrumb={crumbs} title={t("title")} />
        <Alert
          tone={notFound ? "warning" : "danger"}
          title={notFound ? t("notFoundTitle") : tc("loadErrorTitle")}
        >
          {notFound
            ? t("notFoundBody")
            : job.status === "error" && job.reason
              ? te(`load.${job.reason}`)
              : tc("loadErrorBody")}
        </Alert>
        <Link href="/platform" className={buttonClasses("secondary")}>
          {t("backToDashboard")}
        </Link>
      </div>
    );
  }
  return <JobDetail job={job.data} />;
}

function JobDetail({ job }: { job: Job }) {
  const t = useTranslations("platform.jobs");
  const tn = useTranslations("platform.nav");
  const tc = useTranslations("common");
  const locale = useLocale();
  const task = jobTask(job.task_name);
  const title = task
    ? translateOr(t, `taskNames.${task.key}`, "taskUnknown", { task: job.task_name })
    : t("taskUnknown", { task: job.task_name });
  const status = job.status as keyof typeof STATUS_PILL;
  const progress = job.progress ?? {};
  const known: readonly string[] = PROGRESS_FIELDS;
  const fields = [
    ...PROGRESS_FIELDS.filter((key) => key in progress),
    ...Object.keys(progress).filter((key) => !known.includes(key)),
  ];
  const shown = (value: unknown): string | null => {
    if (value === null || value === undefined || value === "") return null;
    if (typeof value === "boolean") return value ? tc("yes") : tc("no");
    if (typeof value === "number") return formatCount(value, locale) ?? String(value);
    return typeof value === "string" ? value : JSON.stringify(value);
  };
  const started = formatDateTime(job.started_at) ?? "";

  return (
    <div className="space-y-6">
      <PageHeader
        eyebrow={t("eyebrow")}
        breadcrumb={[{ label: tn("dashboard"), href: "/platform" }, { label: title }]}
        title={title}
        description={started ? t("startedAt", { when: started }) : undefined}
        badge={
          jobIsStale(job) ? (
            <Pill variant="negative">{t("statuses.stopped")}</Pill>
          ) : status in STATUS_PILL ? (
            <Pill variant={STATUS_PILL[status]}>{t(`statuses.${status}`)}</Pill>
          ) : (
            <Pill variant="tag">{job.status}</Pill>
          )
        }
        actions={
          task ? (
            <Link href={task.href} className={buttonClasses("secondary")}>
              {translateOr(t, `back.${task.key}`, "backToDashboard")}
            </Link>
          ) : undefined
        }
      />
      {jobIsStale(job) ? (
        <Alert tone="warning" title={t("staleTitle")}>
          {t("staleBody")}
        </Alert>
      ) : job.status === "running" ? (
        <Alert tone="info" live title={t("runningTitle")}>
          {t("runningBody")}
        </Alert>
      ) : null}
      {job.error ? (
        <Alert tone="danger" title={t("errorTitle")}>
          <span className="break-words">{job.error}</span>
        </Alert>
      ) : null}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card title={t("factsTitle")}>
          <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
            <dt className="text-ink-muted">{t("colStarted")}</dt>
            <dd>
              <MonoTime value={job.started_at} />
            </dd>
            <dt className="text-ink-muted">{t("colFinished")}</dt>
            <dd>
              {job.finished_at ? (
                <MonoTime value={job.finished_at} />
              ) : (
                <span className="text-ink-muted">{t("notFinished")}</span>
              )}
            </dd>
            <dt className="text-ink-muted">{t("colKey")}</dt>
            <dd>
              <code className="font-mono text-xs break-all">{job.idempotency_key}</code>
            </dd>
            <dt className="text-ink-muted">{t("colId")}</dt>
            <dd>
              <code className="font-mono text-xs break-all">{job.id}</code>
            </dd>
          </dl>
        </Card>
        <Card title={t("progressTitle")}>
          {fields.length === 0 ? (
            <p className="text-sm text-ink-muted">{t("progressEmpty")}</p>
          ) : (
            <dl className="grid grid-cols-label-value gap-x-4 gap-y-3 text-sm">
              {fields.map((key) => (
                <Progress
                  key={key}
                  label={translateOr(t, `progress.${key}`, "progressUnknown", { key })}
                  value={shown(progress[key])}
                />
              ))}
            </dl>
          )}
        </Card>
      </div>
    </div>
  );
}

function Progress({ label, value }: { label: string; value: string | null }) {
  return (
    <>
      <dt className="text-ink-muted">{label}</dt>
      <dd className="num break-words">
        <Value>{value}</Value>
      </dd>
    </>
  );
}
