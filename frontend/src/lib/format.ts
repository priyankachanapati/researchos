const UNITS: Array<[Intl.RelativeTimeFormatUnit, number]> = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
];

const rtf = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

export function relativeTime(iso: string, now: Date = new Date()): string {
  const seconds = Math.round((new Date(iso).getTime() - now.getTime()) / 1000);
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size) return rtf.format(Math.round(seconds / size), unit);
  }
  return "just now";
}

export function absoluteTime(iso: string): string {
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
}

export function pluralize(count: number, singular: string, plural = `${singular}s`): string {
  return `${count} ${count === 1 ? singular : plural}`;
}

/** Human description of an audit entry, derived only from the recorded diff. */
export function describeAudit(entry: {
  action: "insert" | "update" | "delete";
  entity_type: string;
  diff: Record<string, unknown>;
}): string {
  if (entry.entity_type === "research_questions") {
    const row = (entry.diff.new ?? entry.diff.old) as { version?: number } | undefined;
    const v = row?.version ? ` v${row.version}` : "";
    if (entry.action === "insert") return v === " v1" ? "Added research question" : `Revised research question to${v}`;
    if (entry.action === "delete") return `Removed research question${v}`;
    return `Updated research question${v}`;
  }
  if (entry.action === "insert") return "Created project";
  if (entry.action === "delete") return "Deleted project";
  const fields = Object.keys(entry.diff);
  const status = entry.diff.status as { old?: string; new?: string } | undefined;
  if (fields.length === 1 && status?.new) return `Changed status to ${status.new}`;
  const names: Record<string, string> = { title: "title", description: "description", status: "status", budget: "budget" };
  const changed = fields.map((f) => names[f] ?? f.replaceAll("_", " "));
  return changed.length ? `Updated ${changed.join(", ")}` : "Updated project";
}
