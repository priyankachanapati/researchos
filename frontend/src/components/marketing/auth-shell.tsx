import Link from "next/link";
import { Suspense, type ReactNode } from "react";
import { Diamond } from "lucide-react";
import { Wordmark } from "@/components/brand/logo";

const POINTS = [
  "Evidence with citations, passages and confidence scores",
  "Neuro-symbolic checks you can inspect",
  "Your approval at every critical checkpoint",
];

export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <main className="grid min-h-svh flex-1 lg:grid-cols-[1.05fr_1fr]">
      <section className="relative hidden overflow-hidden border-r bg-sidebar lg:flex lg:flex-col lg:justify-between lg:p-12">
        <div aria-hidden className="bg-grid absolute inset-0 opacity-70 [mask-image:radial-gradient(ellipse_at_30%_40%,black,transparent_75%)]" />
        <div
          aria-hidden
          className="absolute -top-40 -left-40 size-[520px] rounded-full bg-primary/15 blur-3xl"
        />
        <Link href="/" className="relative">
          <Wordmark />
        </Link>
        <div className="relative max-w-md space-y-6">
          <h2 className="font-serif text-4xl leading-[1.1] tracking-tight text-balance">
            Research that shows its work.
          </h2>
          <ul className="space-y-3 text-sm text-muted-foreground">
            {POINTS.map((p) => (
              <li key={p} className="flex items-center gap-2.5">
                <Diamond className="size-3 shrink-0 fill-primary text-primary" /> {p}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-muted-foreground">
          Major Project · Dept. of CSIT · MVGR College of Engineering (A)
        </p>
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
