"use client";

/**
 * A rate or a count followed over time: marks exam by exam, attendance month by month.
 * Adapted from Arc (uiarc.dev, MIT; see ./LICENSE-arc).
 *
 *   <LineChart title="Overall marks" summary="Up 6 points since the last exam."
 *     pointHeader="Exam" points={exams} series={[{ id: "percent", label: "Overall", … }]}
 *     range={[0, 100]} />
 *
 * Use it when the order matters and the change is the point. Not for amounts that add up
 * (`BarChart`). `null` breaks the line: no reading is never drawn as zero. Two or more lines
 * differ by dash as well as colour, so they stay apart on a black-and-white printer.
 */

import { ChartFrame, ChartLegend, ReadoutBody, type ChartFrameProps } from "./ChartFrame";
import {
  axisNumber,
  clip,
  DASH,
  FILL,
  labelEvery,
  niceScale,
  runs,
  slotOf,
  STROKE,
  type ChartPoint,
  type ChartSeriesData,
} from "./core";
import { Readout, usePlotPointer, usePlotWidth } from "./plot";

export interface LineChartProps extends Omit<
  ChartFrameProps,
  "table" | "legend" | "children" | "isEmpty"
> {
  points: readonly ChartPoint[];
  series: readonly ChartSeriesData[];
  /** Heading of the table's first column ("Exam", "Month"). */
  pointHeader: string;
  /** Fixed ends of the axis (0 to 100 for a percentage); round numbers from zero otherwise. */
  range?: readonly [number, number];
}

const HEIGHT = 190;
const PAD = { top: 12, right: 14, bottom: 24, left: 46 };
/** Up to here every reading has its own dot; past it only the pointed-at one does. */
const DOTS = 14;

export function LineChart({ points, series, pointHeader, range, ...frame }: LineChartProps) {
  const [ref, width] = usePlotWidth();
  const last = points.length - 1;
  const pointer = usePlotPointer((x) => (last < 0 ? null : Math.round(x * last)));
  const shown = series.slice(0, 4);
  const scale = range
    ? {
        min: range[0],
        max: range[1],
        ticks: [0, 1, 2, 3, 4].map((n) => range[0] + ((range[1] - range[0]) * n) / 4),
      }
    : niceScale(shown.flatMap((one) => one.values));
  const plotWidth = Math.max(60, width - PAD.left - PAD.right);
  const plotHeight = HEIGHT - PAD.top - PAD.bottom;
  const x = (index: number) => PAD.left + (last <= 0 ? plotWidth / 2 : (index / last) * plotWidth);
  const y = (value: number) =>
    PAD.top + ((scale.max - value) / (scale.max - scale.min)) * plotHeight;
  const longest = Math.min(14, Math.max(1, ...points.map((point) => point.label.length)));
  const every = labelEvery(points.length, plotWidth, longest);
  const fits = Math.max(6, Math.floor((plotWidth / Math.max(1, points.length) / 6.2) * every));
  const anchor = (index: number) =>
    last <= 0 ? "middle" : index === 0 ? "start" : index === last ? "end" : "middle";
  const active = pointer.active !== null ? points[pointer.active] : undefined;

  return (
    <ChartFrame
      {...frame}
      isEmpty={shown.every((one) => one.values.every((value) => value === null))}
      table={{
        columns: [pointHeader, ...shown.map((one) => one.label)],
        rows: points.map((point, index) => ({
          id: point.id,
          cells: [point.name ?? point.label, ...shown.map((one) => one.texts[index] ?? "")],
        })),
      }}
      legend={
        shown.length > 1 ? (
          <ChartLegend
            items={shown.map((one, index) => ({
              id: one.id,
              label: one.label,
              mark: (
                <svg viewBox="0 0 24 8" className="h-2 w-6 shrink-0" fill="none">
                  <line
                    x1={0}
                    x2={24}
                    y1={4}
                    y2={4}
                    strokeWidth={2}
                    strokeDasharray={DASH[slotOf(index)]}
                    className={STROKE[slotOf(index)]}
                  />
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
          {scale.ticks.map((tick) => (
            <g key={tick}>
              <line
                x1={PAD.left}
                x2={width - PAD.right}
                y1={y(tick)}
                y2={y(tick)}
                className={tick === scale.min ? "stroke-border-control" : "stroke-border"}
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
          {points.map((point, index) =>
            index % every === 0 ? (
              <text
                key={point.id}
                x={x(index)}
                y={HEIGHT - 7}
                textAnchor={anchor(index)}
                className="num fill-ink-muted text-[11px]"
              >
                {clip(point.label, fits)}
              </text>
            ) : null,
          )}
          {pointer.active !== null ? (
            <line
              x1={x(pointer.active)}
              x2={x(pointer.active)}
              y1={PAD.top}
              y2={PAD.top + plotHeight}
              className="stroke-border-control"
            />
          ) : null}
          {shown.map((one, lane) => {
            const slot = slotOf(lane);
            const lines = runs(one.values);
            const alone = new Set(
              lines.filter((run) => run.length === 1).map((run) => run[0]?.[0]),
            );
            return (
              <g key={one.id}>
                {lines
                  .filter((run) => run.length > 1)
                  .map((run) => (
                    <polyline
                      key={run[0]?.[0]}
                      points={run
                        .map(([i, v]) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`)
                        .join(" ")}
                      fill="none"
                      strokeWidth={2}
                      strokeLinejoin="round"
                      strokeDasharray={DASH[slot]}
                      className={STROKE[slot]}
                      data-line={one.id}
                    />
                  ))}
                {one.values.map((value, index) =>
                  value !== null &&
                  // A reading between two gaps has no line: it always needs its dot.
                  (points.length <= DOTS || index === pointer.active || alone.has(index)) ? (
                    <circle
                      key={points[index]?.id ?? index}
                      cx={x(index)}
                      cy={y(value)}
                      r={index === pointer.active ? 5 : 4}
                      strokeWidth={2}
                      className={`${FILL[slot]} stroke-surface`}
                      data-dot={one.id}
                    />
                  ) : null,
                )}
              </g>
            );
          })}
          <rect
            x={PAD.left}
            y={0}
            width={plotWidth}
            height={HEIGHT - PAD.bottom}
            fill="transparent"
            data-plot=""
            {...pointer.handlers}
          />
        </svg>
        {active && pointer.active !== null ? (
          <Readout x={x(pointer.active)} y={PAD.top} width={width}>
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
