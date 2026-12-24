"use client";

import { useState } from "react";
import { Check, Copy, Info } from "lucide-react";
import { ActivityList } from "@/components/research/activity-list";
import { PipelineRail } from "@/components/research/pipeline-rail";
import { ResearchQuestionCard } from "@/components/research/research-question-card";
import { ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RunControl } from "@/components/workflow/run-control";
import { isActiveRun, type Project, type Run } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useProjectAudit } from "@/lib/queries";
import { DOMAIN_META } from "@/lib/research";

export function ProjectWorkspace() {
  return <ProjectFrame>{(d) => <Workspace project={d.project} runs={d.runs} runsLoading={d.runsLoading} />}</ProjectFrame>;
}

function Workspace({ project, runs, runsLoading }: { project: Project; runs: Run[] | undefined; runsLoading: boolean }) {
  const latest = runs?.[0];
  const active = isActiveRun(latest);
  // Last approved stage across all runs (a cancelled re-run keeps earlier approved work).
  const completedThrough = runs?.find((r) => r.completed_through)?.completed_through ?? null;
  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-6">
        <RunControl project={project} runs={runs} loading={runsLoading} />
        <ResearchQuestionCard project={project} />
        <Card>
          <CardHeader>
            <CardTitle>Research pipeline</CardTitle>
            <CardDescription>Eight specialised agents, with human checkpoints marked.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {!runsLoading && !latest && (
              <div className="flex gap-2.5 rounded-lg border border-dashed bg-muted/40 p-3 text-xs leading-relaxed text-muted-foreground">
                <Info className="mt-px size-3.5 shrink-0 text-primary" />
                No workflow has run for this project yet. Start research above: the agents work through each stage
                and progress updates here live, pausing at every checkpoint for your decision.
              </div>
            )}
            <PipelineRail
              completedThrough={completedThrough}
              activeStage={active ? (latest?.current_stage ?? null) : null}
              waiting={latest?.status === "waiting_approval"}
              domain={project.domain}
            />
          </CardContent>
        </Card>
      </div>

      <div className="space-y-6">
        <DetailsCard project={project} />
        <ProjectActivity projectId={project.id} />
      </div>
    </div>
  );
}

function DetailsCard({ project }: { project: Project }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(project.id);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  const rows: Array<[string, React.ReactNode]> = [
    ["Created", <time key="c" dateTime={project.created_at} title={absoluteTime(project.created_at)}>{relativeTime(project.created_at)}</time>],
    ["Updated", <time key="u" dateTime={project.updated_at} title={absoluteTime(project.updated_at)}>{relativeTime(project.updated_at)}</time>],
    ["Research type", DOMAIN_META[project.domain].label],
    ["Question versions", project.research_question?.version ?? 0],
  ];
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle>Details</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="divide-y text-sm">
          {rows.map(([k, v]) => (
            <div key={k} className="flex justify-between gap-4 py-2">
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="text-right tabular">{v}</dd>
            </div>
          ))}
          <div className="flex items-center justify-between gap-4 py-2">
            <dt className="text-muted-foreground">Project ID</dt>
            <dd className="flex min-w-0 items-center gap-1">
              <code className="truncate font-mono text-xs">{project.id.slice(0, 8)}…</code>
              <Button variant="ghost" size="icon-xs" onClick={() => void copy()} aria-label="Copy project ID">
                {copied ? <Check className="text-success" /> : <Copy />}
              </Button>
            </dd>
          </div>
        </dl>
      </CardContent>
    </Card>
  );
}

function ProjectActivity({ projectId }: { projectId: string }) {
  const audit = useProjectAudit(projectId);
  return (
    <Card className="gap-4">
      <CardHeader>
        <CardTitle>Audit trail</CardTitle>
        <CardDescription>Every change, recorded by the database</CardDescription>
      </CardHeader>
      <CardContent>
        {audit.isError ? (
          <ErrorState error={audit.error} onRetry={() => void audit.refetch()} />
        ) : audit.isPending ? (
          <div className="space-y-4">
            {Array.from({ length: 3 }, (_, i) => (
              <Skeleton key={i} className="h-9" />
            ))}
          </div>
        ) : audit.data.length === 0 ? (
          <p className="text-sm text-muted-foreground">No changes recorded yet.</p>
        ) : (
          <ActivityList entries={audit.data} />
        )}
      </CardContent>
    </Card>
  );
}
