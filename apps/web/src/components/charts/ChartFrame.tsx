"use client";

/**
 * The frame every SchoolOS chart sits in (docs/17 §4.6a): its name, one sentence that says what
 * the picture shows, the drawing, the key and the same numbers as a table.
 *
 * The drawing is `aria-hidden`. The table is always in the page: out of sight until "Show as
 * table" is pressed, read by screen readers at all times, and printed under the drawing,
 * because paper has no button. Adapted from Arc (uiarc.dev, MIT; see ./LICENSE-arc).
 */

import { useTranslations } from "next-intl";
import { useId, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { Skeleton } from "@/components/ui/LoadingState";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";
import { cn } from "@/lib/cn";
import { FILL, type SeriesSlot } from "./core";

export interface ChartTable {
  /** Column headings; the first names the rows ("Date"). */
  columns: readonly string[];
  rows: readonly { id: string; cells: readonly ReactNode[] }[];
  /** Columns that hold words, not numbers (by index; the first always does). */
  words?: readonly number[];
}

export interface ChartFrameProps {
  /** What the chart shows ("Net collected each day"). Names the figure and its table. */
  title: string;
  /** The card around the chart already shows the title. */
  titleHidden?: boolean;
  /**
   * One plain sentence with the point of the picture ("Highest on 12/11/2026: ₹48,000. No
   * receipts on 3 days."). Always shown: it is the answer for someone in a hurry.
   */
  summary: ReactNode;
  table: ChartTable;
  /** Start with the table open (a report people copy numbers from). */
  tableOpen?: boolean;
  /** Nothing to draw: shows `empty` instead of the drawing, key and table. */
  isEmpty?: boolean;
  empty?: ReactNode;
  /** Keeps the drawing's room while the numbers load. */
  loading?: boolean;
  legend?: ReactNode;
  className?: string;
  children: ReactNode;
}

export function ChartFrame({
  title,
  titleHidden = false,
  summary,
  table,
  tableOpen = false,
  isEmpty = false,
  empty,
  loading = false,
  legend,
  className,
  children,
}: ChartFrameProps) {
  const t = useTranslations("ui.chart");
  const [open, setOpen] = useState(tableOpen);
  const id = useId();
  const titleId = `${id}-title`;
  const tableId = `${id}-table`;
  if (loading) {
    return (
      <div role="status" className={cn("load-delay space-y-3", className)}>
        <span className="sr-only">{t("loading", { title })}</span>
        <Skeleton className="h-5 w-2/3 rounded-sm" />
        <Skeleton className="h-44 rounded-lg" />
      </div>
    );
  }
  const heading = (
    <figcaption
      id={titleId}
      className={titleHidden ? "sr-only" : "text-sm font-semibold break-anywhere text-ink"}
    >
      {title}
    </figcaption>
  );
  if (isEmpty) {
    return (
      <figure aria-labelledby={titleId} className={cn("min-w-0 space-y-2", className)}>
        {heading}
        <p className="rounded-lg border border-dashed border-border-soft px-4 py-8 text-center text-sm text-ink-muted">
          {empty ?? t("empty")}
        </p>
      </figure>
    );
  }
  const words = table.words ?? [];
  const isNumber = (column: number) => column > 0 && !words.includes(column);
  const data = (
    <Table density="compact">
      <caption className="sr-only">{title}</caption>
      <THead>
        <Tr>
          {table.columns.map((column, index) => (
            <Th key={column} numeric={isNumber(index)}>
              {column}
            </Th>
          ))}
        </Tr>
      </THead>
      <TBody>
        {table.rows.map((row) => (
          <Tr key={row.id}>
            {row.cells.map((cell, index) => (
              <Td key={index} numeric={isNumber(index)}>
                {cell}
              </Td>
            ))}
          </Tr>
        ))}
      </TBody>
    </Table>
  );
  return (
    <figure aria-labelledby={titleId} className={cn("relative min-w-0 space-y-3", className)}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0 flex-1 basis-56 space-y-0.5">
          {heading}
          <p className="text-sm break-anywhere text-ink-muted">{summary}</p>
        </div>
        <Button
          variant="ghost"
          size="sm"
          data-print="hide"
          aria-expanded={open}
          aria-controls={tableId}
          onClick={() => setOpen((value) => !value)}
          className="-mt-1 shrink-0"
        >
          {open ? t("hideTable") : t("showTable")}
          <span className="sr-only">: {title}</span>
        </Button>
      </div>
      <div aria-hidden="true" className="relative" data-chart="">
        {children}
      </div>
      {legend}
      <div id={tableId} className={open ? undefined : "sr-only print:not-sr-only"}>
        {open ? <TableScroll label={title}>{data}</TableScroll> : data}
      </div>
    </figure>
  );
}

/** The key under a chart: the same mark as in the drawing, then its words. */
export function ChartLegend({
  items,
}: {
  items: readonly { id: string; label: ReactNode; mark: ReactNode }[];
}) {
  return (
    <ul
      aria-hidden="true"
      className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-muted"
      data-legend=""
    >
      {items.map((item) => (
        <li key={item.id} className="inline-flex min-w-0 items-center gap-1.5">
          {item.mark}
          <span className="min-w-0 break-anywhere">{item.label}</span>
        </li>
      ))}
    </ul>
  );
}

/** A readout's words: the number first, then what it is (the key already names the series). */
export function ReadoutBody({
  name,
  rows,
}: {
  name: string;
  rows: readonly { id: string; label: string; text: string; slot: SeriesSlot }[];
}) {
  return (
    <>
      <p className="num break-anywhere text-ink-muted">{name}</p>
      {rows.map((row) => (
        <p key={row.id} className="flex items-baseline gap-1.5">
          {rows.length > 1 ? (
            <svg viewBox="0 0 8 8" className="size-2 shrink-0">
              <rect width={8} height={8} rx={1.5} className={FILL[row.slot]} />
            </svg>
          ) : null}
          <span className="num text-sm font-semibold">{row.text}</span>
          {rows.length > 1 ? <span className="text-ink-muted">{row.label}</span> : null}
        </p>
      ))}
    </>
  );
}
