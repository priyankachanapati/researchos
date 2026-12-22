import type { ReactNode } from "react";
import type { PlanContent, ResearchStage } from "@/lib/api";
import { STAGES } from "@/lib/research";

export function stageName(id: ResearchStage): string {
  return STAGES.find((s) => s.id === id)?.name ?? id;
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2.5">
      <h3 className="font-mono text-[0.7rem] font-medium tracking-[0.14em] text-muted-foreground uppercase">{title}</h3>
      {children}
    </section>
  );
}

function Bullets({ items }: { items: string[] }) {
  if (items.length === 0) return <p className="text-sm text-muted-foreground">None listed.</p>;
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed marker:text-muted-foreground">
      {items.map((x, i) => (
        <li key={i}>{x}</li>
      ))}
    </ul>
  );
}

function Tag({ children }: { children: ReactNode }) {
  return <span className="rounded border bg-muted/50 px-1.5 py-px font-mono text-[0.68rem] text-muted-foreground">{children}</span>;
}

/** Read-only rendering of a structured research plan, exactly as stored. */
export function PlanDocument({ content }: { content: PlanContent }) {
  return (
    <article className="space-y-7">
      <header className="space-y-2">
        <h2 className="text-xl font-semibold tracking-tight text-balance">{content.title}</h2>
        <p className="text-sm text-muted-foreground italic">“{content.research_question}”</p>
        <p className="text-sm leading-relaxed">{content.summary}</p>
      </header>

      <Section title="Objectives">
        <ol className="space-y-3">
          {content.objectives.map((o) => (
            <li key={o.id} className="rounded-lg border p-3">
              <div className="flex items-start gap-2">
                <Tag>{o.id}</Tag>
                <p className="text-sm font-medium">{o.statement}</p>
              </div>
              {o.success_criteria.length > 0 && (
                <div className="mt-2 pl-1">
                  <p className="mb-1 text-xs text-muted-foreground">Success criteria</p>
                  <Bullets items={o.success_criteria} />
                </div>
              )}
            </li>
          ))}
        </ol>
      </Section>

      <Section title="Sub-questions">
        <ul className="space-y-2">
          {content.sub_questions.map((q) => (
            <li key={q.id} className="flex flex-wrap items-baseline gap-2 text-sm">
              <Tag>{q.id}</Tag>
              <span className="flex-1">{q.question}</span>
              <span className="text-xs text-muted-foreground">→ {q.objective_ids.join(", ")}</span>
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Stages">
        <ol className="space-y-3">
          {content.stages.map((s, i) => (
            <li key={`${s.stage}-${i}`} className="rounded-lg border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-sm font-medium">{stageName(s.stage)}</span>
                <span className="ml-auto flex gap-1">
                  {s.objective_ids.map((id) => (
                    <Tag key={id}>{id}</Tag>
                  ))}
                </span>
              </div>
              <p className="mt-1 text-sm text-muted-foreground">{s.goal}</p>
              <div className="mt-2 grid gap-3 sm:grid-cols-2">
                <div>
                  <p className="mb-1 text-xs text-muted-foreground">Tasks</p>
                  <Bullets items={s.tasks} />
                </div>
                <div>
                  <p className="mb-1 text-xs text-muted-foreground">Outputs</p>
                  <Bullets items={s.outputs} />
                </div>
              </div>
            </li>
          ))}
        </ol>
      </Section>

      <div className="grid gap-7 md:grid-cols-2">
        <Section title="In scope">
          <Bullets items={content.scope.in_scope} />
        </Section>
        <Section title="Out of scope">
          <Bullets items={content.scope.out_of_scope} />
        </Section>
      </div>

      <Section title="Literature search queries">
        <ul className="flex flex-wrap gap-1.5">
          {content.search_queries.map((q, i) => (
            <li key={i} className="rounded-md border bg-muted/40 px-2 py-1 font-mono text-xs">
              {q}
            </li>
          ))}
        </ul>
      </Section>

      <Section title="Resources">
        {content.resources.length === 0 ? (
          <p className="text-sm text-muted-foreground">None listed.</p>
        ) : (
          <ul className="space-y-1.5 text-sm">
            {content.resources.map((r, i) => (
              <li key={i} className="flex flex-wrap items-baseline gap-2">
                <Tag>{r.type.replace("_", " ")}</Tag>
                <span className="font-medium">{r.name}</span>
                <span className="text-muted-foreground">— {r.purpose}</span>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Expected outcomes">
        <Bullets items={content.expected_outcomes} />
      </Section>

      <Section title="Risks and mitigations">
        {content.risks.length === 0 ? (
          <p className="text-sm text-muted-foreground">None listed.</p>
        ) : (
          <ul className="space-y-2 text-sm">
            {content.risks.map((r, i) => (
              <li key={i} className="rounded-lg border p-3">
                <p className="font-medium">{r.risk}</p>
                <p className="mt-0.5 text-muted-foreground">Mitigation: {r.mitigation}</p>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Assumptions">
        <Bullets items={content.assumptions} />
      </Section>
    </article>
  );
}
