"use client";

import Link from "next/link";
import { useUser } from "@clerk/nextjs";
import { motion } from "motion/react";
import { ArrowUpRight, FilePen, FolderKanban, History, Plus, Sparkles, Workflow } from "lucide-react";
import { ActivityList } from "@/components/research/activity-list";
import { PageHeader } from "@/components/research/page-header";
import { EmptyState, ErrorState } from "@/components/research/states";
import { StatusBadge } from "@/components/research/status-badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { PROJECT_STATUSES, type DashboardSummary } from "@/lib/api";
import { relativeTime } from "@/lib/format";
import { useActivity, useMe, useRecentProjects, useSummary } from "@/lib/queries";
import { STATUS_META } from "@/lib/research";
import { EASE_OUT, fadeUp } from "@/lib/motion";
import { cn } from "@/lib/utils";

function greeting(date = new Date()): string {
  const h = date.getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

export function DashboardView() {
  const me = useMe();
  const { user } = useUser();
  const summary = useSummary();
  // Clerk is the identity source of truth in the browser; the backend copy syncs via webhook.
  const firstName = user?.firstName ?? me.data?.display_name?.split(" ")[0];

  return (
    <div className="mx-auto max-w-6xl space-y-8">
      <PageHeader
        eyebrow={new Intl.DateTimeFormat("en", { weekday: "long", day: "numeric", month: "long" }).format(new Date())}
        title={
          me.isPending ? <Skeleton className="h-8 w-72" /> : `${greeting()}${firstName ? `, ${firstName}` : ""}`
        }
        description="An overview of your research projects and recent activity."
        actions={
          <Button asChild>
            <Link href="/projects/new">
              <Plus /> New research project
            </Link>
          </Button>
        }
      />

      {summary.isError ? (
        <ErrorState error={summary.error} onRetry={() => void summary.refetch()} title="Couldn’t load your overview" />
      ) : summary.isPending ? (
        <StatsSkeleton />
      ) : summary.data.total_projects === 0 ? (
        <EmptyState
          icon={<Sparkles />}
          title="Start your first research project"
          description="Describe a research question. In upcoming phases, the agents will plan it, review the literature, find gaps and design experiments, and ask for your approval at each checkpoint."
          action={
            <Button asChild>
              <Link href="/projects/new">
                <Plus /> Create a project
              </Link>
            </Button>
          }
          className="py-20"
        />
      ) : (
        <>
          <StatCards summary={summary.data} />
          <div className="grid gap-6 lg:grid-cols-5">
            <RecentProjects className="lg:col-span-3" />
            <RecentActivity className="lg:col-span-2" />
          </div>
        </>
      )}
    </div>
  );
}

function StatsSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading overview">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <Skeleton key={i} className="h-[118px] rounded-xl" />
        ))}
      </div>
      <Skeleton className="h-24 rounded-xl" />
    </div>
  );
}

export function StatCards({ summary }: { summary: DashboardSummary }) {
  const s = summary.by_status;
  const cards = [
    {
      label: "Research projects",
      value: summary.total_projects,
      note: `${s.archived} archived`,
      icon: FolderKanban,
    },
    {
      label: "Pending approvals",
      value: summary.pending_approvals,
      note: summary.pending_approvals ? "Agents are waiting for your decision" : "Nothing waiting for you",
      icon: FilePen,
      href: summary.pending_approvals ? "/approvals" : undefined,
    },
    {
      label: "Active workflows",
      value: summary.active_runs,
      note: `${s.draft} draft project${s.draft === 1 ? "" : "s"}`,
      icon: Workflow,
    },
    {
      label: "Question revisions",
      value: summary.research_question_versions,
      note: summary.last_activity_at ? `Last activity ${relativeTime(summary.last_activity_at)}` : "No activity yet",
      icon: History,
    },
  ];
  return (
    <div className="space-y-4">
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((c, i) => (
          <motion.div key={c.label} variants={fadeUp} initial="hidden" animate="show" custom={i}>
            <Card className={cn("relative gap-3 py-5", c.href && "transition-colors hover:border-primary/40")}>
              {c.href && (
                <Link href={c.href} className="absolute inset-0 rounded-xl" aria-label={`Open ${c.label.toLowerCase()}`} />
              )}
              <CardHeader className="px-5">
                <CardDescription>{c.label}</CardDescription>
                <CardAction>
                  <c.icon className="size-4 text-muted-foreground" />
                </CardAction>
              </CardHeader>
              <CardContent className="px-5">
                <div className="text-3xl font-semibold tracking-tight tabular" data-testid={`stat-${c.label}`}>
                  {c.value}
                </div>
                <p className="mt-1 text-xs text-muted-foreground">{c.note}</p>
              </CardContent>
            </Card>
          </motion.div>
        ))}
      </div>
      <StatusDistribution summary={summary} />
    </div>
  );
}

function StatusDistribution({ summary }: { summary: DashboardSummary }) {
  const total = summary.total_projects;
  return (
    <motion.div variants={fadeUp} initial="hidden" animate="show" custom={4}>
      <Card className="gap-3 py-5">
        <CardHeader className="px-5">
          <CardTitle className="text-sm">Projects by status</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3 px-5">
          <div className="flex h-2.5 overflow-hidden rounded-full bg-muted" role="img" aria-label="Projects by status">
            {PROJECT_STATUSES.map((st) =>
              summary.by_status[st] > 0 ? (
                <motion.div
                  key={st}
                  className={cn("h-full", STATUS_META[st].dot)}
                  initial={{ width: 0 }}
                  animate={{ width: `${(summary.by_status[st] / total) * 100}%` }}
                  transition={{ duration: 0.6, ease: EASE_OUT }}
                />
              ) : null,
            )}
          </div>
          <ul className="flex flex-wrap gap-x-5 gap-y-1.5 text-xs">
            {PROJECT_STATUSES.map((st) => (
              <li key={st} className="flex items-center gap-1.5 text-muted-foreground">
                <span className={cn("size-2 rounded-full", STATUS_META[st].dot)} />
                {STATUS_META[st].label}
                <span className="font-medium text-foreground tabular">{summary.by_status[st]}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>
    </motion.div>
  );
}

function RecentProjects({ className }: { className?: string }) {
  const recent = useRecentProjects(5);
  return (
    <Card className={cn("gap-2", className)}>
      <CardHeader>
        <CardTitle>Recent projects</CardTitle>
        <CardAction>
          <Button asChild variant="ghost" size="sm">
            <Link href="/projects">
              View all <ArrowUpRight />
            </Link>
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="px-2">
        {recent.isError ? (
          <ErrorState error={recent.error} onRetry={() => void recent.refetch()} className="mx-4" />
        ) : recent.isPending ? (
          <div className="space-y-2 px-4">
            {Array.from({ length: 4 }, (_, i) => (
              <Skeleton key={i} className="h-14" />
            ))}
          </div>
        ) : (
          <ul>
            {recent.data.items.map((p) => (
              <li key={p.id}>
                <Link
                  href={`/projects/${p.id}`}
                  className="flex items-center gap-4 rounded-lg px-4 py-3 transition-colors hover:bg-muted/60"
                >
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium">{p.title}</p>
                    <p className="truncate text-xs text-muted-foreground">
                      {p.research_question?.text ?? "No research question yet"}
                    </p>
                  </div>
                  <StatusBadge status={p.status} />
                  <span className="hidden w-24 text-right text-xs text-muted-foreground sm:block">
                    {relativeTime(p.updated_at)}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function RecentActivity({ className }: { className?: string }) {
  const activity = useActivity(8);
  return (
    <Card className={cn("gap-4", className)}>
      <CardHeader>
        <CardTitle>Activity</CardTitle>
        <CardDescription>From the tamper-proof audit log</CardDescription>
      </CardHeader>
      <CardContent>
        {activity.isError ? (
          <ErrorState error={activity.error} onRetry={() => void activity.refetch()} />
        ) : activity.isPending ? (
          <div className="space-y-4">
            {Array.from({ length: 5 }, (_, i) => (
              <Skeleton key={i} className="h-9" />
            ))}
          </div>
        ) : activity.data.length === 0 ? (
          <p className="text-sm text-muted-foreground">No activity yet.</p>
        ) : (
          <ActivityList entries={activity.data} showProject />
        )}
      </CardContent>
    </Card>
  );
}
