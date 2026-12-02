"use client";

// Takes its ideas from interior.dev's progress bar and task steps (MIT; see
// ../console/LICENSE-interior); the steps themselves are SchoolOS's own `Steps`.

import { useLocale, useTranslations } from "next-intl";
import { useId, type ReactNode } from "react";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { formatCount } from "@/lib/format";
import { Icon } from "./Icon";

export type JobState = "waiting" | "running" | "done" | "stopped";

/**
 * A job that runs on our servers while the person waits or goes elsewhere: an import, a class's
 * report cards, a message to the whole school.
 *
 *   <JobProgress state="running" title="Checking every row" done={320} total={1200}
 *     unit="rows">You can leave this page.</JobProgress>
 *
 * With `done` and `total` from the API the bar shows how far it is and says it in words. Without
 * them it only moves: it never invents a percentage. `waiting` is in the queue, `stopped`
 * ended early (say why and what to do in the children). Above it, `Steps` shows the whole job.
 *
 * The title is announced when it changes, the count is not (it would never stop talking); it is
 * read with the bar. Under reduced motion the moving bar stands still and the words carry it.
 */
export function JobProgress({
  state,
  title,
  done,
  total,
  children,
  actions,
  className,
}: {
  state: JobState;
  /** What is happening now, in the person's words. */
  title: string;
  done?: number | null;
  total?: number | null;
  children?: ReactNode;
  /** "Stop sending", "Try again". */
  actions?: ReactNode;
  className?: string;
}) {
  const t = useTranslations("ui.job");
  const locale = useLocale() as Locale;
  const titleId = useId();
  const known =
    typeof done === "number" && typeof total === "number" && total > 0
      ? { done: Math.max(0, Math.min(done, total)), total }
      : null;
  const share = state === "done" ? 100 : known ? (known.done / known.total) * 100 : null;
  const count = known
    ? t("count", {
        done: formatCount(known.done, locale) ?? "",
        total: formatCount(known.total, locale) ?? "",
      })
    : null;
  const moving = state === "running" && share === null;
  const value =
    count ?? (state === "waiting" ? t("waiting") : state === "done" ? t("done") : t("working"));
  return (
    <div
      data-job={state}
      className={cn("space-y-3 rounded-xl border border-border bg-surface p-4 sm:p-5", className)}
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <p className="flex min-w-0 items-center gap-2">
          <Icon
            name={
              state === "done"
                ? "checkCircle"
                : state === "stopped"
                  ? "alert"
                  : state === "waiting"
                    ? "clock"
                    : "refresh"
            }
            className={cn(
              "size-4.5 shrink-0",
              state === "done"
                ? "text-success"
                : state === "stopped"
                  ? "text-danger"
                  : "text-accent",
            )}
          />
          <span
            id={titleId}
            role="status"
            aria-live="polite"
            className="min-w-0 font-semibold break-anywhere text-ink"
          >
            {title}
          </span>
        </p>
        {count ? <span className="num text-sm text-ink-muted">{count}</span> : null}
      </div>
      {state === "stopped" && share === null ? null : (
        <div
          role="progressbar"
          aria-labelledby={titleId}
          aria-valuemin={0}
          aria-valuemax={100}
          {...(share === null ? {} : { "aria-valuenow": Math.round(share) })}
          aria-valuetext={value}
        >
          <svg
            aria-hidden="true"
            viewBox="0 0 100 6"
            preserveAspectRatio="none"
            className="block h-2 w-full overflow-hidden rounded-full"
          >
            <rect width={100} height={6} className="fill-chart-track" />
            {moving ? (
              <rect width={30} height={6} className="job-moving fill-accent" data-moving="" />
            ) : share !== null && share > 0 ? (
              <rect
                width={share}
                height={6}
                className={
                  state === "stopped"
                    ? "fill-danger"
                    : state === "done"
                      ? "fill-success"
                      : "fill-accent"
                }
              />
            ) : null}
          </svg>
        </div>
      )}
      {children ? <div className="text-sm text-ink-muted">{children}</div> : null}
      {actions ? (
        <div className="flex flex-wrap gap-2" data-print="hide">
          {actions}
        </div>
      ) : null}
    </div>
  );
}
