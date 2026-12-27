"use client";

import { CircleCheck, FileText } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { EASE_OUT } from "@/lib/motion";
import { cn } from "@/lib/utils";

/**
 * The landing page's centrepiece: the record of a real completed run (the "Feature scaling for k-NN"
 * verification project); counts are that project's recorded numbers. Glass panel under the spotlight,
 * azure progress, amber stamps for the checkpoints the researcher signed off.
 */
const ENTRIES: { stage: string; result: string; stamp?: string }[] = [
  { stage: "Planning", result: "Plan checked against 9 rules", stamp: "Approved" },
  { stage: "Literature", result: "23 papers, every quote matched" },
  { stage: "Synthesis", result: "8 claims linked to evidence" },
  { stage: "Gap analysis", result: "5 gaps, novelty searched", stamp: "Chosen" },
  { stage: "Experiment design", result: "Conditions and tests", stamp: "Approved" },
  { stage: "Coding", result: "Sandbox, network off: 5 runs", stamp: "Approved" },
  { stage: "Results", result: "Statistics computed from data" },
  { stage: "Report", result: "Cited, PDF and DOCX", stamp: "Approved" },
];

export function RunRecord({ className }: { className?: string }) {
  const reduce = useReducedMotion();
  const step = 0.12;

  return (
    <figure className={cn("relative", className)}>
      {/* the spotlight over the card */}
      <div
        aria-hidden
        className="pointer-events-none absolute -top-40 left-1/2 h-72 w-[min(42rem,120%)] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgb(var(--glow)/38%),transparent)] blur-2xl"
      />
      <div className="glass glow-ring relative overflow-hidden rounded-[22px] p-4 sm:p-5">
        {/* light falling on the top edge */}
        <div
          aria-hidden
          className="pointer-events-none absolute inset-x-0 top-0 h-36 bg-gradient-to-b from-[rgb(var(--glow)/50%)] via-[rgb(var(--glow)/12%)] to-transparent"
        />
        <figcaption className="relative flex items-baseline justify-between gap-4 px-1 pb-4">
          <span className="text-xl font-medium">Run record</span>
          <span className="truncate text-sm text-muted-foreground">Feature scaling for k-NN</span>
        </figcaption>

        <div className="tile relative rounded-2xl p-4">
          <p className="text-[0.95rem] font-medium">Stages complete</p>
          <div className="mt-3 flex items-center gap-3 rounded-xl bg-foreground/[0.04] px-3 py-2.5 text-sm">
            <CircleCheck className="size-4 text-muted-foreground" />
            <span className="tabular">8/8</span>
            <span className="relative ml-2 h-1.5 flex-1 overflow-hidden rounded-full bg-foreground/10">
              <span className="glow-fill absolute inset-0 origin-left rounded-full motion-safe:animate-[fill-in_1.4s_cubic-bezier(0.22,1,0.36,1)_0.3s_both]" />
            </span>
            <span className="tabular text-muted-foreground">100%</span>
          </div>
        </div>

        {/* sparkle where the light catches the edge */}
        <span
          aria-hidden
          className="pointer-events-none absolute top-[8.6rem] right-1 z-10 size-7 motion-safe:animate-[sparkle_3.2s_ease-in-out_infinite]"
        >
          <svg viewBox="0 0 24 24" className="size-full drop-shadow-[0_0_8px_rgb(var(--glow))]">
            <path d="M12 0 L13.6 10.4 L24 12 L13.6 13.6 L12 24 L10.4 13.6 L0 12 L10.4 10.4 Z" fill="white" />
          </svg>
        </span>

        <div className="tile relative mt-3 rounded-2xl p-4">
          <span className="inline-flex rounded-md bg-foreground/[0.06] px-2 py-0.5 text-sm ring-1 ring-border">Completed</span>
          <p className="mt-3 text-lg font-medium">Every checkpoint signed off</p>
          <p className="text-sm text-muted-foreground">Eight agents ran in order; the run stopped five times for a decision.</p>

          <ol className="relative mt-4">
            <motion.span
              aria-hidden
              className="glow-fill absolute top-2.5 bottom-2.5 left-[8px] w-[2px] origin-top rounded-full"
              initial={reduce ? false : { scaleY: 0 }}
              animate={{ scaleY: 1 }}
              transition={{ duration: ENTRIES.length * step, ease: "linear", delay: 0.4 }}
            />
            {ENTRIES.map((e, i) => (
              <motion.li
                key={e.stage}
                className="relative grid grid-cols-[18px_1fr_auto] items-center gap-x-3 py-[5px]"
                initial={reduce ? false : { opacity: 0, x: -6 }}
                animate={{ opacity: 1, x: 0 }}
                transition={{ duration: 0.35, ease: EASE_OUT, delay: 0.4 + i * step }}
              >
                <span aria-hidden className="relative z-10 flex size-[18px] items-center justify-center">
                  {e.stamp ? (
                    <span className="size-[9px] rotate-45 rounded-[2px] bg-stamp ring-[3px] ring-muted" />
                  ) : (
                    <span className="size-[7px] rounded-full bg-primary ring-[3px] ring-muted" />
                  )}
                </span>
                <span className="min-w-0 truncate text-sm">
                  <span className="font-medium">{e.stage}</span>
                  <span className="text-muted-foreground"> · {e.result}</span>
                </span>
                {e.stamp ? <span className="text-xs text-stamp-ink">{e.stamp}</span> : <span />}
              </motion.li>
            ))}
          </ol>
        </div>

        <div className="relative mt-4 flex items-center justify-between gap-4 border-t px-1 pt-4 text-sm">
          <span className="tabular">5/5 checkpoints approved</span>
          <span className="inline-flex items-center gap-1.5 text-muted-foreground">
            <FileText className="size-4" /> Report exported
          </span>
        </div>
      </div>
    </figure>
  );
}
