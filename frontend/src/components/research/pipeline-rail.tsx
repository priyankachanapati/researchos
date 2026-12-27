import type { ResearchStage } from "@/lib/api";
import { STAGES, stageIndex } from "@/lib/research";
import { cn } from "@/lib/utils";

type StageState = "done" | "current" | "upcoming";

/**
 * The eight-stage research pipeline for one project. State comes from the workflow
 * engine: `completedThrough` (last stage finished and approved) and `activeStage`
 * (stage an active run is working on). Without a run, stages show as not started.
 */
export function PipelineRail({
  currentStage,
  completedThrough = null,
  activeStage = null,
  waiting = false,
  domain,
  className,
}: {
  /** @deprecated kept for callers without run data: treated as the active stage */
  currentStage?: ResearchStage | null;
  completedThrough?: ResearchStage | null;
  activeStage?: ResearchStage | null;
  waiting?: boolean;
  domain: "ai_ml" | "general";
  className?: string;
}) {
  const done = stageIndex(completedThrough);
  const current = activeStage !== null || completedThrough !== null ? stageIndex(activeStage) : stageIndex(currentStage ?? null);
  const skipped = new Set<ResearchStage>(domain === "general" ? ["experiment_design", "coding", "results"] : []);

  return (
    <ol className={cn(className)} aria-label="Research pipeline">
      {STAGES.map((stage, i) => {
        const state: StageState = i <= done || i < current ? "done" : i === current ? "current" : "upcoming";
        const isSkipped = skipped.has(stage.id);
        const awaiting = state === "current" && waiting;
        const last = i === STAGES.length - 1;
        return (
          <li key={stage.id} className="relative">
            {/* the spine: blue where the run has passed */}
            {!last && (
              <span
                aria-hidden
                className={cn(
                  "absolute top-10 bottom-0 left-[23px] w-[3px] -translate-x-1/2 rounded-full",
                  state === "done" ? "glow-fill" : "bg-border",
                )}
              />
            )}
            <div
              className={cn(
                "relative flex items-start gap-3 rounded-lg px-2.5 py-2.5",
                state === "current" && (awaiting ? "bg-stamp-wash" : "bg-accent"),
                isSkipped && "opacity-45",
              )}
            >
              <span
                className={cn(
                  "relative z-10 flex size-7 shrink-0 items-center justify-center rounded-full border bg-card text-muted-foreground [&_svg]:size-3.5",
                  state === "done" && "border-primary bg-primary text-primary-foreground shadow-[0_0_14px_-2px_rgb(var(--glow)/70%)]",
                  state === "current" && !awaiting && "border-primary text-primary ring-4 ring-primary/15 motion-safe:animate-pulse",
                  awaiting && "border-stamp text-stamp-ink ring-4 ring-stamp/20",
                )}
              >
                <stage.icon />
              </span>
              <div className="min-w-0 flex-1">
                <div className="flex items-baseline gap-2">
                  <span className="text-sm font-medium">{stage.name}</span>
                  <span
                    className={cn(
                      "ml-auto text-xs text-muted-foreground",
                      awaiting && "font-medium text-stamp-ink",
                      state === "current" && !awaiting && "font-medium text-primary",
                    )}
                  >
                    {isSkipped
                      ? "Not in this workflow"
                      : state === "done"
                        ? "Complete"
                        : state === "current"
                          ? waiting
                            ? "Waiting for your approval"
                            : "In progress"
                          : "Not started"}
                  </span>
                </div>
                <p className="mt-0.5 text-xs leading-relaxed text-muted-foreground">{stage.summary}</p>
                {stage.gate && !isSkipped && (
                  <p
                    className={cn(
                      "mt-1.5 inline-flex items-center gap-1.5 rounded-[3px] px-1.5 py-0.5 text-xs",
                      awaiting ? "bg-stamp-ink text-white dark:text-background" : "bg-stamp-wash text-stamp-ink",
                    )}
                  >
                    <span aria-hidden className={cn("size-2 rotate-45 rounded-[1px]", awaiting ? "bg-current" : "bg-stamp")} />
                    Human checkpoint: {stage.gate}
                  </p>
                )}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
