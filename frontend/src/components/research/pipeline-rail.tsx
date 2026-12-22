import { Diamond } from "lucide-react";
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
    <ol className={cn("space-y-1", className)} aria-label="Research pipeline">
      {STAGES.map((stage, i) => {
        const state: StageState = i <= done || i < current ? "done" : i === current ? "current" : "upcoming";
        const isSkipped = skipped.has(stage.id);
        return (
          <li key={stage.id}>
            <div
              className={cn(
                "group flex items-start gap-3 rounded-lg px-2.5 py-2.5",
                state === "current" && "bg-accent",
                isSkipped && "opacity-45",
              )}
            >
              <div className="flex flex-col items-center">
                <span
                  className={cn(
                    "flex size-7 items-center justify-center rounded-md border text-muted-foreground [&_svg]:size-3.5",
                    state === "done" && "border-success/40 bg-success/10 text-success",
                    state === "current" && "border-primary/40 bg-primary text-primary-foreground",
                  )}
                >
                  <stage.icon />
                </span>
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-2">
                  <span className="font-mono text-[0.65rem] text-muted-foreground tabular">{String(i + 1).padStart(2, "0")}</span>
                  <span className="text-sm font-medium">{stage.name}</span>
                  <span className="ml-auto text-[0.7rem] text-muted-foreground">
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
                  <p className="mt-1.5 inline-flex items-center gap-1 rounded-md border border-dashed px-1.5 py-0.5 text-[0.7rem] text-muted-foreground">
                    <Diamond className="size-2.5 fill-current text-primary" /> Human checkpoint: {stage.gate}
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
