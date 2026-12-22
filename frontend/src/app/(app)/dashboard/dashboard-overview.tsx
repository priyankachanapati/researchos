"use client";

import { useAuth } from "@clerk/nextjs";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Me, type Project } from "@/lib/api";

type State =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; me: Me; projects: Project[] };

export function DashboardOverview() {
  const { getToken, isLoaded } = useAuth();
  const [state, setState] = useState<State>({ kind: "loading" });

  const load = useCallback(async () => {
    setState({ kind: "loading" });
    try {
      const [me, list] = await Promise.all([api.me(getToken), api.listProjects(getToken)]);
      setState({ kind: "ready", me, projects: list.items });
    } catch (err) {
      setState({
        kind: "error",
        message: err instanceof ApiError ? err.message : "Unexpected error while loading your data.",
      });
    }
  }, [getToken]);

  useEffect(() => {
    if (!isLoaded) return;
    // Deferred so the state update happens after the effect, not synchronously inside it.
    const id = setTimeout(() => void load(), 0);
    return () => clearTimeout(id);
  }, [isLoaded, load]);

  if (state.kind === "loading") {
    return (
      <div aria-busy="true" aria-live="polite" className="space-y-3">
        <div className="h-7 w-64 animate-pulse rounded bg-border" />
        <div className="h-4 w-96 animate-pulse rounded bg-border" />
        <span className="sr-only">Loading your workspace…</span>
      </div>
    );
  }

  if (state.kind === "error") {
    return (
      <div role="alert" className="rounded-lg border border-border p-6">
        <h1 className="text-lg font-semibold">Could not load your workspace</h1>
        <p className="mt-1 text-sm text-muted">{state.message}</p>
        <button
          type="button"
          onClick={() => void load()}
          className="mt-4 rounded-md border border-border px-3 py-1.5 text-sm font-medium"
        >
          Try again
        </button>
      </div>
    );
  }

  const { me, projects } = state;
  return (
    <div className="space-y-8">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">
          Welcome{me.display_name ? `, ${me.display_name}` : ""}
        </h1>
        <p className="mt-1 text-sm text-muted">
          Signed in as {me.email ?? me.id} · role: {me.role}
        </p>
      </div>
      <section aria-labelledby="projects-heading">
        <h2 id="projects-heading" className="text-sm font-medium text-muted">
          Research projects ({projects.length})
        </h2>
        {projects.length === 0 ? (
          <p className="mt-3 rounded-lg border border-dashed border-border p-6 text-sm text-muted">
            You have no research projects yet. Project creation arrives in Phase 1.
          </p>
        ) : (
          <ul className="mt-3 divide-y divide-border rounded-lg border border-border">
            {projects.map((p) => (
              <li key={p.id} className="flex items-center justify-between px-4 py-3">
                <span className="font-medium">{p.title}</span>
                <span className="font-mono text-xs text-muted">{p.status}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
