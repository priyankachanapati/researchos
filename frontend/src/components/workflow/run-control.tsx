"use client";

import Link from "next/link";
import { useState } from "react";
import {
  Activity,
  ArrowRight,
  BookOpenText,
  ChevronDown,
  Code2,
  FlaskConical,
  Hourglass,
  KeyRound,
  Loader2,
  Play,
  RotateCcw,
  ChartNoAxesColumn,
  FileText,
  Square,
  Telescope,
} from "lucide-react";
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { isActiveRun, type Experiment, type Plan, type Project, type Run, type StartFrom } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useCancelRun, useCapabilities, useExperiments, useProjectPlans, useStartRun } from "@/lib/queries";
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
      runs?.some(
        (r) =>
          r.question_version === version &&
          ["synthesis", "gaps", "experiment_design", "coding", "results", "report"].includes(r.completed_through ?? ""),
      ),
  );
}

const STAGE_RUNNING_COPY: Partial<Record<NonNullable<Run["current_stage"]>, { text: string; tab: string }>> = {
  literature: { text: "The literature agent is searching databases and reading papers.", tab: "literature" },
  synthesis: { text: "The synthesis agent is combining the evidence into claims.", tab: "synthesis" },
  gaps: { text: "The gap agent is identifying gaps and checking each against the literature.", tab: "gaps" },
  experiment_design: { text: "The design agent is designing the experiment.", tab: "experiment" },
  coding: { text: "The coding agent is writing and smoke-testing the code in the sandbox, or the experiment is running.", tab: "experiment" },
  results: { text: "The analysis agent is interpreting the computed statistics.", tab: "results" },
  report: { text: "The report agent is writing the report; references are rendered from paper metadata.", tab: "report" },
};

const GATE_COPY: Partial<Record<NonNullable<Run["current_stage"]>, { title: string; hint: string; tab: string }>> = {
  planning: { title: "The research plan is ready for your review.", hint: "Approve it, request changes, or reject it.", tab: "plan" },
  gaps: { title: "Research gaps are ready: choose one to pursue.", hint: "Select a gap, ask for different ones, or reject them.", tab: "gaps" },
  experiment_design: { title: "The experiment design is ready for your review.", hint: "Approve it before any code is written.", tab: "experiment" },
  coding: { title: "The experiment code is ready for your review.", hint: "Approve it to run the full experiment in the sandbox.", tab: "experiment" },
  report: { title: "The report is ready for your final review.", hint: "Approve it, request changes, or reject it; you can export it as PDF or DOCX.", tab: "report" },
};

const AFTER = ["gaps", "experiment_design", "coding", "results", "report"];

/** The furthest completed work for the current question decides the next step. */
export function nextSteps(
  project: Project,
  runs: Run[] | undefined,
  plans: Plan[] | undefined,
  experiments: Experiment[] | undefined,
): { next: { from: StartFrom; label: string }; redo: { from: StartFrom; label: string }[] } {
  const version = project.research_question?.version;
  const current = (r: Run) => r.question_version === version;
  const continuable = canContinueFromPlan(project, runs, plans);
  const reviewed = continuable && hasReviewForQuestion(project, runs);
  const gapSelected = reviewed && Boolean(runs?.some((r) => current(r) && AFTER.includes(r.completed_through ?? "")));
  const designApproved =
    gapSelected && Boolean(experiments?.some((e) => e.status === "approved" && runs?.some((r) => r.id === e.run_id && current(r))));
  // a run is only marked completed through coding/results after a successful full run
  const ranCode = designApproved && Boolean(runs?.some((r) => current(r) && ["coding", "results", "report"].includes(r.completed_through ?? "")));
  const analysed = ranCode && Boolean(runs?.some((r) => current(r) && ["results", "report"].includes(r.completed_through ?? "")));
  const reported = Boolean(runs?.some((r) => current(r) && r.completed_through === "report"));
  const redo: { from: StartFrom; label: string }[] = [];
  if (analysed) redo.push({ from: "analysis", label: "Re-analyse results" });
  if (ranCode) redo.push({ from: "coding", label: "Re-run code & experiment" });
  if (designApproved) redo.push({ from: "design", label: "Redo experiment design" });
  if (gapSelected) redo.push({ from: "gaps", label: "Redo gap identification" });
  if (reviewed) redo.push({ from: "literature", label: "Redo literature review" });
  if (continuable) redo.push({ from: "planning", label: "Re-plan" });
  const next = analysed
    ? { from: "report" as const, label: reported ? "Write a new report" : "Continue: report" }
    : ranCode
    ? { from: "analysis" as const, label: "Continue: results analysis" }
    : designApproved
    ? { from: "coding" as const, label: "Continue: code & experiment" }
    : gapSelected
      ? { from: "design" as const, label: "Continue: experiment design" }
      : reviewed
        ? { from: "gaps" as const, label: "Continue: gap identification" }
        : continuable
          ? { from: "literature" as const, label: "Continue: literature review" }
          : { from: "planning" as const, label: runs?.length ? "Start a new run" : "Start research" };
  return { next, redo: redo.filter((r) => r.from !== next.from) };
}

const NEXT_ICON: Record<StartFrom, typeof Play> = {
  auto: Play,
  planning: Play,
  literature: BookOpenText,
  gaps: Telescope,
  design: FlaskConical,
  coding: Code2,
  analysis: ChartNoAxesColumn,
  report: FileText,
};

export function RunControl({ project, runs, loading }: { project: Project; runs: Run[] | undefined; loading: boolean }) {
  const caps = useCapabilities();
  const plans = useProjectPlans(project.id);
  const experiments = useExperiments(project.id);
  const start = useStartRun(project.id);
  const cancel = useCancelRun(project.id);
  const [confirmCancel, setConfirmCancel] = useState(false);
  const latest = runs?.[0];
  const blocker = startBlocker(project, caps.data?.agents_enabled, latest);
  const active = isActiveRun(latest);
  const { next, redo } = nextSteps(project, runs, plans.data, experiments.data);
  const running = active && latest?.status === "running" && latest.current_stage ? STAGE_RUNNING_COPY[latest.current_stage] : undefined;
  const planChange =
    latest?.status === "waiting_approval" && latest.current_stage === "planning" && latest.completed_through && latest.completed_through !== "planning";
  const gate = planChange
    ? { title: "The research controller proposes a plan change.", hint: "Approve it to repeat the literature review, or decline to continue with the current plan.", tab: "plan" }
    : latest?.status === "waiting_approval" && latest.current_stage
      ? GATE_COPY[latest.current_stage]
      : undefined;
  const NextIcon = NEXT_ICON[next.from];
  const sandboxMissing = caps.data?.sandbox_enabled === false && (next.from === "coding" || next.from === "design");

  const onStart = (from: StartFrom) =>
    start.mutate(from, {
      onSuccess: () => toast.success("Research run started"),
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
            {gate && (
              <Link
                href={`/projects/${project.id}/${gate.tab}`}
                className="flex items-center gap-3 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm transition-colors hover:bg-warning/15"
              >
                <Hourglass className="size-4 shrink-0" />
                <span className="flex-1">
                  <span className="font-medium">{gate.title}</span> <span className="text-muted-foreground">{gate.hint}</span>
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
                . The experiment design is next.
              </p>
            )}
            {latest?.status === "completed" && latest.completed_through === "coding" && (
              <p className="text-sm text-muted-foreground">
                The experiment ran in the sandbox.{" "}
                <Link href={`/projects/${project.id}/experiment`} className="font-medium text-foreground underline-offset-4 hover:underline">
                  See the results
                </Link>
                . Its results have not been analysed yet.
              </p>
            )}
            {latest?.status === "completed" && latest.completed_through === "results" && (
              <p className="text-sm text-muted-foreground">
                The results are analysed.{" "}
                <Link href={`/projects/${project.id}/results`} className="font-medium text-foreground underline-offset-4 hover:underline">
                  See the results
                </Link>
                . The report is the next stage.
              </p>
            )}
            {latest?.status === "completed" && latest.completed_through === "report" && (
              <p className="text-sm text-muted-foreground">
                The research run is complete.{" "}
                <Link href={`/projects/${project.id}/report`} className="font-medium text-foreground underline-offset-4 hover:underline">
                  Read the report
                </Link>
                .
              </p>
            )}
            {sandboxMissing && !active && (
              <p className="flex gap-2 text-sm text-muted-foreground">
                <KeyRound className="mt-0.5 size-4 shrink-0" />
                The code sandbox is not configured on this server (E2B_API_KEY): designs work, but code cannot be run.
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
                <>
                  <Button onClick={() => onStart(next.from)} disabled={Boolean(blocker) || start.isPending}>
                    {start.isPending ? <Loader2 className="animate-spin" /> : <NextIcon />}
                    {next.label}
                  </Button>
                  {redo.length > 0 && (
                    <DropdownMenu>
                      <DropdownMenuTrigger asChild>
                        <Button variant="outline" disabled={Boolean(blocker) || start.isPending}>
                          <RotateCcw /> Redo an earlier stage <ChevronDown />
                        </Button>
                      </DropdownMenuTrigger>
                      <DropdownMenuContent align="start">
                        {redo.map((r) => (
                          <DropdownMenuItem key={r.from} onSelect={() => onStart(r.from)}>
                            {r.label}
                          </DropdownMenuItem>
                        ))}
                      </DropdownMenuContent>
                    </DropdownMenu>
                  )}
                </>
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
