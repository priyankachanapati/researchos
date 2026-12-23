"use client";

import Link from "next/link";
import { useState } from "react";
import { FlaskConical, Loader2 } from "lucide-react";
import { CodeView } from "@/components/experiments/code-view";
import { DesignView } from "@/components/experiments/design-view";
import { ExecutionCard } from "@/components/experiments/execution-card";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { GateDecision } from "@/components/workflow/gate-decision";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import type { Experiment, Project, Run } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useCodeDetail, useExperimentDetail, useExperiments } from "@/lib/queries";

const STATUS: Record<Experiment["status"], string> = {
  pending_approval: "Awaiting approval",
  approved: "Approved",
  superseded: "Superseded",
  rejected: "Rejected",
};

export function ExperimentView() {
  return <ProjectFrame>{(d) => <ExperimentBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

function ExperimentBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const working =
    latestRun?.status === "running" && (latestRun.current_stage === "experiment_design" || latestRun.current_stage === "coding");
  const list = useExperiments(project.id, working);
  const [chosen, setChosen] = useState<string | null>(null);
  const preferred = list.data?.find((x) => x.status === "pending_approval") ?? list.data?.find((x) => x.status === "approved") ?? list.data?.[0];
  const selectedId = chosen ?? preferred?.id ?? null;
  const detail = useExperimentDetail(selectedId, working);
  const [codeChoice, setCodeChoice] = useState<string | null>(null);
  const codeId = codeChoice ?? detail.data?.code[0]?.id ?? null;
  const code = useCodeDetail(codeId);

  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.isPending) return <Skeleton className="h-96 rounded-xl" />;
  if (list.data.length === 0) {
    return working ? (
      <EmptyState icon={<Loader2 className="animate-spin" />} title="Designing the experiment" description="The design agent is turning the selected gap into a testable experiment." className="py-20" />
    ) : (
      <EmptyState
        icon={<FlaskConical />}
        title="No experiment yet"
        description="Select a research gap first; the experiment is designed from it."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}`}>Go to overview</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }
  const exp = list.data.find((x) => x.id === selectedId) ?? list.data[0];
  const d = detail.data;
  const failing = d?.evaluations.filter((e) => !e.passed && e.severity === "error").map((e) => e.rule_id) ?? [];

  return (
    <div className="space-y-6">
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <Card>
          <CardHeader>
            <CardTitle>Experiment design · v{exp.version}</CardTitle>
            <CardDescription>
              {STATUS[exp.status]} · <time dateTime={exp.created_at} title={absoluteTime(exp.created_at)}>{relativeTime(exp.created_at)}</time>
              {exp.model ? ` · ${exp.model}` : ""}
              {d?.gap_title ? ` · for gap “${d.gap_title}”` : ""}
            </CardDescription>
            {list.data.length > 1 && (
              <CardAction>
                <Select value={exp.id} onValueChange={(v) => { setChosen(v); setCodeChoice(null); }}>
                  <SelectTrigger size="sm" aria-label="Design version" className="w-28">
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
          <CardContent className="space-y-4">
            {exp.revision_feedback && (
              <div className="rounded-lg border bg-muted/40 p-3 text-sm">
                <p className="mb-1 text-xs text-muted-foreground">Revised in response to your feedback</p>
                <p className="whitespace-pre-line">{exp.revision_feedback}</p>
              </div>
            )}
            <DesignView design={exp.content} />
          </CardContent>
        </Card>
        <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
          <Card className="gap-4">
            <CardHeader>
              <CardTitle>Design approval</CardTitle>
              <CardDescription>Human checkpoint before any code is written.</CardDescription>
            </CardHeader>
            <CardContent>
              {d ? (
                <GateDecision
                  approval={d.approval}
                  projectId={project.id}
                  what="Design"
                  blocked={failing.length ? { rule: "APPROVAL-001", reason: `Blocking rule(s) ${failing.join(", ")} fail on this design.` } : null}
                  revisePlaceholder="e.g. Add a BM25-only condition and report Recall@10."
                />
              ) : (
                <Skeleton className="h-24" />
              )}
            </CardContent>
          </Card>
          <Card className="gap-4">
            <CardHeader>
              <CardTitle>Design rules</CardTitle>
            </CardHeader>
            <CardContent>{d ? <RuleTrace evaluations={d.evaluations} /> : <Skeleton className="h-32" />}</CardContent>
          </Card>
        </div>
      </div>

      {d && d.code.length > 0 && (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
          <Card>
            <CardHeader>
              <CardTitle>Experiment code</CardTitle>
              <CardDescription>
                Written by the coding agent, checked statically and smoke-tested in an isolated sandbox with the network off.
              </CardDescription>
              {d.code.length > 1 && (
                <CardAction>
                  <Select value={codeId ?? undefined} onValueChange={setCodeChoice}>
                    <SelectTrigger size="sm" aria-label="Code version" className="w-28">
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      {d.code.map((c) => (
                        <SelectItem key={c.id} value={c.id}>
                          v{c.version}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </CardAction>
              )}
            </CardHeader>
            <CardContent>{code.data ? <CodeView detail={code.data} /> : <Skeleton className="h-64" />}</CardContent>
          </Card>
          <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
            <Card className="gap-4">
              <CardHeader>
                <CardTitle>Code approval</CardTitle>
                <CardDescription>Nothing runs at full scale until you approve.</CardDescription>
              </CardHeader>
              <CardContent>
                {code.data ? (
                  <GateDecision
                    approval={code.data.approval}
                    projectId={project.id}
                    what="Code"
                    blocked={code.data.code.ready ? null : { rule: "CODEGATE-001", reason: "This code did not pass its static checks and smoke run." }}
                    revisePlaceholder="e.g. Cache the BM25 index instead of rebuilding it per seed."
                  />
                ) : (
                  <Skeleton className="h-24" />
                )}
              </CardContent>
            </Card>
            <Card className="gap-4">
              <CardHeader>
                <CardTitle>Code checks</CardTitle>
              </CardHeader>
              <CardContent>{code.data ? <RuleTrace evaluations={code.data.evaluations} /> : <Skeleton className="h-32" />}</CardContent>
            </Card>
          </div>
        </div>
      )}

      {d?.latest_execution && (
        <Card>
          <CardHeader>
            <CardTitle>Experiment results</CardTitle>
            <CardDescription>The full run of the approved code; results.json validated against the design. Its analysis is on the Results tab.</CardDescription>
          </CardHeader>
          <CardContent>
            <ExecutionCard execution={d.latest_execution} />
          </CardContent>
        </Card>
      )}
    </div>
  );
}
