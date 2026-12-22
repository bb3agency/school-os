"use client";

import { useTranslations } from "next-intl";
import { Pill, type PillVariant } from "@/components/ui/Badge";
import { isValueSource } from "@/features/students/types";
import type { ImportBatch } from "./types";

/*
 * What the home page, the record and the imports pages say about an import, apart from the upload
 * screen (FR-SHW-062).
 */

export const IMPORTS_KEY = ["staff", "imports"] as const;
/** Every list of imports (the imports page and the home's recent imports). */
export const IMPORTS_LIST_KEY = ["staff", "imports", "list"] as const;
/** Workflow pills: busy = in progress, waiting for you = review, added = done. */
const importPill: Record<ImportBatch["status"], PillVariant> = {
  uploaded: "progress",
  parsing: "progress",
  parsed: "review",
  validating: "progress",
  validated: "review",
  committing: "progress",
  committed: "done",
  reverting: "progress",
  reverted: "tag",
  failed: "negative",
};

export function ImportStatusBadge({ status }: { status: ImportBatch["status"] }) {
  const t = useTranslations("imports.status");
  return <Pill variant={importPill[status]}>{t(status)}</Pill>;
}

export function SourceName({ source }: { source: string }) {
  const t = useTranslations("students.sources");
  return <>{isValueSource(source) ? t(source) : source}</>;
}
