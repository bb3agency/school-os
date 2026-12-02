"use client";

import { useTranslations } from "next-intl";
import { Timeline, type TimelineItem } from "@/components/ui/Timeline";
import { formatDate, formatDateTime } from "@/lib/format";
import type { FlagAction } from "./data";

/** The intervention log, oldest first: raised, what people did, closed (FR-EW-007). */
export function ActionLog({ actions, label }: { actions: readonly FlagAction[]; label: string }) {
  const t = useTranslations("insights.log");
  const items: TimelineItem[] = actions.map((action) => ({
    id: action.id,
    title: t(`kind.${action.kind}`),
    time: <time dateTime={action.acted_on}>{formatDate(action.acted_on)}</time>,
    body: (
      <>
        {action.note ? (
          <p className="break-words whitespace-pre-line text-ink">{action.note}</p>
        ) : null}
        <p className="text-xs text-ink-subtle">
          {t("by", {
            name: action.by?.display_name ?? t("someone"),
            at: formatDateTime(action.created_at) ?? action.created_at,
          })}
        </p>
      </>
    ),
    status: "done",
  }));
  return <Timeline items={items} label={label} />;
}
