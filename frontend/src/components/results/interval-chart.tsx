"use client";

import { useEffect, useRef, useState } from "react";
import type { Descriptive } from "@/lib/api";
import { formatStat } from "./format";

/** Fixed categorical order: control first, then treatments in design order. Never cycled. */
export const SERIES = ["var(--series-1)", "var(--series-2)", "var(--series-3)"];

const ROW = 40;
const LABEL_W = 112;
const VALUE_W = 64;
const PAD_TOP = 8;
const AXIS_H = 24;
const DEFAULT_WIDTH = 520;

function ticks(lo: number, hi: number): number[] {
  const span = hi - lo || Math.abs(hi) || 1;
  const step = 10 ** Math.floor(Math.log10(span / 4));
  const nice = [1, 2, 5, 10].map((m) => m * step).find((s) => span / s <= 5) ?? step * 10;
  const out: number[] = [];
  for (let v = Math.ceil(lo / nice) * nice; v <= hi + nice * 1e-9; v += nice) out.push(Number(v.toPrecision(12)));
  return out;
}

/**
 * One metric: each condition's mean (dot) with its 95% confidence interval (whisker).
 * Conditions are direct-labelled, so identity never rests on colour alone; values are
 * printed at the end of each row and the full numbers are in the statistics table.
 */
export function IntervalChart({
  metric,
  rows,
  higherIsBetter,
}: {
  metric: string;
  rows: Descriptive[];
  higherIsBetter: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const box = useRef<HTMLElement>(null);
  const [WIDTH, setWidth] = useState(DEFAULT_WIDTH);
  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    // draw at the real pixel width so text never scales with the layout
    const ro = new ResizeObserver(([e]) => setWidth(Math.max(280, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  const values = rows.flatMap((r) => [r.ci95_low, r.ci95_high, r.mean]).filter((v): v is number => v !== null);
  if (values.length === 0) return null;
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (lo === hi) {
    lo -= Math.abs(lo) * 0.1 || 1;
    hi += Math.abs(hi) * 0.1 || 1;
  }
  const pad = (hi - lo) * 0.08;
  lo -= pad;
  hi += pad;
  const plotW = WIDTH - LABEL_W - VALUE_W;
  const x = (v: number) => LABEL_W + ((v - lo) / (hi - lo)) * plotW;
  const height = PAD_TOP + rows.length * ROW + AXIS_H;
  const t = ticks(lo, hi);
  const active = hover === null ? null : rows[hover];

  return (
    <figure ref={box} className="relative">
      <figcaption className="mb-1 flex items-baseline justify-between gap-2">
        <span className="font-mono text-xs font-medium">{metric}</span>
        <span className="text-[11px] text-muted-foreground">
          mean · 95% CI · {higherIsBetter ? "higher is better" : "lower is better"}
        </span>
      </figcaption>
      <svg
        viewBox={`0 0 ${WIDTH} ${height}`}
        width={WIDTH}
        height={height}
        className="block overflow-visible"
        role="img"
        aria-label={`${metric}: ${rows.map((r) => `${r.condition} mean ${formatStat(r.mean)}`).join(", ")}`}
        onMouseLeave={() => setHover(null)}
      >
        {t.map((v) => (
          <g key={v}>
            <line x1={x(v)} x2={x(v)} y1={PAD_TOP} y2={height - AXIS_H} className="stroke-border" strokeWidth={1} />
            <text x={x(v)} y={height - 8} textAnchor="middle" className="fill-muted-foreground text-[10px] tabular-nums">
              {formatStat(v)}
            </text>
          </g>
        ))}
        {rows.map((r, i) => {
          const cy = PAD_TOP + i * ROW + ROW / 2;
          const color = SERIES[i % SERIES.length];
          const dim = hover !== null && hover !== i;
          return (
            <g key={r.condition} opacity={dim ? 0.45 : 1} onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} tabIndex={0}>
              <rect x={0} y={cy - ROW / 2} width={WIDTH} height={ROW} fill="transparent" />
              <text x={LABEL_W - 10} y={cy + 4} textAnchor="end" className="fill-foreground font-mono text-[11px]">
                {r.condition}
              </text>
              {r.ci95_low !== null && r.ci95_high !== null && (
                <g stroke={color} strokeWidth={2} strokeLinecap="round">
                  <line x1={x(r.ci95_low)} x2={x(r.ci95_high)} y1={cy} y2={cy} />
                  <line x1={x(r.ci95_low)} x2={x(r.ci95_low)} y1={cy - 5} y2={cy + 5} />
                  <line x1={x(r.ci95_high)} x2={x(r.ci95_high)} y1={cy - 5} y2={cy + 5} />
                </g>
              )}
              {r.mean !== null && <circle cx={x(r.mean)} cy={cy} r={5} fill={color} className="stroke-card" strokeWidth={2} />}
              <text x={WIDTH - 4} y={cy + 4} textAnchor="end" className="fill-muted-foreground text-[11px] tabular-nums">
                {formatStat(r.mean)}
              </text>
            </g>
          );
        })}
      </svg>
      {active && (
        <div
          role="tooltip"
          className="pointer-events-none absolute right-2 z-10 rounded-md border bg-popover px-2.5 py-1.5 text-[11px] text-popover-foreground shadow-md"
          style={{ top: PAD_TOP + (hover ?? 0) * ROW + ROW + 14 }}
        >
          <div className="font-mono font-medium">{active.condition}</div>
          <div className="tabular-nums">
            mean {formatStat(active.mean)}
            {active.ci95_low !== null && ` · 95% CI ${formatStat(active.ci95_low)} to ${formatStat(active.ci95_high)}`}
          </div>
          <div className="text-muted-foreground">
            n = {active.n} {active.unit === "item" ? "items" : "seeds"}
            {active.sd !== null && ` · sd ${formatStat(active.sd)}`}
          </div>
        </div>
      )}
    </figure>
  );
}
