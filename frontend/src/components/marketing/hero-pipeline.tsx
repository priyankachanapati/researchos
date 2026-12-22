"use client";

import { EASE_OUT } from "@/lib/motion";
import { motion, useReducedMotion } from "motion/react";
import { Activity, Diamond } from "lucide-react";
import { STAGES } from "@/lib/research";
import { cn } from "@/lib/utils";

/**
 * Architecture illustration (not live data): the eight agent stages, the four
 * human checkpoints, and the Adaptive Research Controller running alongside.
 */
export function HeroPipeline() {
  const reduce = useReducedMotion();
  return (
    <div className="relative rounded-2xl border bg-card/80 p-2 shadow-[0_30px_80px_-30px_color-mix(in_oklch,var(--primary)_35%,transparent)] backdrop-blur">
      <div className="rounded-xl border bg-background/60 p-5 md:p-7">
        <div className="mb-6 flex items-center justify-between">
          <div className="flex items-center gap-2 text-xs text-muted-foreground">
            <span className="size-2 rounded-full bg-primary" />
            <span className="font-mono tracking-wide uppercase">Research pipeline</span>
          </div>
          <span className="text-xs text-muted-foreground">Architecture overview</span>
        </div>

        <ol className="relative grid grid-cols-4 gap-x-3 gap-y-8 md:grid-cols-8 md:gap-x-2">
          <span aria-hidden className="absolute top-5 right-6 left-6 hidden h-px bg-border md:block" />
          {!reduce && (
            <motion.span
              aria-hidden
              className="absolute top-[19px] hidden h-[3px] w-16 rounded-full bg-gradient-to-r from-transparent via-primary to-transparent md:block"
              initial={{ left: "2%" }}
              animate={{ left: ["2%", "88%"] }}
              transition={{ duration: 5.5, repeat: Infinity, ease: "easeInOut", repeatDelay: 0.6 }}
            />
          )}
          {STAGES.map((s, i) => (
            <motion.li
              key={s.id}
              className="relative flex flex-col items-center text-center"
              initial={reduce ? false : { opacity: 0, y: 10 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ delay: 0.25 + i * 0.07, duration: 0.45, ease: EASE_OUT }}
            >
              <span
                className={cn(
                  "relative z-10 flex size-10 items-center justify-center rounded-xl border bg-card text-primary shadow-xs",
                )}
              >
                <s.icon className="size-[18px]" />
                {s.gate && (
                  <Diamond
                    aria-label={`Human checkpoint: ${s.gate}`}
                    className="absolute -top-1.5 -right-1.5 size-3.5 fill-primary text-background"
                  />
                )}
              </span>
              <span className="mt-2.5 text-[0.7rem] leading-tight font-medium">{s.name}</span>
            </motion.li>
          ))}
        </ol>

        <motion.div
          className="mt-8 flex flex-col gap-3 rounded-xl border border-dashed bg-accent/40 p-4 md:flex-row md:items-center"
          initial={reduce ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          transition={{ delay: 1, duration: 0.6 }}
        >
          <span className="flex items-center gap-2 text-sm font-medium text-accent-foreground">
            <Activity className="size-4" /> Adaptive Research Controller
          </span>
          <span className="flex flex-wrap gap-1.5 md:ml-auto">
            {["monitor", "detect failure & bias", "propose re-plan", "await approval", "roll back"].map((t) => (
              <span key={t} className="rounded-md border bg-card px-2 py-0.5 font-mono text-[0.68rem] text-muted-foreground">
                {t}
              </span>
            ))}
          </span>
        </motion.div>
        <p className="mt-4 flex items-center gap-1.5 text-xs text-muted-foreground">
          <Diamond className="size-2.5 fill-primary text-primary" /> human-in-the-loop checkpoint
        </p>
      </div>
    </div>
  );
}
