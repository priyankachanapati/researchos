/** Compact, honest number formatting for statistics (never rounds a small p-value to 0). */
export function formatStat(v: number | null | undefined): string {
  if (v === null || v === undefined || !Number.isFinite(v)) return "–";
  const a = Math.abs(v);
  if (a === 0) return "0";
  if (a >= 1000) return v.toFixed(0);
  if (a >= 100) return v.toFixed(1);
  if (a >= 0.001) return Number(v.toPrecision(3)).toString();
  return v.toExponential(1);
}

export function formatP(p: number | null | undefined): string {
  if (p === null || p === undefined) return "–";
  if (p < 0.0001) return "< 0.0001";
  return Number(p.toPrecision(2)).toString();
}
