"use client";

import Link from "next/link";
import { useState } from "react";
import { Download, FileText, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { ReportText } from "@/components/reports/report-text";
import { ComparisonTable } from "@/components/results/comparison-table";
import { IntervalChart } from "@/components/results/interval-chart";
import { EmptyState, ErrorState, errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { GateDecision } from "@/components/workflow/gate-decision";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import type { Project, ReportDetail, ReportSectionName, ReportSummary, Run } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useReportDetail, useReportExport, useReports } from "@/lib/queries";

const SECTIONS: [ReportSectionName, string][] = [
  ["abstract", "Abstract"],
  ["introduction", "Introduction"],
  ["related_work", "Related work"],
  ["research_gap", "Research gap"],
  ["methodology", "Methodology"],
  ["results", "Results"],
  ["discussion", "Discussion"],
  ["conclusion", "Conclusion"],
];

const STATUS: Record<ReportSummary["status"], string> = {
  pending_approval: "Awaiting your final review",
  approved: "Approved",
  superseded: "Superseded",
  rejected: "Rejected",
};

export function ReportView() {
  return <ProjectFrame>{(d) => <ReportBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

function ReportBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const working = latestRun?.status === "running" && (latestRun.current_stage === "report" || latestRun.current_stage === "results");
  const list = useReports(project.id, working);
  const [chosen, setChosen] = useState<string | null>(null);
  const preferred = list.data?.find((r) => r.status === "pending_approval") ?? list.data?.find((r) => r.status === "approved") ?? list.data?.[0];
  const selectedId = chosen ?? preferred?.id ?? null;
  const detail = useReportDetail(selectedId);

  if (list.isError) return <ErrorState error={list.error} onRetry={() => void list.refetch()} />;
  if (list.isPending) return <Skeleton className="h-96 rounded-xl" />;
  if (list.data.length === 0) {
    return working ? (
      <EmptyState icon={<Loader2 className="animate-spin" />} title="Writing the report" description="The report agent is writing from the approved artifacts; references come from paper metadata." className="py-20" />
    ) : (
      <EmptyState
        icon={<FileText />}
        title="No report yet"
        description="The report is written after the results are analysed."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}/results`}>Go to results</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }
  const summary = list.data.find((r) => r.id === selectedId) ?? list.data[0];
  const d = detail.data;
  const failing = d?.evaluations.filter((e) => !e.passed && e.severity === "error").map((e) => e.rule_id) ?? [];

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_360px]">
      <Card>
        <CardHeader>
          <CardDescription>
            Report v{summary.version} · {STATUS[summary.status]} ·{" "}
            <time dateTime={summary.created_at} title={absoluteTime(summary.created_at)}>
              {relativeTime(summary.created_at)}
            </time>
            {summary.model ? ` · written by ${summary.model}` : ""}
          </CardDescription>
          {list.data.length > 1 && (
            <CardAction>
              <Select value={summary.id} onValueChange={setChosen}>
                <SelectTrigger size="sm" aria-label="Report version" className="w-28">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {list.data.map((r) => (
                    <SelectItem key={r.id} value={r.id}>
                      v{r.version}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </CardAction>
          )}
        </CardHeader>
        <CardContent>{d ? <Document d={d} /> : <Skeleton className="h-[60vh]" />}</CardContent>
      </Card>
      <div className="space-y-6 lg:sticky lg:top-4 lg:self-start">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Final review</CardTitle>
            <CardDescription>The last human checkpoint before the research run is complete.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            {d ? (
              <GateDecision
                approval={d.approval}
                projectId={project.id}
                what="Report"
                blocked={failing.length ? { rule: "APPROVAL-001", reason: `Blocking rule(s) ${failing.join(", ")} fail on this report.` } : null}
                revisePlaceholder="e.g. Shorten the abstract and discuss the latency overhead in more detail."
              />
            ) : (
              <Skeleton className="h-24" />
            )}
            {d && <ExportButtons reportId={d.report.id} />}
          </CardContent>
        </Card>
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Report rules</CardTitle>
            {d && d.report.content.repairs.length > 0 && (
              <CardDescription>
                Repaired {d.report.content.repairs.length}×: {d.report.content.repairs.map((r) => r.join(", ")).join(" → ")}
              </CardDescription>
            )}
          </CardHeader>
          <CardContent>{d ? <RuleTrace evaluations={d.evaluations} /> : <Skeleton className="h-32" />}</CardContent>
        </Card>
        {d && <Provenance d={d} />}
      </div>
    </div>
  );
}

function Document({ d }: { d: ReportDetail }) {
  const stats = d.statistics;
  const order = [stats.control, ...stats.treatments];
  return (
    <article className="mx-auto max-w-3xl font-serif text-[15px]" lang="en">
      <h1 className="mb-6 text-2xl font-semibold leading-tight tracking-tight">{d.report.content.title}</h1>
      {d.report.revision_feedback && (
        <div className="mb-6 rounded-lg border bg-muted/40 p-3 font-sans text-sm">
          <p className="mb-1 text-xs text-muted-foreground">Revised in response to your feedback</p>
          <p className="whitespace-pre-line">{d.report.revision_feedback}</p>
        </div>
      )}
      {SECTIONS.map(([name, label]) => (
        <section key={name} className="mb-6">
          <h2 className="mb-2 font-sans text-base font-semibold">{label}</h2>
          <ReportText text={d.numbered[name]} />
          {name === "results" && stats.comparisons?.length > 0 && (
            <div className="mt-4 space-y-5 font-sans">
              <figure>
                <ComparisonTable comparisons={stats.comparisons} />
                <figcaption className="mt-1 text-xs text-muted-foreground">
                  Table 1. Every treatment against the control; {stats.correction}-adjusted p-values, significant means adjusted p &lt; {stats.alpha}.
                </figcaption>
              </figure>
              {stats.metrics.map((m) => (
                <IntervalChart
                  key={m}
                  metric={m}
                  higherIsBetter={stats.comparisons.find((c) => c.metric === m)?.higher_is_better ?? true}
                  rows={order.map((c) => stats.descriptives.find((x) => x.condition === c && x.metric === m)).filter((x) => x !== undefined)}
                />
              ))}
            </div>
          )}
        </section>
      ))}
      <section>
        <h2 className="mb-2 font-sans text-base font-semibold">References</h2>
        {d.report.references_list.length === 0 ? (
          <p className="text-sm text-muted-foreground">No papers are cited.</p>
        ) : (
          <ol className="space-y-2 text-sm">
            {d.report.references_list.map((r) => (
              <li key={r.number} id={`ref-${r.number}`} className="scroll-mt-20 pl-8 -indent-8">
                [{r.number}] {r.text}
              </li>
            ))}
          </ol>
        )}
        <p className="mt-3 font-sans text-xs text-muted-foreground">
          Rendered from verified paper metadata; the report agent only cites papers by key.
        </p>
      </section>
    </article>
  );
}

function Provenance({ d }: { d: ReportDetail }) {
  const p = d.provenance;
  const rows: [string, string][] = [
    ["Literature", `${p.papers} verified papers · ${p.databases.join(", ") || "—"}`],
    ["Experiment design", p.design_version ? `v${p.design_version}: ${p.design_title ?? ""}` : "—"],
    ["Code", p.code_version ? `v${p.code_version}, approved` : "—"],
    [
      "Execution",
      p.execution ? `${p.execution.provider}, network off, ${Math.round((p.execution.duration_ms ?? 0) / 1000)} s of ${p.execution.timeout_s} s` : "—",
    ],
    ["Results analysis", p.analysis_version ? `v${p.analysis_version}` : "—"],
    ["Workflow seed", p.run_seed !== null ? String(p.run_seed) : "—"],
  ];
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle>Provenance</CardTitle>
        <CardDescription>What this report was written from.</CardDescription>
      </CardHeader>
      <CardContent>
        <dl className="space-y-2 text-sm">
          {rows.map(([k, v]) => (
            <div key={k}>
              <dt className="text-xs text-muted-foreground">{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </CardContent>
    </Card>
  );
}

function ExportButtons({ reportId }: { reportId: string }) {
  const exportReport = useReportExport();
  const [busy, setBusy] = useState<"pdf" | "docx" | null>(null);
  async function download(format: "pdf" | "docx") {
    setBusy(format);
    try {
      const blob = await exportReport(reportId, format);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `report.${format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      toast.error(errorMessage(err));
    } finally {
      setBusy(null);
    }
  }
  return (
    <div className="flex gap-2 border-t pt-4">
      {(["pdf", "docx"] as const).map((f) => (
        <Button key={f} variant="outline" size="sm" disabled={busy !== null} onClick={() => void download(f)}>
          {busy === f ? <Loader2 className="animate-spin" /> : <Download />} {f.toUpperCase()}
        </Button>
      ))}
    </div>
  );
}
