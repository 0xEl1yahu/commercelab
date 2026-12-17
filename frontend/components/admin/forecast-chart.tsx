import { formatGBP } from "@/lib/money";
import type { Forecast } from "@/lib/types";

const WIDTH = 760;
const HEIGHT = 220;
const PAD = { top: 16, right: 16, bottom: 28, left: 56 };

function shortDate(iso: string): string {
  const [, month, day] = iso.split("-");
  return `${Number(day)}/${Number(month)}`;
}

/**
 * Daily revenue chart: solid line for recent actuals, dashed line + shaded
 * constant-width residual heuristic band for the forecast horizon.
 */
export function ForecastChart({ forecast }: { forecast: Forecast }) {
  const actuals = forecast.actuals;
  const projections = forecast.projections;
  const totalPoints = actuals.length + projections.length;

  if (totalPoints === 0) {
    return (
      <p className="py-10 text-center text-callout text-muted">
        No paid order history yet to project from.
      </p>
    );
  }

  const maxVal = Math.max(
    1,
    ...actuals.map((a) => Number(a.revenue)),
    ...projections.map((p) => Number(p.revenue_high)),
  );
  const innerW = WIDTH - PAD.left - PAD.right;
  const innerH = HEIGHT - PAD.top - PAD.bottom;

  const xAt = (idx: number) =>
    PAD.left + (totalPoints <= 1 ? innerW / 2 : (idx / (totalPoints - 1)) * innerW);
  const yAt = (val: number) => PAD.top + innerH - (val / maxVal) * innerH;

  const actualPath = actuals
    .map((pt, i) => `${i === 0 ? "M" : "L"}${xAt(i).toFixed(1)},${yAt(Number(pt.revenue)).toFixed(1)}`)
    .join(" ");

  const projStartIdx = actuals.length;
  const projPathPoints: string[] = [];
  if (actuals.length > 0 && projections.length > 0) {
    const last = actuals[actuals.length - 1];
    projPathPoints.push(
      `M${xAt(projStartIdx - 1).toFixed(1)},${yAt(Number(last.revenue)).toFixed(1)}`,
    );
  }
  projections.forEach((pt, j) => {
    const cmd = projPathPoints.length === 0 ? "M" : "L";
    projPathPoints.push(
      `${cmd}${xAt(projStartIdx + j).toFixed(1)},${yAt(Number(pt.revenue_mid)).toFixed(1)}`,
    );
  });
  const projPath = projPathPoints.join(" ");

  const upperBand = projections
    .map((pt, j) => `${xAt(projStartIdx + j).toFixed(1)},${yAt(Number(pt.revenue_high)).toFixed(1)}`)
    .join(" ");
  const lowerBand = [...projections]
    .reverse()
    .map(
      (pt, revIdx) =>
        `${xAt(projStartIdx + (projections.length - 1 - revIdx)).toFixed(1)},${yAt(Number(pt.revenue_low)).toFixed(1)}`,
    )
    .join(" ");
  const bandPoints = projections.length > 0 ? `${upperBand} ${lowerBand}` : "";

  const ticks = [0, maxVal / 2, maxVal];
  const splitX = actuals.length > 0 ? xAt(actuals.length - 1) : null;
  const firstLabel = actuals[0]?.date ?? projections[0]?.date;
  const splitLabel = projections[0]?.date;
  const lastLabel = projections[projections.length - 1]?.date ?? actuals[actuals.length - 1]?.date;

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-footnote text-ink-2">
        <div className="flex items-center gap-4">
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className="inline-block h-0.5 w-4 bg-ink" />
            Actual (last {actuals.length}d)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className="inline-block h-0.5 w-4 border-t-2 border-dashed border-accent" />
            Projected ({forecast.horizon_days}d)
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden="true" className="inline-block h-2.5 w-4 rounded-sm bg-accent/15" />
            Residual band (±1.28σ)
          </span>
        </div>
        {forecast.backtest.revenue_mae !== null && (
          <span className="tabular-nums text-muted">
            {forecast.backtest.holdout_days}d backtest MAE: {formatGBP(forecast.backtest.revenue_mae)}/day
            {forecast.backtest.revenue_mape_percent !== null
              ? ` (${forecast.backtest.revenue_mape_percent}% MAPE)`
              : ""}
            {forecast.backtest.orders_mae !== null ? ` · ${forecast.backtest.orders_mae} orders/day` : ""}
          </span>
        )}
      </div>

      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        role="img"
        aria-label={`Daily revenue actuals and ${forecast.horizon_days}-day forecast`}
        className="h-auto w-full overflow-visible"
      >
        {ticks.map((val) => {
          const y = yAt(val);
          return (
            <g key={val}>
              <line
                x1={PAD.left}
                x2={WIDTH - PAD.right}
                y1={y}
                y2={y}
                className="stroke-line"
                strokeWidth={1}
              />
              <text
                x={PAD.left - 8}
                y={y + 4}
                textAnchor="end"
                className="fill-muted text-[11px] tabular-nums"
              >
                {formatGBP(val.toFixed(0)).replace(/\.00$/, "")}
              </text>
            </g>
          );
        })}

        {splitX !== null && (
          <line
            x1={splitX}
            x2={splitX}
            y1={PAD.top}
            y2={HEIGHT - PAD.bottom}
            className="stroke-line"
            strokeDasharray="3 3"
            strokeWidth={1}
          />
        )}

        {bandPoints && <polygon points={bandPoints} className="fill-accent/15" />}
        {actualPath && (
          <path d={actualPath} fill="none" className="stroke-ink" strokeWidth={2} />
        )}
        {projPath && (
          <path
            d={projPath}
            fill="none"
            className="stroke-accent"
            strokeWidth={2}
            strokeDasharray="5 4"
          />
        )}

        {firstLabel && (
          <text x={PAD.left} y={HEIGHT - 6} textAnchor="start" className="fill-muted text-[11px]">
            {shortDate(firstLabel)}
          </text>
        )}
        {splitX !== null && splitLabel && (
          <text x={splitX} y={HEIGHT - 6} textAnchor="middle" className="fill-muted text-[11px]">
            {shortDate(splitLabel)}
          </text>
        )}
        {lastLabel && (
          <text x={WIDTH - PAD.right} y={HEIGHT - 6} textAnchor="end" className="fill-muted text-[11px]">
            {shortDate(lastLabel)}
          </text>
        )}
      </svg>

      <p className="mt-2 text-caption text-muted">{forecast.band_note}</p>
    </div>
  );
}
