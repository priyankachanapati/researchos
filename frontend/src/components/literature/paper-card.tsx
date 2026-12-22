"use client";

import { useState } from "react";
import { BadgeCheck, ChevronDown, ExternalLink, FileText, FileWarning, Quote, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Skeleton } from "@/components/ui/skeleton";
import { paperLink, type PaperMeta, type ProjectPaper, type QuotedItem } from "@/lib/api";
import { usePaperAbstract } from "@/lib/queries";
import { cn } from "@/lib/utils";

const SOURCE_LABEL: Record<string, string> = {
  arxiv: "arXiv",
  semantic_scholar: "Semantic Scholar",
  openalex: "OpenAlex",
};

const REGISTRY: Record<string, string> = { crossref: "Crossref", datacite: "DataCite", arxiv: "arXiv" };

export function sourceLabel(source: string): string {
  return SOURCE_LABEL[source] ?? source;
}

export function authorLine(paper: Pick<PaperMeta, "authors" | "year" | "venue">): string {
  const names = paper.authors.map((a) => a.name).filter(Boolean);
  const who = names.length > 3 ? `${names.slice(0, 3).join(", ")} et al.` : names.join(", ") || "Unknown authors";
  return [who, paper.year ?? "n.d.", paper.venue].filter(Boolean).join(" · ");
}

function Tag({ children, tone }: { children: React.ReactNode; tone?: "ok" | "warn" | "bad" }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 items-center gap-1 rounded-full border px-2 text-[0.7rem] whitespace-nowrap text-muted-foreground [&_svg]:size-3",
        tone === "ok" && "border-success/40 bg-success/10 text-[color-mix(in_oklch,var(--success),var(--foreground)_40%)]",
        tone === "warn" && "border-warning/40 bg-warning/10 text-[color-mix(in_oklch,var(--warning),var(--foreground)_45%)]",
        tone === "bad" && "border-destructive/30 bg-destructive/5 text-destructive",
      )}
    >
      {children}
    </span>
  );
}

export function QuoteBlock({ item, kind }: { item: QuotedItem; kind: "finding" | "limitation" }) {
  return (
    <li className="space-y-1.5">
      <p className="text-sm">
        {item.statement}
        {kind === "limitation" && (
          <span className="ml-2 align-middle">
            <Tag tone={item.stated_by_authors ? undefined : "warn"}>
              {item.stated_by_authors ? "stated by the authors" : "inferred by the agent"}
            </Tag>
          </span>
        )}
      </p>
      <blockquote
        className={cn(
          "flex gap-2 rounded-md border-l-2 bg-muted/40 px-3 py-2 text-xs leading-relaxed",
          item.verified ? "border-success/60" : "border-destructive/50",
        )}
      >
        <Quote className="mt-0.5 size-3 shrink-0 text-muted-foreground" />
        <span className="flex-1">
          “{item.quote}”
          <span className="mt-1 flex flex-wrap items-center gap-2 text-[0.7rem] text-muted-foreground">
            {item.verified ? (
              <span className="inline-flex items-center gap-1 text-success">
                <BadgeCheck className="size-3" /> found verbatim in the paper
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 text-destructive">
                <ShieldAlert className="size-3" /> not found in the paper text: excluded from evidence
              </span>
            )}
            {item.page && <span>page {item.page}</span>}
          </span>
        </span>
      </blockquote>
    </li>
  );
}

export function PaperCard({ projectId, item }: { projectId: string; item: ProjectPaper }) {
  const [open, setOpen] = useState(false);
  const [showAbstract, setShowAbstract] = useState(false);
  const { paper, analysis } = item;
  const abstract = usePaperAbstract(projectId, showAbstract ? paper.id : null);
  const link = paperLink(paper);

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="rounded-xl border bg-card">
      <div className="flex items-start gap-3 p-4">
        <span className="mt-0.5 font-mono text-[0.7rem] text-muted-foreground tabular">#{item.rank}</span>
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-start gap-2">
            <h3 className="flex-1 text-sm leading-snug font-medium text-balance">{paper.title}</h3>
            {link && (
              <a
                href={link}
                target="_blank"
                rel="noopener noreferrer"
                className="shrink-0 text-muted-foreground hover:text-foreground"
                aria-label={`Open ${paper.title} at the publisher`}
              >
                <ExternalLink className="size-4" />
              </a>
            )}
          </div>
          <p className="text-xs text-muted-foreground">{authorLine(paper)}</p>
          <div className="flex flex-wrap gap-1.5">
            {paper.metadata_verified ? (
              <Tag tone="ok">
                <BadgeCheck /> verified via {REGISTRY[paper.verification.method ?? ""] ?? "registry"}
              </Tag>
            ) : (
              <Tag tone="bad">
                <ShieldAlert /> unverified
              </Tag>
            )}
            {paper.fulltext_status === "full_text" ? (
              <Tag>
                <FileText /> full text{paper.page_count ? ` · ${paper.page_count} pp.` : ""}
              </Tag>
            ) : paper.fulltext_status === "abstract_only" ? (
              <Tag tone="warn">
                <FileWarning /> abstract only
              </Tag>
            ) : null}
            <Tag>
              <span title="Cosine similarity between the research question and the title + abstract (bge-small embeddings)">
                similarity {item.relevance.toFixed(3)}
              </span>
            </Tag>
            {paper.citation_count !== null && <Tag>{paper.citation_count.toLocaleString()} citations</Tag>}
            {paper.sources.map((s) => (
              <Tag key={s}>{sourceLabel(s)}</Tag>
            ))}
          </div>
          {!item.included && <p className="text-xs text-muted-foreground">Excluded: {item.inclusion_reason}</p>}
          {analysis?.status === "failed" && (
            <p className="text-xs text-destructive">Analysis failed: {analysis.error}</p>
          )}
        </div>
        {(analysis?.status === "ok" || item.included) && (
          <CollapsibleTrigger asChild>
            <Button variant="ghost" size="icon-sm" aria-label={open ? "Hide analysis" : "Show analysis"}>
              <ChevronDown className={cn("transition-transform", open && "rotate-180")} />
            </Button>
          </CollapsibleTrigger>
        )}
      </div>
      <CollapsibleContent>
        <div className="space-y-4 border-t px-4 py-4 pl-11">
          {analysis?.status === "ok" ? (
            <>
              <p className="text-xs text-muted-foreground">
                Analysed from {analysis.based_on === "full_text" ? "the full text" : "the abstract"}
                {analysis.model ? ` by ${analysis.model}` : ""}.
              </p>
              {analysis.relevance_note && <p className="text-sm italic">{analysis.relevance_note}</p>}
              <section className="space-y-1">
                <h4 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Method</h4>
                <p className="text-sm">{analysis.methodology}</p>
              </section>
              <section className="space-y-2">
                <h4 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Findings</h4>
                {analysis.findings.length ? (
                  <ul className="space-y-3">
                    {analysis.findings.map((f) => (
                      <QuoteBlock key={f.evidence_id} item={f} kind="finding" />
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">No findings extracted.</p>
                )}
              </section>
              <section className="space-y-2">
                <h4 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Limitations</h4>
                {analysis.limitations.length ? (
                  <ul className="space-y-3">
                    {analysis.limitations.map((f) => (
                      <QuoteBlock key={f.evidence_id} item={f} kind="limitation" />
                    ))}
                  </ul>
                ) : (
                  <p className="text-sm text-muted-foreground">None stated in the analysed text.</p>
                )}
              </section>
              {analysis.conclusions && (
                <section className="space-y-1">
                  <h4 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Conclusion</h4>
                  <p className="text-sm">{analysis.conclusions}</p>
                </section>
              )}
            </>
          ) : (
            <p className="text-sm text-muted-foreground">Not analysed yet.</p>
          )}
          <div>
            {!showAbstract ? (
              <Button variant="link" size="sm" className="h-auto px-0" onClick={() => setShowAbstract(true)}>
                Show abstract
              </Button>
            ) : abstract.isPending ? (
              <Skeleton className="h-16" />
            ) : (
              <p className="text-xs leading-relaxed whitespace-pre-line text-muted-foreground">
                {abstract.data?.abstract ?? "No abstract available."}
              </p>
            )}
          </div>
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
