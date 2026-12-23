"use client";

import Link from "next/link";
import { useState } from "react";
import { Activity, ArrowRight } from "lucide-react";
import { ControllerPanel } from "@/components/controller/controller-panel";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { EventTimeline } from "@/components/workflow/event-timeline";
import { stageName } from "@/components/workflow/plan-document";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RunStatusBadge } from "@/components/workflow/run-status";
import { isActiveRun, type Project, type Run, type RunDetail } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useRunDetail, useRunEvents } from "@/lib/queries";
import { cn } from "@/lib/utils";

const nf = new Intl.NumberFormat("en");

export function MonitorView() {
  return <ProjectFrame>{(d) => <MonitorBody project={d.project} runs={d.runs} loading={d.runsLoading} />}</ProjectFrame>;
}

function MonitorBody({ project, runs, loading }: { project: Project; runs: Run[] | undefined; loading: boolean }) {
  const [chosen, setChosen] = useState<string | null>(null);
  if (loading) return <Skeleton className="h-96 rounded-xl" />;
  if (!runs || runs.length === 0) {
    return (
      <EmptyState
        icon={<Activity />}
        title="No agent activity yet"
        description="Every agent step, model call and decision is recorded here once a research run starts."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}`}>Go to overview</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }
  const selectedId = chosen ?? runs[0].id;
  return (
    <div className="space-y-6">
    <ControllerPanel projectId={project.id} runActive={isActiveRun(runs[0])} />
    <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
      <Card className="gap-3 self-start">
        <CardHeader>
          <CardTitle>Runs</CardTitle>
        </CardHeader>
        <CardContent className="px-2">
          <ul className="space-y-1">
            {runs.map((r, i) => (
              <li key={r.id}>
                <button
                  type="button"
                  onClick={() => setChosen(r.id)}
                  aria-current={r.id === selectedId ? "true" : undefined}
                  className={cn(
                    "flex w-full flex-col items-start gap-1 rounded-md px-2.5 py-2 text-left transition-colors hover:bg-accent",
                    r.id === selectedId && "bg-accent",
                  )}
                >
                  <span className="flex w-full items-center justify-between gap-2">
                    <span className="text-sm font-medium">Run {runs.length - i}</span>
                    <RunStatusBadge status={r.status} />
                  </span>
                  <span className="text-xs text-muted-foreground">{relativeTime(r.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
      <RunPanel key={selectedId} runId={selectedId} projectId={project.id} />
    </div>
    </div>
  );
}

function RunPanel({ runId, projectId }: { runId: string; projectId: string }) {
  const detail = useRunDetail(runId);
  const active = isActiveRun(detail.data?.run);
  const events = useRunEvents(runId, active);

  if (detail.isError) return <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />;
  if (detail.isPending) return <Skeleton className="h-96 rounded-xl" />;
  const { run } = detail.data;

  return (
    <div className="space-y-6">
      <Card className="gap-4">
        <CardHeader>
          <CardTitle>Run overview</CardTitle>
          <CardDescription>
            Started{" "}
            <time dateTime={run.created_at} title={absoluteTime(run.created_at)}>
              {relativeTime(run.created_at)}
            </time>{" "}
            · question v{run.question_version} · seed <code className="font-mono">{run.seed}</code>
          </CardDescription>
          <CardAction>
            <RunStatusBadge status={run.status} />
          </CardAction>
        </CardHeader>
        <CardContent className="space-y-4">
          {run.error && (
            <p className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">{run.error}</p>
          )}
          {detail.data.pending_approval_id && (
            <Button asChild size="sm">
              <Link href={`/projects/${projectId}/plan`}>
                Review the plan <ArrowRight />
              </Link>
            </Button>
          )}
          <Usage usage={detail.data.usage} />
          <Stages stages={detail.data.stages} />
        </CardContent>
      </Card>

      <Card className="gap-4">
        <CardHeader>
          <CardTitle>Event log</CardTitle>
          <CardDescription>{active ? "Updating live while the run is active." : "Complete record of this run."}</CardDescription>
        </CardHeader>
        <CardContent>
          {events.isError ? (
            <ErrorState error={events.error} onRetry={() => void events.refetch()} />
          ) : events.isPending ? (
            <Skeleton className="h-40" />
          ) : (
            <EventTimeline events={events.data} />
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function Usage({ usage }: { usage: RunDetail["usage"] }) {
  const stats: Array<[string, string]> = [
    ["Model calls", nf.format(usage.calls)],
    ["Input tokens", nf.format(usage.input_tokens)],
    ["Output tokens", nf.format(usage.output_tokens)],
    ["Model time", `${(usage.total_latency_ms / 1000).toFixed(1)} s`],
  ];
  return (
    <div className="space-y-2">
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        {stats.map(([k, v]) => (
          <div key={k} className="rounded-lg border p-2.5">
            <dt className="text-xs text-muted-foreground">{k}</dt>
            <dd className="mt-0.5 text-lg font-semibold tabular">{v}</dd>
          </div>
        ))}
      </dl>
      {Object.keys(usage.by_model).length > 0 && (
        <p className="text-xs text-muted-foreground">
          Models:{" "}
          {Object.entries(usage.by_model)
            .map(([m, u]) => `${m} (${u.calls})`)
            .join(", ")}
        </p>
      )}
    </div>
  );
}

const STAGE_STATUS_LABEL: Record<RunDetail["stages"][number]["status"], string> = {
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  waiting_approval: "Waiting for approval",
  superseded: "Superseded by a revision",
};

function Stages({ stages }: { stages: RunDetail["stages"] }) {
  if (stages.length === 0) return <p className="text-sm text-muted-foreground">No stage has started yet.</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b text-left text-xs text-muted-foreground">
            <th className="py-2 pr-3 font-medium">Stage</th>
            <th className="py-2 pr-3 font-medium">Attempt</th>
            <th className="py-2 pr-3 font-medium">Status</th>
            <th className="py-2 font-medium">Duration</th>
          </tr>
        </thead>
        <tbody>
          {stages.map((s) => (
            <tr key={s.id} className="border-b last:border-0">
              <td className="py-2 pr-3">{stageName(s.stage)}</td>
              <td className="py-2 pr-3 tabular">{s.attempt}</td>
              <td className="py-2 pr-3">
                {STAGE_STATUS_LABEL[s.status]}
                {s.error && <span className="block text-xs text-destructive">{s.error}</span>}
              </td>
              <td className="py-2 tabular">
                {s.ended_at ? `${((new Date(s.ended_at).getTime() - new Date(s.started_at).getTime()) / 1000).toFixed(1)} s` : "—"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
