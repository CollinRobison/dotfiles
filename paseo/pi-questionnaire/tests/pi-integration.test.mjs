import assert from "node:assert/strict";
import { pathToFileURL, fileURLToPath } from "node:url";
import { resolve, dirname } from "node:path";
import test from "node:test";
import { createBridge } from "../server/bridge.ts";

const packageDir = process.env.PI_PACKAGE_DIR;
test("actual Pi extension uses personal plugin socket, returns lossless values, and cancels", { skip: !packageDir }, async (t) => {
  const { loadExtensions } = await import(pathToFileURL(resolve(packageDir, "dist/core/extensions/loader.js")));
  const extensionPath = fileURLToPath(new URL("../../../.pi/extensions/pi-questionnaire.ts", import.meta.url));
  const loaded = await loadExtensions([extensionPath], dirname(extensionPath));
  assert.deepEqual(loaded.errors, []);
  const tool = loaded.extensions[0].tools.get("questionnaire").definition;
  const bridge = await createBridge();
  t.after(() => bridge.close());
  const env = bridge.session("integration-agent");
  const previous = Object.fromEntries(Object.keys(env).map((key) => [key, process.env[key]]));
  Object.assign(process.env, env);
  t.after(() => { for (const [key, value] of Object.entries(previous)) {
    if (value === undefined) delete process.env[key]; else process.env[key] = value;
  } });
  const ctx = { mode: "rpc", hasUI: true, ui: {
    select() { assert.fail("Plugin must not open sequential select dialogs"); },
    custom() { assert.fail("RPC must not invoke terminal UI"); },
  } };
  const questions = [
    { id: "goal", prompt: "Choose", options: [{ label: "Same", value: "first" }, { label: "Same", value: "second" }] },
    { id: "scope", prompt: "Scope", options: ["Server", "App"], multiSelect: true },
  ];
  const stop = bridge.watch("integration-agent", (pending) => {
    if (!pending) return;
    bridge.answer("integration-agent", pending.id, [
      { selectedOptions: [1], otherText: "" }, { selectedOptions: [1, 0], otherText: "custom, text" },
    ]);
  });
  const result = await tool.execute("test", { questions }, undefined, undefined, ctx);
  assert.deepEqual(result.details, { answers: { goal: "second", scope: ["Server", "App", "custom, text"] }, cancelled: false });
  stop();
  bridge.watch("integration-agent", (pending) => { if (pending) bridge.answer("integration-agent", pending.id, null); });
  assert.deepEqual((await tool.execute("test", { questions }, undefined, undefined, ctx)).details, { answers: {}, cancelled: true });
});
