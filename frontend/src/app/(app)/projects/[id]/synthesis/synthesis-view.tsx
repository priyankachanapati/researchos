"use client";

import Link from "next/link";
import { useState } from "react";
import { BadgeCheck, ExternalLink, GitCompareArrows, Loader2, Quote, Wrench } from "lucide-react";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import type { ClaimType, Project, Run, SynthesisClaim, SynthesisSummary } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useSyntheses, useSynthesisDetail } from "@/lib/queries";
import { cn } from "@/lib/utils";

export const CLAIM_META: Record<ClaimType, { label: string; description: string; tone: string }> = {
  consensus: {
    label: "Consensus",
    description: "Supported by at least two different papers",
    tone: "border-success/40 bg-success/10 text-[color-mix(in_oklch,var(--success),var(--foreground)_40%)]",
  },
  contradiction: {
    label: "Contradiction",
    description: "Papers disagree; evidence on both sides",
    tone: "border-destructive/30 bg-destructive/5 text-destructive",
  },
  common_approach: {
    label: "Common approach",
    description: "A method or practice several papers share",
    tone: "border-primary/30 bg-primary/5 text-primary",
  },
  finding: {
    label: "Finding",
    description: "Reported by a single paper",
    tone: "bg-muted text-muted-foreground",
  },
};

const ORDER: ClaimType[] = ["consensus", "contradiction", "common_approach", "finding"];

export function SynthesisView() {
  return <ProjectFrame>{(d) => <SynthesisBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

function SynthesisBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const working = latestRun?.status === "running" && (latestRun.current_stage === "synthesis" || latestRun.current_stage === "literature");
  const list = useSyntheses(project.id, working);
  const [chosen, setChosen] = useState<string | null>(null);
  const selectedId = chosen ?? list.data?.[0]?.id ?? null;
  const detail = useSynthesisDetail(selectedId);

  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.isPending) return <Skeleton className="h-96 rounded-xl" />;
  if (list.data.length === 0) {
    return working ? (
      <EmptyState
        icon={<Loader2 className="animate-spin" />}
        title="The synthesis is on its way"
        description="It is written once the literature review has finished analysing papers."
        className="py-20"
      />
    ) : (
      <EmptyState
        icon={<GitCompareArrows />}
        title="No synthesis yet"
        description="The synthesis agent runs after the literature review."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}`}>Go to overview</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }
  const summary = list.data.find((x) => x.id === selectedId) ?? list.data[0];

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Synthesis · v{summary.version}</CardTitle>
            <CardDescription>
              Written{" "}
              <time dateTime={summary.created_at} title={absoluteTime(summary.created_at)}>
                {relativeTime(summary.created_at)}
              </time>{" "}
              from {summary.content.evidence_count} verified evidence items{summary.model ? ` · ${summary.model}` : ""}
            </CardDescription>
            {list.data.length > 1 && (
              <CardAction>
                <Select value={summary.id} onValueChange={setChosen}>
                  <SelectTrigger size="sm" aria-label="Synthesis version" className="w-28">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {list.data.map((x) => (
                      <SelectItem key={x.id} value={x.id}>
                        v{x.version}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </CardAction>
            )}
          </CardHeader>
          <CardContent className="space-y-5">
            <p className="text-sm leading-relaxed">{summary.content.overview}</p>
            {summary.content.themes.length > 0 && (
              <div className="grid gap-3 sm:grid-cols-2">
                {summary.content.themes.map((t) => (
                  <div key={t.title} className="rounded-lg border p-3">
                    <p className="text-sm font-medium">{t.title}</p>
                    <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{t.summary}</p>
                  </div>
                ))}
              </div>
            )}
          </CardContent>
        </Card>

        {detail.isError ? (
          <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
        ) : detail.isPending ? (
          <Skeleton className="h-64 rounded-xl" />
        ) : (
          <ClaimList claims={detail.data.claims} />
        )}

        {summary.content.open_questions.length > 0 && (
          <Card className="gap-3">
            <CardHeader>
              <CardTitle>Open questions</CardTitle>
              <CardDescription>What the evidence leaves unanswered: input for gap identification.</CardDescription>
            </CardHeader>
            <CardContent>
              <ul className="list-disc space-y-1 pl-5 text-sm">
                {summary.content.open_questions.map((q) => (
                  <li key={q}>{q}</li>
                ))}
              </ul>
            </CardContent>
          </Card>
        )}
      </div>

      <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Rule checks</CardTitle>
            <CardDescription>Evaluated on the final claims.</CardDescription>
          </CardHeader>
          <CardContent>
            {detail.data ? <RuleTrace evaluations={detail.data.evaluations} /> : <Skeleton className="h-40" />}
          </CardContent>
        </Card>
        <FixesCard summary={summary} />
      </div>
    </div>
  );
}

function FixesCard({ summary }: { summary: SynthesisSummary }) {
  const { actions, repairs } = summary.content;
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle>Rule enforcement</CardTitle>
        <CardDescription>How the rules shaped this synthesis.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p className="text-muted-foreground">
          {repairs.length === 0
            ? "The first draft passed the blocking rules."
            : `${repairs.length} repair round${repairs.length === 1 ? "" : "s"} (violations: ${[...new Set(repairs.flat())].join(", ")}).`}
        </p>
        {actions.length > 0 ? (
          <ul className="space-y-2">
            {actions.map((a, i) => (
              <li key={i} className="flex gap-2 text-xs">
                <Wrench className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                <span>
                  Claim {a.claim}:{" "}
                  {a.action === "reclassified"
                    ? `reclassified from ${a.from} to ${a.to} (${a.reason})`
                    : a.action === "removed_uncited_claim"
                      ? "removed: it cited no existing evidence"
                      : `dropped unknown evidence labels ${(a.labels ?? []).join(", ")}`}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-xs text-muted-foreground">No automatic fixes were needed.</p>
        )}
      </CardContent>
    </Card>
  );
}

export function ClaimList({ claims }: { claims: SynthesisClaim[] }) {
  if (claims.length === 0) return <p className="text-sm text-muted-foreground">No claims survived the evidence rules.</p>;
  return (
    <div className="space-y-6">
      {ORDER.filter((t) => claims.some((c) => c.claim_type === t)).map((type) => (
        <section key={type} className="space-y-3" aria-label={CLAIM_META[type].label}>
          <div className="flex items-baseline gap-2">
            <h2 className="text-base font-semibold">{CLAIM_META[type].label}</h2>
            <span className="text-xs text-muted-foreground">{CLAIM_META[type].description}</span>
          </div>
          {claims
            .filter((c) => c.claim_type === type)
            .map((c) => (
              <ClaimCard key={c.id} claim={c} />
            ))}
        </section>
      ))}
    </div>
  );
}

function ClaimCard({ claim }: { claim: SynthesisClaim }) {
  const papers = new Set(claim.evidence.map((e) => e.paper_id)).size;
  return (
    <article className="space-y-3 rounded-xl border bg-card p-4">
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn("inline-flex h-5 items-center rounded-full border px-2 text-[0.7rem] font-medium", CLAIM_META[claim.claim_type].tone)}>
          {CLAIM_META[claim.claim_type].label}
        </span>
        {claim.proposed_type !== claim.claim_type && (
          <span className="text-[0.7rem] text-muted-foreground">
            proposed as {CLAIM_META[claim.proposed_type].label.toLowerCase()}, reclassified by a rule
          </span>
        )}
        <span className="ml-auto text-[0.7rem] text-muted-foreground">
          {claim.evidence.length} evidence · {papers} {papers === 1 ? "paper" : "papers"}
          {claim.sub_question_ids.length > 0 && ` · ${claim.sub_question_ids.join(", ")}`}
        </span>
      </div>
      <p className="text-sm font-medium leading-relaxed">{claim.text}</p>
      <ul className="space-y-2">
        {claim.evidence.map((e) => (
          <li
            key={e.id}
            className={cn(
              "rounded-md border-l-2 bg-muted/40 px-3 py-2 text-xs leading-relaxed",
              e.stance === "contradicts" ? "border-destructive/50" : "border-success/60",
            )}
          >
            <div className="mb-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-[0.7rem] text-muted-foreground">
              <span className="font-medium text-foreground">{e.paper_ref}</span>
              <span>{e.stance === "contradicts" ? "contradicts" : "supports"}</span>
              <span>{e.kind === "passage" ? "retrieved passage" : e.kind.replace("_quote", " quote")}</span>
              {e.page && <span>p. {e.page}</span>}
              {e.verified && (
                <span className="inline-flex items-center gap-1 text-success">
                  <BadgeCheck className="size-3" /> verified text
                </span>
              )}
              {e.url && (
                <a href={e.url} target="_blank" rel="noopener noreferrer" className="ml-auto inline-flex items-center gap-1 hover:text-foreground" aria-label={`Open ${e.paper_title}`}>
                  <ExternalLink className="size-3" />
                </a>
              )}
            </div>
            <p className="flex gap-1.5">
              <Quote className="mt-0.5 size-3 shrink-0 text-muted-foreground" />
              <span className="line-clamp-5">{e.quote}</span>
            </p>
          </li>
        ))}
      </ul>
    </article>
  );
}
