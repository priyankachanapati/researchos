import Link from "next/link";
import { Atom, BookOpen } from "lucide-react";
import type { Project } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { DOMAIN_META, STAGES, stageIndex } from "@/lib/research";
import { cn } from "@/lib/utils";
import { ProjectActions } from "./project-actions";
import { StatusBadge } from "./status-badge";

export function ProjectCard({ project }: { project: Project }) {
  const current = stageIndex(project.current_stage);
  const DomainIcon = project.domain === "ai_ml" ? Atom : BookOpen;
  return (
    <article
      className={cn(
        "group relative flex flex-col rounded-xl border bg-card p-5 shadow-xs transition-all",
        "hover:-translate-y-0.5 hover:border-primary/30 hover:shadow-md",
        project.status === "archived" && "opacity-75",
      )}
    >
      <div className="flex items-start justify-between gap-3">
        <StatusBadge status={project.status} />
        <div className="relative z-10 -mt-1 -mr-2">
          <ProjectActions project={project} />
        </div>
      </div>
      <h3 className="mt-3 line-clamp-2 font-medium leading-snug">
        <Link href={`/projects/${project.id}`} className="after:absolute after:inset-0 focus-visible:outline-none">
          {project.title}
        </Link>
      </h3>
      <p className="mt-1.5 line-clamp-3 text-sm text-muted-foreground">
        {project.research_question?.text ?? project.description ?? "No research question yet."}
      </p>
      <div className="mt-auto pt-5">
        <div className="flex gap-1" aria-label={current < 0 ? "Pipeline not started" : `At stage ${current + 1} of 8`}>
          {STAGES.map((s, i) => (
            <span
              key={s.id}
              title={s.name}
              className={cn(
                "h-1 flex-1 rounded-full bg-muted",
                i < current && "bg-success/70",
                i === current && "bg-primary",
              )}
            />
          ))}
        </div>
        <div className="mt-3 flex items-center justify-between text-xs text-muted-foreground">
          <span className="inline-flex items-center gap-1.5">
            <DomainIcon className="size-3.5" /> {DOMAIN_META[project.domain].label}
          </span>
          <span>Updated {relativeTime(project.updated_at)}</span>
        </div>
      </div>
    </article>
  );
}
