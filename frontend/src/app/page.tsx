import Link from "next/link";
import { Suspense } from "react";
import { Show } from "@clerk/nextjs";
import {
  ArrowRight,
  BookMarked,
  Brain,
  Code2,
  Diamond,
  Gauge,
  Library,
  ListChecks,
  ShieldCheck,
  Waypoints,
} from "lucide-react";
import { Wordmark } from "@/components/brand/logo";
import { HeroPipeline } from "@/components/marketing/hero-pipeline";
import { Reveal } from "@/components/marketing/reveal";
import { ThemeToggle } from "@/components/shell/theme-toggle";
import { Button } from "@/components/ui/button";
import { STAGES } from "@/lib/research";

const PRINCIPLES = [
  {
    icon: BookMarked,
    title: "Evidence-grounded retrieval",
    body: "Every claim is tied to retrieved passages with citations and a documented confidence score. When the evidence is too weak, the system says so instead of guessing.",
    className: "md:col-span-2",
  },
  {
    icon: ListChecks,
    title: "Neuro-symbolic validation",
    body: "Neural models extract and reason. Readable rules then check the results. Every pass and fail is stored as an inspectable reasoning trace.",
  },
  {
    icon: ShieldCheck,
    title: "Human-in-the-loop",
    body: "You approve the plan, the chosen gap, the experiment design, the code and the final report. You can approve, reject or request a revision with feedback.",
  },
  {
    icon: Waypoints,
    title: "Adaptive research controller",
    body: "Watches every stage for failures, inconsistencies and source bias. It proposes plan changes and rolls back to the last approved state, but only with your approval.",
  },
  {
    icon: Gauge,
    title: "Energy-aware execution",
    body: "Tokens, time and compute are measured per stage. Energy and carbon are estimated with a stated method, and always labelled as estimates.",
  },
];

export default function Home() {
  return (
    <div className="relative flex flex-1 flex-col overflow-x-clip">
      <header className="sticky top-0 z-40 border-b border-transparent bg-background/70 backdrop-blur-md">
        <nav className="mx-auto flex h-16 max-w-6xl items-center gap-6 px-6">
          <Link href="/" aria-label="ResearchOS home">
            <Wordmark />
          </Link>
          <div className="hidden items-center gap-5 text-sm text-muted-foreground md:flex">
            <a href="#pipeline" className="hover:text-foreground">
              How it works
            </a>
            <a href="#principles" className="hover:text-foreground">
              Principles
            </a>
            <a href="#knowledge" className="hover:text-foreground">
              Knowledge
            </a>
          </div>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <Suspense fallback={<div className="h-8 w-36 animate-pulse rounded-lg bg-muted" aria-hidden />}>
              <NavAuth />
            </Suspense>
          </div>
        </nav>
      </header>

      <main>
        {/* Hero */}
        <section className="relative">
          <div
            aria-hidden
            className="bg-grid absolute inset-0 [mask-image:radial-gradient(ellipse_70%_60%_at_50%_0%,black,transparent)]"
          />
          <div
            aria-hidden
            className="absolute top-[-12rem] left-1/2 h-[34rem] w-[60rem] -translate-x-1/2 rounded-full bg-primary/12 blur-[120px]"
          />
          <div className="relative mx-auto max-w-6xl px-6 pt-20 pb-16 md:pt-28">
            <Reveal className="mx-auto max-w-3xl text-center">
              <span className="inline-flex items-center gap-2 rounded-full border bg-card/70 px-3 py-1 text-xs text-muted-foreground shadow-xs">
                <span className="size-1.5 rounded-full bg-primary" /> Agentic AI for automated scientific research
              </span>
              <h1 className="mt-6 font-serif text-5xl leading-[1.04] tracking-tight text-balance md:text-7xl">
                From research question to <em className="text-primary">reproducible</em> report.
              </h1>
              <p className="mx-auto mt-6 max-w-2xl text-lg leading-relaxed text-pretty text-muted-foreground">
                Eight specialised AI agents plan, review literature, find evidence-backed gaps, design and run
                experiments, and write the report. Every step is traceable, explainable and approved by you.
              </p>
              <div className="mt-9 flex flex-wrap items-center justify-center gap-3">
                <Suspense fallback={<div className="h-9 w-52 animate-pulse rounded-lg bg-muted" aria-hidden />}>
                  <HeroAuth />
                </Suspense>
                <Button asChild size="lg" variant="ghost">
                  <a href="#pipeline">See how it works</a>
                </Button>
              </div>
            </Reveal>
            <Reveal delay={0.15} className="mx-auto mt-16 max-w-5xl">
              <HeroPipeline />
            </Reveal>
          </div>
        </section>

        {/* Pipeline */}
        <section id="pipeline" className="scroll-mt-20 border-t bg-sidebar/50">
          <div className="mx-auto max-w-6xl px-6 py-24">
            <Reveal className="max-w-2xl">
              <p className="font-mono text-xs tracking-[0.16em] text-primary uppercase">How it works</p>
              <h2 className="mt-3 font-serif text-4xl tracking-tight text-balance">
                One pipeline, eight specialists, four checkpoints.
              </h2>
              <p className="mt-4 text-muted-foreground">
                Each agent has one job and produces a structured, versioned artifact for the next. Nothing important
                moves forward without your review.
              </p>
            </Reveal>
            <div className="mt-12 grid gap-px overflow-hidden rounded-2xl border bg-border sm:grid-cols-2 lg:grid-cols-4">
              {STAGES.map((s, i) => (
                <Reveal key={s.id} delay={(i % 4) * 0.06} className="h-full">
                  <div className="flex h-full flex-col bg-card p-6">
                    <div className="flex items-center justify-between">
                      <span className="flex size-9 items-center justify-center rounded-lg bg-accent text-accent-foreground">
                        <s.icon className="size-[18px]" />
                      </span>
                      <span className="font-mono text-xs text-muted-foreground tabular">
                        {String(i + 1).padStart(2, "0")}
                      </span>
                    </div>
                    <h3 className="mt-5 font-medium">{s.agent}</h3>
                    <p className="mt-1.5 text-sm leading-relaxed text-muted-foreground">{s.summary}</p>
                    {s.gate && (
                      <p className="mt-auto pt-4 text-xs font-medium text-primary">
                        <Diamond className="mr-1 inline size-2.5 fill-current" /> {s.gate}
                      </p>
                    )}
                  </div>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* Principles */}
        <section id="principles" className="scroll-mt-20 border-t">
          <div className="mx-auto max-w-6xl px-6 py-24">
            <Reveal className="max-w-2xl">
              <p className="font-mono text-xs tracking-[0.16em] text-primary uppercase">Principles</p>
              <h2 className="mt-3 font-serif text-4xl tracking-tight text-balance">
                Built to be trusted, not just to be fast.
              </h2>
              <p className="mt-4 text-muted-foreground">
                Current agentic systems are hard to trace, explain, adapt and supervise. ResearchOS is designed around
                those gaps.
              </p>
            </Reveal>
            <div className="mt-12 grid gap-4 md:grid-cols-3">
              {PRINCIPLES.map((p, i) => (
                <Reveal key={p.title} delay={i * 0.05} className={p.className}>
                  <div className="group h-full rounded-2xl border bg-card p-6 transition-colors hover:border-primary/30">
                    <p.icon className="size-5 text-primary" />
                    <h3 className="mt-4 font-medium">{p.title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{p.body}</p>
                  </div>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* Knowledge */}
        <section id="knowledge" className="scroll-mt-20 border-t bg-sidebar/50">
          <div className="mx-auto grid max-w-6xl gap-12 px-6 py-24 lg:grid-cols-[1fr_1.2fr]">
            <Reveal>
              <p className="font-mono text-xs tracking-[0.16em] text-primary uppercase">Knowledge</p>
              <h2 className="mt-3 font-serif text-4xl tracking-tight text-balance">
                Two sources of truth, never mixed.
              </h2>
              <p className="mt-4 text-muted-foreground">
                Research claims are grounded in papers. Experiment code is grounded in official framework
                documentation. One retrieval engine serves both, but the corpora stay separate so a citation always
                means what it says.
              </p>
            </Reveal>
            <div className="grid gap-4 sm:grid-cols-2">
              {[
                {
                  icon: Library,
                  title: "Literature evidence index",
                  body: "Papers found for your project from scholarly sources. Metadata is verified, and each limitation is backed by a verbatim quote.",
                  used: "Literature · Synthesis · Gaps · Report",
                },
                {
                  icon: Code2,
                  title: "AI/ML software knowledge base",
                  body: "Curated official documentation for Python, PyTorch, TensorFlow, scikit-learn, Hugging Face, LangChain and LangGraph, pinned to versions.",
                  used: "Experiment design · Coding",
                },
              ].map((k, i) => (
                <Reveal key={k.title} delay={i * 0.08}>
                  <div className="h-full rounded-2xl border bg-card p-6">
                    <k.icon className="size-5 text-primary" />
                    <h3 className="mt-4 font-medium">{k.title}</h3>
                    <p className="mt-2 text-sm leading-relaxed text-muted-foreground">{k.body}</p>
                    <p className="mt-4 border-t pt-3 font-mono text-[0.7rem] text-muted-foreground">Used by: {k.used}</p>
                  </div>
                </Reveal>
              ))}
            </div>
          </div>
        </section>

        {/* CTA */}
        <section className="border-t">
          <div className="mx-auto max-w-6xl px-6 py-24">
            <Reveal>
              <div className="relative overflow-hidden rounded-3xl border bg-card px-8 py-14 text-center md:px-16">
                <div aria-hidden className="bg-grid absolute inset-0 opacity-60 [mask-image:radial-gradient(black,transparent_70%)]" />
                <Brain className="relative mx-auto size-7 text-primary" />
                <h2 className="relative mx-auto mt-5 max-w-xl font-serif text-4xl tracking-tight text-balance">
                  Bring a question. Keep control of the answer.
                </h2>
                <div className="relative mt-8 flex justify-center">
                  <Suspense fallback={<div className="h-9 w-52 animate-pulse rounded-lg bg-muted" aria-hidden />}>
                    <HeroAuth />
                  </Suspense>
                </div>
              </div>
            </Reveal>
          </div>
        </section>
      </main>

      <footer className="border-t">
        <div className="mx-auto flex max-w-6xl flex-col gap-3 px-6 py-8 text-xs text-muted-foreground md:flex-row md:items-center md:justify-between">
          <Wordmark className="text-sm text-foreground" />
          <p>
            Agentic AI-Based System for Automated Scientific Research · Major Project, Batch 12A · Dept. of CSIT, MVGR
            College of Engineering (A)
          </p>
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
          <Link href="/dashboard">
            Dashboard <ArrowRight />
          </Link>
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
          <Link href="/sign-up">
            Start a research project <ArrowRight />
          </Link>
        </Button>
      </Show>
      <Show when="signed-in">
        <Button asChild size="lg">
          <Link href="/dashboard">
            Open your dashboard <ArrowRight />
          </Link>
        </Button>
      </Show>
    </>
  );
}
