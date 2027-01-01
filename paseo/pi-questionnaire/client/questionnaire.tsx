import { useState } from "react";
import { Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { useMutation } from "@tanstack/react-query";
import { useRpc, useSubscription, type PluginChatFooterItemProps } from "@getpaseo/plugin/client";
import { answerQuestionnaire, watchQuestionnaire, validResponse, type Pending, type Response } from "../shared/questionnaire";

function Form({ pending, agentId, theme, layout }: PluginChatFooterItemProps & { pending: Pending }) {
  const [tab, setTab] = useState(0);
  const [responses, setResponses] = useState<Response[]>(() => pending.questions.map(() => ({ selectedOptions: [], otherText: "" })));
  const answer = useRpc(answerQuestionnaire);
  const mutation = useMutation({ mutationFn: async (value: Response[] | null) => {
    const result = await answer({ agentId, id: pending.id, responses: value });
    if (!result.accepted) throw new Error("This questionnaire is no longer pending.");
  } });
  const question = pending.questions[tab];
  const response = responses[tab];
  const update = (value: Response) => setResponses((current) => current.map((r, i) => i === tab ? value : r));
  const complete = pending.questions.every((q, i) => validResponse(q, responses[i]));
  const text = { color: theme.colors.foreground, fontSize: theme.fontSize?.base ?? 14 };
  const muted = { color: theme.colors.foregroundMuted, fontSize: theme.fontSize?.sm ?? 12 };
  const button = { padding: 10, borderRadius: 6, backgroundColor: theme.colors.surface2 };
  return (
    <View style={{ padding: layout.compact ? 12 : 16, gap: 12, marginVertical: 8, backgroundColor: theme.colors.surface1, borderRadius: 8 }}>
      <Text style={{ ...text, fontWeight: "600" }}>Questionnaire</Text>
      <ScrollView horizontal keyboardShouldPersistTaps="handled">
        <View style={{ flexDirection: "row", gap: 6 }}>
          {pending.questions.map((q, i) => (
            <Pressable key={q.id} accessibilityRole="tab" aria-selected={tab === i} accessibilityState={{ selected: tab === i }} onPress={() => setTab(i)} style={{ ...button, borderWidth: tab === i ? 1 : 0, borderColor: theme.colors.foregroundMuted }}>
              <Text style={text}>{validResponse(q, responses[i]) ? "✓ " : ""}{q.label}</Text>
            </Pressable>
          ))}
        </View>
      </ScrollView>
      <Text style={text}>{question.prompt}</Text>
      <Text style={muted}>{question.multiSelect ? "Choose any that apply." : "Choose one answer."} All questions are required.</Text>
      {question.options.map((option, i) => {
        const selected = response.selectedOptions.includes(i);
        return (
          <Pressable key={i} disabled={mutation.isPending} accessibilityRole={question.multiSelect ? "checkbox" : "radio"} aria-checked={selected} accessibilityState={{ checked: selected }} onPress={() => update({
            selectedOptions: question.multiSelect ? (selected ? response.selectedOptions.filter((value) => value !== i) : [...response.selectedOptions, i]) : [i],
            otherText: question.multiSelect ? response.otherText : "",
          })} style={button}>
            <Text style={text}>{selected ? "☑" : "☐"} {option.label}</Text>
            {option.description ? <Text style={muted}>{option.description}</Text> : null}
          </Pressable>
        );
      })}
      {question.allowOther ? (
        <View style={{ gap: 6 }}>
          <Text style={muted}>Other / write your own</Text>
          <TextInput accessibilityLabel="Other / write your own" multiline editable={!mutation.isPending} value={response.otherText} onChangeText={(otherText) => update({
            selectedOptions: !question.multiSelect && otherText.trim() ? [] : response.selectedOptions,
            otherText,
          })} placeholder="Write your answer" placeholderTextColor={theme.colors.foregroundMuted} style={{ ...text, ...button, minHeight: 44 }} />
        </View>
      ) : null}
      {mutation.error ? <Text accessibilityRole="alert" style={text}>{mutation.error.message}</Text> : null}
      <View style={{ flexDirection: "row", flexWrap: "wrap", gap: 8 }}>
        <Pressable disabled={mutation.isPending} onPress={() => mutation.mutate(null)} style={button}><Text style={text}>Cancel</Text></Pressable>
        {tab > 0 ? <Pressable onPress={() => setTab(tab - 1)} style={button}><Text style={text}>Previous</Text></Pressable> : null}
        {tab < pending.questions.length - 1 ? <Pressable onPress={() => setTab(tab + 1)} style={button}><Text style={text}>Next</Text></Pressable> : null}
        <Pressable accessibilityRole="button" accessibilityState={{ disabled: !complete || mutation.isPending }} disabled={!complete || mutation.isPending} onPress={() => mutation.mutate(responses)} style={{ ...button, opacity: complete ? 1 : 0.4 }}>
          <Text style={text}>{mutation.isPending ? "Sending…" : "Submit all answers"}</Text>
        </Pressable>
      </View>
    </View>
  );
}

export function QuestionnaireFooter(props: PluginChatFooterItemProps) {
  const [pending, setPending] = useState<Pending | null>(null);
  const subscription = useSubscription(watchQuestionnaire, { agentId: props.agentId }, setPending);
  if (subscription.status !== "live" || !pending) return null;
  return <Form key={`${props.agentId}:${pending.id}`} {...props} pending={pending} />;
}
