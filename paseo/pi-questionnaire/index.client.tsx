import type { PluginClientContext } from "@getpaseo/plugin/client";
import { QuestionnaireFooter } from "./client/questionnaire";

export default function contribute(client: PluginClientContext) {
  if (!client.addChatFooterItem) throw new Error("Update the Paseo app to use questionnaire forms.");
  return client.addChatFooterItem({ id: "questionnaire", Component: QuestionnaireFooter });
}
