"use client";

/**
 * Columns over time or over a few named groups: receipts per day, students per class.
 * Adapted from Arc (uiarc.dev, MIT; see ./LICENSE-arc).
 *
 *   <BarChart title="Net collected each day" summary="Highest on 12/11/2026: ₹48,000."
 *     pointHeader="Date" points={days} series={[{ id: "net", label: "Net", values, texts }]} />
 *
 * Use it for amounts and counts where the size matters. Not for parts of one whole or a long
 * list of names (`BarList`), nor for a rate followed over time (`LineChart`). At most four
 * series. A value below zero hangs under the line; a suppressed value (`null`) draws nothing.
 */

import { useId } from "react";
import {
  ChartFrame,
  ChartLegend,
  ReadoutBody,
  type ChartFrameProps,
  type ChartTable,
} from "./ChartFrame";
import {
  axisNumber,
  clip,
  FILL,
  labelEvery,
  niceScale,
  slotOf,
  type ChartPoint,
  type ChartSeriesData,
  type SeriesSlot,
} from "./core";
import { Readout, usePlotPointer, usePlotWidth } from "./plot";

export interface BarChartProps extends Omit<
  ChartFrameProps,
  "table" | "legend" | "children" | "isEmpty"
> {
  points: readonly ChartPoint[];
  series: readonly ChartSeriesData[];
  /** Heading of the table's first column ("Date", "Class"). */
  pointHeader: string;
  /** A table that says more than the drawing (a count beside the amount). */
  table?: ChartTable;
}

const HEIGHT = 200;
const PAD = { top: 10, right: 12, bottom: 24, left: 46 };
const MAX_BAR = 28;
const GAP = 2;

/** A bar from the zero line to its value: the far end rounded, the foot square. */
function barPath(x: number, zero: number, end: number, width: number): string {
  const size = Math.abs(zero - end);
  if (size < 0.5) return "";
  const r = Math.min(3, width / 2, size);
  const inward = end < zero ? r : -r;
  const right = x + width;
  return (
    `M${x},${zero}V${end + inward}Q${x},${end} ${x + r},${end}` +
    `H${right - r}Q${right},${end} ${right},${end + inward}V${zero}Z`
  );
}

/**
 * Hatching that only a printer sees (globals.css `.chart-print`), so a second series stays
 * apart from the first in black and white.
 */
function PrintHatch({ id, slot }: { id: string; slot: SeriesSlot }) {
  const turn = slot === 2 ? 45 : slot === 3 ? 135 : 90;
  return (
    <pattern
      id={id}
      width={5}
      height={5}
      patternUnits="userSpaceOnUse"
      patternTransform={`rotate(${turn})`}
    >
      <rect width={5} height={5} fill="#ffffff" />
      <line x1={0} y1={0} x2={0} y2={5} stroke="#000000" strokeWidth={slot === 4 ? 1.5 : 2.5} />
    </pattern>
  );
}

export function BarChart({ points, series, pointHeader, table, ...frame }: BarChartProps) {
  const [ref, width] = usePlotWidth();
  const hatch = useId();
  const pointer = usePlotPointer((x) =>
    points.length === 0 ? null : Math.floor(x * points.length),
  );
  const shown = series.slice(0, 4);
  const scale = niceScale(shown.flatMap((one) => one.values));
  const plotWidth = Math.max(60, width - PAD.left - PAD.right);
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const y = (value: number) =>
    PAD.top + ((scale.max - value) / (scale.max - scale.min)) * plotHeight;
  const band = plotWidth / Math.max(1, points.length);
  const lanes = Math.max(1, shown.length);
  const bar = Math.max(1, Math.min(MAX_BAR, (band * 0.72 - GAP * (lanes - 1)) / lanes));
  const group = bar * lanes + GAP * (lanes - 1);
  const longest = Math.min(14, Math.max(1, ...points.map((point) => point.label.length)));
  const every = labelEvery(points.length, plotWidth, longest);
  const fits = Math.max(6, Math.floor((band * every) / 6.2));
  const active = pointer.active !== null ? points[pointer.active] : undefined;

  return (
    <ChartFrame
      {...frame}
      isEmpty={
        points.length === 0 ||
        shown.every((one) => one.values.every((value) => value === null || value === 0))
      }
      table={
        table ?? {
          columns: [pointHeader, ...shown.map((one) => one.label)],
          rows: points.map((point, index) => ({
            id: point.id,
            cells: [point.name ?? point.label, ...shown.map((one) => one.texts[index] ?? "")],
          })),
        }
      }
      legend={
        shown.length > 1 ? (
          <ChartLegend
            items={shown.map((one, index) => ({
              id: one.id,
              label: one.label,
              mark: (
                <svg viewBox="0 0 12 12" className="size-3 shrink-0">
                  <rect width={12} height={12} rx={2} className={FILL[slotOf(index)]} />
                  {index > 0 ? (
                    <rect
                      width={12}
                      height={12}
                      fill={`url(#${hatch}${slotOf(index)})`}
                      stroke="#000000"
                      className="chart-print"
                    />
                  ) : null}
                </svg>
              ),
            }))}
          />
        ) : null
      }
    >
      <div ref={ref} className="w-full">
        <svg
          viewBox={`0 0 ${width} ${HEIGHT}`}
          width="100%"
          height={HEIGHT}
          preserveAspectRatio="xMinYMid meet"
          className="block"
        >
          <defs>
            {shown.slice(1).map((one, index) => (
              <PrintHatch
                key={one.id}
                id={`${hatch}${slotOf(index + 1)}`}
                slot={slotOf(index + 1)}
              />
            ))}
          </defs>
          {scale.ticks.map((tick) => (
            <g key={tick}>
              <line
                x1={PAD.left}
                x2={width - PAD.right}
                y1={y(tick)}
                y2={y(tick)}
                className={tick === 0 ? "stroke-border-control" : "stroke-border"}
              />
              <text
                x={PAD.left - 6}
                y={y(tick)}
                dy="0.32em"
                textAnchor="end"
                className="num fill-ink-muted text-[11px]"
              >
                {axisNumber(tick)}
              </text>
            </g>
          ))}
          {points.map((point, index) => {
            const left = PAD.left + band * index + (band - group) / 2;
            return (
              <g key={point.id}>
                {pointer.active === index ? (
                  <rect
                    x={PAD.left + band * index}
                    y={PAD.top}
                    width={band}
                    height={plotHeight}
                    className="fill-accent-soft"
                  />
                ) : null}
                {shown.map((one, lane) => {
                  const value = one.values[index];
                  if (value === null || value === undefined) return null;
                  const path = barPath(left + lane * (bar + GAP), y(0), y(value), bar);
                  if (!path) return null;
                  return (
                    <g key={one.id}>
                      <path d={path} className={FILL[slotOf(lane)]} data-bar={one.id} />
                      {lane > 0 ? (
                        <path
                          d={path}
                          fill={`url(#${hatch}${slotOf(lane)})`}
                          stroke="#000000"
                          className="chart-print"
                        />
                      ) : null}
                    </g>
                  );
                })}
                {index % every === 0 ? (
                  <text
                    x={PAD.left + band * (index + 0.5)}
                    y={HEIGHT - 7}
                    textAnchor="middle"
                    className="num fill-ink-muted text-[11px]"
                  >
                    {clip(point.label, fits)}
                  </text>
                ) : null}
              </g>
            );
          })}
          <rect
            x={PAD.left}
            y={PAD.top}
            width={plotWidth}
            height={plotHeight}
            fill="transparent"
            data-plot=""
            {...pointer.handlers}
          />
        </svg>
        {active && pointer.active !== null ? (
          <Readout x={PAD.left + band * (pointer.active + 0.5)} y={PAD.top} width={width}>
            <ReadoutBody
              name={active.name ?? active.label}
              rows={shown.map((one, index) => ({
                id: one.id,
                label: one.label,
                text: one.texts[pointer.active ?? 0] ?? "",
                slot: slotOf(index),
              }))}
            />
          </Readout>
        ) : null}
      </div>
    </ChartFrame>
  );
}
