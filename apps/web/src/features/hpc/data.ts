"use client";

import type { ApiClient, components } from "@schoolos/api-client";
import { useRef } from "react";
import { runPollDelay } from "@/lib/poll-delay";
import { pollHeaders } from "@/lib/bff/poll";
import { unwrap, useApiQuery, useBffClient } from "@/lib/bff/query";
import type { Loadable } from "@/lib/loadable";

/**
 * Holistic progress cards for Classes I-VIII (FT-05; ADR-0066; FR-HPC-001..FR-HPC-040) through
 * the BFF. Formats per class need `hpc.setup`; keying in entries `hpc.record`; generating
 * `hpc.generate`; approving `hpc.approve`; reading `hpc.read`. These values only decide what the
 * screens offer; the API checks every call (404 outside the caller's sections, 404
 * `module_hidden` while the school's switch `hpc_enabled` is off).
 */

type S = components["schemas"];
export type HpcFormat = S["HpcFormatOut"];
export type HpcFormats = S["HpcFormatsOut"];
export type HpcPart = S["HpcPartOut"];
export type ClassFormats = S["HpcClassFormatsOut"];
export type ClassFormat = S["HpcClassFormatOut"];
export type Grid = S["HpcGridOut"];
export type GridItem = S["HpcItemOut"];
export type EntryIn = S["HpcEntryIn"];
export type EntriesWriteOut = S["HpcEntriesWriteOut"];
export type Progress = S["HpcProgressOut"];
export type Batch = S["HpcBatchDetailOut"];
export type Card = S["HpcCardOut"];
export type PartKey = S["HpcEntriesWrite"]["part"];

export const HPC_PERM = {
  read: "hpc.read",
  record: "hpc.record",
  setup: "hpc.setup",
  generate: "hpc.generate",
  approve: "hpc.approve",
  settings: "tenant.settings.manage",
} as const;

export const HPC_ANY = [
  HPC_PERM.read,
  HPC_PERM.record,
  HPC_PERM.setup,
  HPC_PERM.generate,
  HPC_PERM.approve,
] as const;

export const HPC_KEYS = {
  all: ["staff", "hpc"] as const,
  formats: ["staff", "hpc", "formats"] as const,
  classFormats: (yearId: string) => ["staff", "hpc", "class-formats", yearId] as const,
  grid: (sectionId: string, term: string, part: string, domain: string) =>
    ["staff", "hpc", "grid", sectionId, term, part, domain] as const,
  progress: (sectionId: string, term: string) =>
    ["staff", "hpc", "progress", sectionId, term] as const,
  batches: ["staff", "hpc", "batch"] as const,
  batch: (batchId: string) => ["staff", "hpc", "batch", batchId] as const,
};

export function ifMatch(version: number): string {
  return `W/"${version}"`;
}

export function useFormats(enabled: boolean): Loadable<HpcFormats> {
  const api = useBffClient("staff");
  return useApiQuery(HPC_KEYS.formats, () => unwrap(api.GET("/api/v1/hpc/formats")), {
    enabled,
  });
}

export function useClassFormats(yearId: string | null): Loadable<ClassFormats> {
  const api = useBffClient("staff");
  return useApiQuery(
    HPC_KEYS.classFormats(yearId ?? ""),
    () =>
      unwrap(
        api.GET("/api/v1/academic-years/{year_id}/hpc-formats", {
          params: { path: { year_id: yearId ?? "" } },
        }),
      ),
    { enabled: yearId !== null },
  );
}

export function useGrid(
  sectionId: string,
  term: string,
  part: string,
  domain: string,
): Loadable<Grid> {
  const api = useBffClient("staff");
  return useApiQuery(
    HPC_KEYS.grid(sectionId, term, part, domain),
    () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/hpc/entries", {
          params: { path: { section_id: sectionId }, query: { term, part, domain } },
        }),
      ),
    { enabled: sectionId !== "" && term !== "" && part !== "" && domain !== "" },
  );
}

export function useProgress(sectionId: string, term: string): Loadable<Progress> {
  const api = useBffClient("staff");
  return useApiQuery(
    HPC_KEYS.progress(sectionId, term),
    () =>
      unwrap(
        api.GET("/api/v1/sections/{section_id}/hpc/progress", {
          params: { path: { section_id: sectionId }, query: { term } },
        }),
      ),
    { enabled: sectionId !== "" && term !== "" },
  );
}

/**
 * Pause before reading an approved batch again while the print workers make its card PDFs
 * (2 s, 3 s, 4.5 s … at most 15 s; XO-03; FR-HPC-026). Tests shorten it.
 */
let batchPollDelay: (attempt: number) => number = runPollDelay;
export function setHpcBatchPollDelayForTesting(delay: ((attempt: number) => number) | null) {
  batchPollDelay = delay ?? runPollDelay;
}

/** True while an approved batch still has a card whose PDF is being made. */
export function pdfsPending(batch: Batch | undefined): boolean {
  return batch?.status === "approved" && batch.items.some((card) => card.pdf_status === "queued");
}

export function useBatch(batchId: string | null): Loadable<Batch> {
  const api = useBffClient("staff");
  const polls = useRef(0);
  return useApiQuery(
    HPC_KEYS.batch(batchId ?? ""),
    (context) =>
      unwrap(
        api.GET("/api/v1/hpc-batches/{hpc_batch_id}", {
          // The PDF polls after approval are passive (XB-07).
          headers: pollHeaders(context),
          params: { path: { hpc_batch_id: batchId ?? "" } },
        }),
      ),
    {
      enabled: batchId !== null,
      // Approving queues one PDF per card on the print workers: read the batch again until
      // every card shows ready or failed, so Download appears without a reload.
      refetchInterval: (current) => {
        if (!pdfsPending(current)) {
          polls.current = 0;
          return false;
        }
        polls.current += 1;
        return batchPollDelay(polls.current - 1);
      },
    },
  );
}

export function setClassFormat(
  api: ApiClient,
  yearId: string,
  classId: string,
  formatKey: string,
  version: number,
): Promise<ClassFormat> {
  return unwrap(
    api.PUT("/api/v1/academic-years/{year_id}/classes/{class_id}/hpc-format", {
      params: { path: { year_id: yearId, class_id: classId } },
      headers: { "If-Match": ifMatch(version) },
      body: { format_key: formatKey },
    }),
  );
}

export function saveEntries(
  api: ApiClient,
  sectionId: string,
  term: string,
  part: PartKey,
  domain: string,
  entries: readonly EntryIn[],
  idempotencyKey: string,
): Promise<EntriesWriteOut> {
  // ADR-0078 (FR-HPC-041, FR-HPC-045): one key per version of what was typed, so a retry after
  // a lost answer is replayed by the school instead of refused as changed (412).
  return unwrap(
    api.PUT("/api/v1/sections/{section_id}/hpc/entries", {
      params: { path: { section_id: sectionId } },
      headers: { "Idempotency-Key": idempotencyKey },
      body: { term, part, domain, entries: [...entries] },
    }),
  );
}

export function generateCards(
  api: ApiClient,
  sectionId: string,
  term: string,
  idempotencyKey: string,
): Promise<Batch> {
  return unwrap(
    api.POST("/api/v1/sections/{section_id}/hpc-cards", {
      params: { path: { section_id: sectionId } },
      headers: { "Idempotency-Key": idempotencyKey },
      body: { term },
    }),
  );
}

export function approveBatch(api: ApiClient, batch: Batch): Promise<Batch> {
  return unwrap(
    api.POST("/api/v1/hpc-batches/{hpc_batch_id}/approve", {
      params: { path: { hpc_batch_id: batch.id } },
      headers: { "If-Match": ifMatch(batch.version) },
    }),
  );
}

export function retryPdf(api: ApiClient, cardId: string): Promise<Card> {
  return unwrap(
    api.POST("/api/v1/hpc-cards/{hpc_card_id}/render", {
      params: { path: { hpc_card_id: cardId } },
    }),
  );
}

export function downloadUrl(api: ApiClient, cardId: string): Promise<S["HpcDownloadOut"]> {
  return unwrap(
    api.GET("/api/v1/hpc-cards/{hpc_card_id}/download-url", {
      params: { path: { hpc_card_id: cardId } },
    }),
  );
}

export function batchPrintHref(batchId: string): string {
  return `/bff/api/v1/hpc-batches/${batchId}/print`;
}

export function cardPrintHref(cardId: string): string {
  return `/bff/api/v1/hpc-cards/${cardId}/print`;
}

// --- the entry grid (FR-HPC-011..FR-HPC-013) -----------------------------------------------------

/** A cell's key in the grid's draft map. */
export function cellKey(studentId: string, itemKey: string): string {
  return `${studentId}|${itemKey}`;
}

/** What a cell holds: a level (level items) or a text (text items); null is empty. */
export type CellValue = number | string | null;

export interface StoredCell {
  value: CellValue;
  version: number;
}

/** The stored value and version of every cell of the grid (empty cells are absent). */
export function storedCells(grid: Grid): Map<string, StoredCell> {
  const out = new Map<string, StoredCell>();
  for (const row of grid.students) {
    for (const cell of row.cells) {
      out.set(cellKey(row.student.student_id, cell.item_key), {
        value: cell.level ?? cell.text ?? null,
        version: cell.version,
      });
    }
  }
  return out;
}

/**
 * The cells whose draft differs from what was stored, as save entries with the version the
 * grid read (the API answers 412 when someone changed one meanwhile). An empty draft clears.
 */
export function changedEntries(
  grid: Grid,
  stored: ReadonlyMap<string, StoredCell>,
  drafts: Readonly<Record<string, CellValue>>,
): EntryIn[] {
  const types = new Map(grid.items.map((i) => [i.key, i.type]));
  const out: EntryIn[] = [];
  for (const [key, raw] of Object.entries(drafts)) {
    const [studentId, itemKey] = key.split("|");
    if (!studentId || !itemKey) continue;
    const type = types.get(itemKey);
    if (type === undefined) continue;
    const before = stored.get(key);
    const value = typeof raw === "string" ? raw.trim() || null : raw;
    if (value === (before?.value ?? null)) continue;
    const entry: EntryIn = {
      student_id: studentId,
      item_key: itemKey,
      expected_version: before?.version ?? 0,
    };
    if (value !== null) {
      if (type === "level") entry.level = Number(value);
      else entry.text = String(value);
    }
    out.push(entry);
  }
  return out;
}

/** The level a key press chooses (1..n on the number row or keypad), or null. */
export function levelFromKey(key: string, levels: number): number | null {
  if (!/^[1-9]$/.test(key)) return null;
  const value = Number(key);
  return value <= levels ? value : null;
}

/** The cell an arrow key moves to in a grid of `rows` x `cols` (stays inside). */
export function moveCell(
  row: number,
  col: number,
  key: string,
  rows: number,
  cols: number,
): [number, number] | null {
  switch (key) {
    case "ArrowUp":
      return [Math.max(0, row - 1), col];
    case "ArrowDown":
    case "Enter":
      return [Math.min(rows - 1, row + 1), col];
    case "ArrowLeft":
      return [row, Math.max(0, col - 1)];
    case "ArrowRight":
      return [row, Math.min(cols - 1, col + 1)];
    default:
      return null;
  }
}

/** Every (part, domain) pair of a format in card order, for the domain picker. */
export function domainsOf(
  format: HpcFormat,
): { part: HpcPart; domain: HpcPart["domains"][number] }[] {
  return format.parts.flatMap((part) => part.domains.map((domain) => ({ part, domain })));
}
