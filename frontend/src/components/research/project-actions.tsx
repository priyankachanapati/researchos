"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { Archive, ArchiveRestore, MoreHorizontal, Pause, Play, Trash2 } from "lucide-react";
import { toast } from "sonner";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import type { Project } from "@/lib/api";
import { useDeleteProject, useUpdateProject } from "@/lib/queries";
import { errorMessage } from "./states";

export function ProjectActions({
  project,
  redirectAfterDelete,
  align = "end",
}: {
  project: Project;
  redirectAfterDelete?: string;
  align?: "start" | "end";
}) {
  const router = useRouter();
  const update = useUpdateProject(project.id);
  const remove = useDeleteProject();
  const [confirmOpen, setConfirmOpen] = useState(false);

  const setStatus = (status: "draft" | "paused" | "archived", message: string) =>
    update.mutate(
      { status },
      {
        onSuccess: () => toast.success(message),
        onError: (e) => toast.error(errorMessage(e)),
      },
    );

  const onDelete = () =>
    remove.mutate(project.id, {
      onSuccess: () => {
        toast.success(`Deleted “${project.title}”`);
        setConfirmOpen(false);
        if (redirectAfterDelete) router.push(redirectAfterDelete);
      },
      onError: (e) => toast.error(errorMessage(e)),
    });

  const archived = project.status === "archived";
  const workflowOwned = project.status === "active" || project.status === "completed";

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon-sm" aria-label={`Actions for ${project.title}`} disabled={update.isPending}>
            <MoreHorizontal />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align={align} className="w-48">
          {!workflowOwned && project.status === "draft" && (
            <DropdownMenuItem onSelect={() => setStatus("paused", "Project paused")}>
              <Pause /> Pause
            </DropdownMenuItem>
          )}
          {!workflowOwned && project.status === "paused" && (
            <DropdownMenuItem onSelect={() => setStatus("draft", "Project resumed as draft")}>
              <Play /> Resume
            </DropdownMenuItem>
          )}
          {archived ? (
            <DropdownMenuItem onSelect={() => setStatus("draft", "Project restored")}>
              <ArchiveRestore /> Restore
            </DropdownMenuItem>
          ) : (
            <DropdownMenuItem onSelect={() => setStatus("archived", "Project archived")}>
              <Archive /> Archive
            </DropdownMenuItem>
          )}
          <DropdownMenuSeparator />
          <DropdownMenuItem variant="destructive" onSelect={() => setConfirmOpen(true)}>
            <Trash2 /> Delete…
          </DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>

      <AlertDialog open={confirmOpen} onOpenChange={setConfirmOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete “{project.title}”?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently deletes the project and all of its research-question versions. It cannot be
              undone. The audit trail of the deletion is kept. To keep the project but hide it, archive it
              instead.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={remove.isPending}>Cancel</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              disabled={remove.isPending}
              onClick={(e) => {
                e.preventDefault();
                onDelete();
              }}
            >
              {remove.isPending ? "Deleting…" : "Delete permanently"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
