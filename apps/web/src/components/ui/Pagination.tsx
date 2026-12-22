"use client";

import { useLocale, useTranslations } from "next-intl";
import { useId } from "react";
import type { Locale } from "@/i18n/routing";
import { cn } from "@/lib/cn";
import { formatCount } from "@/lib/format";
import { Icon } from "./Icon";

export interface PaginationProps {
  /** First and last row number on this page (1-based), for "1–50 of 1,240". */
  from: number;
  to: number;
  /** Total rows when the API returns it; cursor lists leave it out ("1–50"). */
  total?: number | null;
  /** The page is loading: the range says "Loading…", never "No rows". */
  loading?: boolean;
  hasPrevious: boolean;
  hasNext: boolean;
  onPrevious: () => void;
  onNext: () => void;
  /** Rows per page and its choices (25/50/100); omit both to hide the choice. */
  pageSize?: number;
  pageSizes?: readonly number[];
  onPageSizeChange?: (size: number) => void;
  /** Name of the navigation landmark when a page has more than one list ("Pages of notices"). */
  label?: string;
  className?: string;
}

/**
 * Server-side paging under a table (docs/17 §4.3): the range shown, rows per page and
 * Previous/Next. Works with cursor APIs (no page numbers needed). The range is a polite
 * live region, so a keyboard user hears where they landed after Next.
 *
 * The controls are not printed. A table with more pages says on paper that it holds only these
 * rows (FR-DDA-190): a printed page of 50 students was read as the whole list.
 */
export function Pagination({
  from,
  to,
  total = null,
  loading = false,
  hasPrevious,
  hasNext,
  onPrevious,
  onNext,
  pageSize,
  pageSizes,
  onPageSizeChange,
  label,
  className,
}: PaginationProps) {
  const t = useTranslations("ui.pagination");
  const tCommon = useTranslations("common");
  const locale = useLocale() as Locale;
  const sizeId = useId();
  const number = (value: number) => formatCount(value, locale) ?? String(value);
  const range = loading
    ? tCommon("loading")
    : to < from
      ? t("none")
      : total === null
        ? t("range", { from: number(from), to: number(to) })
        : t("rangeOf", { from: number(from), to: number(to), total: number(total) });
  const button =
    "pressable inline-flex min-h-9 items-center justify-center gap-1.5 rounded-md border border-border-soft bg-surface px-3 text-sm font-semibold text-ink hover:bg-surface-muted disabled:cursor-not-allowed disabled:opacity-50 pointer-coarse:min-h-11";
  return (
    <>
      {!loading && to >= from && (hasPrevious || hasNext) ? (
        <p className="hidden text-sm font-semibold print:block">
          {t("printPartial", { from: number(from), to: number(to) })}
        </p>
      ) : null}
      <nav
        aria-label={label ?? t("label")}
        className={cn("flex flex-wrap items-center justify-between gap-3 text-sm", className)}
        data-print="hide"
      >
        <p aria-live="polite" className="num text-ink-muted">
          {range}
        </p>
        {/* Phones: Previous and Next share the width (thumb-sized, docs/17 §5.7). */}
        <div className="flex flex-wrap items-center gap-2 max-sm:w-full">
          {pageSize && pageSizes && onPageSizeChange ? (
            <span className="inline-flex items-center gap-2">
              <label htmlFor={sizeId} className="text-ink-muted">
                {t("rowsPerPage")}
              </label>
              <select
                id={sizeId}
                value={pageSize}
                onChange={(event) => onPageSizeChange(Number(event.target.value))}
                className="select-chevron min-h-9 rounded-md border border-border-control bg-surface ps-2.5 pe-8 text-sm text-ink pointer-coarse:min-h-11 pointer-coarse:text-base"
              >
                {pageSizes.map((size) => (
                  <option key={size} value={size}>
                    {size}
                  </option>
                ))}
              </select>
            </span>
          ) : null}
          <span className="flex gap-2 max-sm:w-full max-sm:[&>*]:flex-1">
            <button type="button" className={button} disabled={!hasPrevious} onClick={onPrevious}>
              <Icon name="chevronLeft" className="size-4" />
              {t("previous")}
            </button>
            <button type="button" className={button} disabled={!hasNext} onClick={onNext}>
              {t("next")}
              <Icon name="chevronRight" className="size-4" />
            </button>
          </span>
        </div>
      </nav>
    </>
  );
}
