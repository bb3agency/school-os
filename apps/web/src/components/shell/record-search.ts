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

import type { ApiClient } from "@schoolos/api-client";
import { useLocale, useTranslations } from "next-intl";
import { useMemo } from "react";
import {
  SEARCH_MAX_RESULTS,
  type CommandItem,
  type PaletteSearch,
} from "@/components/console/CommandPalette";
import type { Locale } from "@/i18n/routing";
import { unwrap, useBffClient } from "@/lib/bff/query";
import type { SessionKind } from "@/lib/bff/session-client";
import { formatDate, formatInr } from "@/lib/format";

/** Which records this person may look for (the school console decides by permission). */
export interface RecordSearch {
  kind: SessionKind;
  students: boolean;
  receipts: boolean;
  certificates: boolean;
  documents: boolean;
}

/** Rows of the sources beside students: the number names one record, a title a few. */
const NUMBER_ROWS = 3;
const DOCUMENT_ROWS = 4;
/** Shortest text worth asking the documents for. */
const DOCUMENT_MIN_CHARS = 3;

type Paper = "receipt" | "certificate";

const PAPER_WORDS: Readonly<Record<string, Paper>> = {
  receipt: "receipt",
  rct: "receipt",
  bill: "receipt",
  tc: "certificate",
  bonafide: "certificate",
  study: "certificate",
  conduct: "certificate",
  certificate: "certificate",
};
const NUMBER = /^[0-9]{1,9}$/;
const PRINTED = /^[A-Za-z][A-Za-z0-9-]*(\/[A-Za-z0-9-]+)+$/;

/**
 * The number of a paper in what was typed: "412", "receipt 412", "TC no. 38", "RCT/2026-27/000412".
 * `paper` is set when a word says which paper it is. Null: not a number of a paper.
 */
export function paperNumber(text: string): { number: string; paper: Paper | null } | null {
  const words = text
    .trim()
    .split(/\s+/)
    .filter((word) => !/^(no|number|num|#)\.?$/i.test(word));
  const last = words.at(-1) ?? "";
  const named = words.slice(0, -1).map((word) => PAPER_WORDS[word.toLowerCase()]);
  if (named.some((paper) => paper === undefined)) return null;
  const number = last.replace(/^#/, "");
  if (!NUMBER.test(number) && !PRINTED.test(number)) return null;
  return { number, paper: named.find((paper) => paper !== undefined) ?? null };
}

type Translate = ReturnType<typeof useTranslations<"ui.palette">>;
type Find = (query: string, signal: AbortSignal) => Promise<CommandItem[]>;

function students(api: ApiClient, t: Translate): Find {
  return async (query, signal) => {
    const page = await unwrap(
      api.POST("/api/v1/students/search", { body: { query, limit: SEARCH_MAX_RESULTS }, signal }),
    );
    return page.data.map((row) => ({
      id: `student:${row.id}`,
      label: row.display_name ?? t("studentNoName"),
      group: t("groupStudents"),
      href: `/students/${row.id}`,
      hint: [row.class_section, row.admission_no].filter(Boolean).join(" · "),
      icon: "users",
    }));
  };
}

function receipts(api: ApiClient, t: Translate, locale: Locale): Find {
  return async (number, signal) => {
    const page = await unwrap(
      api.GET("/api/v1/fees/receipts", {
        params: { query: { number, limit: NUMBER_ROWS } },
        signal,
      }),
    );
    return page.data.map((row) => ({
      id: `receipt:${row.id}`,
      label: t("receiptRow", { number: row.receipt_number, name: row.student_name }),
      group: t("groupReceipts"),
      href: `/fees/receipts/${row.id}`,
      hint: [formatInr(row.amount, locale), formatDate(row.receipt_date)]
        .filter(Boolean)
        .join(" · "),
      icon: "receipt",
    }));
  };
}

function certificates(api: ApiClient, t: Translate): Find {
  return async (serial_no, signal) => {
    const page = await unwrap(
      api.GET("/api/v1/certificates", {
        params: { query: { serial_no, limit: NUMBER_ROWS } },
        signal,
      }),
    );
    return page.data.map((row) => ({
      id: `certificate:${row.id}`,
      label: [row.serial, row.student_name].filter(Boolean).join(" · "),
      group: t("groupCertificates"),
      href: `/certificates/${row.id}`,
      hint: formatDate(row.issued_at) ?? "",
      icon: "file",
    }));
  };
}

function documents(api: ApiClient, t: Translate): Find {
  return async (query, signal) => {
    const page = await unwrap(
      api.POST("/api/v1/documents/search", {
        body: { query, library: true, limit: DOCUMENT_ROWS },
        signal,
      }),
    );
    return page.data.map((row) => ({
      id: `document:${row.id}`,
      label: row.title,
      group: t("groupDocuments"),
      href: row.doc_type === "circular" ? `/circulars/${row.id}` : `/documents/${row.id}`,
      hint: [row.issuer, formatDate(row.issued_on)].filter(Boolean).join(" · "),
      icon: "folder",
    }));
  };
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
    if (!canStudents && !canReceipts && !canCertificates && !canDocuments) return undefined;
    return {
      group: t("groupStudents"),
      groups: [t("groupStudents"), t("groupReceipts"), t("groupCertificates"), t("groupDocuments")],
      messages: {
        loading: t("studentsLoading"),
        empty: t("studentsEmpty"),
        error: t("studentsError"),
        offline: t("studentsOffline"),
      },
      run: async (query: string, signal: AbortSignal): Promise<CommandItem[]> => {
        const paper = paperNumber(query);
        const asked: Promise<CommandItem[]>[] = [];
        const ask = (find: Find, text: string) => asked.push(find(text, signal));
        // "receipt 412" is no child's name: only the papers are asked.
        const named = paper?.paper ?? null;
        if (canStudents && named === null) ask(students(api, t), query);
        if (paper && canReceipts && named !== "certificate")
          ask(receipts(api, t, locale), paper.number);
        if (paper && canCertificates && named !== "receipt") {
          ask(certificates(api, t), paper.number);
        }
        if (canDocuments && !paper && query.length >= DOCUMENT_MIN_CHARS) {
          ask(documents(api, t), query);
        }
        const answers = await Promise.allSettled(asked);
        const first = answers[0];
        if (first?.status === "rejected") throw first.reason;
        return answers.flatMap((answer) => (answer.status === "fulfilled" ? answer.value : []));
      },
    };
  }, [api, canCertificates, canDocuments, canReceipts, canStudents, locale, t]);
}
