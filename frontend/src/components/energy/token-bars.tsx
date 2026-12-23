"use client";

import { useState } from "react";
import { stageName } from "@/components/workflow/plan-document";
import type { EnergyStage, ResearchStage } from "@/lib/api";

const nf = new Intl.NumberFormat("en");

/**
 * Model tokens per stage: one series (so no legend), direct labels, and a hover/focus tooltip with
 * the exact split. Bars are thin, rounded at the data end and anchored at zero.
 */
export function TokenBars({ stages }: { stages: EnergyStage[] }) {
  const [active, setActive] = useState<string | null>(null);
  const rows = stages.filter((s) => s.tokens > 0);
  const max = Math.max(1, ...rows.map((s) => s.tokens));
  if (rows.length === 0) return <p className="text-sm text-muted-foreground">No model calls recorded yet.</p>;
  return (
    <figure aria-label="Model tokens by stage">
      <ul className="space-y-2.5">
        {rows.map((s) => {
          const label = s.stage === "unassigned" ? "Not tied to a stage" : stageName(s.stage as ResearchStage);
          const open = active === s.stage;
          return (
            <li
              key={s.stage}
              className="relative grid grid-cols-[9rem_minmax(0,1fr)_6.5rem] items-center gap-3 text-sm"
              onMouseEnter={() => setActive(s.stage)}
              onMouseLeave={() => setActive(null)}
              onFocus={() => setActive(s.stage)}
              onBlur={() => setActive(null)}
              tabIndex={0}
            >
              <span className="truncate">{label}</span>
              <span className="h-3 rounded-r-[4px] bg-[var(--series-1)]" style={{ width: `${Math.max(1, (s.tokens / max) * 100)}%` }} />
              <span className="text-right tabular-nums text-muted-foreground">
                {nf.format(s.tokens)} · {Math.round(s.token_share * 100)}%
              </span>
              {open && (
                <div role="tooltip" className="absolute top-full left-36 z-10 mt-1 rounded-md border bg-popover px-2.5 py-1.5 text-xs shadow-md">
                  <div className="font-medium">{label}</div>
                  <div className="tabular-nums">
                    {nf.format(s.input_tokens)} in · {nf.format(s.output_tokens)} out · {s.calls} call{s.calls === 1 ? "" : "s"}
                    {s.errors ? ` (${s.errors} failed)` : ""}
                  </div>
                  <div className="text-muted-foreground tabular-nums">{(s.latency_ms / 1000).toFixed(1)} s waiting for models</div>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </figure>
  );
}
