import Link from "next/link";
import { Suspense } from "react";
import { UserButton } from "@clerk/nextjs";

// Phase 0 authenticated shell. Access is enforced by src/proxy.ts (Clerk) and,
// for data, by the backend (JWT verification + Postgres RLS).
export default function AppLayout({ children }: LayoutProps<"/">) {
  return (
    <div className="flex flex-1 flex-col">
      <header className="flex items-center justify-between border-b border-border px-6 py-3">
        <Link href="/dashboard" className="font-mono text-sm font-semibold tracking-tight">
          ResearchOS
        </Link>
        <Suspense fallback={<div className="size-7 rounded-full bg-border" aria-hidden />}>
          <UserButton />
        </Suspense>
      </header>
      <main className="mx-auto w-full max-w-5xl flex-1 px-6 py-10">{children}</main>
    </div>
  );
}
