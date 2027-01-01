import { createServer, type ServerResponse } from "node:http";
import { mkdtemp, chmod, rm } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { questionsSchema, validResponse, type Pending, type Response } from "../shared/questionnaire.ts";

type Waiting = { pending: Pending; response: ServerResponse };

export async function createBridge() {
  const directory = await mkdtemp("/tmp/pi-questionnaire-");
  await chmod(directory, 0o700);
  const socket = `${directory}/bridge.sock`;
  const sessions = new Map<string, string>();
  const waiting = new Map<string, Waiting>();
  const listeners = new Map<string, Set<(pending: Pending | null) => void>>();
  const emit = (agentId: string) => {
    const pending = waiting.get(agentId)?.pending ?? null;
    for (const listener of listeners.get(agentId) ?? []) listener(pending);
  };
  const finish = (agentId: string, body: unknown, status = 200) => {
    const current = waiting.get(agentId);
    if (!current) return;
    waiting.delete(agentId);
    current.response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify(body));
    emit(agentId);
  };
  const server = createServer(async (request, response) => {
    const reject = (code: number) => response.writeHead(code).end();
    if (request.method !== "POST" || request.url !== "/collect") { reject(404); return; }
    const agentId = request.headers["x-agent-id"];
    if (typeof agentId !== "string" || !sessions.has(agentId) || request.headers.authorization !== `Bearer ${sessions.get(agentId)}`) {
      reject(403); return;
    }
    try {
      const chunks: Buffer[] = [];
      let size = 0;
      for await (const chunk of request) {
        size += chunk.length;
        if (size > 256 * 1024) { reject(413); return; }
        chunks.push(Buffer.from(chunk));
      }
      const questions = questionsSchema.parse(JSON.parse(Buffer.concat(chunks).toString("utf8")));
      if (response.destroyed) return;
      if (waiting.has(agentId)) { reject(409); return; }
      const pending = { id: randomUUID(), questions };
      waiting.set(agentId, { pending, response });
      response.on("close", () => {
        if (waiting.get(agentId)?.pending.id === pending.id) {
          waiting.delete(agentId);
          emit(agentId);
        }
      });
      emit(agentId);
    } catch {
      if (!response.headersSent) reject(400);
    }
  });
  server.requestTimeout = 0; // Human input has no tool-style deadline.
  try {
    await new Promise<void>((resolve, reject) => {
      server.once("error", reject);
      server.listen(socket, () => { server.off("error", reject); resolve(); });
    });
    await chmod(socket, 0o600);
  } catch (error) {
    server.close();
    await rm(directory, { recursive: true, force: true });
    throw error;
  }
  return {
    session(agentId: string) {
      // Keep the same credentials on hook refresh, so idle sessions need no needless reopen.
      if (!sessions.has(agentId)) sessions.set(agentId, randomUUID());
      return { PI_QUESTIONNAIRE_SOCKET: socket, PI_QUESTIONNAIRE_AGENT: agentId, PI_QUESTIONNAIRE_TOKEN: sessions.get(agentId)! };
    },
    closeAgent(agentId: string) {
      finish(agentId, { status: "cancelled" });
      sessions.delete(agentId);
    },
    watch(agentId: string, listener: (pending: Pending | null) => void) {
      let set = listeners.get(agentId);
      if (!set) listeners.set(agentId, set = new Set());
      set.add(listener);
      listener(waiting.get(agentId)?.pending ?? null);
      return () => { set.delete(listener); if (!set.size) listeners.delete(agentId); };
    },
    answer(agentId: string, id: string, responses: Response[] | null) {
      const current = waiting.get(agentId);
      if (!current || current.pending.id !== id) return { accepted: false };
      if (responses !== null && (responses.length !== current.pending.questions.length ||
        !responses.every((response, i) => validResponse(current.pending.questions[i], response)))) {
        throw new Error("Every question needs a valid answer.");
      }
      finish(agentId, responses === null ? { status: "cancelled" } : { status: "submitted", responses });
      return { accepted: true };
    },
    async close() {
      for (const agentId of waiting.keys()) finish(agentId, { status: "cancelled" });
      sessions.clear();
      listeners.clear();
      server.closeAllConnections();
      await new Promise<void>((resolve) => server.close(() => resolve()));
      await rm(directory, { recursive: true, force: true });
    },
  };
}
