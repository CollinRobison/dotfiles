import { defineRpc, defineSubscription } from "@getpaseo/plugin";
import { z } from "zod";

export const questionSchema = z.object({
  id: z.string().min(1),
  label: z.string(),
  prompt: z.string(),
  options: z.array(z.object({ value: z.string(), label: z.string(), description: z.string().optional() })).max(100),
  multiSelect: z.boolean(),
  allowOther: z.boolean(),
});
export const questionsSchema = z.array(questionSchema).min(1).max(50)
  .refine((questions) => new Set(questions.map((q) => q.id)).size === questions.length, "Duplicate question IDs");
export const responseSchema = z.object({ selectedOptions: z.array(z.number().int().nonnegative()), otherText: z.string() });
export const pendingSchema = z.object({ id: z.string(), questions: questionsSchema });
export type Question = z.infer<typeof questionSchema>;
export type Response = z.infer<typeof responseSchema>;
export type Pending = z.infer<typeof pendingSchema>;

export function validResponse(question: Question, response: Response): boolean {
  const selected = response.selectedOptions;
  const text = response.otherText.trim();
  return selected.every((i) => Number.isInteger(i) && i >= 0 && i < question.options.length) &&
    new Set(selected).size === selected.length &&
    (!text || question.allowOther) &&
    (question.multiSelect || selected.length + (text ? 1 : 0) <= 1) &&
    (selected.length > 0 || text.length > 0);
}

// Deliberately Owner-only: this personal plugin does not expose questionnaire data to collaborators.
export const watchQuestionnaire = defineSubscription({
  name: "questionnaire.watch",
  input: z.object({ agentId: z.string() }),
  event: pendingSchema.nullable(),
});
export const answerQuestionnaire = defineRpc({
  name: "questionnaire.answer",
  input: z.object({ agentId: z.string(), id: z.string(), responses: z.array(responseSchema).nullable() }),
  output: z.object({ accepted: z.boolean() }),
});
