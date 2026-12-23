import {
  AlertTriangle,
  BookOpenText,
  Bot,
  ChartNoAxesColumn,
  FileSearch,
  FileText,
  GitCompareArrows,
  Library,
  CheckCircle2,
  CircleSlash,
  ClipboardList,
  Hourglass,
  Play,
  Radar,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Stamp,
  Telescope,
  FlaskConical,
  Code2,
  Terminal,
  Undo2,
  XCircle,
  type LucideIcon,
} from "lucide-react";
import type { AgentEvent } from "@/lib/api";
import { absoluteTime } from "@/lib/format";
import { cn } from "@/lib/utils";

const EVENT_META: Record<string, { icon: LucideIcon; tone?: string }> = {
  "run.queued": { icon: Hourglass },
  "run.started": { icon: Play },
  "stage.started": { icon: Bot },
  "llm.call": { icon: Sparkles },
  "rules.repair": { icon: ShieldCheck, tone: "text-warning" },
  "plan.created": { icon: ClipboardList, tone: "text-primary" },
  "approval.requested": { icon: Stamp, tone: "text-warning" },
  "approval.decided": { icon: Stamp, tone: "text-primary" },
  "retry.scheduled": { icon: RefreshCw, tone: "text-warning" },
  "stage.failed": { icon: AlertTriangle, tone: "text-destructive" },
  "run.failed": { icon: XCircle, tone: "text-destructive" },
  "run.completed": { icon: CheckCircle2, tone: "text-success" },
  "plan.approved": { icon: CheckCircle2, tone: "text-success" },
  "literature.search_started": { icon: FileSearch },
  "literature.papers_selected": { icon: Library, tone: "text-primary" },
  "literature.text_ready": { icon: FileText },
  "literature.paper_analysed": { icon: BookOpenText },
  "literature.paper_failed": { icon: AlertTriangle, tone: "text-warning" },
  "literature.paper_skipped": { icon: AlertTriangle, tone: "text-warning" },
  "literature.completed": { icon: CheckCircle2, tone: "text-success" },
  "synthesis.created": { icon: GitCompareArrows, tone: "text-primary" },
  "gaps.search_checked": { icon: FileSearch },
  "gaps.created": { icon: Telescope, tone: "text-primary" },
  "gap.selected": { icon: CheckCircle2, tone: "text-success" },
  "design.created": { icon: FlaskConical, tone: "text-primary" },
  "coding.attempt": { icon: Code2 },
  "code.created": { icon: Code2, tone: "text-primary" },
  "code.auto_approved": { icon: Code2 },
  "execution.finished": { icon: Terminal, tone: "text-primary" },
  "analysis.created": { icon: ChartNoAxesColumn, tone: "text-primary" },
  "report.created": { icon: FileText, tone: "text-primary" },
  "run.cancelled": { icon: CircleSlash },
  "run.closed": { icon: CircleSlash },
  "controller.reviewed": { icon: Radar, tone: "text-primary" },
  "controller.finding": { icon: Radar, tone: "text-warning" },
  "run.rolled_back": { icon: Undo2 },
};

function time(iso: string): string {
  return new Intl.DateTimeFormat("en", { hour: "2-digit", minute: "2-digit", second: "2-digit" }).format(new Date(iso));
}

/** Append-only log of what each agent and the workflow engine did, as recorded. */
export function EventTimeline({ events }: { events: AgentEvent[] }) {
  if (events.length === 0) return <p className="text-sm text-muted-foreground">No events recorded yet.</p>;
  return (
    <ol className="relative space-y-3 before:absolute before:top-2 before:bottom-2 before:left-[11px] before:w-px before:bg-border" aria-label="Agent events">
      {events.map((e) => {
        const meta = EVENT_META[e.type] ?? { icon: Bot };
        return (
          <li key={e.id} className="relative flex gap-3">
            <span className={cn("z-10 flex size-6 shrink-0 items-center justify-center rounded-full border bg-background", meta.tone)}>
              <meta.icon className="size-3.5" />
            </span>
            <div className="min-w-0 flex-1 pt-0.5">
              <p className="text-sm leading-snug">{e.message}</p>
              <p className="mt-0.5 flex flex-wrap gap-x-2 text-[0.7rem] text-muted-foreground">
                <time dateTime={e.created_at} title={absoluteTime(e.created_at)} className="tabular">
                  {time(e.created_at)}
                </time>
                <span>{e.agent}</span>
                <code className="font-mono">{e.type}</code>
              </p>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
