"use client";

import { useLocale, useTranslations } from "next-intl";
import { useId } from "react";
import type { Locale } from "@/i18n/routing";
import { formatCount } from "@/lib/format";
import { deliveredCount, type Broadcast } from "./data";

/** One broadcast's delivery in a line: how many arrived, and the bar. */
export function DeliveryProgress({ broadcast }: { broadcast: Broadcast }) {
  const t = useTranslations("messaging.broadcasts");
  const locale = useLocale() as Locale;
  const labelId = useId();
  const counts = broadcast.counts;
  const delivered = deliveredCount(counts);
  // Everything that no longer waits: handed to WhatsApp, or left out with its reason.
  const handled = Object.entries(counts).reduce((n, [s, c]) => (s === "queued" ? n : n + c), 0);
  const total = Math.max(broadcast.queued, 1);
  const count = (n: number) => formatCount(n, locale) ?? "0";
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap justify-between gap-2 text-sm">
        <span id={labelId} className="font-semibold">
          {t("deliveredOf", { delivered: count(delivered), total: count(broadcast.queued) })}
        </span>
        <span className="text-ink-muted">
          {broadcast.status === "done"
            ? t("finished")
            : t("sendingOf", {
                done: count(handled),
                total: count(broadcast.queued),
              })}
        </span>
      </div>
      <progress aria-labelledby={labelId} className="w-full" max={total} value={delivered}>
        {count(delivered)}
      </progress>
      <p className="text-sm text-ink-muted">
        {t("countsLine", {
          waiting: count(counts.queued ?? 0),
          sent: count(counts.sent ?? 0),
          delivered: count(counts.delivered ?? 0),
          read: count(counts.read ?? 0),
          failed: count((counts.failed ?? 0) + (counts.skipped ?? 0)),
        })}
      </p>
    </div>
  );
}
