"use client";

import { useState } from "react";
import { AlertTriangle, CircleAlert, Info, Loader2, Radar, Undo2 } from "lucide-react";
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
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { stageName } from "@/components/workflow/plan-document";
import type { ControllerFinding, ResearchStage, RollbackTarget } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useFindings, useRollback, useSetFindingStatus } from "@/lib/queries";
import { cn } from "@/lib/utils";

const SEVERITY: Record<ControllerFinding["severity"], { icon: typeof Info; tone: string; label: string }> = {
  error: { icon: CircleAlert, tone: "text-destructive", label: "Error" },
  warning: { icon: AlertTriangle, tone: "text-warning", label: "Warning" },
  info: { icon: Info, tone: "text-muted-foreground", label: "Info" },
};

export const ROLLBACK_TARGETS: { to: RollbackTarget; label: string; supersedes: string }[] = [
  { to: "literature", label: "Literature review", supersedes: "the selected gap, approved design, code and report" },
  { to: "gaps", label: "Gap identification", supersedes: "the selected gap, approved design, code and report" },
  { to: "design", label: "Experiment design", supersedes: "the approved design, code and report" },
  { to: "coding", label: "Code & experiment", supersedes: "the approved code and report" },
  { to: "analysis", label: "Results analysis", supersedes: "the approved report" },
  { to: "report", label: "Report", supersedes: "the approved report" },
];

/** The Adaptive Research Controller's findings, and rollback to the last approved work. */
export function ControllerPanel({ projectId, runActive }: { projectId: string; runActive: boolean }) {
  const findings = useFindings(projectId, runActive);
  const [showClosed, setShowClosed] = useState(false);
  const setStatus = useSetFindingStatus(projectId);

  const all = findings.data ?? [];
  const open = all.filter((f) => f.status === "open");
  const shown = showClosed ? all : open;

  return (
    <Card className="gap-4">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Radar className="size-4 text-primary" /> Research controller
        </CardTitle>
        <CardDescription>
          After the literature review the controller checks for bias, quality problems and drift from the plan; failed runs are
          recorded with where to resume. Serious problems become a plan-change proposal that you approve or decline.
        </CardDescription>
        <CardAction>
          <RollbackButton projectId={projectId} disabled={runActive} />
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-3">
        {findings.isPending ? (
          <Skeleton className="h-20" />
        ) : all.length === 0 ? (
          <p className="text-sm text-muted-foreground">No findings yet. The controller reviews each run after its synthesis.</p>
        ) : (
          <>
            <div className="flex items-center justify-between text-sm">
              <span>
                {open.length} open finding{open.length === 1 ? "" : "s"}
                <span className="text-muted-foreground"> · {all.length - open.length} addressed or dismissed</span>
              </span>
              <Button variant="ghost" size="sm" onClick={() => setShowClosed((v) => !v)}>
                {showClosed ? "Hide closed" : "Show all"}
              </Button>
            </div>
            <ul className="space-y-2">
              {shown.map((f) => {
                const sev = SEVERITY[f.severity];
                const Icon = sev.icon;
                return (
                  <li key={f.id} className={cn("rounded-lg border p-3", f.status !== "open" && "opacity-60")}>
                    <div className="flex flex-wrap items-center gap-2 text-sm">
                      <Icon className={cn("size-4", sev.tone)} aria-label={sev.label} />
                      <span className="font-medium">{f.title}</span>
                      <Badge variant="outline" className="font-mono">
                        {f.code}
                      </Badge>
                      <Badge variant="secondary">{f.kind}</Badge>
                      {f.stage && <span className="text-xs text-muted-foreground">after {stageName(f.stage as ResearchStage)}</span>}
                      <span className="ml-auto text-xs text-muted-foreground">
                        <time dateTime={f.created_at} title={absoluteTime(f.created_at)}>
                          {relativeTime(f.created_at)}
                        </time>
                        {f.status !== "open" && ` · ${f.status}`}
                      </span>
                    </div>
                    <p className="mt-1.5 text-sm">{f.description}</p>
                    {f.recommendation && <p className="mt-1 text-sm text-muted-foreground">Suggested: {f.recommendation}</p>}
                    <div className="mt-2 flex gap-2">
                      {f.status === "open" ? (
                        <Button
                          variant="outline"
                          size="sm"
                          disabled={setStatus.isPending}
                          onClick={() => setStatus.mutate({ id: f.id, status: "dismissed" }, { onError: (e) => toast.error(errorMessage(e)) })}
                        >
                          Dismiss
                        </Button>
                      ) : (
                        <Button
                          variant="ghost"
                          size="sm"
                          disabled={setStatus.isPending}
                          onClick={() => setStatus.mutate({ id: f.id, status: "open" }, { onError: (e) => toast.error(errorMessage(e)) })}
                        >
                          Reopen
                        </Button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function RollbackButton({ projectId, disabled }: { projectId: string; disabled: boolean }) {
  const rollback = useRollback(projectId);
  const [to, setTo] = useState<RollbackTarget>("design");
  const target = ROLLBACK_TARGETS.find((t) => t.to === to)!;
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled} title={disabled ? "Cancel or finish the active run first" : undefined}>
          <Undo2 /> Roll back
        </Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Roll back to the last approved work</AlertDialogTitle>
          <AlertDialogDescription>
            Choose the stage to redo. Approved work after it is marked superseded (nothing is deleted; the history and audit log
            stay), and a new run starts at that stage.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <div className="space-y-2">
          <Select value={to} onValueChange={(v) => setTo(v as RollbackTarget)}>
            <SelectTrigger aria-label="Stage to redo" className="w-full">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {ROLLBACK_TARGETS.map((t) => (
                <SelectItem key={t.to} value={t.to}>
                  Redo from: {t.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-sm text-muted-foreground">Superseded: {target.supersedes}.</p>
        </div>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction
            disabled={rollback.isPending}
            onClick={() =>
              rollback.mutate(to, {
                onSuccess: () => toast.success(`Rolled back: a run started at ${target.label.toLowerCase()}`),
                onError: (e) => toast.error(errorMessage(e)),
              })
            }
          >
            {rollback.isPending && <Loader2 className="animate-spin" />} Roll back and redo
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}
