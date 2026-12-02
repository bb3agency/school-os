"use client";

import type { AnnouncementBrief } from "@schoolos/api-client";
import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useSyncExternalStore } from "react";
import { ExpandableText } from "@/components/ui/ExpandableText";
import { Icon, type IconName } from "@/components/ui/Icon";
import { unwrap, useBffClient } from "@/lib/bff/query";
import { cn } from "@/lib/cn";
import { formatDateTime } from "@/lib/format";

/**
 * Dismissed announcement ids, kept in memory for this browser session (the page is a
 * single-page app: they survive navigation, and a full reload shows banners again). Browser
 * storage is deliberately not used (docs/07 §5.2); ids are not personal data anyway.
 */
const dismissedIds = new Set<string>();
const listeners = new Set<() => void>();
let snapshot: readonly string[] = [];

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

function dismissId(id: string): void {
  dismissedIds.add(id);
  snapshot = [...dismissedIds];
  for (const listener of listeners) listener();
}

/** Tests only. */
export function resetDismissedAnnouncements(): void {
  dismissedIds.clear();
  snapshot = [];
}

interface Tone {
  box: string;
  icon: IconName;
}

const NOTICE: Tone = { box: "border-info-border bg-info-soft text-info-ink", icon: "megaphone" };

const TONE: Record<string, Tone> = {
  info: NOTICE,
  maintenance: { ...NOTICE, icon: "clock" },
  warning: {
    box: "border-warning-border/40 bg-warning-soft text-warning-ink",
    icon: "alert",
  },
  critical: { box: "border-danger/30 bg-danger-soft text-danger", icon: "alert" },
};

const ORDER = ["critical", "warning", "maintenance", "info"];
function rank(severity: string): number {
  const place = ORDER.indexOf(severity);
  return place < 0 ? ORDER.length : place;
}

/**
 * FR-PLT-026 (docs/16 §14): platform announcements for this school, in the UI language
 * (English or Telugu). Each can be dismissed for the rest of the browser session. Loading
 * or failing quietly shows nothing: banners never block school work. It stands above every page of
 * the school, so it is one quiet line on an office PC, never the loudest thing on the screen
 * (FR-UI-051).
 */
export function AnnouncementBanner({
  initial = null,
}: {
  /** The list as the server read it for the first HTML; null: the browser asks for it. */
  initial?: AnnouncementBrief[] | null;
}) {
  const t = useTranslations("school.announcements");
  const locale = useLocale();
  const api = useBffClient("staff");
  const dismissed = useSyncExternalStore(
    subscribe,
    () => snapshot,
    () => snapshot,
  );
  const query = useQuery({
    queryKey: ["staff", "announcements"],
    queryFn: () => unwrap(api.GET("/api/v1/announcements")),
    ...(Array.isArray(initial) ? { initialData: initial } : {}),
    staleTime: 5 * 60_000,
    retry: false,
  });

  // A malformed answer (not a list) shows no banner rather than crashing the shell.
  if (!Array.isArray(query.data)) return null;
  // The most serious first; the API's order within one severity.
  const visible = query.data
    .filter((item) => !dismissed.includes(item.id))
    .sort((a, b) => rank(a.severity) - rank(b.severity));
  if (visible.length === 0) return null;

  return (
    <section aria-label={t("label")} className="mb-4 space-y-2" data-print="hide">
      {visible.map((item) => {
        const title = locale === "te" ? item.title_te : item.title_en;
        const body = locale === "te" ? item.body_te : item.body_en;
        const tone = TONE[item.severity] ?? NOTICE;
        return (
          <div
            key={item.id}
            className={cn(
              "flex items-start gap-2.5 rounded-lg border py-1.5 ps-3 pe-1.5 text-sm",
              tone.box,
            )}
          >
            <Icon name={tone.icon} className="mt-1 size-4.5 shrink-0" />
            {/* Three lines at most (a normal notice on a phone), so a long one does not push the
                day's work off the screen; its end time is never cut. */}
            <div className="min-w-0 flex-1 py-0.5 sm:flex sm:flex-wrap sm:items-baseline sm:gap-x-2">
              <ExpandableText lines={3} label={title} className="min-w-0">
                <span className="font-semibold">{title}</span>{" "}
                <span lang={locale} className="text-ink">
                  {body}
                </span>
              </ExpandableText>
              <p className="num text-xs">
                {t("until", { date: formatDateTime(item.ends_at) ?? "" })}
              </p>
            </div>
            <button
              type="button"
              onClick={() => dismissId(item.id)}
              className="pressable inline-flex min-h-7 shrink-0 items-center rounded-md px-2 font-semibold hover:bg-surface/60 pointer-coarse:min-h-11"
            >
              {t("dismiss")}
              <span className="sr-only">: {title}</span>
            </button>
          </div>
        );
      })}
    </section>
  );
}
