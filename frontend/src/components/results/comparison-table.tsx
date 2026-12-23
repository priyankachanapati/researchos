import type { Comparison } from "@/lib/api";
import { formatP, formatStat } from "./format";

/** The table view of every comparison: the exact numbers behind the charts and the text. */
export function ComparisonTable({ comparisons }: { comparisons: Comparison[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b text-left text-muted-foreground">
            <th className="py-1.5 pr-3 font-medium">Metric</th>
            <th className="py-1.5 pr-3 font-medium">Treatment vs control</th>
            <th className="py-1.5 pr-3 text-right font-medium">Control</th>
            <th className="py-1.5 pr-3 text-right font-medium">Treatment</th>
            <th className="py-1.5 pr-3 text-right font-medium">Δ (95% CI)</th>
            <th className="py-1.5 pr-3 font-medium">Test · n</th>
            <th className="py-1.5 pr-3 text-right font-medium">p</th>
            <th className="py-1.5 pr-3 text-right font-medium">Adjusted p</th>
            <th className="py-1.5 font-medium">Result</th>
          </tr>
        </thead>
        <tbody>
          {comparisons.map((c) => (
            <tr key={c.id} className="border-b align-top last:border-0">
              <td className="py-1.5 pr-3 font-mono">{c.metric}</td>
              <td className="py-1.5 pr-3 font-mono">
                {c.treatment} vs {c.control}
              </td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatStat(c.control_mean)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatStat(c.treatment_mean)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">
                {formatStat(c.mean_difference)}
                {c.difference_ci95_low !== null && (
                  <span className="text-muted-foreground">
                    {" "}
                    ({formatStat(c.difference_ci95_low)}, {formatStat(c.difference_ci95_high)})
                  </span>
                )}
              </td>
              <td className="py-1.5 pr-3">
                {c.test ?? "no test"} · {c.n} {c.unit === "item" ? "items" : "seeds"}
                {c.note && <div className="text-muted-foreground">{c.note}</div>}
              </td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatP(c.p_value)}</td>
              <td className="py-1.5 pr-3 text-right tabular-nums">{formatP(c.p_adjusted)}</td>
              <td className="py-1.5">
                {c.significant ? (
                  <span className="font-medium">
                    Significant · treatment {c.treatment_better ? "better" : "worse"}
                  </span>
                ) : (
                  <span className="text-muted-foreground">Not significant</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
