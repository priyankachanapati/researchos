import { Suspense } from "react";
import { SignUp } from "@clerk/nextjs";

export default function SignUpPage() {
  return (
    <main className="flex flex-1 items-center justify-center px-6 py-16">
      {/* Clerk reads the URL at runtime, so it streams in after the static shell. */}
      <Suspense fallback={<div className="h-[28rem] w-[25rem] animate-pulse rounded-xl bg-border" aria-hidden />}>
        <SignUp />
      </Suspense>
    </main>
  );
}
