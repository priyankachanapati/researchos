import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ComparisonTable } from "@/components/results/comparison-table";
import { formatP, formatStat } from "@/components/results/format";
import { IntervalChart } from "@/components/results/interval-chart";
import type { Comparison, Descriptive } from "@/lib/api";

const desc = (condition: string, mean: number, lo: number, hi: number): Descriptive => ({
  condition, metric: "coverage_at_10", unit: "item", n: 62, mean, sd: 0.2, ci95_low: lo, ci95_high: hi,
  seed_values: {}, seed_mean: mean,
});

const comp = (o: Partial<Comparison> = {}): Comparison => ({
  id: "rrf_vs_dense:coverage_at_10", metric: "coverage_at_10", control: "dense", treatment: "rrf", higher_is_better: true,
  unit: "seed", n: 3, control_mean: 0.9677, treatment_mean: 0.9194, mean_difference: -0.0484,
  difference_ci95_low: -0.0858, difference_ci95_high: -0.011, relative_difference_pct: -5, ratio: 0.95,
  effect_size_dz: -2.1, test: "paired t-test", statistic: -5.2, p_value: 0.0351, p_adjusted: 0.0702,
  note: null, direction: "lower", significant: false, treatment_better: false, ...o,
});

describe("results formatting", () => {
  it("never rounds a tiny p-value to zero", () => {
    expect(formatP(3e-12)).toBe("< 0.0001");
    expect(formatP(0.07019)).toBe("0.07");
    expect(formatStat(0.968387)).toBe("0.968");
    expect(formatStat(0.00031)).toBe("3.1e-4");
    expect(formatStat(null)).toBe("–");
  });
});

describe("IntervalChart", () => {
  it("labels every condition directly and shows the interval on hover", () => {
    const { container } = render(
      <IntervalChart metric="coverage_at_10" higherIsBetter rows={[desc("dense", 0.97, 0.93, 1), desc("rrf", 0.92, 0.86, 0.97)]} />,
    );
    expect(screen.getByRole("img", { name: /dense mean 0.97, rrf mean 0.92/ })).toBeInTheDocument();
    expect(screen.getByText("higher is better", { exact: false })).toBeInTheDocument();
    const rows = container.querySelectorAll("g[tabindex='0']");
    expect(rows).toHaveLength(2);
    fireEvent.mouseEnter(rows[1]);
    expect(screen.getByRole("tooltip")).toHaveTextContent("rrf");
    expect(screen.getByRole("tooltip")).toHaveTextContent("95% CI 0.86 to 0.97");
    expect(screen.getByRole("tooltip")).toHaveTextContent("n = 62 items");
  });
});

describe("ComparisonTable", () => {
  it("states significance only from the adjusted p-value", () => {
    render(
      <ComparisonTable
        comparisons={[
          comp(),
          comp({ id: "lat", metric: "avg_latency_ms", significant: true, treatment_better: false, p_adjusted: 0.0035, direction: "higher" }),
          comp({ id: "one", metric: "precision_at_10", test: null, p_value: null, p_adjusted: null, n: 1, note: "only 1 paired unit(s): no test is possible" }),
        ]}
      />,
    );
    expect(screen.getAllByText("Not significant")).toHaveLength(2);
    expect(screen.getByText("Significant · treatment worse")).toBeInTheDocument();
    expect(screen.getByText(/no test is possible/)).toBeInTheDocument();
    expect(screen.getByText("0.07")).toBeInTheDocument();
  });
});
