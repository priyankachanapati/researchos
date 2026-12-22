"use client";

import { Fragment, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2 } from "lucide-react";
import { HoverCard, HoverCardContent, HoverCardTrigger } from "@/components/ui/hover-card";
import type { KBAnswer, KBCitation } from "@/lib/api";
import { cn } from "@/lib/utils";
import { InlineText, MiniMarkdown } from "./mini-markdown";

/**
 * Renders a grounded answer. The answer model returns text segments, each with zero or more
 * citations. We join the segments into one Markdown string, placing a sentinel after each
 * cited segment, and render citation chips at those sentinels. Uncited prose segments get a
 * dashed underline so unsupported text is visible.
 */
const SENTINEL = /\u0000(\d+)\u0000/;
const UNCITED_OPEN = "\u0001";
const UNCITED_CLOSE = "\u0002";

export function AnswerView({
  answer,
  onSelectPassage,
}: {
  answer: NonNullable<KBAnswer["answer"]>;
  onSelectPassage: (rank: number) => void;
}) {
  const segments = answer.segments;
  let source = "";
  segments.forEach((seg, i) => {
    const substantive = seg.text.trim().length > 0 && !/^[\s`#*\-.,:;()]+$/.test(seg.text);
    if (seg.citations.length) source += seg.text + `\u0000${i}\u0000`;
    else if (substantive && !seg.text.includes("```")) source += UNCITED_OPEN + seg.text + UNCITED_CLOSE;
    else source += seg.text;
  });

  const chipsFor = (i: number) => (
    <CitationChips citations={segments[i]?.citations ?? []} onSelect={onSelectPassage} />
  );

  const renderInline = (text: string): ReactNode => {
    const out: ReactNode[] = [];
    let rest = text;
    let key = 0;
    while (rest.length) {
      const m = rest.match(SENTINEL);
      const u = rest.indexOf(UNCITED_OPEN);
      const nextSentinel = m?.index ?? Infinity;
      const nextUncited = u >= 0 ? u : Infinity;
      if (nextSentinel === Infinity && nextUncited === Infinity) {
        out.push(<InlineText key={key++} text={rest.replace(/[\u0001\u0002]/g, "")} />);
        break;
      }
      if (nextSentinel < nextUncited) {
        out.push(<InlineText key={key++} text={rest.slice(0, nextSentinel).replace(/[\u0001\u0002]/g, "")} />);
        out.push(<Fragment key={key++}>{chipsFor(Number(m![1]))}</Fragment>);
        rest = rest.slice(nextSentinel + m![0].length);
      } else {
        out.push(<InlineText key={key++} text={rest.slice(0, nextUncited).replace(/\u0002/g, "")} />);
        const end = rest.indexOf(UNCITED_CLOSE, nextUncited);
        const inner = rest.slice(nextUncited + 1, end < 0 ? undefined : end);
        out.push(
          <span
            key={key++}
            title="Not supported by a citation"
            className="decoration-warning/70 underline decoration-dashed underline-offset-4"
          >
            <InlineText text={inner} />
          </span>,
        );
        rest = end < 0 ? "" : rest.slice(end + 1);
      }
    }
    return out;
  };

  const afterCode = (code: string) => {
    const ids = [...code.matchAll(/\u0000(\d+)\u0000/g)].map((m) => Number(m[1]));
    return ids.length ? <div className="mt-1">{ids.map((i) => <Fragment key={i}>{chipsFor(i)}</Fragment>)}</div> : null;
  };

  return (
    <MiniMarkdown
      source={source}
      renderInline={renderInline}
      renderAfterCode={afterCode}
      className="text-[0.95rem]"
    />
  );
}

function CitationChips({ citations, onSelect }: { citations: KBCitation[]; onSelect: (rank: number) => void }) {
  // One chip per cited passage; a chip is verified only if all its quotes were verified.
  const byRank = new Map<number, KBCitation[]>();
  for (const c of citations) byRank.set(c.passage_rank, [...(byRank.get(c.passage_rank) ?? []), c]);
  return (
    <>
      {[...byRank.entries()].map(([rank, cites]) => {
        const verified = cites.every((c) => c.verified);
        return (
          <HoverCard key={rank} openDelay={120} closeDelay={80}>
            <HoverCardTrigger asChild>
              <button
                type="button"
                onClick={() => onSelect(rank)}
                aria-label={`Citation ${rank}${verified ? "" : " (could not be verified)"}`}
                className={cn(
                  "mx-0.5 inline-flex h-[1.15rem] -translate-y-px items-center gap-0.5 rounded-md border px-1 align-middle font-mono text-[0.68rem] font-medium transition-colors",
                  verified
                    ? "border-primary/25 bg-accent text-accent-foreground hover:border-primary/60"
                    : "border-warning/40 bg-warning/10 text-foreground hover:border-warning",
                )}
              >
                {rank}
                {!verified && <AlertTriangle className="size-2.5" />}
              </button>
            </HoverCardTrigger>
            <HoverCardContent className="w-96 space-y-2 text-xs" side="top">
              <p className="flex items-center gap-1.5 font-medium">
                {verified ? (
                  <CheckCircle2 className="size-3.5 text-success" />
                ) : (
                  <AlertTriangle className="size-3.5 text-warning" />
                )}
                Passage {rank} · {verified ? "quote verified in source" : "quote not found in passage"}
              </p>
              {cites.map((c, i) => (
                <blockquote key={i} className="border-l-2 border-primary/40 pl-2 text-muted-foreground">
                  “{c.cited_text.trim().slice(0, 400)}”
                </blockquote>
              ))}
            </HoverCardContent>
          </HoverCard>
        );
      })}
    </>
  );
}
