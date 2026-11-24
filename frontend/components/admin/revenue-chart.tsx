"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent, type PointerEvent } from "react";

import { formatAxisLabel, formatPointLabel } from "@/lib/admin-format";
import { formatGBP } from "@/lib/money";
import type { Dashboard, SeriesPoint } from "@/lib/types";
import { cn } from "@/lib/utils";

import { EmptyState, Panel } from "./panel";

type Props = {
  series: SeriesPoint[];
  unit: Dashboard["series_unit"];
  windowStart: string;
  /** No counted orders in the window: show the empty state instead of a flat chart. */
  empty: boolean;
  className?: string;
};

/** Room above the highest gridline for its label. */
const PAD_TOP = 16;
/** Up to this many days are drawn as bars; longer ranges as a filled line. */
const MAX_BARS = 45;
/** Hours are drawn on a whole day's axis, so an early-morning "Today" isn't stretched. */
const HOURS_IN_DAY = 24;
const HOUR_MS = 3_600_000;

// Axis labels only: a scale is drawing, not a figure. Every amount the chart shows as
// text is the API's own string, formatted.
const TICK = new Intl.NumberFormat("en-GB", {
  style: "currency",
  currency: "GBP",
  notation: "compact",
  maximumFractionDigits: 1,
});

/** A round step so that about four gridlines cover `max`. */
function niceStep(max: number): number {
  const rough = max / 4;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const f = rough / magnitude;
  return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 5 ? 5 : 10) * magnitude;
}

/** The element's content size, measured; zero until the browser has laid it out. */
function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    const observer = new ResizeObserver(([entry]) =>
      setSize({ width: Math.round(entry.contentRect.width), height: Math.round(entry.contentRect.height) }),
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  return [ref, size] as const;
}

/**
 * Revenue per day with its 7-day average, or revenue per hour for Today. Plain SVG,
 * drawn at the measured width so bars, lines and dots stay crisp. Hover, or focus
 * and the arrow keys, show one point's date and revenue; a table carries the same
 * figures for screen readers.
 */
export function RevenueChart({ series, unit, windowStart, empty, className }: Props) {
  const hourly = unit === "hour";
  const title = hourly ? "Revenue per hour" : "Revenue per day · 7-day average";
  const asBars = hourly || series.length <= MAX_BARS;

  return (
    <Panel
      title={title}
      className={className}
      aside={
        empty ? null : (
          <div aria-hidden="true" className="flex items-center gap-3 text-caption text-muted">
            <span className="flex items-center gap-1.5">
              <span className={cn("size-2.5 rounded-[3px] bg-accent/25", !asBars && "h-0.5 w-3 rounded-full bg-accent/50")} />
              {hourly ? "Hourly" : "Daily"}
            </span>
            {hourly ? null : (
              <span className="flex items-center gap-1.5">
                <span className="h-0.5 w-3 rounded-full bg-accent" />
                7-day average
              </span>
            )}
          </div>
        )
      }
    >
      {empty || series.length === 0 ? (
        <EmptyState className="min-h-[224px]" />
      ) : (
        <Plot series={series} hourly={hourly} asBars={asBars} windowStart={windowStart} />
      )}
    </Panel>
  );
}

function Plot({
  series,
  hourly,
  asBars,
  windowStart,
}: {
  series: SeriesPoint[];
  hourly: boolean;
  asBars: boolean;
  windowStart: string;
}) {
  const [ref, { width, height }] = useSize<HTMLDivElement>();
  const [active, setActive] = useState<number | null>(null);
  const [keyboard, setKeyboard] = useState(false);
  const tableId = useId();
  const unit = hourly ? "hour" : "day";

  const values = series.map((p) => Number(p.revenue));
  const means = series.map((p) => (p.rolling_mean === null ? null : Number(p.rolling_mean)));
  const peak = Math.max(0, ...values, ...means.map((m) => m ?? 0));
  const step = peak > 0 ? niceStep(peak) : 1;
  const top = Math.max(step, Math.ceil(peak / step) * step);
  const ticks = Array.from({ length: Math.round(top / step) + 1 }, (_, i) => i * step);

  const slots = hourly ? Math.max(HOURS_IN_DAY, series.length) : series.length;
  const slot = width / slots;
  const x = (i: number) => (asBars ? i * slot + slot / 2 : slots === 1 ? width / 2 : (i * width) / (slots - 1));
  const y = (v: number) => height - (v / top) * (height - PAD_TOP);

  const barWidth = Math.max(1, Math.min(slot * 0.64, 28));
  const meanPath = linePath(means, x, y);
  const dailyPath = asBars ? "" : linePath(values, x, y);
  const areaPath = asBars || values.length < 2
    ? ""
    : `${dailyPath} L${x(values.length - 1)},${height} L${x(0)},${height} Z`;

  const labels = axisLabels(series, slots, hourly, windowStart, width);
  // Hours label the start of their slot; days the middle of their bar, with the first
  // and last label kept inside the chart.
  const labelLeft = (index: number, n: number, count: number) =>
    hourly ? index * slot : n === 0 ? 0 : n === count - 1 ? width : x(index);

  function pick(event: PointerEvent<HTMLDivElement>) {
    if (!width) return;
    const offset = event.clientX - event.currentTarget.getBoundingClientRect().left;
    const raw = asBars ? Math.floor(offset / slot) : Math.round((offset / width) * (slots - 1));
    setKeyboard(false);
    setActive(Math.min(series.length - 1, Math.max(0, raw)));
  }

  function onKey(event: KeyboardEvent<HTMLDivElement>) {
    const last = series.length - 1;
    const current = active ?? last;
    const next =
      event.key === "ArrowLeft" ? current - 1
      : event.key === "ArrowRight" ? current + 1
      : event.key === "Home" ? 0
      : event.key === "End" ? last
      : null;
    if (next === null) return;
    event.preventDefault();
    setKeyboard(true);
    setActive(Math.min(last, Math.max(0, next)));
  }

  const point = active === null ? null : series[active];
  const tipLeft = active === null ? 0 : Math.min(Math.max(x(active), 72), Math.max(72, width - 72));

  return (
    <div className="flex flex-1 flex-col">
      <div className="relative flex flex-1 flex-col">
        <div
          ref={ref}
          tabIndex={0}
          role="group"
          aria-roledescription="chart"
          aria-label={`${hourly ? "Revenue per hour" : "Revenue per day"}. Arrow keys step through the ${unit}s.`}
          aria-describedby={tableId}
          onPointerMove={pick}
          onPointerLeave={() => setActive(null)}
          onFocus={() => setActive((a) => a ?? series.length - 1)}
          onBlur={() => setActive(null)}
          onKeyDown={onKey}
          className="relative min-h-[200px] flex-1 touch-pan-y rounded-md outline-none focus-visible:ring-3 focus-visible:ring-ring/40"
        >
          {width > 0 && height > 0 ? (
            <svg width={width} height={height} aria-hidden="true" className="absolute inset-0 block overflow-visible">
              {ticks.map((tick) => (
                <line
                  key={tick}
                  x1={0}
                  x2={width}
                  y1={y(tick) + 0.5}
                  y2={y(tick) + 0.5}
                  className={tick === 0 ? "stroke-line" : "stroke-line/70"}
                  strokeDasharray={tick === 0 ? undefined : "2 4"}
                />
              ))}
              {active !== null ? (
                <line x1={x(active)} x2={x(active)} y1={PAD_TOP} y2={height} className="stroke-ink/15" />
              ) : null}
              {asBars
                ? values.map((v, i) => {
                    const h = Math.max(v > 0 ? 2 : 0, height - y(v));
                    return (
                      <rect
                        key={series[i].at}
                        x={x(i) - barWidth / 2}
                        y={height - h}
                        width={barWidth}
                        height={h}
                        rx={Math.min(3, barWidth / 2)}
                        className={cn(
                          "transition-[fill] duration-150",
                          active === i ? "fill-accent/60" : hourly ? "fill-accent/70" : "fill-accent/20",
                        )}
                      />
                    );
                  })
                : (
                    <>
                      <path d={areaPath} className="fill-accent/8" />
                      <path d={dailyPath} fill="none" strokeWidth={1.25} className="stroke-accent/35" strokeLinejoin="round" />
                    </>
                  )}
              {meanPath ? (
                <path
                  d={meanPath}
                  fill="none"
                  strokeWidth={2.25}
                  strokeLinejoin="round"
                  strokeLinecap="round"
                  className="stroke-accent"
                />
              ) : null}
              {active !== null && means[active] !== null ? (
                <circle cx={x(active)} cy={y(means[active] ?? 0)} r={4} strokeWidth={2} className="fill-white stroke-accent" />
              ) : null}
            </svg>
          ) : null}

          {/* Gridline labels, at the right end of each line. */}
          {height > 0 && ticks.slice(1).map((tick) => (
            <span
              key={tick}
              aria-hidden="true"
              className="pointer-events-none absolute right-0 -translate-y-full rounded-sm bg-white/85 px-1 pb-0.5 text-[11px] leading-none text-muted tabular-nums"
              style={{ top: y(tick) }}
            >
              {TICK.format(tick)}
            </span>
          ))}
        </div>

        {point ? (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-2 z-10 -translate-x-1/2 -translate-y-full rounded-lg bg-white px-3 py-2 shadow-md ring-1 ring-ink/10"
            style={{ left: tipLeft }}
          >
            <p className="text-caption whitespace-nowrap text-muted">{formatPointLabel(point.at, unit)}</p>
            <p className="text-footnote font-semibold whitespace-nowrap text-ink tabular-nums">{formatGBP(point.revenue)}</p>
            {point.rolling_mean !== null ? (
              <p className="text-caption whitespace-nowrap text-ink-2 tabular-nums">
                7-day average {formatGBP(point.rolling_mean)}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>

      {/* Day or hour labels under the chart. */}
      <div aria-hidden="true" className="relative mt-2 h-4 text-caption text-muted tabular-nums">
        {width > 0
          ? labels.map(({ index, text }, n) => (
              <span
                key={index}
                className={cn(
                  "absolute top-0 whitespace-nowrap",
                  n === 0 ? "translate-x-0" : n === labels.length - 1 && !hourly ? "-translate-x-full" : "-translate-x-1/2",
                )}
                style={{ left: labelLeft(index, n, labels.length) }}
              >
                {text}
              </span>
            ))
          : null}
      </div>

      {/* Read out as the arrow keys move; silent for the mouse. */}
      <p aria-live="polite" className="sr-only">
        {keyboard && point
          ? `${formatPointLabel(point.at, unit)}: ${formatGBP(point.revenue)}${
              point.rolling_mean !== null ? `, 7-day average ${formatGBP(point.rolling_mean)}` : ""
            }`
          : ""}
      </p>

      <table id={tableId} className="sr-only">
        <caption>{hourly ? "Revenue per hour" : "Revenue per day, with the 7-day average"}</caption>
        <thead>
          <tr>
            <th scope="col">{hourly ? "Hour" : "Day"}</th>
            <th scope="col">Revenue</th>
            {hourly ? null : <th scope="col">7-day average</th>}
          </tr>
        </thead>
        <tbody>
          {series.map((p) => (
            <tr key={p.at}>
              <th scope="row">{formatPointLabel(p.at, unit)}</th>
              <td>{formatGBP(p.revenue)}</td>
              {hourly ? null : <td>{p.rolling_mean === null ? "—" : formatGBP(p.rolling_mean)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function linePath(values: (number | null)[], x: (i: number) => number, y: (v: number) => number): string {
  let d = "";
  let pen = false;
  values.forEach((v, i) => {
    if (v === null) {
      pen = false;
      return;
    }
    d += `${pen ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`;
    pen = true;
  });
  return d;
}

/** A handful of evenly spaced labels; for hours, every six hours of the day. */
function axisLabels(
  series: SeriesPoint[],
  slots: number,
  hourly: boolean,
  windowStart: string,
  width: number,
): { index: number; text: string }[] {
  if (hourly) {
    const start = new Date(windowStart).getTime();
    return [0, 6, 12, 18]
      .filter((i) => i < slots)
      .map((i) => ({ index: i, text: formatAxisLabel(new Date(start + i * HOUR_MS).toISOString(), "hour") }));
  }
  const n = series.length;
  const count = Math.min(n, width < 480 ? 3 : n <= 7 ? 7 : 5);
  if (count <= 1) return [{ index: 0, text: formatAxisLabel(series[0].at, "day") }];
  const indexes = [...new Set(Array.from({ length: count }, (_, k) => Math.round((k * (n - 1)) / (count - 1))))];
  return indexes.map((index) => ({ index, text: formatAxisLabel(series[index].at, "day") }));
}
