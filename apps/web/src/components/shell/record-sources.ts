/**
 * The sources behind the palette's record search (record-search.ts; FR-FIT-120..122, FR-FIT-133):
 * each is the scoped API of its own screen. Loaded with the first search.
 */

import type { ApiClient } from "@schoolos/api-client";
import type { useTranslations } from "next-intl";
import { SEARCH_MAX_RESULTS, type CommandItem } from "@/components/console/CommandPalette";
import type { Locale } from "@/i18n/routing";
import { unwrap } from "@/lib/bff/query";
import { formatDate, formatInr } from "@/lib/format";
import type { RecordSearch } from "./record-search";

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

/** Rows for `query` from every source this person may ask, students first. */
export async function findRecords(
  {
    api,
    t,
    locale,
    records,
  }: {
    api: ApiClient;
    t: Translate;
    locale: Locale;
    records: Omit<RecordSearch, "kind">;
  },
  query: string,
  signal: AbortSignal,
): Promise<CommandItem[]> {
  const paper = paperNumber(query);
  const asked: Promise<CommandItem[]>[] = [];
  const ask = (find: Find, text: string) => asked.push(find(text, signal));
  // "receipt 412" is no child's name: only the papers are asked.
  const named = paper?.paper ?? null;
  if (records.students && named === null) ask(students(api, t), query);
  if (paper && records.receipts && named !== "certificate") {
    ask(receipts(api, t, locale), paper.number);
  }
  if (paper && records.certificates && named !== "receipt") {
    ask(certificates(api, t), paper.number);
  }
  if (records.documents && !paper && query.length >= DOCUMENT_MIN_CHARS) {
    ask(documents(api, t), query);
  }
  const answers = await Promise.allSettled(asked);
  // Students are the main source: when they cannot be asked, the search says so.
  const first = answers[0];
  if (first?.status === "rejected") throw first.reason;
  return answers.flatMap((answer) => (answer.status === "fulfilled" ? answer.value : []));
}
