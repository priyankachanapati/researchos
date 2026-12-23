"use client";

import Link from "next/link";
import { useState } from "react";
import { Loader2, Telescope, Wrench } from "lucide-react";
import { GAP_META, GapCard } from "@/components/gaps/gap-card";
import { GapSelection } from "@/components/gaps/gap-selection";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import type { GapSet, GapType, Project, Run } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useGapSetDetail, useGapSets } from "@/lib/queries";

const STATUS_LABEL: Record<GapSet["status"], string> = {
  pending_selection: "Awaiting your selection",
  selected: "Gap selected",
  superseded: "Superseded",
  rejected: "Rejected",
};

export function GapsView() {
  return <ProjectFrame>{(d) => <GapsBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

function GapsBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const working = latestRun?.status === "running" && latestRun.current_stage === "gaps";
  const sets = useGapSets(project.id, working);
  const [chosen, setChosen] = useState<string | null>(null);
  const preferred = sets.data?.find((x) => x.status === "pending_selection") ?? sets.data?.find((x) => x.status === "selected") ?? sets.data?.[0];
  const selectedId = chosen ?? preferred?.id ?? null;
  const detail = useGapSetDetail(selectedId);

  if (sets.isError) return <ErrorState error={sets.error} onRetry={() => void sets.refetch()} />;
  if (sets.isPending) return <Skeleton className="h-96 rounded-xl" />;
  if (sets.data.length === 0) {
    return working ? (
      <EmptyState
        icon={<Loader2 className="animate-spin" />}
        title="Identifying research gaps"
        description="The gap agent is reading the evidence and checking each candidate gap against the literature."
        className="py-20"
      />
    ) : (
      <EmptyState
        icon={<Telescope />}
        title="No research gaps yet"
        description="Gaps are identified after the literature review and synthesis."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}`}>Go to overview</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }
  const current = sets.data.find((x) => x.id === selectedId) ?? sets.data[0];

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <div className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle>Research gaps · v{current.version}</CardTitle>
            <CardDescription>
              {STATUS_LABEL[current.status]} · identified{" "}
              <time dateTime={current.created_at} title={absoluteTime(current.created_at)}>
                {relativeTime(current.created_at)}
              </time>
              {current.model ? ` by ${current.model}` : ""}
            </CardDescription>
            {sets.data.length > 1 && (
              <CardAction>
                <Select value={current.id} onValueChange={setChosen}>
                  <SelectTrigger size="sm" aria-label="Gap set version" className="w-28">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {sets.data.map((x) => (
                      <SelectItem key={x.id} value={x.id}>
                        v{x.version}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </CardAction>
            )}
          </CardHeader>
          <CardContent className="space-y-4">
            {current.revision_feedback && (
              <div className="rounded-lg border bg-muted/40 p-3 text-sm">
                <p className="mb-1 text-xs text-muted-foreground">Revised in response to your feedback</p>
                <p className="whitespace-pre-line">{current.revision_feedback}</p>
              </div>
            )}
            {current.content.summary && <p className="text-sm leading-relaxed">{current.content.summary}</p>}
            <dl className="grid gap-2 text-xs sm:grid-cols-2">
              {(Object.keys(GAP_META) as GapType[]).map((t) => (
                <div key={t} className="rounded-md border p-2">
                  <dt className="font-medium">{GAP_META[t].label}</dt>
                  <dd className="mt-0.5 text-muted-foreground">{GAP_META[t].description}</dd>
                </div>
              ))}
            </dl>
          </CardContent>
        </Card>

        {detail.isError ? (
          <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
        ) : detail.isPending ? (
          <Skeleton className="h-64 rounded-xl" />
        ) : (
          <div className="space-y-4">
            {detail.data.gaps.map((g) => (
              <GapCard key={g.id} gap={g} selected={g.id === detail.data.gap_set.selected_gap_id} />
            ))}
          </div>
        )}
      </div>

      <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Your selection</CardTitle>
            <CardDescription>Human checkpoint: choose the gap to pursue.</CardDescription>
          </CardHeader>
          <CardContent>{detail.data ? <GapSelection detail={detail.data} /> : <Skeleton className="h-40" />}</CardContent>
        </Card>
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Rule checks</CardTitle>
            <CardDescription>On the whole gap set; per-gap checks are on each card.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {detail.data ? <RuleTrace evaluations={detail.data.evaluations} /> : <Skeleton className="h-24" />}
            {(current.content.actions ?? []).length > 0 && (
              <ul className="space-y-1.5 border-t pt-3">
                {(current.content.actions ?? []).map((a, i) => (
                  <li key={i} className="flex gap-2 text-xs">
                    <Wrench className="mt-0.5 size-3.5 shrink-0 text-muted-foreground" />
                    <span>
                      Gap {a.gap}:{" "}
                      {a.action === "removed_novelty_claim"
                        ? `removed a novelty claim from the ${a.field}`
                        : a.action === "removed_uncited_gap"
                          ? `removed (no existing evidence): ${a.title}`
                          : `dropped unknown evidence labels ${(a.labels ?? []).join(", ")}`}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
