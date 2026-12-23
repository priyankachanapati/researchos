"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import type { ReactNode } from "react";
import { ArrowLeft, FileQuestion } from "lucide-react";
import { EditProjectDialog } from "@/components/research/edit-project-dialog";
import { ProjectActions } from "@/components/research/project-actions";
import { EmptyState, ErrorState } from "@/components/research/states";
import { StatusBadge } from "@/components/research/status-badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, type Project, type Run } from "@/lib/api";
import { useProject, useProjectRuns } from "@/lib/queries";
import { DOMAIN_META } from "@/lib/research";
import { ProjectNav } from "./project-nav";

export interface ProjectFrameData {
  project: Project;
  runs: Run[] | undefined;
  runsLoading: boolean;
}

/** Shared chrome for every project tab: loading / not-found states, header and section nav. */
export function ProjectFrame({ children }: { children: (data: ProjectFrameData) => ReactNode }) {
  const { id } = useParams<{ id: string }>();
  const project = useProject(id);
  const runs = useProjectRuns(id);

  if (project.isError) {
    const notFound = project.error instanceof ApiError && (project.error.status === 404 || project.error.status === 422);
    return (
      <div className="mx-auto max-w-6xl">
        {notFound ? (
          <EmptyState
            icon={<FileQuestion />}
            title="Project not found"
            description="It may have been deleted, or it belongs to another account."
            action={
              <Button asChild variant="outline">
                <Link href="/projects">Back to projects</Link>
              </Button>
            }
            className="py-20"
          />
        ) : (
          <ErrorState error={project.error} onRetry={() => void project.refetch()} title="Couldn’t load this project" />
        )}
      </div>
    );
  }

  if (project.isPending) return <FrameSkeleton />;
  const p = project.data;
  const latest = runs.data?.[0];
  const GATE_OF: Record<string, "plan" | "gap" | "design" | "code" | "report"> = {
    planning: "plan",
    gaps: "gap",
    experiment_design: "design",
    coding: "code",
    report: "report",
  };
  const pendingGate = latest?.status === "waiting_approval" ? (GATE_OF[latest.current_stage ?? ""] ?? null) : null;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div className="space-y-5">
        <div>
          <Button asChild variant="ghost" size="sm" className="-ml-2 mb-3 text-muted-foreground">
            <Link href="/projects">
              <ArrowLeft /> Projects
            </Link>
          </Button>
          <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
            <div className="min-w-0 space-y-2">
              <div className="flex items-center gap-2">
                <StatusBadge status={p.status} />
                <span className="text-xs text-muted-foreground">{DOMAIN_META[p.domain].label}</span>
              </div>
              <h1 className="text-2xl font-semibold tracking-tight text-balance md:text-3xl">{p.title}</h1>
              {p.description && (
                <p className="max-w-3xl text-sm whitespace-pre-line text-muted-foreground">{p.description}</p>
              )}
            </div>
            <div className="flex shrink-0 items-center gap-1.5">
              <EditProjectDialog project={p} />
              <ProjectActions project={p} redirectAfterDelete="/projects" />
            </div>
          </div>
        </div>
        <ProjectNav projectId={p.id} pendingGate={pendingGate} />
      </div>
      {children({ project: p, runs: runs.data, runsLoading: runs.isPending })}
    </div>
  );
}

function FrameSkeleton() {
  return (
    <div className="mx-auto max-w-6xl space-y-6" aria-busy="true" aria-label="Loading project">
      <Skeleton className="h-6 w-24" />
      <Skeleton className="h-9 w-2/3" />
      <Skeleton className="h-9 w-80" />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <Skeleton className="h-96 rounded-xl" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    </div>
  );
}
