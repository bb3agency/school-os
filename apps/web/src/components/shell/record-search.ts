"use client";

/*
 * Records in the command palette (D72, docs/17 §5.9, invariant 3; FR-FIT-120..122, FR-FIT-133).
 *
 * What an office has in its hand when the phone rings: half a name, the father's name, a mobile
 * number, an admission number, the number on a receipt or a certificate, the subject of a circular.
 * Each source is the scoped API of its own screen and is asked only for people who hold that
 * screen's permission, so the palette never widens what a person can see. Names, numbers and
 * titles travel in request bodies (SEC-008); a receipt or certificate number is no personal data.
 * Rows open the record; they are kept only while the palette is open (never in "Recent" or browser
 * storage).
 */

import { useLocale, useTranslations } from "next-intl";
import { useMemo } from "react";
import type { CommandItem, PaletteSearch } from "@/components/console/CommandPalette";
import type { Locale } from "@/i18n/routing";
import { useBffClient } from "@/lib/bff/query";
import type { SessionKind } from "@/lib/bff/session-client";

/** Which records this person may look for (the school console decides by permission). */
export interface RecordSearch {
  kind: SessionKind;
  students: boolean;
  receipts: boolean;
  certificates: boolean;
  documents: boolean;
}

/**
 * The palette's record search for this person, or undefined when they may look for nothing.
 * Students are the main source: when they cannot be asked, the search says so. Another source that
 * fails only leaves its rows out.
 */
export function useRecordPaletteSearch(records: RecordSearch | null): PaletteSearch | undefined {
  const t = useTranslations("ui.palette");
  const locale = useLocale() as Locale;
  const api = useBffClient(records?.kind ?? "staff");
  const canStudents = records?.students ?? false;
  const canReceipts = records?.receipts ?? false;
  const canCertificates = records?.certificates ?? false;
  const canDocuments = records?.documents ?? false;
  return useMemo(() => {
    const wanted = {
      students: canStudents,
      receipts: canReceipts,
      certificates: canCertificates,
      documents: canDocuments,
    };
    if (!Object.values(wanted).some(Boolean)) return undefined;
    return {
      group: t("groupStudents"),
      groups: [t("groupStudents"), t("groupReceipts"), t("groupCertificates"), t("groupDocuments")],
      messages: {
        loading: t("studentsLoading"),
        empty: t("studentsEmpty"),
        error: t("studentsError"),
        offline: t("studentsOffline"),
      },
      // What it asks loads with the first search, not with every page (NFR-PERF-030).
      run: async (query: string, signal: AbortSignal): Promise<CommandItem[]> => {
        const { findRecords } = await import("./record-sources");
        return findRecords({ api, t, locale, records: wanted }, query, signal);
      },
    };
  }, [api, canCertificates, canDocuments, canReceipts, canStudents, locale, t]);
}
