"use client";

import Link from "next/link";
import { useState } from "react";
import { ClipboardList, Loader2 } from "lucide-react";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ApprovalPanel } from "@/components/workflow/approval-panel";
import { PlanDocument } from "@/components/workflow/plan-document";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import type { Plan, Project, Run } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { usePlanDetail, useProjectPlans } from "@/lib/queries";

export const PLAN_STATUS_LABEL: Record<Plan["status"], string> = {
  draft: "Draft",
  pending_approval: "Awaiting approval",
  approved: "Approved",
  rejected: "Rejected",
  superseded: "Superseded",
};

export function PlanView() {
  return <ProjectFrame>{(d) => <PlanBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

function PlanBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const drafting = latestRun?.status === "queued" || latestRun?.status === "running";
  const plans = useProjectPlans(project.id, drafting);
  const [chosen, setChosen] = useState<string | null>(null);
  // Default view: the plan awaiting a decision, else the approved plan, else the newest version.
  const preferred =
    plans.data?.find((p) => p.status === "pending_approval") ?? plans.data?.find((p) => p.status === "approved") ?? plans.data?.[0];
  const selectedId = chosen ?? preferred?.id ?? null;
  const detail = usePlanDetail(selectedId);

  if (plans.isError) return <ErrorState error={plans.error} onRetry={() => void plans.refetch()} />;
  if (plans.isPending) return <Skeleton className="h-96 rounded-xl" />;

  if (plans.data.length === 0) {
    return drafting ? (
      <EmptyState
        icon={<Loader2 className="animate-spin" />}
        title="The planning agent is drafting your plan"
        description="This usually takes under a minute. The plan appears here as soon as it is ready."
        action={
          <Button asChild variant="outline">
            <Link href={`/projects/${project.id}/monitor`}>Watch agent activity</Link>
          </Button>
        }
        className="py-20"
      />
    ) : (
      <EmptyState
        icon={<ClipboardList />}
        title="No research plan yet"
        description="Start a research run from the overview. The planning agent drafts a plan and stops for your approval."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}`}>Go to overview</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }

  const selected = plans.data.find((p) => p.id === selectedId) ?? plans.data[0];
  const isLatest = selected.id === plans.data[0].id;

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card>
        <CardHeader>
          <CardTitle>Research plan · v{selected.version}</CardTitle>
          <CardDescription>
            {PLAN_STATUS_LABEL[selected.status]} · {selected.author_type === "user" ? "edited by you" : "drafted by the planning agent"}{" "}
            <time dateTime={selected.created_at} title={absoluteTime(selected.created_at)}>
              {relativeTime(selected.created_at)}
            </time>
          </CardDescription>
          {plans.data.length > 1 && (
            <CardAction>
              <Select value={selected.id} onValueChange={setChosen}>
                <SelectTrigger size="sm" aria-label="Plan version" className="w-40">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {plans.data.map((p) => (
                    <SelectItem key={p.id} value={p.id}>
                      v{p.version} · {PLAN_STATUS_LABEL[p.status]}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </CardAction>
          )}
        </CardHeader>
        <CardContent className="space-y-5">
          {drafting && isLatest && (
            <p className="flex items-center gap-2 rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
              <Loader2 className="size-4 animate-spin" /> The planning agent is drafting a new version.
            </p>
          )}
          {selected.revision_feedback && (
            <div className="rounded-lg border bg-muted/40 p-3 text-sm">
              <p className="mb-1 text-xs text-muted-foreground">Revised in response to your feedback</p>
              <p className="whitespace-pre-line">{selected.revision_feedback}</p>
            </div>
          )}
          <PlanDocument content={selected.content} />
        </CardContent>
      </Card>

      <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Your decision</CardTitle>
            <CardDescription>Human checkpoint: nothing proceeds without you.</CardDescription>
          </CardHeader>
          <CardContent>
            {detail.isError ? (
              <ErrorState error={detail.error} onRetry={() => void detail.refetch()} />
            ) : detail.isPending ? (
              <Skeleton className="h-24" />
            ) : (
              <ApprovalPanel plan={detail.data.plan} approval={detail.data.approval} />
            )}
          </CardContent>
        </Card>
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Rule checks</CardTitle>
            <CardDescription>Deterministic symbolic rules, evaluated on this exact version.</CardDescription>
          </CardHeader>
          <CardContent>
            {detail.isPending ? <Skeleton className="h-40" /> : detail.data && <RuleTrace evaluations={detail.data.evaluations} />}
          </CardContent>
        </Card>
      </div>
    </div>
  );
}
