"use client";

/*
 * The bar over a list. Idea after Arc's `filter-toolbar` (uiarc.dev, MIT, ./LICENSE-arc),
 * rewritten for SchoolOS as a search form for `DataTableV2`'s `toolbar`.
 */

import { useTranslations } from "next-intl";
import { useId, useState, type FormEvent, type ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { Icon } from "@/components/ui/Icon";
import { cn } from "@/lib/cn";
import { SavedViews } from "./SavedViews";

export interface FilterToolbarProps {
  /** Names the search form ("Find students"). */
  label: string;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  /** Change it to start the fields again (a chip removed, a view chosen); the bar itself stays. */
  formKey?: string | number;
  /** The search box. Always on screen. */
  search?: ReactNode;
  /** One to four everyday filters (class, section). Folded behind one button on a phone. */
  filters?: ReactNode;
  /** The rare ones (an exact APAAR ID), behind "More filters". */
  more?: ReactNode;
  moreLabel?: ReactNode;
  moreOpen?: boolean;
  /** "Search" and "Clear". */
  actions: ReactNode;
  /** How many filters (not the search) are set, said on the phone's button. */
  activeCount?: number;
  /** Saved views of this list; only filters that may be in an address (`useUrlFilters`). */
  views?: {
    listId: string;
    values: Readonly<Record<string, string>>;
    onApply: (values: Readonly<Record<string, string>>) => void;
  };
  className?: string;
}

/**
 * Search, filters and saved views of a list, for `DataTableV2`'s `toolbar`; the filters in use
 * stay the table's own chips (`chips`, `FilterChips`). It owns the shape, not the filtering: the
 * page passes its fields and reads the form on submit, as before.
 *
 * ```tsx
 * <DataTableV2 toolbar={<FilterToolbar label={t("find")} onSubmit={submit} search={…}
 *   filters={…} actions={…} activeCount={2} views={{ listId: "students", values, onApply }} />}
 *   chips={chips} … />
 * ```
 *
 * On a phone the search stays and the filters open with "Filters (2)", so the first rows are on
 * the first screen. Folded fields stay in the form and still count.
 */
export function FilterToolbar({
  label,
  onSubmit,
  formKey,
  search,
  filters,
  more,
  moreLabel,
  moreOpen = false,
  actions,
  activeCount = 0,
  views,
  className,
}: FilterToolbarProps) {
  const t = useTranslations("formKit.toolbar");
  const foldId = useId();
  const [open, setOpen] = useState(false);
  return (
    <div
      className={cn("flex w-full flex-wrap items-end gap-3 xl:flex-nowrap", className)}
      data-print="hide"
    >
      <form
        key={formKey}
        role="search"
        aria-label={label}
        noValidate
        onSubmit={onSubmit}
        className="min-w-0 flex-1 basis-full space-y-3 xl:basis-0"
      >
        {/* Each filter keeps room for a choice ("This year"): when "Clear" joins "Search" and the
            row is full, the buttons go to a line of their own instead of cutting every box. */}
        <div className="grid grid-cols-2 items-end gap-3 xl:flex xl:flex-wrap">
          {search ? (
            <div className="col-span-2 min-w-0 md:col-span-1 xl:min-w-68 xl:flex-[2_1_0%]">
              {search}
            </div>
          ) : null}
          {filters ? (
            <Button
              variant="secondary"
              aria-expanded={open}
              aria-controls={foldId}
              onClick={() => setOpen((value) => !value)}
              className="sm:hidden"
            >
              <Icon name="filter" className="size-4" />
              {activeCount > 0 ? t("foldCount", { count: activeCount }) : t("fold")}
            </Button>
          ) : null}
          {filters ? (
            <div
              id={foldId}
              className={cn(
                "grid min-w-0 items-end gap-3 col-span-2 sm:auto-cols-[minmax(7.5rem,1fr)] sm:grid-flow-col xl:min-w-min xl:flex-[3_1_0%]",
                !open && "max-sm:hidden",
              )}
            >
              {filters}
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-2">{actions}</div>
        </div>
        {more ? (
          <details
            className={cn(
              "group rounded-lg",
              Boolean(filters) && !open && !moreOpen && "max-sm:hidden",
            )}
            open={moreOpen || undefined}
          >
            <summary className="inline-flex min-h-8 cursor-pointer items-center gap-1.5 rounded-md text-sm font-semibold text-accent pointer-coarse:min-h-11">
              <Icon name="chevronRight" className="size-4 group-open:rotate-90" />
              {moreLabel ?? t("more")}
            </summary>
            <div className="mt-3 flex flex-wrap items-end gap-4">{more}</div>
          </details>
        ) : null}
      </form>
      {views ? <SavedViews {...views} /> : null}
    </div>
  );
}
