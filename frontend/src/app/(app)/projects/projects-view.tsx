"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { FolderSearch, Loader2, Plus, Search, X } from "lucide-react";
import { PageHeader } from "@/components/research/page-header";
import { ProjectCard } from "@/components/research/project-card";
import { EmptyState, ErrorState } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PROJECT_STATUSES, type ProjectStatus } from "@/lib/api";
import { useProjects, useSummary } from "@/lib/queries";
import { STATUS_META } from "@/lib/research";

type Filter = "all" | ProjectStatus;

function isFilter(v: string | null): v is Filter {
  return v === "all" || (PROJECT_STATUSES as readonly string[]).includes(v ?? "");
}

export function ProjectsView() {
  const router = useRouter();
  const pathname = usePathname();
  const params = useSearchParams();
  const filterParam = params.get("status");
  const filter: Filter = isFilter(filterParam) ? filterParam : "all";
  const q = params.get("q") ?? "";
  const [search, setSearch] = useState(q);

  const setParams = (next: { status?: Filter; q?: string }) => {
    const sp = new URLSearchParams(params.toString());
    if (next.status !== undefined) {
      if (next.status === "all") sp.delete("status");
      else sp.set("status", next.status);
    }
    if (next.q !== undefined) {
      if (next.q.trim()) sp.set("q", next.q.trim());
      else sp.delete("q");
    }
    const qs = sp.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  };

  // Debounce typing into the URL (which drives the query).
  useEffect(() => {
    if (search.trim() === q) return;
    const id = setTimeout(() => setParams({ q: search }), 300);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- setParams is recreated each render
  }, [search, q]);

  const summary = useSummary();
  const projects = useProjects({ statuses: filter === "all" ? [] : [filter], q });
  const items = projects.data?.pages.flatMap((p) => p.items) ?? [];
  const total = projects.data?.pages[0]?.total ?? 0;
  const counts = summary.data?.by_status;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <PageHeader
        title="Research projects"
        description="Every project, its research question and where it is in the pipeline."
        actions={
          <Button asChild>
            <Link href="/projects/new">
              <Plus /> New project
            </Link>
          </Button>
        }
      />

      <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
        <Tabs
          value={filter}
          onValueChange={(v) => isFilter(v) && setParams({ status: v })}
          className="-mx-4 overflow-x-auto px-4 md:mx-0 md:px-0"
        >
          <TabsList className="w-max">
            <TabsTrigger value="all">
              All{summary.data && <span className="ml-1 text-muted-foreground tabular">{summary.data.total_projects}</span>}
            </TabsTrigger>
            {PROJECT_STATUSES.map((s) => (
              <TabsTrigger key={s} value={s}>
                {STATUS_META[s].label}
                {counts && <span className="ml-1 text-muted-foreground tabular">{counts[s]}</span>}
              </TabsTrigger>
            ))}
          </TabsList>
        </Tabs>
        <div className="relative md:w-72">
          <Search className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search titles and descriptions"
            aria-label="Search projects"
            className="pr-8 pl-8"
            maxLength={200}
          />
          {search && (
            <button
              type="button"
              aria-label="Clear search"
              onClick={() => setSearch("")}
              className="absolute top-1/2 right-2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-foreground"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>
      </div>

      {projects.isError ? (
        <ErrorState error={projects.error} onRetry={() => void projects.refetch()} title="Couldn’t load projects" />
      ) : projects.isPending ? (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3" aria-busy="true">
          {Array.from({ length: 6 }, (_, i) => (
            <Skeleton key={i} className="h-52 rounded-xl" />
          ))}
        </div>
      ) : items.length === 0 ? (
        q || filter !== "all" ? (
          <EmptyState
            icon={<FolderSearch />}
            title="No matching projects"
            description="Try a different search or status filter."
            action={
              <Button
                variant="outline"
                onClick={() => {
                  setSearch("");
                  setParams({ status: "all", q: "" });
                }}
              >
                Clear filters
              </Button>
            }
          />
        ) : (
          <EmptyState
            icon={<Plus />}
            title="No research projects yet"
            description="Create a project with a research question to get started."
            action={
              <Button asChild>
                <Link href="/projects/new">New project</Link>
              </Button>
            }
          />
        )
      ) : (
        <>
          <p className="text-xs text-muted-foreground" aria-live="polite">
            Showing {items.length} of {total}
            {projects.isFetching && !projects.isFetchingNextPage && (
              <Loader2 className="ml-1.5 inline size-3 animate-spin" aria-label="Refreshing" />
            )}
          </p>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {items.map((p) => (
              <ProjectCard key={p.id} project={p} />
            ))}
          </div>
          {projects.hasNextPage && (
            <div className="flex justify-center">
              <Button variant="outline" onClick={() => void projects.fetchNextPage()} disabled={projects.isFetchingNextPage}>
                {projects.isFetchingNextPage ? <Loader2 className="animate-spin" /> : null} Load more
              </Button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
