"use client";

import { ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import type { Execution } from "@/lib/api";
import { cn } from "@/lib/utils";

const STATUS: Record<Execution["status"], { label: string; tone: string }> = {
  succeeded: { label: "Succeeded", tone: "text-success" },
  failed: { label: "Failed", tone: "text-destructive" },
  timeout: { label: "Timed out", tone: "text-destructive" },
  invalid_results: { label: "Invalid results.json", tone: "text-destructive" },
  error: { label: "Sandbox error", tone: "text-destructive" },
};

export function ResultsTable({ results }: { results: NonNullable<Execution["results"]> }) {
  const metrics = [...new Set(results.conditions.flatMap((c) => Object.keys(c.metrics)))];
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b text-left text-muted-foreground">
            <th className="py-1.5 pr-3 font-medium">Condition</th>
            <th className="py-1.5 pr-3 font-medium">Seed</th>
            {metrics.map((m) => (
              <th key={m} className="py-1.5 pr-3 text-right font-mono font-medium">
                {m}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {results.conditions.map((c, i) => (
            <tr key={i} className="border-b last:border-0">
              <td className="py-1.5 pr-3 font-mono">{c.name}</td>
              <td className="py-1.5 pr-3 tabular">{c.seed}</td>
              {metrics.map((m) => (
                <td key={m} className="py-1.5 pr-3 text-right tabular">
                  {c.metrics[m] === undefined ? "–" : Number(c.metrics[m]).toPrecision(4)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ExecutionCard({ execution }: { execution: Execution }) {
  const s = STATUS[execution.status];
  return (
    <div className="space-y-2 rounded-lg border p-3 text-sm" aria-label={`${execution.kind} run`}>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="font-medium">{execution.kind === "smoke" ? "Smoke run" : "Full run"}</span>
        <span className={cn("font-medium", s.tone)}>{s.label}</span>
        <span className="text-xs text-muted-foreground">
          {execution.duration_ms !== null ? `${(execution.duration_ms / 1000).toFixed(1)} s` : "–"} of {execution.timeout_s} s limit ·{" "}
          {execution.provider === "e2b" ? "E2B sandbox, network off" : execution.provider}
          {execution.exit_code !== null && ` · exit ${execution.exit_code}`}
        </span>
      </p>
      {execution.problems.length > 0 && (
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-destructive">
          {execution.problems.map((p, i) => (
            <li key={i} className="whitespace-pre-wrap">
              {p}
            </li>
          ))}
        </ul>
      )}
      {execution.results && <ResultsTable results={execution.results} />}
      {(execution.stdout_tail || execution.stderr_tail) && (
        <Collapsible>
          <CollapsibleTrigger asChild>
            <Button variant="ghost" size="sm" className="-ml-2 text-muted-foreground">
              Output <ChevronDown />
            </Button>
          </CollapsibleTrigger>
          <CollapsibleContent className="space-y-2">
            {execution.stdout_tail && (
              <pre className="max-h-60 overflow-auto rounded-md bg-muted p-2 text-[0.7rem] leading-relaxed">{execution.stdout_tail}</pre>
            )}
            {execution.stderr_tail && (
              <pre className="max-h-60 overflow-auto rounded-md bg-destructive/5 p-2 text-[0.7rem] leading-relaxed">
                {execution.stderr_tail}
              </pre>
            )}
          </CollapsibleContent>
        </Collapsible>
      )}
    </div>
  );
}
