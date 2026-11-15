"use client";

import { useTranslations } from "next-intl";
import { Pill } from "@/components/ui/Badge";
import { formatDate } from "@/lib/format";
import { useStudentReplies, type AbsenceReply } from "./data";

/**
 * FP-09 (FR-MSG-071): a parent's tapped answer next to an absence. "On leave" is what the parent
 * says, not leave permission: the school checks. Codes only, never typed text.
 */
export function ReplyChip({ reply }: { reply: Pick<AbsenceReply, "reply_code"> }) {
  const t = useTranslations("insights.replies");
  return (
    <Pill variant={reply.reply_code === "call_me" ? "review" : "progress"} icon="message">
      {t(reply.reply_code)}
    </Pill>
  );
}

/**
 * FP-09 (FR-MSG-072): the answers parents tapped on the absence messages of a flag's days, so
 * staff do not phone a parent who already answered. Nothing is shown when there are none.
 */
export function FlagReplies({
  studentId,
  from,
  to,
  enabled,
}: {
  studentId: string;
  from: string;
  to: string;
  enabled: boolean;
}) {
  const t = useTranslations("insights.replies");
  const replies = useStudentReplies(studentId, from, to, enabled);
  if (replies.length === 0) return null;
  return (
    <div className="space-y-2 rounded-lg border border-border p-4">
      <p className="text-sm font-semibold text-ink">{t("flagTitle")}</p>
      <ul className="space-y-1.5">
        {replies.map((reply, index) => (
          <li key={`${reply.absent_on}:${index}`} className="flex flex-wrap items-center gap-2">
            <span className="num text-sm text-ink-muted">{formatDate(reply.absent_on)}</span>
            <ReplyChip reply={reply} />
          </li>
        ))}
      </ul>
      <p className="text-xs text-ink-subtle">{t("checkNote")}</p>
    </div>
  );
}
