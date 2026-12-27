import Link from "next/link";
import { Suspense } from "react";
import { Show } from "@clerk/nextjs";
import { Wordmark } from "@/components/brand/logo";
import { RunRecord } from "@/components/marketing/run-record";
import { ThemeToggle } from "@/components/shell/theme-toggle";
import { Button } from "@/components/ui/button";
import { STAGES } from "@/lib/research";

/** What the researcher decides at each of the five checkpoints (the stages with a gate). */
const DECISIONS: Record<string, string> = {
  planning: "Read the objectives, sub-questions and rule checks. Approve the plan, ask for changes, or reject it.",
  gaps: "Pick the gap the experiment will test, or ask the agent for different ones.",
  experiment_design: "Check hypotheses, datasets, baselines and metrics before a single line of code exists.",
  coding: "Read the generated code and its smoke run before the full experiment is allowed to run.",
  report: "Approve the report or send it back with notes, then export it as PDF or DOCX.",
};

const PRINCIPLES = [
  {
    term: "Every claim has a source",
    body: "Claims link to the passages they came from, with a confidence score. When the evidence is too thin, the system refuses instead of guessing.",
  },
  {
    term: "Rules check the models",
    body: "Language models draft; readable rules verify. Each pass and fail is stored, so you can see exactly why a plan or report was blocked.",
  },
  {
    term: "Numbers come from data",
    body: "Statistics are computed by code from the experiment's output. A report sentence quoting a number that is not in the data is rejected.",
  },
  {
    term: "A controller watches the run",
    body: "It looks for source bias, weak evidence and drift from the question, proposes plan changes, and can roll back to the last approved stage.",
  },
  {
    term: "Cost is measured, not hidden",
    body: "Tokens, time and sandbox compute are recorded per stage. Energy is estimated with a stated method and always marked as an estimate.",
  },
];

export default function Home() {
  return (
    <div className="flex flex-1 flex-col overflow-x-clip">
      <header className="sticky top-0 z-40 border-b bg-background/40 backdrop-blur-xl">
        <nav className="mx-auto flex h-16 max-w-6xl items-center gap-8 px-6">
          <Link href="/" aria-label="ResearchOS home">
            <Wordmark />
          </Link>
          <div className="hidden items-center gap-6 text-sm text-muted-foreground md:flex">
            <a href="#checkpoints" className="hover:text-foreground">
              Checkpoints
            </a>
            <a href="#trust" className="hover:text-foreground">
              Why trust it
            </a>
            <a href="#knowledge" className="hover:text-foreground">
              Knowledge
            </a>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <Suspense fallback={<div className="h-8 w-36 animate-pulse rounded-md bg-muted" aria-hidden />}>
              <NavAuth />
            </Suspense>
          </div>
        </nav>
      </header>

      <main>
        {/* Hero: the claim on the left, the evidence (a real run record) on the right */}
        <section className="mx-auto flex max-w-6xl flex-col items-center px-6 pt-16 pb-24 text-center md:pt-24">
          <div className="max-w-3xl">
            <h1 className="font-display text-[3rem] text-balance sm:text-6xl lg:text-[4.6rem]">
              Eight agents do the research. You sign off every step.
            </h1>
            <p className="mx-auto mt-6 max-w-xl text-lg leading-relaxed text-pretty text-muted-foreground">
              ResearchOS takes a question through literature review, gap finding, sandboxed experiments and a cited
              report. Every claim points to its source, and nothing passes a checkpoint without your approval.
            </p>
            <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
              <Suspense fallback={<div className="h-10 w-52 animate-pulse rounded-md bg-muted" aria-hidden />}>
                <HeroAuth />
              </Suspense>
              <Button asChild size="lg" variant="ghost">
                <a href="#checkpoints">See the checkpoints</a>
              </Button>
            </div>
          </div>
          <RunRecord className="mt-24 w-full max-w-xl text-left" />
        </section>

        {/* Checkpoints */}
        <section id="checkpoints" className="scroll-mt-16">
          <div className="mx-auto grid max-w-6xl gap-12 px-6 py-24 lg:grid-cols-[minmax(0,22rem)_1fr] lg:gap-20">
            <div className="lg:sticky lg:top-28 lg:self-start">
              <h2 className="font-display text-5xl text-balance">Five decisions stay with you.</h2>
              <p className="mt-5 leading-relaxed text-muted-foreground">
                The agents work in sequence and stop at each checkpoint. A stopped run waits, without a deadline, until
                you approve, ask for changes, or reject.
              </p>
            </div>
            <ol className="reveal glass space-y-3 rounded-[22px] p-4 sm:p-5">
              {STAGES.filter((s) => s.gate).map((s) => (
                <li key={s.id} className="tile grid grid-cols-[1.25rem_1fr] gap-x-4 rounded-2xl px-5 py-5">
                  <span aria-hidden className="mt-2 size-3 rotate-45 rounded-[2px] bg-stamp" />
                  <div>
                    <h3 className="text-lg font-semibold">{s.gate}</h3>
                    <p className="mt-1.5 max-w-prose leading-relaxed text-muted-foreground">{DECISIONS[s.id]}</p>
                    <p className="mt-3 text-sm text-muted-foreground">
                      After the <span className="text-foreground">{s.agent}</span>
                    </p>
                  </div>
                </li>
              ))}
            </ol>
          </div>
        </section>

        {/* Trust */}
        <section id="trust" className="scroll-mt-16">
          <div className="mx-auto max-w-6xl px-6 py-24">
            <h2 className="max-w-2xl font-display text-5xl text-balance">Built so you can check its work.</h2>
            <dl className="reveal glass mt-12 divide-y rounded-[22px] px-6 sm:px-8">
              {PRINCIPLES.map((p) => (
                <div key={p.term} className="grid gap-2 py-6 md:grid-cols-[minmax(0,18rem)_1fr] md:gap-12">
                  <dt className="text-lg font-semibold">{p.term}</dt>
                  <dd className="max-w-prose leading-relaxed text-muted-foreground">{p.body}</dd>
                </div>
              ))}
            </dl>
          </div>
        </section>

        {/* Knowledge */}
        <section id="knowledge" className="scroll-mt-16">
          <div className="mx-auto max-w-6xl px-6 py-24">
            <h2 className="max-w-2xl font-display text-5xl text-balance">Two sources of truth, never mixed.</h2>
            <p className="mt-5 max-w-2xl leading-relaxed text-muted-foreground">
              Research claims are grounded in papers. Experiment code is grounded in official framework documentation.
              The two collections are kept apart, so a citation always means what it says.
            </p>
            <div className="mt-12 grid gap-6 md:grid-cols-2">
              {[
                {
                  title: "Papers for your project",
                  body: "Searched in arXiv, Semantic Scholar and OpenAlex for each project, then verified against Crossref, DataCite or arXiv. Each stated limitation is backed by a verbatim quote.",
                  used: "Used for the literature review, synthesis, gaps and report",
                },
                {
                  title: "AI and ML documentation",
                  body: "Ten official sources, including Python, PyTorch, TensorFlow, scikit-learn, Hugging Face, LangChain, LangGraph and FastAPI, pinned to versions. You can ask it questions directly.",
                  used: "Used for experiment design and code",
                },
              ].map((k) => (
                <div key={k.title} className="reveal glass rounded-[22px] p-7 transition-shadow duration-300 hover:glow-ring">
                  <h3 className="text-lg font-semibold">{k.title}</h3>
                  <p className="mt-2 leading-relaxed text-muted-foreground">{k.body}</p>
                  <p className="mt-5 border-l-[3px] border-primary pl-3 text-sm">{k.used}</p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Close */}
        <section className="px-6 pb-24">
          <div className="reveal glass relative mx-auto flex max-w-6xl flex-col items-start gap-7 overflow-hidden rounded-[22px] px-8 py-14 md:flex-row md:items-end md:justify-between md:px-12">
            <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-32 bg-gradient-to-b from-[rgb(var(--glow)/22%)] to-transparent" />
            <h2 className="relative max-w-xl font-display text-5xl text-balance">Bring a question. Keep control of the answer.</h2>
            <Suspense fallback={<div className="h-10 w-52 animate-pulse rounded-md bg-muted" aria-hidden />}>
              <HeroAuth />
            </Suspense>
          </div>
        </section>
      </main>

      <footer className="border-t bg-background/40 backdrop-blur-xl">
        <div className="mx-auto flex max-w-6xl flex-col gap-4 px-6 py-8 text-sm text-muted-foreground md:flex-row md:items-start md:justify-between">
          <Wordmark className="text-foreground" />
          <div className="md:text-right">
            <p>Agentic AI-Based System for Automated Scientific Research</p>
            <p>Major Project, Batch 12A, Dept. of CSIT, MVGR College of Engineering (A)</p>
          </div>
        </div>
      </footer>
    </div>
  );
}

// These read the request's auth state, so they stream in behind Suspense boundaries.
function NavAuth() {
  return (
    <>
      <Show when="signed-out">
        <Button asChild variant="ghost" size="sm">
          <Link href="/sign-in">Sign in</Link>
        </Button>
        <Button asChild size="sm">
          <Link href="/sign-up">Get started</Link>
        </Button>
      </Show>
      <Show when="signed-in">
        <Button asChild size="sm">
          <Link href="/dashboard">Dashboard</Link>
        </Button>
      </Show>
    </>
  );
}

function HeroAuth() {
  return (
    <>
      <Show when="signed-out">
        <Button asChild size="lg">
          <Link href="/sign-up">Start a research project</Link>
        </Button>
      </Show>
      <Show when="signed-in">
        <Button asChild size="lg">
          <Link href="/dashboard">Open your dashboard</Link>
        </Button>
      </Show>
    </>
  );
}
