"use client";

import Link from "next/link";
import { useState } from "react";
import { Activity, ArrowRight, BookOpenText, Hourglass, KeyRound, Loader2, Play, RotateCcw, Square, Telescope } from "lucide-react";
import { toast } from "sonner";
import { errorMessage } from "@/components/research/states";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { isActiveRun, type Plan, type Project, type Run, type StartFrom } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useCancelRun, useCapabilities, useProjectPlans, useStartRun } from "@/lib/queries";
import { RunStatusBadge } from "./run-status";

export function startBlocker(project: Project, agentsEnabled: boolean | undefined, latest: Run | undefined): string | null {
  if (agentsEnabled === false)
    return "Agents are not configured on this server: an administrator must set GROQ_API_KEY and/or GEMINI_API_KEY.";
  if (!project.research_question) return "Add a research question first.";
  if (project.status === "archived") return "Restore the project to start research.";
  if (isActiveRun(latest)) return "A workflow is already running for this project.";
  return null;
}

/** True when an approved plan exists for the project's *current* question version. */
export function canContinueFromPlan(project: Project, runs: Run[] | undefined, plans: Plan[] | undefined): boolean {
  const approved = plans?.find((p) => p.status === "approved");
  if (!approved || !project.research_question) return false;
  const run = runs?.find((r) => r.id === approved.run_id);
  return run?.question_version === project.research_question.version;
}

/** True when a literature review and synthesis exist for the current question version. */
export function hasReviewForQuestion(project: Project, runs: Run[] | undefined): boolean {
  const version = project.research_question?.version;
  return Boolean(
    version &&
      runs?.some((r) => r.question_version === version && (r.completed_through === "synthesis" || r.completed_through === "gaps")),
  );
}

const STAGE_RUNNING_COPY: Partial<Record<NonNullable<Run["current_stage"]>, { text: string; tab: string }>> = {
  literature: { text: "The literature agent is searching databases and reading papers.", tab: "literature" },
  synthesis: { text: "The synthesis agent is combining the evidence into claims.", tab: "synthesis" },
  gaps: { text: "The gap agent is identifying gaps and checking each against the literature.", tab: "gaps" },
};

export function RunControl({ project, runs, loading }: { project: Project; runs: Run[] | undefined; loading: boolean }) {
  const caps = useCapabilities();
  const plans = useProjectPlans(project.id);
  const start = useStartRun(project.id);
  const cancel = useCancelRun(project.id);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const latest = runs?.[0];
  const blocker = startBlocker(project, caps.data?.agents_enabled, latest);
  const active = isActiveRun(latest);

  const continuable = canContinueFromPlan(project, runs, plans.data);
  const reviewed = continuable && hasReviewForQuestion(project, runs);
  const gapGate = latest?.status === "waiting_approval" && latest.current_stage === "gaps";
  const running = active && latest?.status === "running" && latest.current_stage ? STAGE_RUNNING_COPY[latest.current_stage] : undefined;

  const onStart = (from: StartFrom) =>
    start.mutate(from, {
      onSuccess: () =>
        toast.success(
          from === "gaps"
            ? "Gap identification started from your synthesis"
            : from === "literature"
              ? "Literature review started from your approved plan"
              : "Research run started: the planning agent is drafting your plan",
        ),
      onError: (e) => toast.error(errorMessage(e)),
    });

  return (
    <Card className="gap-4">
      <CardHeader>
        <CardTitle>Research run</CardTitle>
        <CardDescription>
          {latest ? `Latest run started ${relativeTime(latest.created_at)}` : "Agents work through the pipeline and stop at each checkpoint for you."}
        </CardDescription>
        {latest && (
          <CardAction>
            <RunStatusBadge status={latest.status} />
          </CardAction>
        )}
      </CardHeader>
      <CardContent className="space-y-4">
        {loading || caps.isPending ? (
          <Skeleton className="h-16" />
        ) : (
          <>
            {latest?.status === "waiting_approval" && (
              <Link
                href={`/projects/${project.id}/${gapGate ? "gaps" : "plan"}`}
                className="flex items-center gap-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm transition-colors hover:bg-warning/15"
              >
                <Hourglass className="size-4 shrink-0" />
                <span className="flex-1">
                  <span className="font-medium">
                    {gapGate ? "Research gaps are ready: choose one to pursue." : "The research plan is ready for your review."}
                  </span>{" "}
                  <span className="text-muted-foreground">
                    {gapGate ? "Select a gap, ask for different ones, or reject them." : "Approve it, request changes, or reject it."}
                  </span>
                </span>
                <ArrowRight className="size-4" />
              </Link>
            )}
            {latest?.status === "failed" && (
              <p className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm">
                <span className="font-medium">The last run failed.</span>{" "}
                <span className="text-muted-foreground">{latest.error}</span>
              </p>
            )}
            {running && (
              <Link
                href={`/projects/${project.id}/${running.tab}`}
                className="flex items-center gap-3 rounded-lg border bg-accent/50 p-3 text-sm transition-colors hover:bg-accent"
              >
                <Loader2 className="size-4 shrink-0 animate-spin" />
                <span className="flex-1">{running.text}</span>
                <ArrowRight className="size-4" />
              </Link>
            )}
            {latest?.status === "completed" && latest.completed_through === "synthesis" && (
              <p className="text-sm text-muted-foreground">
                The literature review and synthesis are complete.{" "}
                <Link href={`/projects/${project.id}/synthesis`} className="font-medium text-foreground underline-offset-4 hover:underline">
                  Read the synthesis
                </Link>
                . Gap identification is next.
              </p>
            )}
            {latest?.status === "completed" && latest.completed_through === "gaps" && (
              <p className="text-sm text-muted-foreground">
                A research gap is selected.{" "}
                <Link href={`/projects/${project.id}/gaps`} className="font-medium text-foreground underline-offset-4 hover:underline">
                  View the gaps
                </Link>
                . Experiment design is the next stage (coming in Phase 6).
              </p>
            )}
            {!active && continuable && !reviewed && (
              <p className="text-sm text-muted-foreground">Your plan is approved. Continue with the literature review.</p>
            )}
            {blocker && !active && (
              <p className="flex gap-2 text-sm text-muted-foreground">
                {caps.data?.agents_enabled === false && <KeyRound className="mt-0.5 size-4 shrink-0" />}
                {blocker}
              </p>
            )}
            <div className="flex flex-wrap gap-2">
              {active ? (
                <Button variant="outline" onClick={() => setConfirmCancel(true)} disabled={cancel.isPending}>
                  <Square /> Cancel run
                </Button>
              ) : (
                reviewed ? (
                  <>
                    <Button onClick={() => onStart("gaps")} disabled={Boolean(blocker) || start.isPending}>
                      {start.isPending ? <Loader2 className="animate-spin" /> : <Telescope />}
                      {latest?.completed_through === "gaps" ? "Redo gap identification" : "Continue: gap identification"}
                    </Button>
                    <Button variant="outline" onClick={() => onStart("literature")} disabled={Boolean(blocker) || start.isPending}>
                      <BookOpenText /> Redo literature review
                    </Button>
                    <Button variant="ghost" onClick={() => onStart("planning")} disabled={Boolean(blocker) || start.isPending}>
                      <RotateCcw /> Re-plan
                    </Button>
                  </>
                ) : continuable ? (
                  <>
                    <Button onClick={() => onStart("literature")} disabled={Boolean(blocker) || start.isPending}>
                      {start.isPending ? <Loader2 className="animate-spin" /> : <BookOpenText />}
                      Continue: literature review
                    </Button>
                    <Button variant="outline" onClick={() => onStart("planning")} disabled={Boolean(blocker) || start.isPending}>
                      <RotateCcw /> Re-plan
                    </Button>
                  </>
                ) : (
                  <Button onClick={() => onStart("planning")} disabled={Boolean(blocker) || start.isPending}>
                    {start.isPending ? <Loader2 className="animate-spin" /> : <Play />}
                    {latest ? "Start a new run" : "Start research"}
                  </Button>
                )
              )}
              {latest && (
                <Button asChild variant="ghost">
                  <Link href={`/projects/${project.id}/monitor`}>
                    <Activity /> Agent activity
                  </Link>
                </Button>
              )}
            </div>
          </>
        )}
      </CardContent>

      <AlertDialog open={confirmCancel} onOpenChange={setConfirmCancel}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Cancel this research run?</AlertDialogTitle>
            <AlertDialogDescription>
              The run stops and any pending approval is withdrawn. Plans and activity recorded so far are kept, and you can
              start a new run at any time.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep running</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={(e) => {
                e.preventDefault();
                if (!latest) return;
                cancel.mutate(latest.id, {
                  onSuccess: () => {
                    toast.success("Run cancelled");
                    setConfirmCancel(false);
                  },
                  onError: (err) => toast.error(errorMessage(err)),
                });
              }}
            >
              Cancel run
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}
