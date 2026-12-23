import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { Table, TableScroll, TBody, Td, Th, THead, Tr } from "@/components/ui/Table";

/**
 * Parts of one whole, or a ranked list, as bars inside a real table: money by mode, students by
 * class, answers by source. It stands where a donut would: lengths compare at a glance and
 * angles do not, the names wrap instead of hiding in a key, and one colour prints well.
 *
 *   <BarList caption="By mode" nameHeader="Mode" valueHeader="Net (₹)"
 *     rows={[{ id: "cash", name: "Cash", value: 48000, text: "48,000.00" }]} share />
 *
 * The table is the chart, so it needs no second one. `value: null` is a number that may not be
 * shown (small-cell suppression): no bar and no share, only its text ("Fewer than 5"). If any
 * row is suppressed, no row shows a share, because the missing one could be worked out from the
 * rest. Server-safe; not for time (`BarChart`) or more than about 20 rows (a table).
 */
export interface BarListRow {
  id: string;
  name: ReactNode;
  /** The bar's length only. `null`: suppressed. At or below zero: no bar. */
  value: number | null;
  /** What a person reads, already formatted. */
  text: ReactNode;
  /** Extra cells between the name and the value, in the order of `extraHeaders`. */
  extra?: readonly ReactNode[];
}

/** Shares in whole per cent, or null when the parts do not make an honest whole. */
export function sharesOf(values: readonly (number | null)[]): (number | null)[] {
  const whole = values.reduce<number>((sum, value) => sum + (value ?? 0), 0);
  if (whole <= 0 || values.some((value) => value === null || value < 0)) {
    return values.map(() => null);
  }
  // Multiplied first: (23 / 40) * 100 is 57.49999… in floating point and rounded to 57.
  return values.map((value) => ((value ?? 0) * 100) / whole);
}

export function BarList({
  caption,
  nameHeader,
  valueHeader,
  extraHeaders = [],
  rows,
  share = false,
  empty,
}: {
  /** Names the table and its scroll region. */
  caption: string;
  nameHeader: string;
  valueHeader: string;
  /** Headings of numeric columns before the value ("Receipts"). */
  extraHeaders?: readonly string[];
  rows: readonly BarListRow[];
  /** The rows are the parts of one whole: add each one's share. */
  share?: boolean;
  empty?: ReactNode;
}) {
  const t = useTranslations("ui.chart");
  if (rows.length === 0) return <p className="text-sm text-ink-muted">{empty ?? t("empty")}</p>;
  const peak = Math.max(0, ...rows.map((row) => row.value ?? 0));
  const shares = sharesOf(rows.map((row) => row.value));
  const showShare = share && shares.some((value) => value !== null);
  const shareText = (value: number | null | undefined) =>
    value === null || value === undefined
      ? ""
      : value > 0 && value < 1
        ? t("underOne")
        : t("percent", { value: String(Math.round(value)) });
  return (
    <TableScroll label={caption}>
      <Table density="compact">
        <caption className="sr-only">{caption}</caption>
        <THead>
          <Tr>
            <Th>{nameHeader}</Th>
            {extraHeaders.map((header) => (
              <Th key={header} numeric>
                {header}
              </Th>
            ))}
            <Th numeric>{valueHeader}</Th>
            {showShare ? <Th numeric>{t("share")}</Th> : null}
          </Tr>
        </THead>
        <TBody>
          {rows.map((row, index) => {
            const length =
              row.value !== null && row.value > 0 && peak > 0 ? (row.value / peak) * 100 : 0;
            return (
              <Tr key={row.id}>
                <Td className="w-full min-w-32">
                  <span className="block break-anywhere">{row.name}</span>
                  <svg
                    aria-hidden="true"
                    viewBox="0 0 100 6"
                    preserveAspectRatio="none"
                    className="mt-1 block h-1.5 w-full"
                  >
                    {length > 0 ? (
                      <rect
                        width={Math.max(1, length)}
                        height={6}
                        className="fill-chart-1"
                        data-length={Math.round(length)}
                      />
                    ) : null}
                  </svg>
                </Td>
                {(row.extra ?? []).map((cell, column) => (
                  <Td key={column} numeric>
                    {cell}
                  </Td>
                ))}
                <Td numeric>{row.text}</Td>
                {showShare ? <Td numeric>{shareText(shares[index])}</Td> : null}
              </Tr>
            );
          })}
        </TBody>
      </Table>
    </TableScroll>
  );
}
