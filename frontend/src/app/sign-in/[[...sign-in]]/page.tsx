import { Suspense } from "react";
import { SignIn } from "@clerk/nextjs";

export default function SignInPage() {
  return (
    <main className="flex flex-1 items-center justify-center px-6 py-16">
      {/* Clerk reads the URL at runtime, so it streams in after the static shell. */}
      <Suspense fallback={<div className="h-[28rem] w-[25rem] animate-pulse rounded-xl bg-border" aria-hidden />}>
        <SignIn />
      </Suspense>
    </main>
  );
}
