"use client";

import { useState } from "react";
import { BadgeCheck, ExternalLink, ShieldAlert } from "lucide-react";
import { cn } from "@/lib/utils";
import type { CodeDetail } from "@/lib/api";
import { ExecutionCard } from "./execution-card";

export function CodeView({ detail }: { detail: CodeDetail }) {
  const { code, executions } = detail;
  const [active, setActive] = useState(code.entrypoint);
  const file = code.files.find((f) => f.path === active) ?? code.files[0];
  return (
    <div className="space-y-5">
      <p className="text-sm text-muted-foreground">{code.notes}</p>
      <div className="overflow-hidden rounded-lg border">
        <div role="tablist" aria-label="Files" className="flex gap-1 overflow-x-auto border-b bg-muted/40 px-2 py-1">
          {code.files.map((f) => (
            <button
              key={f.path}
              role="tab"
              type="button"
              aria-selected={f.path === file?.path}
              onClick={() => setActive(f.path)}
              className={cn(
                "rounded px-2 py-1 font-mono text-xs",
                f.path === file?.path ? "bg-background font-medium shadow-sm" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {f.path}
              {f.path === code.entrypoint && " ▶"}
            </button>
          ))}
        </div>
        <pre className="max-h-[32rem] overflow-auto p-3 text-[0.72rem] leading-relaxed">
          <code>{file?.content}</code>
        </pre>
      </div>

      <section className="space-y-2" aria-label="Documentation citations">
        <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Documentation citations ({code.kb_citations.filter((c) => c.verified).length} verified of {code.kb_citations.length})
        </h3>
        {code.kb_citations.length === 0 ? (
          <p className="text-sm text-muted-foreground">None given.</p>
        ) : (
          <ul className="space-y-2">
            {code.kb_citations.map((c, i) => (
              <li key={i} className={cn("rounded-md border-l-2 bg-muted/40 px-3 py-2 text-xs", c.verified ? "border-success/60" : "border-destructive/50")}>
                <p className="mb-1 flex flex-wrap items-center gap-2 text-[0.7rem] text-muted-foreground">
                  <span className="font-medium text-foreground">{c.used_for}</span>
                  {c.source && <span>{c.source}</span>}
                  {c.verified ? (
                    <span className="inline-flex items-center gap-1 text-success">
                      <BadgeCheck className="size-3" /> found in the documentation
                    </span>
                  ) : (
                    <span className="inline-flex items-center gap-1 text-destructive">
                      <ShieldAlert className="size-3" /> not found in the documentation
                    </span>
                  )}
                  {c.url && (
                    <a href={c.url} target="_blank" rel="noopener noreferrer" className="ml-auto hover:text-foreground" aria-label="Open documentation">
                      <ExternalLink className="size-3" />
                    </a>
                  )}
                </p>
                <p>“{c.quote}”</p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="space-y-2" aria-label="Attempts">
        <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Attempts ({code.attempts.length})</h3>
        <ol className="space-y-1.5 text-xs">
          {code.attempts.map((a) => (
            <li key={a.attempt} className="rounded-md border p-2">
              <p className="font-medium">
                Attempt {a.attempt}: {a.problems.length === 0 ? "passed" : `${a.problems.length} problem(s)`} · smoke run {a.smoke}
              </p>
              {a.problems.length > 0 && (
                <ul className="mt-1 list-disc space-y-0.5 pl-5 text-muted-foreground">
                  {a.problems.map((p, i) => (
                    <li key={i} className="whitespace-pre-wrap">
                      {p.slice(0, 600)}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </section>

      {executions.length > 0 && (
        <section className="space-y-2" aria-label="Sandbox runs">
          <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Sandbox runs</h3>
          {executions.map((e) => (
            <ExecutionCard key={e.id} execution={e} />
          ))}
        </section>
      )}
    </div>
  );
}
