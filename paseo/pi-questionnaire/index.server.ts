import type { PluginServerContext } from "@getpaseo/plugin/server";
import { createBridge } from "./server/bridge";
import { answerQuestionnaire, watchQuestionnaire } from "./shared/questionnaire";

export default async function contribute(server: PluginServerContext) {
  if (process.platform === "win32") throw new Error("This personal plugin requires Unix sockets (macOS or Linux).");
  const bridge = await createBridge();
  server.addHook("agent.open.before", async ({ request }) => {
    if (request.provider !== "pi" || request.purpose === "history") return;
    return { ...request, env: { ...request.env, ...bridge.session(request.agentId) } };
  });
  server.addHook("agent.close.after", async ({ agent }) => bridge.closeAgent(agent.id));
  server.handle(watchQuestionnaire, ({ agentId }, { push }) =>
    bridge.watch(agentId, (pending) => { void push(pending).catch(() => {}); }));
  server.handle(answerQuestionnaire, ({ agentId, id, responses }) => bridge.answer(agentId, id, responses));
  return () => bridge.close();
}
