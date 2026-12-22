import { AlertTriangle, CheckCircle2, Info, XCircle } from "lucide-react";
import type { RuleEvaluation } from "@/lib/api";
import { cn } from "@/lib/utils";

function icon(e: RuleEvaluation) {
  if (e.passed) return <CheckCircle2 className="size-4 text-success" aria-label="passed" />;
  if (e.severity === "error") return <XCircle className="size-4 text-destructive" aria-label="failed" />;
  if (e.severity === "warning") return <AlertTriangle className="size-4 text-warning" aria-label="warning" />;
  return <Info className="size-4 text-muted-foreground" aria-label="note" />;
}

/**
 * The symbolic rule trace for one artifact: every rule evaluated, its verdict and the
 * deterministic explanation the rule engine produced.
 */
export function RuleTrace({ evaluations }: { evaluations: RuleEvaluation[] }) {
  if (evaluations.length === 0) return <p className="text-sm text-muted-foreground">No rules were evaluated.</p>;
  const failing = evaluations.filter((e) => !e.passed && e.severity === "error").length;
  const warnings = evaluations.filter((e) => !e.passed && e.severity === "warning").length;
  // Failures first, then warnings, then passes.
  const rank = (e: RuleEvaluation) => (e.passed ? 2 : e.severity === "error" ? 0 : 1);
  const sorted = [...evaluations].sort((a, b) => rank(a) - rank(b) || a.rule_id.localeCompare(b.rule_id));
  return (
    <div className="space-y-3">
      <p className="text-sm">
        <span className="font-medium tabular">
          {evaluations.length - failing - warnings}/{evaluations.length}
        </span>{" "}
        <span className="text-muted-foreground">
          rules passed
          {failing > 0 && `, ${failing} blocking`}
          {warnings > 0 && `, ${warnings} ${warnings === 1 ? "warning" : "warnings"}`}
        </span>
      </p>
      <ul className="space-y-1.5">
        {sorted.map((e) => (
          <li
            key={e.rule_id}
            className={cn(
              "rounded-lg border p-2.5",
              !e.passed && e.severity === "error" && "border-destructive/30 bg-destructive/5",
              !e.passed && e.severity === "warning" && "border-warning/40 bg-warning/5",
            )}
          >
            <div className="flex items-start gap-2">
              <span className="mt-px shrink-0">{icon(e)}</span>
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-baseline gap-x-2">
                  <code className="font-mono text-[0.7rem] text-muted-foreground">{e.rule_id}</code>
                  <span className="text-sm font-medium">{e.title ?? e.rule_id}</span>
                </div>
                <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{e.explanation}</p>
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
