import Link from "next/link";
import { Bot, Cog, FilePen, FilePlus2, Trash2, UserRound } from "lucide-react";
import type { ActivityEntry, AuditEntry } from "@/lib/api";
import { absoluteTime, describeAudit, relativeTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const ACTION_ICON = { insert: FilePlus2, update: FilePen, delete: Trash2 } as const;
const ACTOR_ICON = { user: UserRound, agent: Bot, system: Cog } as const;

function actorLabel(entry: AuditEntry): string {
  if (entry.actor_type === "user") return "You";
  if (entry.actor_type === "agent") return entry.actor_id;
  return entry.actor_id === "clerk-webhook" ? "Account sync" : "System";
}

/** Vertical timeline of audit entries. Every line is derived from the recorded audit row. */
export function ActivityList({
  entries,
  showProject = false,
  className,
}: {
  entries: Array<AuditEntry | ActivityEntry>;
  showProject?: boolean;
  className?: string;
}) {
  return (
    <ol className={cn("relative space-y-0", className)}>
      {entries.map((entry, i) => {
        const Icon = ACTION_ICON[entry.action];
        const Actor = ACTOR_ICON[entry.actor_type];
        const project = "project_title" in entry ? entry : null;
        return (
          <li key={entry.id} className="relative flex gap-3 pb-5 last:pb-0">
            {i < entries.length - 1 && (
              <span aria-hidden className="absolute top-7 bottom-0 left-[13px] w-px bg-border" />
            )}
            <span
              className={cn(
                "relative mt-0.5 flex size-[27px] shrink-0 items-center justify-center rounded-full border bg-card",
                entry.action === "delete" ? "text-destructive" : "text-muted-foreground",
              )}
            >
              <Icon className="size-3.5" />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <p className="text-sm leading-snug">
                {describeAudit(entry)}
                {showProject && project && (
                  <>
                    {" · "}
                    {project.project_title && project.project_id ? (
                      <Link href={`/projects/${project.project_id}`} className="font-medium hover:underline">
                        {project.project_title}
                      </Link>
                    ) : (
                      <span className="text-muted-foreground italic">deleted project</span>
                    )}
                  </>
                )}
              </p>
              <p className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
                <Actor className="size-3" />
                {actorLabel(entry)}
                <span aria-hidden>·</span>
                <time dateTime={entry.occurred_at} title={absoluteTime(entry.occurred_at)}>
                  {relativeTime(entry.occurred_at)}
                </time>
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
