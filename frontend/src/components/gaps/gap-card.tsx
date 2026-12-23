"use client";

import { BadgeCheck, ChevronDown, ExternalLink, Quote, Search, ShieldAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { sourceLabel } from "@/components/literature/paper-card";
import type { GapType, ResearchGap } from "@/lib/api";
import { cn } from "@/lib/utils";

export const GAP_META: Record<GapType, { label: string; description: string; tone: string }> = {
  author_reported: {
    label: "Author-reported limitation",
    description: "The authors state it themselves, in a quote verified against the paper.",
    tone: "border-primary/30 bg-primary/5 text-primary",
  },
  inferred: {
    label: "Inferred by the agent",
    description: "The agent's reasoning from the evidence; no author states it.",
    tone: "bg-muted text-muted-foreground",
  },
  candidate: {
    label: "Candidate gap",
    description: "Recurs across papers and the targeted search found nothing addressing it.",
    tone: "border-warning/40 bg-warning/10 text-[color-mix(in_oklch,var(--warning),var(--foreground)_45%)]",
  },
  no_prior_work_found: {
    label: "No prior work found (search-bounded)",
    description: "Nothing addressing it in the databases searched, on the date shown. Not a claim of novelty.",
    tone: "border-success/40 bg-success/10 text-[color-mix(in_oklch,var(--success),var(--foreground)_40%)]",
  },
};

export function GapTypeBadge({ type }: { type: GapType }) {
  return (
    <span
      className={cn("inline-flex h-5 items-center rounded-full border px-2 text-[0.7rem] font-medium whitespace-nowrap", GAP_META[type].tone)}
      title={GAP_META[type].description}
    >
      {GAP_META[type].label}
    </span>
  );
}

const RELATION_LABEL: Record<string, string> = {
  addresses: "Addresses the gap",
  partially: "Partly addresses it (related setting or part of the gap)",
  unrelated: "Does not address it",
  unjudged: "Not judged",
};

function resultLink(r: { doi: string | null; arxiv_id: string | null; url: string | null }): string | null {
  if (r.doi) return `https://doi.org/${r.doi}`;
  if (r.arxiv_id) return `https://arxiv.org/abs/${r.arxiv_id}`;
  return r.url;
}

export function GapCard({ gap, selected }: { gap: ResearchGap; selected?: boolean }) {
  const search = gap.novelty_search;
  const supporting = gap.evidence.filter((e) => e.role === "supports");
  const counter = gap.evidence.filter((e) => e.role === "counter");
  const flagged = gap.evaluations.filter((e) => !e.passed);
  const proposedLabel = GAP_META[gap.proposed_type as GapType]?.label ?? gap.proposed_type;

  return (
    <article className={cn("space-y-3 rounded-xl border bg-card p-4", selected && "ring-2 ring-primary")} aria-label={gap.title}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-[0.7rem] text-muted-foreground">G{gap.position}</span>
        <GapTypeBadge type={gap.gap_type} />
        {gap.proposed_type !== gap.gap_type && (
          <span className="text-[0.7rem] text-muted-foreground">proposed as {proposedLabel.toLowerCase()}, assigned by the rules</span>
        )}
        {selected && <span className="ml-auto text-xs font-medium text-primary">Selected</span>}
      </div>
      <h3 className="text-base leading-snug font-semibold text-balance">{gap.title}</h3>
      <p className="text-sm leading-relaxed">{gap.description}</p>
      <p className="rounded-md bg-muted/50 px-3 py-2 text-xs leading-relaxed text-muted-foreground">
        <span className="font-medium text-foreground">Why this label: </span>
        {gap.type_reason}
      </p>
      <p className="text-sm text-muted-foreground">
        <span className="font-medium text-foreground">Rationale: </span>
        {gap.rationale}
      </p>
      <p className="flex flex-wrap gap-x-3 text-xs text-muted-foreground">
        {gap.sub_question_ids.length > 0 && <span>Sub-questions: {gap.sub_question_ids.join(", ")}</span>}
        {gap.recency.latest_supporting_year && <span>Newest supporting paper: {gap.recency.latest_supporting_year}</span>}
        {gap.recency.latest_related_year && <span>Newest related search result: {gap.recency.latest_related_year}</span>}
      </p>
      {flagged.length > 0 && (
        <ul className="space-y-1">
          {flagged.map((e) => (
            <li key={e.rule_id} className="flex gap-1.5 text-xs text-[color-mix(in_oklch,var(--warning),var(--foreground)_45%)]">
              <ShieldAlert className="mt-0.5 size-3 shrink-0" />
              <span>
                {e.rule_id}: {e.explanation}
              </span>
            </li>
          ))}
        </ul>
      )}

      <section className="space-y-2" aria-label="Supporting evidence">
        <h4 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
          Supporting evidence ({supporting.length})
        </h4>
        <EvidenceList items={supporting} />
        {counter.length > 0 && (
          <>
            <h4 className="pt-1 text-xs font-medium tracking-wide text-muted-foreground uppercase">
              Counter-evidence ({counter.length})
            </h4>
            <EvidenceList items={counter} />
          </>
        )}
      </section>

      <Collapsible>
        <CollapsibleTrigger asChild>
          <Button variant="ghost" size="sm" className="-ml-2 text-muted-foreground">
            <Search /> Targeted search: {search.results?.filter((r) => r.relation === "addresses").length ?? 0} address it,{" "}
            {search.results?.filter((r) => r.relation === "partially").length ?? 0} partly, of {search.results?.length ?? 0}{" "}
            <ChevronDown />
          </Button>
        </CollapsibleTrigger>
        <CollapsibleContent className="space-y-2 pt-1 text-xs">
          <p className="text-muted-foreground">
            Searched {search.searched_at ?? "–"} in {(search.sources_ok ?? []).map(sourceLabel).join(", ") || "no database"}
            {(search.sources_failed ?? []).length > 0 && ` (failed: ${(search.sources_failed ?? []).map(sourceLabel).join(", ")})`}
            {" · queries: "}
            {(search.queries ?? []).map((q) => `“${q}”`).join(", ") || "none"}
            {search.judged === false && " · the addressing judgement was unavailable, so no search-bounded label was given"}
          </p>
          {(search.results ?? []).length === 0 ? (
            <p className="text-muted-foreground">No results outside the papers already in the review.</p>
          ) : (
            <ul className="space-y-1.5">
              {(search.results ?? []).map((r) => {
                const link = resultLink(r);
                return (
                  <li
                    key={r.title}
                    className={cn(
                      "rounded-md border p-2",
                      r.relation === "addresses" && "border-warning/50 bg-warning/5",
                      r.relation === "partially" && "border-dashed border-warning/40",
                    )}
                  >
                    <p className="flex items-start gap-2">
                      <span className="flex-1 font-medium">
                        {r.title} {r.year ? `(${r.year})` : ""}
                      </span>
                      {link && (
                        <a href={link} target="_blank" rel="noopener noreferrer" aria-label={`Open ${r.title}`} className="text-muted-foreground hover:text-foreground">
                          <ExternalLink className="size-3" />
                        </a>
                      )}
                    </p>
                    <p className="mt-0.5 text-muted-foreground">
                      {RELATION_LABEL[r.relation ?? "unjudged"]}
                      {r.reason ? `: ${r.reason}` : ""} · {sourceLabel(r.source)} · similarity {r.similarity.toFixed(3)} · metadata not
                      verified
                    </p>
                  </li>
                );
              })}
            </ul>
          )}
        </CollapsibleContent>
      </Collapsible>
    </article>
  );
}

function EvidenceList({ items }: { items: ResearchGap["evidence"] }) {
  return (
    <ul className="space-y-2">
      {items.map((e) => (
        <li
          key={e.id}
          className={cn(
            "rounded-md border-l-2 bg-muted/40 px-3 py-2 text-xs leading-relaxed",
            e.role === "counter" ? "border-destructive/50" : "border-success/60",
          )}
        >
          <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.7rem] text-muted-foreground">
            <span className="font-medium text-foreground">{e.paper_ref}</span>
            <span>{e.kind === "passage" ? "retrieved passage" : e.kind.replace("_quote", " quote")}</span>
            {e.author_stated && <span className="font-medium text-primary">stated by the authors</span>}
            {e.page && <span>p. {e.page}</span>}
            {e.verified && (
              <span className="inline-flex items-center gap-1 text-success">
                <BadgeCheck className="size-3" /> verified text
              </span>
            )}
            {e.url && (
              <a href={e.url} target="_blank" rel="noopener noreferrer" className="ml-auto hover:text-foreground" aria-label={`Open ${e.paper_title}`}>
                <ExternalLink className="size-3" />
              </a>
            )}
          </div>
          <p className="flex gap-1.5">
            <Quote className="mt-0.5 size-3 shrink-0 text-muted-foreground" />
            <span className="line-clamp-4">{e.quote}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}
