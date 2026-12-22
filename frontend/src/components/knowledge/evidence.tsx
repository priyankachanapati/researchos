"use client";

import { forwardRef, useState } from "react";
import { ChevronDown, ExternalLink, Info } from "lucide-react";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { KBConfidence, KBPassage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { MiniMarkdown } from "./mini-markdown";

const pct = (x: number) => `${Math.round(x * 100)}%`;

export function relevanceTone(r: number) {
  return r >= 0.75 ? "bg-success" : r >= 0.5 ? "bg-primary" : r >= 0.3 ? "bg-warning" : "bg-muted-foreground/40";
}

export function ConfidenceMeter({ confidence }: { confidence: KBConfidence }) {
  const { score, label, components: c, weights, thresholds } = confidence;
  const tone = label === "high" ? "text-success" : label === "medium" ? "text-primary" : "text-warning";
  const rows: Array<[string, string, string]> = [
    ["Top passage relevance", pct(c.top_relevance), `weight ${weights.top_relevance}`],
    [
      "Supporting passages",
      `${c.supporting_passages} ≥ ${thresholds.support.toFixed(2)}`,
      `weight ${weights.support}`,
    ],
  ];
  if (c.citation_coverage !== null)
    rows.push([
      "Grounded coverage",
      `${pct(c.citation_coverage)} cited · ${pct(c.verified_citation_ratio ?? 0)} verified`,
      `weight ${weights.grounded_coverage}`,
    ]);
  return (
    <div className="space-y-3">
      <div className="flex items-baseline justify-between">
        <span className="text-xs font-medium text-muted-foreground uppercase">
          {confidence.kind === "answer" ? "Answer confidence" : "Retrieval confidence"}
        </span>
        <span className={cn("text-sm font-semibold capitalize", tone)}>{label}</span>
      </div>
      <div className="flex items-center gap-3">
        <div className="h-2 flex-1 overflow-hidden rounded-full bg-muted" role="meter" aria-valuenow={score} aria-valuemin={0} aria-valuemax={1} aria-label="Confidence">
          <div className={cn("h-full rounded-full", relevanceTone(score))} style={{ width: pct(score) }} />
        </div>
        <span className="w-10 text-right font-mono text-sm tabular">{score.toFixed(2)}</span>
      </div>
      <dl className="space-y-1.5 text-xs">
        {rows.map(([k, v, w]) => (
          <div key={k} className="flex justify-between gap-3">
            <dt className="text-muted-foreground">{k}</dt>
            <dd className="text-right tabular">
              {v} <span className="text-muted-foreground/70">· {w}</span>
            </dd>
          </div>
        ))}
      </dl>
      <p className="flex gap-1.5 text-[0.7rem] leading-relaxed text-muted-foreground">
        <Info className="mt-px size-3 shrink-0" />
        <span>
          Refuses below a top relevance of {thresholds.refuse_below.toFixed(2)} ·{" "}
          {thresholds.calibrated ? thresholds.calibration_note : "thresholds are defaults, not yet calibrated"} ·{" "}
          {confidence.method}
        </span>
      </p>
    </div>
  );
}

export const PassageCard = forwardRef<HTMLElement, { passage: KBPassage; highlighted?: boolean; cited?: boolean }>(
  function PassageCard({ passage: p, highlighted, cited }, ref) {
    const [open, setOpen] = useState(false);
    return (
      <article
        ref={ref}
        id={`passage-${p.rank}`}
        className={cn(
          "scroll-mt-24 rounded-xl border bg-card p-4 transition-shadow",
          highlighted && "ring-2 ring-primary/60",
        )}
      >
        <header className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span
            className={cn(
              "flex size-6 items-center justify-center rounded-md font-mono text-xs font-semibold",
              cited ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground",
            )}
          >
            {p.rank}
          </span>
          <span className="rounded-md bg-secondary px-1.5 py-0.5 text-[0.7rem] font-medium">
            {p.framework} {p.version}
          </span>
          <span className="min-w-0 flex-1 truncate text-sm font-medium" title={p.heading_path}>
            {p.heading_path}
          </span>
          <Tooltip>
            <TooltipTrigger asChild>
              <span className="flex items-center gap-1.5 text-xs text-muted-foreground tabular">
                <span className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
                  <span className={cn("block h-full", relevanceTone(p.relevance))} style={{ width: pct(p.relevance) }} />
                </span>
                {pct(p.relevance)}
              </span>
            </TooltipTrigger>
            <TooltipContent>Cross-encoder relevance: sigmoid(logit {p.rerank_logit.toFixed(2)})</TooltipContent>
          </Tooltip>
        </header>
        <MiniMarkdown source={p.content} className="mt-3 line-clamp-none text-[0.85rem] text-foreground/90" />
        <footer className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t pt-2.5 text-xs text-muted-foreground">
          <a
            href={p.url}
            target="_blank"
            rel="noreferrer noopener"
            className="inline-flex items-center gap-1 hover:text-foreground hover:underline"
          >
            {p.source_name} · {p.document_title} <ExternalLink className="size-3" />
          </a>
          <Collapsible open={open} onOpenChange={setOpen}>
            <CollapsibleTrigger className="inline-flex items-center gap-1 hover:text-foreground">
              Why this passage <ChevronDown className={cn("size-3 transition-transform", open && "rotate-180")} />
            </CollapsibleTrigger>
            <CollapsibleContent className="mt-2 w-full">
              <dl className="grid grid-cols-2 gap-x-6 gap-y-1 font-mono text-[0.7rem] sm:grid-cols-4">
                <ScoreRow k="semantic rank" v={p.semantic_rank ?? "—"} />
                <ScoreRow k="cosine sim." v={p.semantic_similarity?.toFixed(3) ?? "—"} />
                <ScoreRow k="keyword rank" v={p.keyword_rank ?? "—"} />
                <ScoreRow k="ts_rank_cd" v={p.keyword_score?.toFixed(3) ?? "—"} />
                <ScoreRow k="RRF score" v={p.rrf_score.toFixed(4)} />
                <ScoreRow k="rerank logit" v={p.rerank_logit.toFixed(2)} />
                <ScoreRow k="relevance" v={p.relevance.toFixed(3)} />
                <ScoreRow k="licence" v={p.license} />
              </dl>
            </CollapsibleContent>
          </Collapsible>
        </footer>
      </article>
    );
  },
);

function ScoreRow({ k, v }: { k: string; v: string | number }) {
  return (
    <div className="flex justify-between gap-2">
      <dt className="text-muted-foreground">{k}</dt>
      <dd>{v}</dd>
    </div>
  );
}
