import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { Wordmark } from "@/components/brand/logo";

const POINTS = [
  { text: "Every claim links to the passage it came from", stamp: false },
  { text: "Readable rules check what the models produce", stamp: false },
  { text: "Nothing passes a checkpoint without your approval", stamp: true },
];

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <main className="grid min-h-svh flex-1 lg:grid-cols-[1.05fr_1fr]">
      <section className="hidden border-r bg-sidebar lg:flex lg:flex-col lg:justify-between lg:p-12">
        <Link href="/">
          <Wordmark />
        </Link>
        <div className="max-w-md">
          <h2 className="font-display text-6xl text-balance">Research that shows its work.</h2>
          <ul className="relative mt-10 space-y-5">
            <span aria-hidden className="absolute top-2 bottom-2 left-[5px] w-[3px] rounded-full bg-primary" />
            {POINTS.map((p) => (
              <li key={p.text} className="relative flex items-center gap-4">
                {p.stamp ? (
                  <span aria-hidden className="ml-px size-[11px] shrink-0 rotate-45 rounded-[2px] bg-stamp ring-[3px] ring-sidebar" />
                ) : (
                  <span aria-hidden className="ml-[1.5px] size-[10px] shrink-0 rounded-full bg-primary ring-[3px] ring-sidebar" />
                )}
                <span className="text-muted-foreground">{p.text}</span>
              </li>
            ))}
          </ul>
        </div>
        <p className="text-sm text-muted-foreground">Major Project, Dept. of CSIT, MVGR College of Engineering (A)</p>
      </section>
      <section className="flex flex-col items-center justify-center gap-8 px-6 py-12">
        <Link href="/" className="lg:hidden">
          <Wordmark />
        </Link>
        {/* Clerk reads the URL at runtime, so it streams in after the static shell. */}
        <Suspense fallback={<div className="h-[30rem] w-full max-w-[25rem] animate-pulse rounded-xl bg-muted" aria-hidden />}>
          {children}
        </Suspense>
      </section>
    </main>
  );
}
