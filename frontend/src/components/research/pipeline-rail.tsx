import { Diamond } from "lucide-react";
import type { ResearchStage } from "@/lib/api";
import { STAGES, stageIndex } from "@/lib/research";
import { cn } from "@/lib/utils";

type StageState = "done" | "current" | "upcoming";

/**
 * The eight-stage research pipeline for one project. State comes only from
 * `projects.current_stage`, which the workflow engine sets (Phase 3+); until a
 * workflow runs, every stage is honestly shown as not started.
 */
export function PipelineRail({
  currentStage,
  domain,
  className,
}: {
  currentStage: ResearchStage | null;
  domain: "ai_ml" | "general";
  className?: string;
}) {
  const current = stageIndex(currentStage);
  const skipped = new Set<ResearchStage>(domain === "general" ? ["experiment_design", "coding", "results"] : []);

  return (
    <ol className={cn("space-y-1", className)} aria-label="Research pipeline">
      {STAGES.map((stage, i) => {
        const state: StageState = i < current ? "done" : i === current ? "current" : "upcoming";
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
                          ? "In progress"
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
