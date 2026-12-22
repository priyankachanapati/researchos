"use client";

import { useState } from "react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2, Pencil } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Field, FieldError, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { Project } from "@/lib/api";
import { useUpdateProject } from "@/lib/queries";
import { projectDetailsSchema, type ProjectDetailsValues } from "@/lib/validation";
import { errorMessage } from "./states";

export function EditProjectDialog({ project }: { project: Project }) {
  const [open, setOpen] = useState(false);
  const update = useUpdateProject(project.id);
  const form = useForm<ProjectDetailsValues>({
    resolver: zodResolver(projectDetailsSchema),
    values: { title: project.title, description: project.description ?? "" },
  });
  const { register, handleSubmit, formState } = form;

  const onSubmit = handleSubmit((values) =>
    update
      .mutateAsync({ title: values.title, description: values.description || null })
      .then(() => {
        toast.success("Project details saved");
        setOpen(false);
      })
      .catch((e: unknown) => toast.error(errorMessage(e))),
  );

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm">
          <Pencil /> Edit details
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={onSubmit} noValidate className="space-y-5">
          <DialogHeader>
            <DialogTitle>Edit project details</DialogTitle>
            <DialogDescription>Changes are recorded in the project’s audit trail.</DialogDescription>
          </DialogHeader>
          <FieldGroup>
            <Field data-invalid={!!formState.errors.title}>
              <FieldLabel htmlFor="edit-title">Title</FieldLabel>
              <Input id="edit-title" aria-invalid={!!formState.errors.title} {...register("title")} />
              <FieldError errors={[formState.errors.title]} />
            </Field>
            <Field data-invalid={!!formState.errors.description}>
              <FieldLabel htmlFor="edit-description">Context</FieldLabel>
              <Textarea id="edit-description" rows={4} {...register("description")} />
              <FieldError errors={[formState.errors.description]} />
            </Field>
          </FieldGroup>
          <DialogFooter>
            <DialogClose asChild>
              <Button type="button" variant="ghost">
                Cancel
              </Button>
            </DialogClose>
            <Button type="submit" disabled={formState.isSubmitting || !formState.isDirty}>
              {formState.isSubmitting && <Loader2 className="animate-spin" />} Save changes
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
