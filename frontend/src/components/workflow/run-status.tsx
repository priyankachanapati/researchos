import { CheckCircle2, CircleDashed, CircleSlash, Hourglass, Loader2, XCircle } from "lucide-react";
import type { RunStatus } from "@/lib/api";
import { cn } from "@/lib/utils";

export const RUN_STATUS_META: Record<RunStatus, { label: string; icon: typeof Loader2; tone: string; spin?: boolean }> = {
  queued: { label: "Queued", icon: CircleDashed, tone: "bg-muted text-muted-foreground" },
  running: { label: "Running", icon: Loader2, tone: "bg-accent text-accent-foreground", spin: true },
  waiting_approval: { label: "Waiting for you", icon: Hourglass, tone: "bg-warning/15 text-[color-mix(in_oklch,var(--warning),var(--foreground)_45%)]" },
  completed: { label: "Completed", icon: CheckCircle2, tone: "bg-success/15 text-[color-mix(in_oklch,var(--success),var(--foreground)_40%)]" },
  failed: { label: "Failed", icon: XCircle, tone: "bg-destructive/10 text-destructive" },
  cancelled: { label: "Cancelled", icon: CircleSlash, tone: "bg-secondary text-muted-foreground" },
};

export function RunStatusBadge({ status, className }: { status: RunStatus; className?: string }) {
  const m = RUN_STATUS_META[status];
  return (
    <span className={cn("inline-flex h-5 items-center gap-1 rounded-full px-2 text-xs font-medium whitespace-nowrap", m.tone, className)}>
      <m.icon className={cn("size-3", m.spin && "animate-spin")} />
      {m.label}
    </span>
  );
}
