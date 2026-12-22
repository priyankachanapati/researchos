import { z } from "zod";

/** Mirrors backend constraints in app/schemas/projects.py and the SQL CHECKs. */
export const LIMITS = {
  title: { min: 3, max: 200 },
  description: { max: 5000 },
  question: { min: 10, max: 2000 },
} as const;

export const titleSchema = z
  .string()
  .trim()
  .min(LIMITS.title.min, `Use at least ${LIMITS.title.min} characters`)
  .max(LIMITS.title.max, `Keep it under ${LIMITS.title.max} characters`);

export const questionSchema = z
  .string()
  .trim()
  .min(LIMITS.question.min, `Describe the question in at least ${LIMITS.question.min} characters`)
  .max(LIMITS.question.max, `Keep it under ${LIMITS.question.max} characters`);

export const descriptionSchema = z
  .string()
  .trim()
  .max(LIMITS.description.max, `Keep it under ${LIMITS.description.max} characters`);

export const projectFormSchema = z.object({
  title: titleSchema,
  research_question: questionSchema,
  description: descriptionSchema,
  domain: z.enum(["ai_ml", "general"]),
});
export type ProjectFormValues = z.infer<typeof projectFormSchema>;

export const projectDetailsSchema = z.object({ title: titleSchema, description: descriptionSchema });
export type ProjectDetailsValues = z.infer<typeof projectDetailsSchema>;

export const questionFormSchema = z.object({ text: questionSchema });
export type QuestionFormValues = z.infer<typeof questionFormSchema>;
