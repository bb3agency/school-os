"use client";

import type { ApiClient, Job } from "@schoolos/api-client";
import { pollHeaders } from "@/lib/bff/poll";
import { unwrap } from "@/lib/bff/query";

/**
 * Platform jobs (wave F15; FR-PLT-118..119; docs/16 §8.1 `GET /platform/jobs/{job_id}`): the
 * monthly invoice run and the platform audit chain check record a `platform.job_runs` row.
 * A job is shown to the operator who started it and to holders of `platform.audit.read`; the
 * API answers 404 to anyone else. Control-plane data only: task names, counts and times.
 */

export const JOB_KEYS = {
  detail: (id: string) => ["operator", "jobs", id] as const,
};

/** The tasks the control plane records, with their translation key and the page they serve. */
export const JOB_TASKS = {
  "billing.generate_invoices": { key: "generateInvoices", href: "/platform/invoices" },
  "platform.audit_verify": { key: "auditVerify", href: "/platform/audit" },
} as const;

/** The progress fields each task writes, in the order shown. Others follow as recorded. */
export const PROGRESS_FIELDS = [
  "due",
  "generated",
  "failed",
  "ok",
  "checked",
  "first_bad_seq",
  "reason",
] as const;

/** Statuses written by `platform.repository.start_job` and the two tasks. */
export const JOB_STATUSES = ["running", "succeeded", "failed"] as const;

/** Poll a running job every few seconds; stop once it has finished. */
export const JOB_POLL_MS = 5_000;

export function jobTask(taskName: string) {
  return (JOB_TASKS as Record<string, { key: string; href: string } | undefined>)[taskName];
}

/** The page of one job (any operator; 404 unless its creator or `platform.audit.read`). */
export function jobHref(jobId: string): string {
  return `/platform/jobs/${jobId}`;
}

export function fetchJob(
  api: ApiClient,
  jobId: string,
  context?: Parameters<typeof pollHeaders>[0],
): Promise<Job> {
  return unwrap(
    api.GET("/api/v1/platform/jobs/{job_id}", {
      // Polls after the first load are passive (XB-07).
      headers: context ? pollHeaders(context) : {},
      params: { path: { job_id: jobId } },
    }),
  );
}
