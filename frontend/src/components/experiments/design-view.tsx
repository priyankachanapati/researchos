import type { ReactNode } from "react";
import type { ExperimentDesign } from "@/lib/api";

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-2">
      <h3 className="font-mono text-[0.7rem] font-medium tracking-[0.14em] text-muted-foreground uppercase">{title}</h3>
      {children}
    </section>
  );
}

export function DesignView({ design }: { design: ExperimentDesign }) {
  return (
    <article className="space-y-6">
      <header className="space-y-1.5">
        <h2 className="text-lg font-semibold text-balance">{design.title}</h2>
        <p className="text-sm leading-relaxed">{design.objective}</p>
      </header>
      <Section title="Hypotheses">
        <ul className="space-y-2">
          {design.hypotheses.map((h) => (
            <li key={h.id} className="rounded-lg border p-3 text-sm">
              <p className="font-medium">
                {h.id}: {h.h1}
              </p>
              <p className="text-muted-foreground">H0: {h.h0}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {h.independent_variable} → {h.dependent_variable}
              </p>
            </li>
          ))}
        </ul>
      </Section>
      <div className="grid gap-6 md:grid-cols-2">
        <Section title="Conditions">
          <ul className="space-y-1.5 text-sm">
            <li>
              <code className="font-mono text-xs">{design.control.name}</code> <span className="text-muted-foreground">(control)</span>
              <p className="text-xs text-muted-foreground">{design.control.description}</p>
            </li>
            {design.treatments.map((t) => (
              <li key={t.name}>
                <code className="font-mono text-xs">{t.name}</code>
                <p className="text-xs text-muted-foreground">{t.description}</p>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">Baselines: {design.baselines.join(", ")}</p>
        </Section>
        <Section title="Metrics">
          <ul className="space-y-1.5 text-sm">
            {design.metrics.map((m) => (
              <li key={m.name}>
                <code className="font-mono text-xs">{m.name}</code> {m.higher_is_better ? "↑" : "↓"}
                <p className="text-xs text-muted-foreground">{m.definition}</p>
              </li>
            ))}
          </ul>
        </Section>
      </div>
      <div className="grid gap-6 md:grid-cols-2">
        <Section title="Variables">
          <ul className="space-y-1 text-sm">
            {design.independent_variables.map((v) => (
              <li key={v.name}>
                <span className="font-medium">{v.name}</span>: {v.levels.join(", ")}
              </li>
            ))}
            {design.dependent_variables.map((v) => (
              <li key={v.name} className="text-muted-foreground">
                {v.name} measured by <code className="font-mono text-xs">{v.metric}</code>
              </li>
            ))}
          </ul>
        </Section>
        <Section title="Data and budget">
          <ul className="space-y-1 text-sm">
            {design.datasets.map((d) => (
              <li key={d.dataset_id}>
                <code className="font-mono text-xs">{d.dataset_id}</code>
                <p className="text-xs text-muted-foreground">{d.usage}</p>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted-foreground">
            ≤ {design.budget.max_minutes} min · seeds {design.budget.seeds.join(", ")} · {design.statistical_test}
          </p>
        </Section>
      </div>
      <Section title="Method">
        <ol className="list-decimal space-y-1 pl-5 text-sm">
          {design.methodology.map((m, i) => (
            <li key={i}>{m}</li>
          ))}
        </ol>
      </Section>
      <Section title="Threats to validity">
        <ul className="list-disc space-y-1 pl-5 text-sm">
          {design.threats_to_validity.map((t, i) => (
            <li key={i}>{t}</li>
          ))}
        </ul>
      </Section>
      <div className="rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm">
        <p className="mb-1 text-xs font-medium">What this experiment cannot measure about the gap</p>
        <p className="text-muted-foreground">{design.limitations_vs_gap}</p>
      </div>
    </article>
  );
}
