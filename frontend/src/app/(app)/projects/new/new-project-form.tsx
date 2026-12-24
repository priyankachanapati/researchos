"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Controller, useForm, useWatch } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { ArrowLeft, Atom, BookOpen, Check, Diamond, Loader2 } from "lucide-react";
import { toast } from "sonner";
import { PageHeader } from "@/components/research/page-header";
import { errorMessage } from "@/components/research/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel, FieldLegend, FieldSet } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCreateProject } from "@/lib/queries";
import { DOMAIN_META, STAGES } from "@/lib/research";
import { cn } from "@/lib/utils";
import { LIMITS, projectFormSchema, type ProjectFormValues } from "@/lib/validation";

const DOMAIN_ICON = { ai_ml: Atom, general: BookOpen } as const;

export function NewProjectForm() {
  const router = useRouter();
  const create = useCreateProject();
  const form = useForm<ProjectFormValues>({
    resolver: zodResolver(projectFormSchema),
    defaultValues: { title: "", research_question: "", description: "", domain: "ai_ml" },
    mode: "onTouched",
  });
  const { register, handleSubmit, formState, control } = form;
  const questionLength = useWatch({ control, name: "research_question" }).trim().length;
  const domain = useWatch({ control, name: "domain" });

  const onSubmit = handleSubmit((values) =>
    create.mutateAsync(
      {
        title: values.title,
        research_question: values.research_question,
        description: values.description || undefined,
        domain: values.domain,
      },
      {
        onSuccess: (project) => {
          toast.success("Research project created");
          router.push(`/projects/${project.id}`);
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    ).catch(() => undefined),
  );

  return (
    <div className="mx-auto max-w-5xl space-y-8">
      <div>
        <Button asChild variant="ghost" size="sm" className="-ml-2 mb-3 text-muted-foreground">
          <Link href="/projects">
            <ArrowLeft /> Projects
          </Link>
        </Button>
        <PageHeader
          eyebrow="New research project"
          title="What do you want to investigate?"
          description="A precise question leads to a better research plan. You can revise it later; every version is kept."
        />
      </div>

      <div className="grid gap-8 lg:grid-cols-[1fr_300px]">
        <form onSubmit={onSubmit} noValidate className="space-y-8">
          <FieldGroup>
            <Field data-invalid={!!formState.errors.research_question}>
              <FieldLabel htmlFor="research_question">Research question</FieldLabel>
              <Textarea
                id="research_question"
                rows={4}
                placeholder="e.g. Does reciprocal-rank fusion of BM25 and dense retrieval improve answer faithfulness for API-documentation RAG compared with dense retrieval alone?"
                aria-invalid={!!formState.errors.research_question}
                className="font-serif text-base leading-relaxed"
                {...register("research_question")}
              />
              <div className="flex justify-between gap-4">
                <FieldError errors={[formState.errors.research_question]} />
                <span
                  className={cn(
                    "ml-auto text-xs text-muted-foreground tabular",
                    questionLength > LIMITS.question.max && "text-destructive",
                  )}
                >
                  {questionLength}/{LIMITS.question.max}
                </span>
              </div>
            </Field>

            <Field data-invalid={!!formState.errors.title}>
              <FieldLabel htmlFor="title">Project title</FieldLabel>
              <Input
                id="title"
                placeholder="Hybrid retrieval for documentation RAG"
                aria-invalid={!!formState.errors.title}
                {...register("title")}
              />
              <FieldError errors={[formState.errors.title]} />
            </Field>

            <Field data-invalid={!!formState.errors.description}>
              <FieldLabel htmlFor="description">
                Context <span className="font-normal text-muted-foreground">(optional)</span>
              </FieldLabel>
              <Textarea
                id="description"
                rows={3}
                placeholder="Motivation, constraints, datasets you have in mind…"
                aria-invalid={!!formState.errors.description}
                {...register("description")}
              />
              <FieldDescription>Shared with the planning agent as background.</FieldDescription>
              <FieldError errors={[formState.errors.description]} />
            </Field>
          </FieldGroup>

          <FieldSet>
            <FieldLegend>Research type</FieldLegend>
            <FieldDescription>Determines which pipeline stages run.</FieldDescription>
            <Controller
              control={control}
              name="domain"
              render={({ field }) => (
                <div role="radiogroup" aria-label="Research type" className="grid gap-3 sm:grid-cols-2">
                  {(["ai_ml", "general"] as const).map((d) => {
                    const Icon = DOMAIN_ICON[d];
                    const selected = field.value === d;
                    return (
                      <button
                        key={d}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        onClick={() => field.onChange(d)}
                        className={cn(
                          "relative rounded-xl border bg-card p-4 text-left transition-all outline-none",
                          "focus-visible:ring-3 focus-visible:ring-ring/50",
                          selected ? "border-primary ring-1 ring-primary" : "hover:border-foreground/20",
                        )}
                      >
                        {selected && (
                          <Check className="absolute top-3 right-3 size-4 rounded-full bg-primary p-0.5 text-primary-foreground" />
                        )}
                        <Icon className="size-5 text-primary" />
                        <p className="mt-3 text-sm font-medium">{DOMAIN_META[d].label}</p>
                        <p className="mt-1 text-xs leading-relaxed text-muted-foreground">{DOMAIN_META[d].description}</p>
                      </button>
                    );
                  })}
                </div>
              )}
            />
          </FieldSet>

          <div className="flex items-center justify-end gap-2 border-t pt-6">
            <Button asChild variant="ghost">
              <Link href="/projects">Cancel</Link>
            </Button>
            <Button type="submit" disabled={formState.isSubmitting}>
              {formState.isSubmitting && <Loader2 className="animate-spin" />}
              Create project
            </Button>
          </div>
        </form>

        <aside className="hidden lg:block">
          <Card className="sticky top-20 gap-4 py-5">
            <CardContent className="space-y-4 px-5">
              <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">What happens next</p>
              <ol className="space-y-2.5">
                {STAGES.map((s, i) => {
                  const skipped = domain === "general" && ["experiment_design", "coding", "results"].includes(s.id);
                  return (
                    <li key={s.id} className={cn("flex items-start gap-2.5 text-sm", skipped && "opacity-40 line-through")}>
                      <span className="mt-0.5 font-mono text-[0.65rem] text-muted-foreground tabular">
                        {String(i + 1).padStart(2, "0")}
                      </span>
                      <span className="flex-1">
                        {s.name}
                        {s.gate && !skipped && (
                          <Diamond className="ml-1.5 inline size-2.5 fill-primary text-primary" aria-label="human checkpoint" />
                        )}
                      </span>
                    </li>
                  );
                })}
              </ol>
              <p className="border-t pt-3 text-xs leading-relaxed text-muted-foreground">
                <Diamond className="mr-1 inline size-2.5 fill-primary text-primary" />
                marks a checkpoint where you approve before agents continue. The project is saved as a draft; start
                the research run from its workspace when you are ready.
              </p>
            </CardContent>
          </Card>
        </aside>
      </div>
    </div>
  );
}
