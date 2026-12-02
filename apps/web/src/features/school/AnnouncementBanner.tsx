"use client";

import { useQuery } from "@tanstack/react-query";
import { useLocale, useTranslations } from "next-intl";
import { useSyncExternalStore } from "react";
import { Alert, type AlertTone } from "@/components/ui/Alert";
import { Button } from "@/components/ui/Button";
import { ExpandableText } from "@/components/ui/ExpandableText";
import { unwrap, useBffClient } from "@/lib/bff/query";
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

const TONE: Record<string, AlertTone> = {
  info: "info",
  maintenance: "info",
  warning: "warning",
  critical: "danger",
};

const ORDER = ["critical", "warning", "maintenance", "info"];
function rank(severity: string): number {
  const place = ORDER.indexOf(severity);
  return place < 0 ? ORDER.length : place;
}

/**
 * FR-PLT-026 (docs/16 §14): platform announcements for this school, in the UI language
 * (English or Telugu). Each can be dismissed for the rest of the browser session. Loading
 * or failing quietly shows nothing: banners never block school work.
 */
export function AnnouncementBanner() {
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
    <section aria-label={t("label")} className="mb-6 space-y-3" data-print="hide">
      {visible.map((item) => {
        const title = locale === "te" ? item.title_te : item.title_en;
        const body = locale === "te" ? item.body_te : item.body_en;
        return (
          <Alert
            key={item.id}
            tone={TONE[item.severity] ?? "info"}
            title={title}
            aside={
              <Button size="sm" variant="ghost" onClick={() => dismissId(item.id)}>
                {t("dismiss")}
                <span className="sr-only">: {title}</span>
              </Button>
            }
          >
            {/* Two lines, so a long notice does not push the day's work off the screen. */}
            <div lang={locale}>
              <ExpandableText lines={2} label={title}>
                {body}
              </ExpandableText>
            </div>
            <p className="num mt-1 text-xs">
              {t("until", { date: formatDateTime(item.ends_at) ?? "" })}
            </p>
          </Alert>
        );
      })}
    </section>
  );
}
