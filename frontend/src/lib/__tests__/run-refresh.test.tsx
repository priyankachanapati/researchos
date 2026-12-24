import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Run } from "@/lib/api";

vi.mock("@clerk/nextjs", () => ({
  useAuth: () => ({ getToken: async () => "token", isLoaded: true, isSignedIn: true }),
}));

const listRuns = vi.fn<() => Promise<Run[]>>();
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, workflowApi: { ...actual.workflowApi, listRuns: () => listRuns() } };
});

const { runsSignature, useProjectRuns } = await import("@/lib/queries");

const run = (over: Partial<Run>): Run => ({
  id: "r1",
  project_id: "p1",
  status: "running",
  current_stage: "planning",
  completed_through: null,
  question_version: 1,
  seed: 42,
  config: {},
  error: null,
  started_at: null,
  finished_at: null,
  created_at: "2026-12-24T00:00:00Z",
  ...over,
});

describe("run progress refreshes stage data", () => {
  beforeEach(() => listRuns.mockReset());

  it("the signature changes with status and stage only", () => {
    expect(runsSignature([run({})])).toBe(runsSignature([run({ error: "x" })]));
    expect(runsSignature([run({})])).not.toBe(runsSignature([run({ status: "waiting_approval" })]));
    expect(runsSignature([run({})])).not.toBe(runsSignature([run({ current_stage: "literature" })]));
  });

  it("marks the project's cached plans stale when the run reaches a gate", async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 30_000, retry: false } } });
    // The overview fetched the plan list before the agent wrote a plan: empty and "fresh".
    qc.setQueryData(["project", "p1", "plans"], []);
    qc.setQueryData(["project", "p2", "plans"], []);
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );

    listRuns.mockResolvedValueOnce([run({})]);
    const { result } = renderHook(() => useProjectRuns("p1"), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(qc.getQueryState(["project", "p1", "plans"])?.isInvalidated).toBe(false);

    listRuns.mockResolvedValueOnce([run({ status: "waiting_approval" })]);
    await result.current.refetch();
    expect(qc.getQueryState(["project", "p1", "plans"])?.isInvalidated).toBe(true);
    expect(qc.getQueryState(["project", "p2", "plans"])?.isInvalidated).toBe(false);
  });
});
