import type { ReactNode } from "react";
import { Link } from "@/i18n/navigation";
import { cn } from "@/lib/cn";
import { Icon } from "./Icon";
import { TickValue } from "./TickValue";

export interface MetricChange {
  direction: "up" | "down" | "flat";
  /** The whole change in words: "12% more than 01/10/2026 to 09/10/2026". */
  text: string;
}

export interface MetricItem {
  id: string;
  label: ReactNode;
  /** Already formatted, or null when the API has no number. */
  value: string | null;
  /** The change since last time; only from two numbers the API returned. */
  change?: MetricChange | null | undefined;
  hint?: ReactNode;
  /** A small drawing beside the number (`ProgressRing`, `Sparkline`). */
  aside?: ReactNode;
  /** The filtered list behind the number: the label becomes its link. */
  href?: string;
}

/**
 * Several numbers in one card, parted by hairlines, where separate cards would push the work
 * below the fold of a 1366×768 screen: a dashboard's key numbers, a report's totals.
 *
 *   <MetricRow label="Key numbers" unavailableLabel="Not available" items={items} />
 *
 * Three to about twelve numbers. One number that matters most is a `HeroFigure`; a number with
 * its own drawing and story is a `KpiCard`. An arrow says up or down, the words say by how much
 * and since when, and no colour says "good" or "bad": more is not always better.
 */
export function MetricRow({
  label,
  items,
  unavailableLabel,
  dense = false,
  className,
}: {
  /** Names the list. */
  label: string;
  items: readonly MetricItem[];
  unavailableLabel: string;
  /** Narrower numbers: six of them fit on one line of an office PC beside the menu. */
  dense?: boolean;
  className?: string;
}) {
  return (
    // The 1px gaps of a border-coloured grid are the hairlines, however the items wrap.
    <div
      className={cn(
        "overflow-hidden rounded-xl border border-border bg-surface print:rounded-none",
        className,
      )}
    >
      <dl
        aria-label={label}
        className={cn(
          "-mr-px -mb-px grid grid-cols-2",
          dense
            ? "sm:grid-cols-[repeat(auto-fit,minmax(10.5rem,1fr))]"
            : "sm:grid-cols-[repeat(auto-fit,minmax(14rem,1fr))]",
        )}
      >
        {items.map((item) => (
          <div
            key={item.id}
            className="flex min-w-0 flex-col gap-1 border-r border-b border-border p-3 sm:p-4"
          >
            <dt className="text-sm break-anywhere text-ink-muted">
              {item.href ? (
                <Link
                  href={item.href}
                  className="underline-offset-4 hover:text-ink hover:underline"
                >
                  {item.label}
                </Link>
              ) : (
                item.label
              )}
            </dt>
            <dd className="flex min-w-0 items-center justify-between gap-3">
              <span className="num min-w-0 text-lg leading-7 font-semibold break-anywhere text-ink sm:text-xl">
                <TickValue value={item.value}>
                  {item.value ?? (
                    <>
                      <span aria-hidden="true">—</span>
                      <span className="sr-only">{unavailableLabel}</span>
                    </>
                  )}
                </TickValue>
              </span>
              {item.aside}
            </dd>
            {item.change && item.value !== null ? (
              <dd>
                <ChangeText change={item.change} />
              </dd>
            ) : null}
            {item.hint ? (
              <dd className="text-xs break-anywhere text-ink-subtle">{item.hint}</dd>
            ) : null}
          </div>
        ))}
      </dl>
    </div>
  );
}

/** "▲ 12% more than last month": the arrow is decorative, the words say it all. */
export function ChangeText({ change }: { change: MetricChange }) {
  return (
    <span
      className="inline-flex items-start gap-1 text-xs text-ink-muted"
      data-direction={change.direction}
    >
      {change.direction === "flat" ? null : (
        <Icon
          name={change.direction === "up" ? "arrowUp" : "arrowDown"}
          className="mt-0.5 size-3.5 text-ink"
        />
      )}
      <span className="num min-w-0 break-anywhere">{change.text}</span>
    </span>
  );
}
