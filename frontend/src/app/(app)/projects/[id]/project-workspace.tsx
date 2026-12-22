"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { ArrowLeft, Check, Copy, FileQuestion, Info } from "lucide-react";
import { ActivityList } from "@/components/research/activity-list";
import { EditProjectDialog } from "@/components/research/edit-project-dialog";
import { PipelineRail } from "@/components/research/pipeline-rail";
import { ProjectActions } from "@/components/research/project-actions";
import { ResearchQuestionCard } from "@/components/research/research-question-card";
import { EmptyState, ErrorState } from "@/components/research/states";
import { StatusBadge } from "@/components/research/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ApiError, type Project } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useProject, useProjectAudit } from "@/lib/queries";
import { DOMAIN_META } from "@/lib/research";

export function ProjectWorkspace() {
  const { id } = useParams<{ id: string }>();
  const project = useProject(id);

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

  if (project.isPending) return <WorkspaceSkeleton />;
  return <Workspace project={project.data} />;
}

function Workspace({ project }: { project: Project }) {
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2 mb-3 text-muted-foreground">
          <Link href="/projects">
            <ArrowLeft /> Projects
          </Link>
        </Button>
        <div className="flex flex-col gap-4 md:flex-row md:items-start md:justify-between">
          <div className="min-w-0 space-y-2">
            <div className="flex items-center gap-2">
              <StatusBadge status={project.status} />
              <span className="text-xs text-muted-foreground">{DOMAIN_META[project.domain].label}</span>
            </div>
            <h1 className="text-2xl font-semibold tracking-tight text-balance md:text-3xl">{project.title}</h1>
            {project.description && (
              <p className="max-w-3xl text-sm whitespace-pre-line text-muted-foreground">{project.description}</p>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            <EditProjectDialog project={project} />
            <ProjectActions project={project} redirectAfterDelete="/projects" />
          </div>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-6">
          <ResearchQuestionCard project={project} />
          <Card>
            <CardHeader>
              <CardTitle>Research pipeline</CardTitle>
              <CardDescription>Eight specialised agents, with human checkpoints marked.</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {project.current_stage === null && (
                <div className="flex gap-2.5 rounded-lg border border-dashed bg-muted/40 p-3 text-xs leading-relaxed text-muted-foreground">
                  <Info className="mt-px size-3.5 shrink-0 text-primary" />
                  No workflow has run for this project. Running agents arrives with the orchestration engine in
                  Phase 3; stage progress will then update here live.
                </div>
              )}
              <PipelineRail currentStage={project.current_stage} domain={project.domain} />
            </CardContent>
          </Card>
        </div>

        <div className="space-y-6">
          <DetailsCard project={project} />
          <ProjectActivity projectId={project.id} />
        </div>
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

function WorkspaceSkeleton() {
  return (
    <div className="mx-auto max-w-6xl space-y-6" aria-busy="true" aria-label="Loading project">
      <Skeleton className="h-6 w-24" />
      <Skeleton className="h-9 w-2/3" />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-6">
          <Skeleton className="h-44 rounded-xl" />
          <Skeleton className="h-96 rounded-xl" />
        </div>
        <div className="space-y-6">
          <Skeleton className="h-48 rounded-xl" />
          <Skeleton className="h-64 rounded-xl" />
        </div>
      </div>
    </div>
  );
}
