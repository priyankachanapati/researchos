"use client";

import { useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { History, Loader2, PenLine, Quote } from "lucide-react";
import { toast } from "sonner";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, FieldError } from "@/components/ui/field";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import type { Project } from "@/lib/api";
import { absoluteTime, relativeTime } from "@/lib/format";
import { useQuestions, useReviseQuestion } from "@/lib/queries";
import { questionFormSchema, type QuestionFormValues } from "@/lib/validation";
import { ErrorState, errorMessage } from "./states";

export function ResearchQuestionCard({ project }: { project: Project }) {
  const question = project.research_question;
  const [editing, setEditing] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const revise = useReviseQuestion(project.id);
  const history = useQuestions(showHistory ? project.id : "");

  const form = useForm<QuestionFormValues>({
    resolver: zodResolver(questionFormSchema),
    values: { text: question?.text ?? "" },
  });

  const onSubmit = form.handleSubmit((values) =>
    revise
      .mutateAsync(values.text)
      .then((q) => {
        toast.success(q.version === 1 ? "Research question added" : `Saved as version ${q.version}`);
        setEditing(false);
      })
      .catch((e: unknown) => toast.error(errorMessage(e))),
  );

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          Research question
          {question && <Badge variant="secondary" className="font-mono">v{question.version}</Badge>}
        </CardTitle>
        <CardDescription>
          {question ? `Last revised ${relativeTime(question.created_at)}` : "Not defined yet"}
        </CardDescription>
        <CardAction className="flex gap-1">
          {question && question.version > 1 && (
            <Button variant="ghost" size="sm" onClick={() => setShowHistory((v) => !v)} aria-expanded={showHistory}>
              <History /> History
            </Button>
          )}
          {!editing && (
            <Button variant="ghost" size="sm" onClick={() => setEditing(true)}>
              <PenLine /> {question ? "Revise" : "Add"}
            </Button>
          )}
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-4">
        {editing ? (
          <form onSubmit={onSubmit} noValidate className="space-y-3">
            <Field data-invalid={!!form.formState.errors.text}>
              <Textarea
                rows={4}
                autoFocus
                aria-label="Research question"
                aria-invalid={!!form.formState.errors.text}
                className="font-serif text-base leading-relaxed"
                {...form.register("text")}
              />
              <FieldError errors={[form.formState.errors.text]} />
            </Field>
            <div className="flex items-center justify-between gap-2">
              <p className="text-xs text-muted-foreground">Saving creates a new version. Earlier versions are kept.</p>
              <div className="flex gap-2">
                <Button type="button" variant="ghost" size="sm" onClick={() => setEditing(false)}>
                  Cancel
                </Button>
                <Button type="submit" size="sm" disabled={form.formState.isSubmitting || !form.formState.isDirty}>
                  {form.formState.isSubmitting && <Loader2 className="animate-spin" />} Save version
                </Button>
              </div>
            </div>
          </form>
        ) : question ? (
          <blockquote className="relative pl-7 font-serif text-lg leading-relaxed text-pretty">
            <Quote className="absolute top-1 left-0 size-4 text-primary/60" aria-hidden />
            {question.text}
          </blockquote>
        ) : (
          <p className="text-sm text-muted-foreground">
            Add a research question so the planning agent has something to work from.
          </p>
        )}

        <AnimatePresence initial={false}>
          {showHistory && (
            <motion.div
              initial={{ height: 0, opacity: 0 }}
              animate={{ height: "auto", opacity: 1 }}
              exit={{ height: 0, opacity: 0 }}
              className="overflow-hidden"
            >
              <div className="border-t pt-4">
                {history.isError ? (
                  <ErrorState error={history.error} onRetry={() => void history.refetch()} />
                ) : history.isPending ? (
                  <Skeleton className="h-20" />
                ) : (
                  <ol className="space-y-3">
                    {history.data.map((q) => (
                      <li key={q.id} className="flex gap-3 text-sm">
                        <span className="w-8 shrink-0 font-mono text-xs text-muted-foreground">v{q.version}</span>
                        <div className="min-w-0">
                          <p className={q.version === question?.version ? "" : "text-muted-foreground"}>{q.text}</p>
                          <time className="text-xs text-muted-foreground" dateTime={q.created_at}>
                            {absoluteTime(q.created_at)}
                          </time>
                        </div>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </CardContent>
    </Card>
  );
}
