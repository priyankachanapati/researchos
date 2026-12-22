"use client";

import Link from "next/link";
import { useState } from "react";
import { Activity, ArrowRight, Hourglass, KeyRound, Loader2, Play, Square } from "lucide-react";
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
import { isActiveRun, type Project, type Run } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useCancelRun, useCapabilities, useStartRun } from "@/lib/queries";
import { RunStatusBadge } from "./run-status";

export function startBlocker(project: Project, agentsEnabled: boolean | undefined, latest: Run | undefined): string | null {
  if (agentsEnabled === false)
    return "Agents are not configured on this server: an administrator must set GROQ_API_KEY and/or GEMINI_API_KEY.";
  if (!project.research_question) return "Add a research question first.";
  if (project.status === "archived") return "Restore the project to start research.";
  if (isActiveRun(latest)) return "A workflow is already running for this project.";
  return null;
}

export function RunControl({ project, runs, loading }: { project: Project; runs: Run[] | undefined; loading: boolean }) {
  const caps = useCapabilities();
  const start = useStartRun(project.id);
  const cancel = useCancelRun(project.id);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const latest = runs?.[0];
  const blocker = startBlocker(project, caps.data?.agents_enabled, latest);
  const active = isActiveRun(latest);

  const onStart = () =>
    start.mutate(undefined, {
      onSuccess: () => toast.success("Research run started: the planning agent is drafting your plan"),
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
                href={`/projects/${project.id}/plan`}
                className="flex items-center gap-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm transition-colors hover:bg-warning/15"
              >
                <Hourglass className="size-4 shrink-0" />
                <span className="flex-1">
                  <span className="font-medium">The research plan is ready for your review.</span>{" "}
                  <span className="text-muted-foreground">Approve it, request changes, or reject it.</span>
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
            {latest?.status === "completed" && latest.completed_through === "planning" && (
              <p className="text-sm text-muted-foreground">
                Planning is complete and the plan is approved. Literature analysis is the next stage (coming in Phase 4).
              </p>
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
                <Button onClick={onStart} disabled={Boolean(blocker) || start.isPending}>
                  {start.isPending ? <Loader2 className="animate-spin" /> : <Play />}
                  {latest ? "Start a new run" : "Start research"}
                </Button>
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
