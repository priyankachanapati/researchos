import Link from "next/link";
import { Suspense } from "react";
import { Show } from "@clerk/nextjs";

// Phase 0 landing page: real navigation only. The designed landing page is a Phase 1 deliverable.
export default function Home() {
  return (
    <main className="mx-auto flex w-full max-w-3xl flex-1 flex-col justify-center gap-8 px-6 py-24">
      <p className="font-mono text-xs uppercase tracking-[0.2em] text-muted">ResearchOS</p>
      <h1 className="text-4xl font-semibold tracking-tight text-balance">
        Agentic AI for automated scientific research
      </h1>
      <p className="max-w-2xl text-lg text-muted">
        Specialised agents plan, review literature, identify research gaps, design and run experiments,
        and write reports. Every result comes with citations and confidence scores, and a human approves
        each critical step.
      </p>
      <Suspense fallback={<div className="h-9 w-64 animate-pulse rounded-md bg-border" aria-hidden />}>
        <AuthActions />
      </Suspense>
    </main>
  );
}

// Reads the request's auth state, so it streams in behind a Suspense boundary.
function AuthActions() {
  return (
      <div className="flex gap-3">
        <Show when="signed-out">
          <Link
            href="/sign-up"
            className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-white hover:opacity-90"
          >
            Create an account
          </Link>
          <Link href="/sign-in" className="rounded-md border border-border px-4 py-2 text-sm font-medium">
            Sign in
          </Link>
        </Show>
        <Show when="signed-in">
          <Link
            href="/dashboard"
            className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-white hover:opacity-90"
          >
            Open dashboard
          </Link>
        </Show>
      </div>
  );
}
