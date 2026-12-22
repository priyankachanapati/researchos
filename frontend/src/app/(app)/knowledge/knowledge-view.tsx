"use client";

import { useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import {
  AlertTriangle,
  ArrowUp,
  BookMarked,
  CheckCircle2,
  CircleSlash,
  Clock,
  ExternalLink,
  Library,
  Loader2,
  SearchCheck,
} from "lucide-react";
import { toast } from "sonner";
import { AnswerView } from "@/components/knowledge/answer-view";
import { ConfidenceMeter, PassageCard } from "@/components/knowledge/evidence";
import { PageHeader } from "@/components/research/page-header";
import { EmptyState, ErrorState, errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { Textarea } from "@/components/ui/textarea";
import type { KBAnswer, KBSource } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { EASE_OUT } from "@/lib/motion";
import { useKBAsk, useKBHistory, useKBHistoryItem, useKBStatus } from "@/lib/queries";
import { cn } from "@/lib/utils";

const EXAMPLES = [
  "How do I make PyTorch training runs reproducible?",
  "How do I avoid data leakage when scaling features before cross-validation?",
  "How do I pause a LangGraph graph for human approval?",
  "How do I create an HNSW index for cosine distance in pgvector?",
];

const STATUS_META: Record<KBAnswer["status"], { label: string; icon: typeof CheckCircle2; tone: string }> = {
  answered: { label: "Grounded answer", icon: CheckCircle2, tone: "text-success" },
  refused: { label: "Not enough evidence", icon: CircleSlash, tone: "text-warning" },
  retrieval_only: { label: "Evidence only", icon: SearchCheck, tone: "text-primary" },
  error: { label: "Answer unavailable", icon: AlertTriangle, tone: "text-destructive" },
};

export function KnowledgeView() {
  const status = useKBStatus();
  const history = useKBHistory();
  const ask = useKBAsk();
  const [query, setQuery] = useState("");
  const [selectedSources, setSelectedSources] = useState<string[]>([]);
  const [activeId, setActiveId] = useState<string | null>(null);
  const active = useKBHistoryItem(activeId);

  const submit = (q = query) => {
    const text = q.trim();
    if (text.length < 3) return;
    ask.mutate(
      { query: text, sources: selectedSources },
      {
        onSuccess: (answer) => setActiveId(answer.id),
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  };

  const frameworks = useMemo(() => {
    const groups = new Map<string, KBSource[]>();
    for (const s of status.data?.sources ?? []) groups.set(s.framework, [...(groups.get(s.framework) ?? []), s]);
    return [...groups.entries()];
  }, [status.data]);

  const toggleFramework = (slugs: string[]) =>
    setSelectedSources((cur) =>
      slugs.every((s) => cur.includes(s)) ? cur.filter((s) => !slugs.includes(s)) : [...new Set([...cur, ...slugs])],
    );

  const result = ask.isPending ? null : (active.data ?? null);

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <PageHeader
        eyebrow="Software AI/ML knowledge base"
        title="Ask the documentation"
        description="Answers grounded in official, version-pinned documentation, with every claim linked to the passage that supports it. When the evidence is too weak, it says so instead of guessing."
      />

      <Tabs defaultValue="ask">
        <TabsList>
          <TabsTrigger value="ask">Ask</TabsTrigger>
          <TabsTrigger value="sources">
            Sources{status.data && <span className="ml-1 text-muted-foreground tabular">{status.data.sources.length}</span>}
          </TabsTrigger>
        </TabsList>

        <TabsContent value="ask" className="mt-6">
          <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
            <div className="min-w-0 space-y-6">
              {status.data && !status.data.generation_enabled && (
                <div className="flex gap-2.5 rounded-xl border border-dashed bg-muted/40 p-3 text-sm text-muted-foreground">
                  <SearchCheck className="mt-0.5 size-4 shrink-0 text-primary" />
                  <p>
                    Answer generation is not configured on this server (no GROQ_API_KEY or GEMINI_API_KEY), so you will see the retrieved
                    evidence and its confidence, but no generated answer.
                  </p>
                </div>
              )}

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  submit();
                }}
                className="rounded-2xl border bg-card p-3 shadow-xs focus-within:border-primary/50 focus-within:ring-3 focus-within:ring-ring/20"
              >
                <Textarea
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault();
                      submit();
                    }
                  }}
                  maxLength={1000}
                  rows={2}
                  placeholder="Ask about PyTorch, scikit-learn, Hugging Face, LangGraph, FastAPI…"
                  aria-label="Question"
                  className="min-h-14 resize-none border-0 bg-transparent p-1 text-base shadow-none focus-visible:ring-0 dark:bg-transparent"
                />
                <div className="mt-2 flex flex-wrap items-center gap-1.5">
                  {status.isPending ? (
                    <Skeleton className="h-6 w-80" />
                  ) : (
                    frameworks.map(([fw, srcs]) => {
                      const slugs = srcs.map((s) => s.slug);
                      const on = slugs.every((s) => selectedSources.includes(s));
                      return (
                        <button
                          key={fw}
                          type="button"
                          aria-pressed={on}
                          onClick={() => toggleFramework(slugs)}
                          className={cn(
                            "rounded-full border px-2.5 py-0.5 text-xs transition-colors",
                            on ? "border-primary bg-accent text-accent-foreground" : "text-muted-foreground hover:text-foreground",
                          )}
                        >
                          {fw}
                        </button>
                      );
                    })
                  )}
                  <span className="ml-auto text-xs text-muted-foreground">
                    {selectedSources.length ? "Filtered" : "All sources"}
                  </span>
                  <Button type="submit" size="icon" aria-label="Ask" disabled={ask.isPending || query.trim().length < 3}>
                    {ask.isPending ? <Loader2 className="animate-spin" /> : <ArrowUp />}
                  </Button>
                </div>
              </form>

              <AnimatePresence mode="wait">
                {ask.isPending ? (
                  <motion.div key="pending" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }}>
                    <PendingState generation={status.data?.generation_enabled ?? false} />
                  </motion.div>
                ) : active.isError ? (
                  <ErrorState key="err" error={active.error} onRetry={() => void active.refetch()} />
                ) : activeId && active.isPending ? (
                  <Skeleton key="loading" className="h-64 rounded-xl" />
                ) : result ? (
                  <motion.div
                    key={result.id}
                    initial={{ opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ duration: 0.35, ease: EASE_OUT }}
                  >
                    <ResultView result={result} />
                  </motion.div>
                ) : (
                  <motion.div key="empty" initial={{ opacity: 0 }} animate={{ opacity: 1 }}>
                    <EmptyState
                      icon={<BookMarked />}
                      title="Ask a technical question"
                      description="Try one of these, or ask your own:"
                      action={
                        <div className="flex max-w-xl flex-wrap justify-center gap-2">
                          {EXAMPLES.map((ex) => (
                            <Button
                              key={ex}
                              variant="outline"
                              size="sm"
                              className="h-auto py-1.5 text-left whitespace-normal"
                              onClick={() => {
                                setQuery(ex);
                                submit(ex);
                              }}
                            >
                              {ex}
                            </Button>
                          ))}
                        </div>
                      }
                    />
                  </motion.div>
                )}
              </AnimatePresence>
            </div>

            <aside className="space-y-4">
              <Card className="gap-3 py-5">
                <CardHeader className="px-5">
                  <CardTitle className="flex items-center gap-2 text-sm">
                    <Clock className="size-4 text-muted-foreground" /> Your questions
                  </CardTitle>
                </CardHeader>
                <CardContent className="px-3">
                  {history.isError ? (
                    <ErrorState error={history.error} onRetry={() => void history.refetch()} />
                  ) : history.isPending ? (
                    <Skeleton className="mx-2 h-24" />
                  ) : history.data.length === 0 ? (
                    <p className="px-2 text-sm text-muted-foreground">No questions yet.</p>
                  ) : (
                    <ul className="max-h-[28rem] space-y-0.5 overflow-y-auto">
                      {history.data.map((h) => {
                        const meta = STATUS_META[h.status];
                        return (
                          <li key={h.id}>
                            <button
                              type="button"
                              onClick={() => setActiveId(h.id)}
                              className={cn(
                                "w-full rounded-lg px-2 py-2 text-left transition-colors hover:bg-muted/60",
                                activeId === h.id && "bg-muted",
                              )}
                            >
                              <span className="line-clamp-2 text-sm">{h.query}</span>
                              <span className="mt-1 flex items-center gap-1.5 text-xs text-muted-foreground">
                                <meta.icon className={cn("size-3", meta.tone)} />
                                {meta.label}
                                {h.confidence_score !== null && <span className="tabular">· {h.confidence_score.toFixed(2)}</span>}
                                <span className="ml-auto">{relativeTime(h.created_at)}</span>
                              </span>
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </CardContent>
              </Card>
              {status.data && (
                <p className="px-1 text-xs leading-relaxed text-muted-foreground">
                  {status.data.total_chunks.toLocaleString()} passages from {status.data.sources.length} official
                  documentation sources.{" "}
                  {status.data.generation_enabled ? `Answers by ${status.data.answer_model}.` : "Retrieval-only mode."}
                </p>
              )}
            </aside>
          </div>
        </TabsContent>

        <TabsContent value="sources" className="mt-6">
          <SourcesTable sources={status.data?.sources} loading={status.isPending} error={status.error} />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function PendingState({ generation }: { generation: boolean }) {
  const steps = ["Embedding the question", "Hybrid search (semantic + keyword)", "Reranking candidates"];
  if (generation) steps.push("Generating a cited answer");
  return (
    <Card className="py-6">
      <CardContent className="space-y-3 px-6" aria-live="polite">
        {steps.map((s, i) => (
          <motion.p
            key={s}
            initial={{ opacity: 0, x: -6 }}
            animate={{ opacity: 1, x: 0 }}
            transition={{ delay: i * 0.6 }}
            className="flex items-center gap-2 text-sm text-muted-foreground"
          >
            <Loader2 className="size-3.5 animate-spin text-primary" /> {s}…
          </motion.p>
        ))}
      </CardContent>
    </Card>
  );
}

function ResultView({ result }: { result: KBAnswer }) {
  const [highlight, setHighlight] = useState<number | null>(null);
  const refs = useRef(new Map<number, HTMLElement>());
  const meta = STATUS_META[result.status];
  const cited = new Set(result.answer?.segments.flatMap((s) => s.citations.map((c) => c.passage_rank)) ?? []);

  const selectPassage = (rank: number) => {
    setHighlight(rank);
    refs.current.get(rank)?.scrollIntoView({ behavior: "smooth", block: "center" });
    setTimeout(() => setHighlight((h) => (h === rank ? null : h)), 2200);
  };

  return (
    <div className="space-y-6">
      <Card className="gap-4">
        <CardHeader>
          <CardDescription className={cn("flex items-center gap-1.5 font-medium", meta.tone)}>
            <meta.icon className="size-4" /> {meta.label}
          </CardDescription>
          <CardTitle className="text-lg leading-snug">{result.query}</CardTitle>
        </CardHeader>
        <CardContent className="grid gap-6 md:grid-cols-[minmax(0,1fr)_240px]">
          <div className="min-w-0">
            {result.status === "answered" && result.answer ? (
              <AnswerView answer={result.answer} onSelectPassage={selectPassage} />
            ) : result.status === "retrieval_only" ? (
              <p className="text-sm text-muted-foreground">
                No answer was generated. The passages below are the most relevant documentation found, ranked by the
                cross-encoder.
              </p>
            ) : (
              <div className="rounded-lg border border-warning/30 bg-warning/5 p-3 text-sm">
                <p className="font-medium">{result.status === "error" ? "The answer could not be generated." : "I can’t answer this reliably."}</p>
                <p className="mt-1 text-muted-foreground">{result.refusal_reason}</p>
              </div>
            )}
            <p className="mt-4 text-xs text-muted-foreground">
              {absoluteTime(result.created_at)}
              {result.model && ` · ${result.model}`}
              {result.latency_ms !== null && ` · ${(result.latency_ms / 1000).toFixed(1)} s`}
              {typeof result.usage?.input_tokens === "number" &&
                ` · ${result.usage.input_tokens as number} in / ${result.usage.output_tokens as number} out tokens`}
            </p>
          </div>
          <div className="border-t pt-4 md:border-t-0 md:border-l md:pt-0 md:pl-6">
            <ConfidenceMeter confidence={result.confidence} />
          </div>
        </CardContent>
      </Card>

      <section aria-labelledby="evidence-heading" className="space-y-3">
        <h2 id="evidence-heading" className="flex items-center gap-2 text-sm font-medium">
          <Library className="size-4 text-muted-foreground" />
          {result.status === "refused" ? "Closest passages found" : "Evidence"}
          <span className="font-normal text-muted-foreground">({result.passages.length})</span>
        </h2>
        {result.passages.length === 0 ? (
          <p className="text-sm text-muted-foreground">No passages matched.</p>
        ) : (
          result.passages.map((p) => (
            <PassageCard
              key={p.chunk_id}
              passage={p}
              cited={cited.has(p.rank)}
              highlighted={highlight === p.rank}
              ref={(el) => {
                if (el) refs.current.set(p.rank, el);
              }}
            />
          ))
        )}
      </section>
    </div>
  );
}

function SourcesTable({ sources, loading, error }: { sources?: KBSource[]; loading: boolean; error: unknown }) {
  if (error) return <ErrorState error={error} />;
  if (loading || !sources) return <Skeleton className="h-80 rounded-xl" />;
  if (sources.length === 0)
    return (
      <EmptyState
        icon={<Library />}
        title="The knowledge base is empty"
        description="An administrator ingests sources with: uv run python -m app.rag.cli ingest"
      />
    );
  return (
    <div className="overflow-x-auto rounded-xl border bg-card">
      <table className="w-full text-sm">
        <thead className="border-b text-left text-xs text-muted-foreground">
          <tr>
            <th className="px-4 py-2.5 font-medium">Source</th>
            <th className="px-4 py-2.5 font-medium">Version</th>
            <th className="px-4 py-2.5 text-right font-medium">Documents</th>
            <th className="px-4 py-2.5 text-right font-medium">Passages</th>
            <th className="px-4 py-2.5 font-medium">Licence</th>
            <th className="px-4 py-2.5 font-medium">Ingested</th>
          </tr>
        </thead>
        <tbody className="divide-y">
          {sources.map((s) => (
            <tr key={s.slug}>
              <td className="px-4 py-2.5">
                <a href={s.homepage_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 font-medium hover:underline">
                  {s.name} <ExternalLink className="size-3 text-muted-foreground" />
                </a>
                <div className="text-xs text-muted-foreground">{s.framework}</div>
              </td>
              <td className="px-4 py-2.5 font-mono text-xs">
                {s.version_label}
                {s.commit_sha && <div className="text-muted-foreground">{s.commit_sha.slice(0, 7)}</div>}
              </td>
              <td className="px-4 py-2.5 text-right tabular">{s.document_count}</td>
              <td className="px-4 py-2.5 text-right tabular">{s.chunk_count.toLocaleString()}</td>
              <td className="px-4 py-2.5 text-xs">{s.license}</td>
              <td className="px-4 py-2.5 text-xs text-muted-foreground">
                {s.last_ingested_at ? relativeTime(s.last_ingested_at) : "never"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
