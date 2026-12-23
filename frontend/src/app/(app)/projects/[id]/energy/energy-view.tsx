"use client";

import { Leaf, Lightbulb } from "lucide-react";
import { TokenBars } from "@/components/energy/token-bars";
import { EmptyState, ErrorState } from "@/components/research/states";
import { stageName } from "@/components/workflow/plan-document";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFrame } from "@/components/workflow/project-frame";
import type { EnergySummary, Project, ResearchStage } from "@/lib/api";
import { useEnergy } from "@/lib/queries";
import { cn } from "@/lib/utils";

const nf = new Intl.NumberFormat("en");

export function EnergyView() {
  return <ProjectFrame>{(d) => <EnergyBody project={d.project} />}</ProjectFrame>;
}

/** Wh with sensible precision; CodeCarbon reports kWh. */
export function formatWh(kwh: number | null | undefined): string {
  if (kwh === null || kwh === undefined) return "–";
  const wh = kwh * 1000;
  if (wh === 0) return "0 Wh";
  return wh >= 10 ? `${wh.toFixed(1)} Wh` : wh >= 0.01 ? `${wh.toPrecision(3)} Wh` : `${(wh * 1000).toPrecision(3)} mWh`;
}

export function formatGrams(kg: number | null | undefined): string {
  if (kg === null || kg === undefined) return "–";
  const g = kg * 1000;
  return g >= 1 ? `${g.toPrecision(3)} g CO₂e` : `${(g * 1000).toPrecision(3)} mg CO₂e`;
}

function Tag({ kind }: { kind: "Measured" | "Estimated" | "Not estimated" }) {
  return (
    <Badge variant={kind === "Measured" ? "secondary" : "outline"} className={cn("font-normal", kind !== "Measured" && "border-dashed")}>
      {kind}
    </Badge>
  );
}

function EnergyBody({ project }: { project: Project }) {
  const energy = useEnergy(project.id);
  if (energy.isError) return <ErrorState error={energy.error} onRetry={() => void energy.refetch()} />;
  if (energy.isPending) return <Skeleton className="h-96 rounded-xl" />;
  const e = energy.data;
  if (e.totals.calls === 0 && e.totals.measured_jobs === 0) {
    return <EmptyState icon={<Leaf />} title="Nothing measured yet" description="Model calls and compute are recorded once a research run starts." className="py-20" />;
  }
  return (
    <div className="space-y-6">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat
          label="Model tokens"
          tag="Measured"
          value={nf.format(e.totals.input_tokens + e.totals.output_tokens)}
          note={`${nf.format(e.totals.input_tokens)} in · ${nf.format(e.totals.output_tokens)} out`}
        />
        <Stat
          label="Model calls"
          tag="Measured"
          value={nf.format(e.totals.calls)}
          note={`${e.totals.errors} failed · ${(e.totals.latency_ms / 1000).toFixed(0)} s waiting`}
        />
        <Stat
          label="Local compute energy"
          tag="Estimated"
          value={formatWh(e.totals.local_energy_kwh)}
          note={e.totals.measured_jobs ? `${formatGrams(e.totals.local_emissions_kg)} · ${e.totals.measured_jobs} worker job(s)` : "No job measured yet"}
        />
        <Stat
          label="Sandbox CPU time"
          tag="Measured"
          value={e.totals.sandbox_cpu_seconds !== null ? `${e.totals.sandbox_cpu_seconds.toFixed(1)} s` : "–"}
          note={`${e.sandbox.length} sandbox run(s)`}
        />
      </div>

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              Model tokens by stage <Tag kind="Measured" />
            </CardTitle>
            <CardDescription>Across every run of this project; hover a bar for the split.</CardDescription>
          </CardHeader>
          <CardContent>
            <TokenBars stages={e.stages} />
          </CardContent>
        </Card>
        <Card className="gap-3">
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              <Lightbulb className="size-4 text-primary" /> Recommendations
            </CardTitle>
            <CardDescription>Derived from the numbers on this page.</CardDescription>
          </CardHeader>
          <CardContent>
            {e.recommendations.length === 0 ? (
              <p className="text-sm text-muted-foreground">Nothing stands out yet.</p>
            ) : (
              <ul className="list-disc space-y-2 pl-4 text-sm">
                {e.recommendations.map((r, i) => (
                  <li key={i}>{r.text}</li>
                ))}
              </ul>
            )}
          </CardContent>
        </Card>
      </div>

      <StageTable e={e} />

      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              Models <Tag kind="Measured" />
            </CardTitle>
          </CardHeader>
          <CardContent>
            <Table
              head={["Model", "Calls", "Failed", "Tokens", "Waiting"]}
              rows={e.models.map((m) => [
                <span key="m" className="font-mono text-xs">{m.model}</span>,
                nf.format(m.calls),
                nf.format(m.errors),
                nf.format(m.input_tokens + m.output_tokens),
                `${(m.latency_ms / 1000).toFixed(1)} s`,
              ])}
            />
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle className="flex items-center gap-2">
              Sandbox runs <Tag kind="Measured" />
            </CardTitle>
            <CardDescription>CPU time and peak memory are recorded inside the sandbox for runs since Phase 9.</CardDescription>
          </CardHeader>
          <CardContent>
            <Table
              head={["Kind", "Status", "Wall", "CPU", "Peak memory"]}
              rows={e.sandbox.map((x) => [
                x.kind,
                x.status,
                x.duration_ms !== null ? `${(x.duration_ms / 1000).toFixed(1)} s` : "–",
                x.cpu_seconds !== null ? `${x.cpu_seconds.toFixed(1)} s` : "not recorded",
                x.peak_mem_mb !== null ? `${x.peak_mem_mb.toFixed(0)} MB` : "not recorded",
              ])}
            />
          </CardContent>
        </Card>
      </div>

      <Card className="gap-3">
        <CardHeader>
          <CardTitle>How these numbers are obtained</CardTitle>
        </CardHeader>
        <CardContent>
          <dl className="grid gap-3 text-sm md:grid-cols-2">
            <Method term="Tokens" tag="Measured" text={e.methods.tokens} />
            <Method term="Latency" tag="Measured" text={e.methods.latency} />
            <Method term="Local compute energy and CO₂e" tag="Estimated" text={e.methods.local_energy} />
            <Method term="Model-call energy" tag="Not estimated" text={e.methods.llm_energy} />
            <Method term="Sandbox" tag="Measured" text={e.methods.sandbox} />
          </dl>
        </CardContent>
      </Card>
    </div>
  );
}

function Stat({ label, tag, value, note }: { label: string; tag: "Measured" | "Estimated"; value: string; note: string }) {
  return (
    <Card className="gap-1 py-4">
      <CardContent className="space-y-1">
        <div className="flex items-center justify-between gap-2 text-sm text-muted-foreground">
          {label} <Tag kind={tag} />
        </div>
        <div className="text-2xl font-semibold tabular-nums">{value}</div>
        <div className="text-xs text-muted-foreground">{note}</div>
      </CardContent>
    </Card>
  );
}

function Method({ term, tag, text }: { term: string; tag: "Measured" | "Estimated" | "Not estimated"; text: string }) {
  return (
    <div>
      <dt className="flex items-center gap-2 font-medium">
        {term} <Tag kind={tag} />
      </dt>
      <dd className="mt-1 text-muted-foreground">{text}</dd>
    </div>
  );
}

function StageTable({ e }: { e: EnergySummary }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>By stage</CardTitle>
        <CardDescription>
          Tokens and waiting time are measured; local energy is CodeCarbon&apos;s estimate for the worker process, split evenly
          between the stages a job ran.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Table
          head={["Stage", "Calls", "Input tokens", "Output tokens", "Waiting", "Local energy (est.)", "CO₂e (est.)"]}
          rows={e.stages.map((s) => [
            s.stage === "unassigned" ? "Not tied to a stage" : stageName(s.stage as ResearchStage),
            nf.format(s.calls),
            nf.format(s.input_tokens),
            nf.format(s.output_tokens),
            `${(s.latency_ms / 1000).toFixed(1)} s`,
            formatWh(s.local_energy_kwh),
            formatGrams(s.local_emissions_kg),
          ])}
        />
      </CardContent>
    </Card>
  );
}

function Table({ head, rows }: { head: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <thead>
          <tr className="border-b text-left text-muted-foreground">
            {head.map((h, i) => (
              <th key={h} className={cn("py-1.5 pr-3 font-medium", i > 0 && "text-right")}>
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b last:border-0">
              {r.map((c, j) => (
                <td key={j} className={cn("py-1.5 pr-3", j > 0 && "text-right tabular-nums")}>
                  {c}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
