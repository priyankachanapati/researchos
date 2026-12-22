"use client";

import Link from "next/link";
import { useState } from "react";
import { BookOpenText, Loader2, Search } from "lucide-react";
import { toast } from "sonner";
import { PaperCard, sourceLabel } from "@/components/literature/paper-card";
import { EmptyState, ErrorState, errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectFrame } from "@/components/workflow/project-frame";
import { RuleTrace } from "@/components/workflow/rule-trace";
import { type LiteratureReview, type Project, type Run } from "@/lib/api";
import { useEvidenceSearch, useLiterature } from "@/lib/queries";

export function LiteratureView() {
  return <ProjectFrame>{(d) => <LiteratureBody project={d.project} latestRun={d.runs?.[0]} />}</ProjectFrame>;
}

function LiteratureBody({ project, latestRun }: { project: Project; latestRun: Run | undefined }) {
  const working = latestRun?.status === "running" && latestRun.current_stage === "literature";
  const review = useLiterature(project.id, working);

  if (review.isError) return <ErrorState error={review.error} onRetry={() => void review.refetch()} />;
  if (review.isPending) return <Skeleton className="h-96 rounded-xl" />;
  const data = review.data;

  if (!data.run_id) {
    return working ? (
      <EmptyState
        icon={<Loader2 className="animate-spin" />}
        title="Searching the literature"
        description="The literature agent is querying arXiv, Semantic Scholar and OpenAlex. Papers appear here as they are selected."
        className="py-20"
      />
    ) : (
      <EmptyState
        icon={<BookOpenText />}
        title="No literature review yet"
        description="Approve a research plan, then continue with the literature review from the overview."
        action={
          <Button asChild>
            <Link href={`/projects/${project.id}`}>Go to overview</Link>
          </Button>
        }
        className="py-20"
      />
    );
  }

  const included = data.papers.filter((p) => p.included);
  const excluded = data.papers.filter((p) => !p.included);
  const analysed = included.filter((p) => p.analysis?.status === "ok").length;

  return (
    <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="space-y-6">
        {working && (
          <p className="flex items-center gap-2 rounded-lg border border-dashed p-3 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" /> Reading papers: {analysed} of {included.length} analysed so far.
          </p>
        )}
        <EvidenceSearch projectId={project.id} disabled={included.length === 0} />
        <section className="space-y-3" aria-label="Included papers">
          <div className="flex items-baseline justify-between">
            <h2 className="text-base font-semibold">Included papers</h2>
            <span className="text-xs text-muted-foreground">
              {included.length} included · {analysed} analysed
            </span>
          </div>
          {included.length ? (
            included.map((p) => <PaperCard key={p.paper.id} projectId={project.id} item={p} />)
          ) : (
            <p className="text-sm text-muted-foreground">No paper met the inclusion criteria.</p>
          )}
        </section>
        {excluded.length > 0 && (
          <Collapsible className="space-y-3">
            <CollapsibleTrigger asChild>
              <Button variant="outline" size="sm">
                Show {excluded.length} excluded {excluded.length === 1 ? "paper" : "papers"} and why
              </Button>
            </CollapsibleTrigger>
            <CollapsibleContent className="space-y-3">
              {excluded.map((p) => (
                <PaperCard key={p.paper.id} projectId={project.id} item={p} />
              ))}
            </CollapsibleContent>
          </Collapsible>
        )}
      </div>

      <div className="space-y-6">
        <Card className="gap-4">
          <CardHeader>
            <CardTitle>Rule checks</CardTitle>
            <CardDescription>Evidence requirements for the review.</CardDescription>
          </CardHeader>
          <CardContent>
            {data.evaluations.length ? (
              <RuleTrace evaluations={data.evaluations} />
            ) : (
              <p className="text-sm text-muted-foreground">Evaluated when the review finishes.</p>
            )}
          </CardContent>
        </Card>
        <SearchLog data={data} />
      </div>
    </div>
  );
}

function SearchLog({ data }: { data: LiteratureReview }) {
  const sources = [...new Set(data.searches.map((s) => s.source))];
  const queries = [...new Set(data.searches.map((s) => s.query))];
  return (
    <Card className="gap-4">
      <CardHeader>
        <CardTitle>Search log</CardTitle>
        <CardDescription>Every query sent to every database, with its result count.</CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <table className="w-full text-xs">
          <thead>
            <tr className="border-b text-left text-muted-foreground">
              <th className="py-1.5 pr-2 font-medium">Query</th>
              {sources.map((s) => (
                <th key={s} className="py-1.5 pr-2 text-right font-medium">
                  {sourceLabel(s)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {queries.map((q) => (
              <tr key={q} className="border-b last:border-0">
                <td className="py-1.5 pr-2">{q}</td>
                {sources.map((s) => {
                  const row = data.searches.find((x) => x.query === q && x.source === s);
                  return (
                    <td
                      key={s}
                      className="py-1.5 pr-2 text-right tabular"
                      title={row?.status === "error" ? (row.error ?? "error") : undefined}
                    >
                      {!row ? "–" : row.status === "ok" ? row.result_count : <span className="text-destructive">failed</span>}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  );
}

function EvidenceSearch({ projectId, disabled }: { projectId: string; disabled: boolean }) {
  const [query, setQuery] = useState("");
  const search = useEvidenceSearch(projectId);
  return (
    <Card className="gap-3">
      <CardHeader>
        <CardTitle>Search these papers</CardTitle>
        <CardDescription>Hybrid search over the passages of this project’s included papers only.</CardDescription>
      </CardHeader>
      <CardContent className="space-y-3">
        <form
          className="flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (query.trim().length < 3) return;
            search.mutate(query.trim(), { onError: (err) => toast.error(errorMessage(err)) });
          }}
        >
          <Input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="e.g. how was faithfulness measured?"
            aria-label="Search the project's papers"
            maxLength={500}
            disabled={disabled}
          />
          <Button type="submit" disabled={disabled || query.trim().length < 3 || search.isPending}>
            {search.isPending ? <Loader2 className="animate-spin" /> : <Search />} Search
          </Button>
        </form>
        {search.data && (
          <ol className="space-y-2">
            {search.data.length === 0 && <li className="text-sm text-muted-foreground">No matching passages.</li>}
            {search.data.map((p) => {
              const link = p.url;
              return (
                <li key={p.chunk_id} className="rounded-lg border p-3 text-sm">
                  <p className="mb-1 text-xs text-muted-foreground">
                    {p.paper_ref} · {p.section || "Body"}
                    {p.page ? ` · p. ${p.page}` : ""}
                    {link && (
                      <a href={link} target="_blank" rel="noopener noreferrer" className="ml-2 underline-offset-4 hover:underline">
                        source
                      </a>
                    )}
                  </p>
                  <p className="line-clamp-4 text-sm leading-relaxed">{p.content}</p>
                </li>
              );
            })}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}
