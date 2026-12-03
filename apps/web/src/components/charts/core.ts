/**
 * What every SchoolOS chart shares that is not markup: the data shape, scales, axis text and
 * series looks (docs/17 §4.6a). Plain functions, no React, so they are cheap to test.
 *
 * Adapted from Arc (uiarc.dev, MIT; see ./LICENSE-arc) by way of the owner's Calevate console.
 * Written for SchoolOS: Indian units, values below zero (a day with more refunds than
 * receipts), suppressed values and black-and-white print.
 */

/** One place on the axis. */
export interface ChartPoint {
  id: string;
  /** Short text under the axis ("12 Nov"). */
  label: string;
  /** Full text for the readout and the table ("12/11/2026"); `label` when left out. */
  name?: string;
}

export interface ChartSeriesData {
  id: string;
  /** What the numbers are ("Net collected"). */
  label: string;
  /**
   * One value per point, used for the mark's size only. `null`: no reading, or a count the API
   * suppressed. It draws nothing (never zero) and shows its `texts` entry.
   */
  values: readonly (number | null)[];
  /** What a person reads for each value ("₹1,23,456.00", "Fewer than 5"), already formatted. */
  texts: readonly string[];
}

export type SeriesSlot = 1 | 2 | 3 | 4;

/** Colour follows the series' place in the caller's list, never its rank. At most four. */
export function slotOf(index: number): SeriesSlot {
  return (Math.min(index, 3) + 1) as SeriesSlot;
}

/** Token classes by slot (globals.css `--color-chart-*`); checked by charts.test.tsx. */
export const FILL: Record<SeriesSlot, string> = {
  1: "fill-chart-1",
  2: "fill-chart-2",
  3: "fill-chart-3",
  4: "fill-chart-4",
};
export const STROKE: Record<SeriesSlot, string> = {
  1: "stroke-chart-1",
  2: "stroke-chart-2",
  3: "stroke-chart-3",
  4: "stroke-chart-4",
};
/** Lines differ by dash as well as colour, on screen and on a black-and-white printer. */
export const DASH: Record<SeriesSlot, string | undefined> = {
  1: undefined,
  2: "7 4",
  3: "2 4",
  4: "10 3 2 3",
};

export interface Scale {
  min: number;
  max: number;
  ticks: number[];
}

const STEPS = [1, 2, 2.5, 5, 10] as const;

/** Round ticks that always include zero and cover every value: 0 / 50 / 100, never 0 / 37. */
export function niceScale(values: readonly (number | null)[], wanted = 4): Scale {
  const real = values.filter((v): v is number => v !== null && Number.isFinite(v));
  const low = Math.min(0, ...real);
  const high = Math.max(0, ...real);
  const span = high - low;
  if (span === 0) return { min: 0, max: 1, ticks: [0, 1] };
  const raw = span / wanted;
  const unit = 10 ** Math.floor(Math.log10(raw));
  const step = (STEPS.find((s) => s * unit >= raw) ?? 10) * unit;
  const first = Math.floor(low / step);
  const last = Math.ceil(high / step);
  const ticks = Array.from({ length: last - first + 1 }, (_, i) => {
    const value = (first + i) * step;
    return Math.round(value * 1e6) / 1e6;
  });
  return { min: ticks[0] ?? 0, max: ticks.at(-1) ?? 1, ticks };
}

function short(value: number): string {
  return String(Math.round(value * 10) / 10);
}

/**
 * Axis numbers in the units an Indian office reads: 45000 → "45K", 120000 → "1.2 L",
 * 25000000 → "2.5 Cr". Axis only: readouts and tables show the exact amount.
 */
export function axisNumber(value: number): string {
  const size = Math.abs(value);
  const sign = value < 0 ? "−" : "";
  if (size >= 1e7) return `${sign}${short(size / 1e7)} Cr`;
  if (size >= 1e5) return `${sign}${short(size / 1e5)} L`;
  if (size >= 1e3) return `${sign}${short(size / 1e3)}K`;
  return `${sign}${short(size)}`;
}

/** Every how many points a label fits, for labels about `chars` long in `width` pixels. */
export function labelEvery(count: number, width: number, chars: number): number {
  const slot = Math.max(28, chars * 6.5 + 14);
  return Math.max(1, Math.ceil((count * slot) / Math.max(1, width)));
}

export type ChangeDirection = "up" | "down" | "flat";

/**
 * How a number moved since last time, or null when there is nothing honest to say: no earlier
 * number, or an earlier zero (a percentage of nothing). Percentages are whole; under one per
 * cent is "flat".
 */
export function changeSince(
  current: number | null | undefined,
  previous: number | null | undefined,
): { direction: ChangeDirection; percent: number } | null {
  if (current === null || current === undefined || !Number.isFinite(current)) return null;
  if (previous === null || previous === undefined || !Number.isFinite(previous)) return null;
  if (previous <= 0) return null;
  const percent = Math.round(((current - previous) / previous) * 100);
  return {
    direction: percent > 0 ? "up" : percent < 0 ? "down" : "flat",
    percent: Math.abs(percent),
  };
}

/** Cut a label to what fits under its place; the readout and the table have it in full. */
export function clip(label: string, chars: number): string {
  return label.length > chars ? `${label.slice(0, Math.max(1, chars - 1))}…` : label;
}

/** Runs of readings between gaps, as [index, value]: one line each. */
export function runs(values: readonly (number | null)[]): [number, number][][] {
  const out: [number, number][][] = [];
  let run: [number, number][] = [];
  values.forEach((value, index) => {
    if (value !== null) {
      run.push([index, value]);
      return;
    }
    if (run.length > 0) out.push(run);
    run = [];
  });
  if (run.length > 0) out.push(run);
  return out;
}
