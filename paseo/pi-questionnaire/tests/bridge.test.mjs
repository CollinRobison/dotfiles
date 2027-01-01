import assert from "node:assert/strict";
import { request } from "node:http";
import { stat } from "node:fs/promises";
import test from "node:test";
import { createBridge } from "../server/bridge.ts";
import { validResponse } from "../shared/questionnaire.ts";

const question = { id: "goal", label: "Goal", prompt: "Choose", options: [{ value: "a", label: "Same" }, { value: "b", label: "Same" }], multiSelect: false, allowOther: true };
const post = (env, questions = [question], { signal, token = env.PI_QUESTIONNAIRE_TOKEN } = {}) => new Promise((resolve, reject) => {
  const req = request({ socketPath: env.PI_QUESTIONNAIRE_SOCKET, path: "/collect", method: "POST", signal,
    headers: { "x-agent-id": env.PI_QUESTIONNAIRE_AGENT, authorization: `Bearer ${token}` } }, (res) => {
    let body = "";
    res.on("data", (chunk) => { body += chunk; });
    res.on("end", () => resolve({ status: res.statusCode, body: body ? JSON.parse(body) : null }));
  });
  req.on("error", reject);
  req.end(JSON.stringify(questions));
});
async function setup(t) {
  const bridge = await createBridge();
  t.after(() => bridge.close());
  return { bridge, env: bridge.session("agent-one") };
}
function nextPending(bridge, agentId = "agent-one") {
  return new Promise((resolve) => {
    const stop = bridge.watch(agentId, (pending) => { if (pending) { queueMicrotask(() => stop()); resolve(pending); } });
  });
}

test("socket is private; refresh preserves session credentials", async (t) => {
  const { bridge, env } = await setup(t);
  assert.deepEqual(bridge.session("agent-one"), env);
  assert.equal((await stat(env.PI_QUESTIONNAIRE_SOCKET)).mode & 0o777, 0o600);
});
test("reject unauthorized and malformed requests", async (t) => {
  const { env } = await setup(t);
  assert.equal((await post(env, [question], { token: "incorrect" })).status, 403);
  assert.equal((await post(env, [])).status, 400);
  assert.equal((await post(env, [question, question])).status, 400);
});
test("one complete submission preserves indices, duplicates, and custom commas", async (t) => {
  const { bridge, env } = await setup(t);
  const ready = nextPending(bridge);
  const result = post(env, [question, { ...question, id: "scope", multiSelect: true }]);
  const pending = await ready;
  const responses = [{ selectedOptions: [1], otherText: "" }, { selectedOptions: [1, 0], otherText: "custom, text" }];
  assert.deepEqual(bridge.answer("agent-one", pending.id, responses), { accepted: true });
  assert.deepEqual(await result, { status: 200, body: { status: "submitted", responses } });
  assert.deepEqual(bridge.answer("agent-one", pending.id, responses), { accepted: false });
});
test("reject partial and invalid submissions without losing the pending form", async (t) => {
  const { bridge, env } = await setup(t);
  const ready = nextPending(bridge);
  const result = post(env);
  const pending = await ready;
  assert.throws(() => bridge.answer("agent-one", pending.id, []), /valid answer/);
  assert.throws(() => bridge.answer("agent-one", pending.id, [{ selectedOptions: [5], otherText: "" }]), /valid answer/);
  assert.deepEqual(bridge.answer("another-agent", pending.id, null), { accepted: false });
  bridge.answer("agent-one", pending.id, null);
  assert.equal((await result).body.status, "cancelled");
});
test("reconnect receives current form; concurrent collect cannot replace it", async (t) => {
  const { bridge, env } = await setup(t);
  const ready = nextPending(bridge);
  const result = post(env);
  const pending = await ready;
  assert.deepEqual(await nextPending(bridge), pending);
  assert.equal((await post(env)).status, 409);
  bridge.closeAgent("agent-one");
  assert.equal((await result).body.status, "cancelled");
  assert.equal((await post(env)).status, 403);
});
test("tool abort clears pending form", async (t) => {
  const { bridge, env } = await setup(t);
  const controller = new AbortController();
  const ready = nextPending(bridge);
  const result = post(env, [question], { signal: controller.signal });
  const rejected = assert.rejects(result, /abort/i);
  await ready;
  const cleared = new Promise((resolve) => bridge.watch("agent-one", (pending) => { if (!pending) resolve(); }));
  controller.abort();
  await rejected;
  await cleared;
});
test("plugin shutdown cancels outstanding forms and removes socket", async () => {
  const bridge = await createBridge();
  const env = bridge.session("agent-one");
  const ready = nextPending(bridge);
  const result = post(env);
  await ready;
  await bridge.close();
  assert.equal((await result).body.status, "cancelled");
  await assert.rejects(stat(env.PI_QUESTIONNAIRE_SOCKET), { code: "ENOENT" });
});
for (const [label, q, response, expected] of [
  ["required", question, { selectedOptions: [], otherText: " " }, false],
  ["duplicate selection", question, { selectedOptions: [0, 0], otherText: "" }, false],
  ["single plus custom", question, { selectedOptions: [0], otherText: "custom" }, false],
  ["single choice", question, { selectedOptions: [1], otherText: "" }, true],
  ["disabled Other", { ...question, allowOther: false }, { selectedOptions: [], otherText: "custom" }, false],
  ["multi plus custom", { ...question, multiSelect: true }, { selectedOptions: [0, 1], otherText: "custom, text" }, true],
]) test(label, () => assert.equal(validResponse(q, response), expected));
