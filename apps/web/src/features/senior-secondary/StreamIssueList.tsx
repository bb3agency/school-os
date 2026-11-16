"use client";

import { useTranslations } from "next-intl";
import type { StreamIssue } from "./data";

/** The school's own stream rules that a student's subjects do not meet (never DQ findings). */
export function StreamIssueList({
  issues,
  names,
}: {
  issues: readonly StreamIssue[];
  names: ReadonlyMap<string, string>;
}) {
  const t = useTranslations("seniorSecondary");
  if (issues.length === 0) return null;
  return (
    <ul className="space-y-0.5 text-sm text-ink-muted">
      {issues.map((issue, index) => {
        const code = issue.code ?? "";
        const subject = code ? `${names.get(code) ?? code} (${code})` : "";
        return (
          <li key={`${issue.reason}:${code}:${index}`}>
            {t(`streamIssue.${issue.reason}`, { subject })}
          </li>
        );
      })}
    </ul>
  );
}
