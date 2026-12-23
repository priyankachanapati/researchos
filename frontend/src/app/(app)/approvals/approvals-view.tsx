"use client";

import Link from "next/link";
import { ArrowRight, Inbox, ShieldAlert } from "lucide-react";
import { PageHeader } from "@/components/research/page-header";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Card, CardContent } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import type { Approval } from "@/lib/api";
import { absoluteTime, pluralize, relativeTime } from "@/lib/format";
import { useApprovals } from "@/lib/queries";
import { cn } from "@/lib/utils";

const GATE_LABEL: Record<Approval["gate"], string> = {
  plan: "Research plan",
  gap: "Research gap",
  design: "Experiment design",
  code: "Experiment code",
  plan_change: "Plan change",
  report: "Final report",
};

const GATE_PAGE: Partial<Record<Approval["gate"], string>> = { plan: "plan", gap: "gaps", design: "experiment", code: "experiment", report: "report", plan_change: "plan" };

const STATUS_LABEL: Record<Approval["status"], string> = {
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
  revision_requested: "Revision requested",
  cancelled: "Withdrawn",
};

export function ApprovalsView() {
  const pending = useApprovals("pending");
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <PageHeader
        eyebrow="Human in the loop"
        title="Approvals"
        description="Agents stop at each checkpoint and wait for your decision. Nothing proceeds without it."
      />
      <Tabs defaultValue="pending">
        <TabsList>
          <TabsTrigger value="pending">
            Pending{pending.data && pending.data.length > 0 ? ` (${pending.data.length})` : ""}
          </TabsTrigger>
          <TabsTrigger value="history">History</TabsTrigger>
        </TabsList>
        <TabsContent value="pending" className="mt-4">
          <ApprovalList query={pending} emptyTitle="You’re all caught up" emptyText="No checkpoint is waiting for you." />
        </TabsContent>
        <TabsContent value="history" className="mt-4">
          <HistoryList />
        </TabsContent>
      </Tabs>
    </div>
  );
}

function HistoryList() {
  const decided = useApprovals("decided");
  return <ApprovalList query={decided} emptyTitle="No decisions yet" emptyText="Approvals you decide are listed here." />;
}

function ApprovalList({
  query,
  emptyTitle,
  emptyText,
}: {
  query: ReturnType<typeof useApprovals>;
  emptyTitle: string;
  emptyText: string;
}) {
  if (query.isError) return <ErrorState error={query.error} onRetry={() => void query.refetch()} />;
  if (query.isPending)
    return (
      <div className="space-y-3">
        {Array.from({ length: 3 }, (_, i) => (
          <Skeleton key={i} className="h-20 rounded-xl" />
        ))}
      </div>
    );
  if (query.data.length === 0) return <EmptyState icon={<Inbox />} title={emptyTitle} description={emptyText} className="py-16" />;
  return (
    <ul className="space-y-3">
      {query.data.map((a) => (
        <li key={a.id}>
          <ApprovalRow approval={a} />
        </li>
      ))}
    </ul>
  );
}

function ApprovalRow({ approval: a }: { approval: Approval }) {
  const failing = a.summary.failing_rules ?? [];
  const facts = [
    a.summary.objectives !== undefined && pluralize(a.summary.objectives, "objective"),
    a.summary.stages !== undefined && pluralize(a.summary.stages, "stage"),
    a.summary.search_queries !== undefined && pluralize(a.summary.search_queries, "search query", "search queries"),
    a.summary.gaps !== undefined && pluralize(a.summary.gaps, "gap"),
  ].filter(Boolean);
  const when = a.decided_at ?? a.created_at;
  return (
    <Card className="py-0 transition-colors hover:bg-accent/40">
      <CardContent className="p-0">
        <Link href={`/projects/${a.project_id}/${GATE_PAGE[a.gate] ?? "plan"}`} className="flex items-center gap-4 p-4">
          <div className="min-w-0 flex-1 space-y-1">
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <span className="font-medium text-foreground">{GATE_LABEL[a.gate]}</span>
              <span>v{a.target_version}</span>
              <span>·</span>
              <span className="truncate">{a.project_title ?? "Deleted project"}</span>
            </div>
            <p className="truncate text-sm font-medium">{a.summary.title ?? "Untitled"}</p>
            <p className="flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
              {facts.length > 0 && <span>{facts.join(" · ")}</span>}
              {failing.length > 0 && (
                <span className="inline-flex items-center gap-1 text-destructive">
                  <ShieldAlert className="size-3" /> {failing.join(", ")} failing
                </span>
              )}
            </p>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <span
              className={cn(
                "rounded-full px-2 py-0.5 text-xs font-medium",
                a.status === "pending" ? "bg-warning/15" : a.status === "approved" ? "bg-success/15" : "bg-muted text-muted-foreground",
              )}
            >
              {STATUS_LABEL[a.status]}
            </span>
            <time dateTime={when} title={absoluteTime(when)} className="text-xs text-muted-foreground">
              {relativeTime(when)}
            </time>
          </div>
          <ArrowRight className="size-4 shrink-0 text-muted-foreground" />
        </Link>
      </CardContent>
    </Card>
  );
}
