"use client";

import Link from "next/link";
import { useState } from "react";
import { AlertTriangle, ChartNoAxesColumn, CheckCircle2, CircleHelp, Loader2, XCircle } from "lucide-react";
import { ComparisonTable } from "@/components/results/comparison-table";
import { formatP, formatStat } from "@/components/results/format";
import { IntervalChart } from "@/components/results/interval-chart";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import type { AnalysisDetail, Comparison, HypothesisFinding, Project, Run } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useAnalyses, useAnalysisDetail } from "@/lib/queries";

export function ResultsView() {
  return <ProjectFrame>{(d) => <ResultsBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

const VERDICT: Record<HypothesisFinding["verdict"], { label: string; icon: typeof CheckCircle2; tone: string }> = {
  supported: { label: "Supported", icon: CheckCircle2, tone: "text-success" },
  not_supported: { label: "Not supported", icon: XCircle, tone: "text-destructive" },
  inconclusive: { label: "Inconclusive", icon: CircleHelp, tone: "text-muted-foreground" },
};

function ResultsBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const working = latestRun?.status === "running" && latestRun.current_stage === "results";
  const list = useAnalyses(project.id, working);
  const [chosen, setChosen] = useState<string | null>(null);
  const selectedId = chosen ?? list.data?.[0]?.id ?? null;
  const detail = useAnalysisDetail(selectedId);

  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.isPending) return <Skeleton className="h-96 rounded-xl" />;
  if (list.data.length === 0) {
    return working ? (
      <EmptyState icon={<Loader2 className="animate-spin" />} title="Analysing the results" description="Computing the statistics and checking the interpretation against them." className="py-20" />
    ) : (
      <EmptyState
        icon={<ChartNoAxesColumn />}
        title="No results yet"
        description="Results are analysed automatically once the approved experiment code has run successfully."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}/experiment`}>Go to experiment</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }
  const summary = list.data.find((a) => a.id === selectedId) ?? list.data[0];
  const d = detail.data;

  return (
    <div className="space-y-6">
      <Card>
        <CardHeader>
          <CardTitle>Results analysis · v{summary.version}</CardTitle>
          <CardDescription>
            <time dateTime={summary.created_at} title={absoluteTime(summary.created_at)}>
              {relativeTime(summary.created_at)}
            </time>
            {summary.model ? ` · interpreted by ${summary.model}` : ""}
            {d?.experiment_title ? ` · experiment design v${d.experiment_version}: ${d.experiment_title}` : ""}
          </CardDescription>
          {list.data.length > 1 && (
            <CardAction>
              <Select value={summary.id} onValueChange={setChosen}>
                <SelectTrigger size="sm" aria-label="Analysis version" className="w-28">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {list.data.map((a) => (
                    <SelectItem key={a.id} value={a.id}>
                      v{a.version}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </CardAction>
          )}
        </CardHeader>
        <CardContent>
          {d ? (
            <div className="space-y-3">
              {!summary.rules_passed && (
                <p className="flex items-start gap-2 rounded-lg border border-destructive/40 bg-destructive/5 p-3 text-sm">
                  <AlertTriangle className="mt-0.5 size-4 shrink-0 text-destructive" />
                  The interpretation still fails a blocking rule after its repair rounds; read it against the statistics below.
                </p>
              )}
              <p className="text-sm leading-relaxed">{d.analysis.content.summary}</p>
              <p className="text-xs text-muted-foreground">
                Statistics computed by the platform: {d.analysis.statistics.correction}-adjusted p-values, α ={" "}
                {d.analysis.statistics.alpha}. The agent only interprets them; every number in its text is checked
                against the data (RES-001).
              </p>
            </div>
          ) : (
            <Skeleton className="h-16" />
          )}
        </CardContent>
      </Card>

      {d && <Body d={d} />}
    </div>
  );
}

function Body({ d }: { d: AnalysisDetail }) {
  const stats = d.analysis.statistics;
  const content = d.analysis.content;
  const comps = Object.fromEntries(stats.comparisons.map((c) => [c.id, c]));
  const order = [stats.control, ...stats.treatments];
  const better = Object.fromEntries((d.design?.metrics ?? []).map((m) => [m.name, m.higher_is_better]));
  const hypotheses = Object.fromEntries((d.design?.hypotheses ?? []).map((h) => [h.id, h]));

  return (
    <>
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="space-y-6">
          <Card>
            <CardHeader>
              <CardTitle>Hypotheses</CardTitle>
              <CardDescription>Each verdict must agree with its test (RES-002).</CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              {content.findings.map((f, i) => (
                <Finding key={i} finding={f} comparison={comps[f.comparison_id]} h1={hypotheses[f.hypothesis_id]?.h1} />
              ))}
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>Conditions by metric</CardTitle>
              <CardDescription>
                Mean and 95% confidence interval per condition, over {stats.descriptives[0]?.unit === "item" ? "evaluated items" : "seeds"}.
              </CardDescription>
            </CardHeader>
            <CardContent className="grid gap-8 2xl:grid-cols-2">
              {stats.metrics.map((m) => (
                <IntervalChart
                  key={m}
                  metric={m}
                  higherIsBetter={better[m] ?? true}
                  rows={order.map((c) => stats.descriptives.find((x) => x.condition === c && x.metric === m)).filter((x) => x !== undefined)}
                />
              ))}
            </CardContent>
          </Card>
        </div>
        <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
          {stats.warnings.length > 0 && (
            <Card className="gap-3">
              <CardHeader>
                <CardTitle className="flex items-center gap-2">
                  <AlertTriangle className="size-4 text-warning" /> Statistical warnings
                </CardTitle>
              </CardHeader>
              <CardContent>
                <ul className="list-disc space-y-1.5 pl-4 text-sm">
                  {stats.warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </CardContent>
            </Card>
          )}
          <Card className="gap-4">
            <CardHeader>
              <CardTitle>Analysis rules</CardTitle>
              {content.repairs.length > 0 && (
                <CardDescription>
                  Repaired {content.repairs.length}× before passing: {content.repairs.map((r) => r.join(", ")).join(" → ")}
                </CardDescription>
              )}
            </CardHeader>
            <CardContent>
              <RuleTrace evaluations={d.evaluations} />
            </CardContent>
          </Card>
        </div>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Statistics</CardTitle>
          <CardDescription>
            Every treatment against the control. Design&apos;s named test: {stats.design_test.replace(/\.\s*$/, "") || "not stated"}.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <ComparisonTable comparisons={stats.comparisons} />
        </CardContent>
      </Card>

      <div className="grid gap-6 md:grid-cols-3">
        <TextList title="Unexpected outcomes" items={content.unexpected_outcomes} empty="None reported." />
        <TextList title="Limitations" items={content.limitations} empty="None stated." />
        <TextList title="Conclusions" items={content.conclusions} empty="None drawn." />
      </div>
    </>
  );
}

function Finding({ finding, comparison, h1 }: { finding: HypothesisFinding; comparison: Comparison | undefined; h1?: string }) {
  const v = VERDICT[finding.verdict];
  const Icon = v.icon;
  return (
    <div className="rounded-lg border p-4">
      <div className="flex flex-wrap items-center gap-2">
        <Badge variant="outline" className="font-mono">
          {finding.hypothesis_id}
        </Badge>
        <span className={`inline-flex items-center gap-1 text-sm font-medium ${v.tone}`}>
          <Icon className="size-4" /> {v.label}
        </span>
        {comparison && (
          <span className="ml-auto font-mono text-xs text-muted-foreground">
            {comparison.treatment} vs {comparison.control} · {comparison.metric}
          </span>
        )}
      </div>
      {h1 && <p className="mt-2 text-sm text-muted-foreground">{h1}</p>}
      {comparison && (
        <p className="mt-2 text-xs tabular-nums text-muted-foreground">
          Δ {formatStat(comparison.mean_difference)}
          {comparison.difference_ci95_low !== null &&
            ` (95% CI ${formatStat(comparison.difference_ci95_low)} to ${formatStat(comparison.difference_ci95_high)})`}{" "}
          · {comparison.test ?? "no test"}
          {comparison.p_adjusted !== null && `, adjusted p = ${formatP(comparison.p_adjusted)}`} · n = {comparison.n}{" "}
          {comparison.unit === "item" ? "items" : "seeds"}
        </p>
      )}
      <p className="mt-2 text-sm leading-relaxed">{finding.interpretation}</p>
    </div>
  );
}

function TextList({ title, items, empty }: { title: string; items: string[]; empty: string }) {
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle>{title}</CardTitle>
      </CardHeader>
      <CardContent>
        {items.length === 0 ? (
          <p className="text-sm text-muted-foreground">{empty}</p>
        ) : (
          <ul className="list-disc space-y-1.5 pl-4 text-sm">
            {items.map((t, i) => (
              <li key={i}>{t}</li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
