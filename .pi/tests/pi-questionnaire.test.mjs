// Run with an installed Pi package (no model calls or credentials required):
// PI_PACKAGE_DIR=/path/to/node_modules/@earendil-works/pi-coding-agent \
//   node --test .pi/tests/pi-questionnaire.test.mjs
import assert from "node:assert/strict";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";
import { dirname, resolve } from "node:path";
import test from "node:test";
import { spawn } from "node:child_process";
import { mkdtemp, writeFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { createInterface } from "node:readline";

const packageDir = process.env.PI_PACKAGE_DIR;
assert.ok(packageDir, "Set PI_PACKAGE_DIR to the installed @earendil-works/pi-coding-agent package directory.");
const { loadExtensions } = await import(pathToFileURL(resolve(packageDir, "dist/core/extensions/loader.js")));
const requirePi = createRequire(resolve(packageDir, "package.json"));
const { visibleWidth } = await import(pathToFileURL(requirePi.resolve("@earendil-works/pi-tui")));
const extensionPath = fileURLToPath(new URL("../extensions/pi-questionnaire.ts", import.meta.url));
const loaded = await loadExtensions([extensionPath], dirname(extensionPath));
assert.deepEqual(loaded.errors, []);
const tools = loaded.extensions[0].tools;
const q = (overrides = {}) => ({ id: "goal", prompt: "Choose a goal", options: ["Build", "Review"], ...overrides });
const json = (value) => JSON.parse(JSON.stringify(value));

function execute(name, params, ctx, signal) {
	return tools.get(name).definition.execute("test-call", params, signal, undefined, ctx);
}

function dialogs(steps, mode = "rpc") {
	const calls = [];
	let index = 0;
	const call = async (method, title, options, config) => {
		const step = steps[index++];
		assert.ok(step, `Unexpected ${method}: ${title}`);
		assert.equal(method, step.method ?? "select");
		const actual = { method, title, options, config };
		calls.push(actual);
		step.check?.(actual);
		return typeof step.reply === "function" ? step.reply(actual) : step.reply;
	};
	return {
		ctx: { mode, hasUI: true, ui: {
			select: (...args) => call("select", ...args),
			input: (...args) => call("input", ...args),
			custom: () => assert.fail("RPC must never call ui.custom"),
		} },
		calls,
		complete: () => assert.equal(index, steps.length, "Unconsumed dialog responses"),
	};
}

function terminal(keys, { after, customResult } = {}) {
	let customCalls = 0;
	return {
		ctx: { mode: "tui", hasUI: true, ui: {
			select: () => assert.fail("Terminal must keep its custom screen"),
			input: () => assert.fail("Terminal must keep its custom editor"),
			custom: async (factory) => {
				customCalls++;
				if (customResult) return customResult();
				let result;
				const tui = { requestRender() {}, terminal: { rows: 40, columns: 80 } };
				const theme = { fg: (_color, text) => text, bg: (_color, text) => text, bold: (text) => text };
				const component = await factory(tui, theme, {}, (value) => { result = value; });
				for (const key of keys) component.handleInput(key);
				after?.(component);
				assert.ok(result, "Terminal did not finish");
				return result;
			},
		} },
		calls: () => customCalls,
	};
}

const nativeKey = Symbol.for("@getpaseo/pi-questionnaire:v1");
function nativeBridge(t, collect) {
	const previous = globalThis[nativeKey];
	globalThis[nativeKey] = { version: 1, collect };
	t.after(() => {
		if (previous === undefined) delete globalThis[nativeKey];
		else globalThis[nativeKey] = previous;
	});
}

test("native Paseo form returns the entire questionnaire once, preserving values and custom commas", async (t) => {
	const controller = new AbortController();
	let calls = 0;
	const ui = dialogs([]);
	nativeBridge(t, async (ctx, questions, signal) => {
		calls++;
		assert.equal(ctx, ui.ctx);
		assert.equal(signal, controller.signal);
		assert.equal(questions.length, 2);
		return JSON.stringify({ status: "submitted", responses: [
			{ selectedOptions: [1], otherText: "" },
			{ selectedOptions: [1, 0], otherText: "custom, text" },
		] });
	});
	const result = await execute("questionnaire", { questions: [
		q({ options: [{ label: "Duplicate", value: "first" }, { label: "Duplicate", value: "second" }] }),
		q({ id: "scope", multiSelect: true }),
	] }, ui.ctx, controller.signal);
	assert.deepEqual(result.details, { answers: { goal: "second", scope: ["Build", "Review", "custom, text"] }, cancelled: false });
	assert.equal(calls, 1);
	ui.complete();
});

test("native single-question tool preserves its public answer contract", async (t) => {
	nativeBridge(t, async () => JSON.stringify({ status: "submitted", responses: [{ selectedOptions: [], otherText: "custom" }] }));
	const result = await execute("question", { question: "Choose", options: [{ label: "Preset" }] }, dialogs([]).ctx);
	assert.deepEqual(result.details, { answer: "custom", question: "Choose", cancelled: false });
});

test("native form abort ignores a late submitted answer", async (t) => {
	const controller = new AbortController();
	nativeBridge(t, async () => {
		controller.abort();
		return JSON.stringify({ status: "submitted", responses: [{ selectedOptions: [0], otherText: "" }] });
	});
	const result = await execute("questionnaire", { questions: [q()] }, dialogs([]).ctx, controller.signal);
	assert.deepEqual(result.details, { answers: {}, cancelled: true });
});

test("native form rejects custom text when Other is disabled", async (t) => {
	nativeBridge(t, async () => JSON.stringify({ status: "submitted", responses: [{ selectedOptions: [], otherText: "custom" }] }));
	await assert.rejects(execute("questionnaire", { questions: [q({ allowOther: false })] }, dialogs([]).ctx), /native questionnaire/i);
});

test("native form dismissal cancels everything without opening fallback dialogs", async (t) => {
	nativeBridge(t, async () => undefined);
	const ui = dialogs([]);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx);
	assert.deepEqual(result.details, { answers: {}, cancelled: true });
	ui.complete();
});

test("terminal does not use an advertised native bridge", async (t) => {
	nativeBridge(t, () => assert.fail("Terminal must keep its tabs"));
	const ui = terminal(["\r"]);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Build");
});

test("older Paseo apps explicitly fall back to standard dialogs", async (t) => {
	nativeBridge(t, async () => JSON.stringify({ status: "unsupported" }));
	const ui = dialogs([{ reply: ({ options }) => options[0] }]);
	const notifications = [];
	ui.ctx.ui.notify = (...args) => notifications.push(args);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Build");
	assert.equal(notifications.length, 1);
	ui.complete();
});

for (const responses of [[], [{ selectedOptions: [9], otherText: "" }], [{ selectedOptions: [0, 0], otherText: "" }], [{ selectedOptions: [0, 1], otherText: "" }], [{ selectedOptions: [], otherText: "" }], [{ selectedOptions: [0], otherText: "extra" }]]) {
	test(`native form rejects invalid answers: ${JSON.stringify(responses)}`, async (t) => {
		nativeBridge(t, async () => JSON.stringify({ status: "submitted", responses }));
		await assert.rejects(execute("questionnaire", { questions: [q()] }, dialogs([]).ctx), /native questionnaire/i);
	});
}

const pick = (index) => ({ reply: ({ options }) => options[index] });
const named = (value) => ({ reply: ({ options }) => {
	assert.ok(options.includes(value), `Missing action ${value}: ${options}`);
	return value;
} });

// Both public tools retain their result contracts and label/value mapping.
test("RPC single question preserves descriptions and stable values", async () => {
	const ui = dialogs([{ reply: ({ options }) => options[0], check: ({ title, options }) => {
		assert.match(title, /Choose/);
		assert.match(options[0], /Build — Make a feature/);
	} }]);
	const result = await execute("question", { question: "Choose", options: [{ label: "Build", value: "feature", description: "Make a feature" }] }, ui.ctx);
	assert.deepEqual(result.details, { answer: "feature", question: "Choose", cancelled: false });
	ui.complete();
});

test("RPC single question accepts Other and trims it", async () => {
	const ui = dialogs([pick(2), { method: "input", reply: "  My goal  " }]);
	const result = await execute("question", { question: "Choose", options: [{ label: "Build" }, { label: "Review" }] }, ui.ctx);
	assert.equal(result.details.answer, "My goal");
	ui.complete();
});

test("RPC empty or dismissed Other returns to choices", async () => {
	const ui = dialogs([pick(2), { method: "input", reply: "   " }, pick(2), { method: "input", reply: undefined }, pick(1)]);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx);
	assert.deepEqual(result.details, { answers: { goal: "Review" }, cancelled: false });
	ui.complete();
});

test("RPC multi-select toggles choices, retains Other, and reviews before submitting", async () => {
	const ui = dialogs([pick(1), pick(0), pick(0), pick(2), { method: "input", reply: "Custom" }, named("Done selecting"), named("Submit answers")]);
	const result = await execute("questionnaire", { questions: [q({ multiSelect: true })] }, ui.ctx);
	assert.deepEqual(result.details, { answers: { goal: ["Review", "Custom"] }, cancelled: false });
	ui.complete();
});

test("RPC multi-select clear removes old choices and custom text", async () => {
	const ui = dialogs([pick(0), pick(2), { method: "input", reply: "Custom" }, named("Clear selection"), pick(1), named("Done selecting"), named("Submit answers")]);
	const result = await execute("questionnaire", { questions: [q({ multiSelect: true })] }, ui.ctx);
	assert.deepEqual(result.details.answers, { goal: ["Review"] });
	ui.complete();
});

test("RPC review can edit earlier answers, replacing a listed answer with Other", async () => {
	const ui = dialogs([pick(0), pick(0), named("Edit 1. Goal"), pick(2), { method: "input", reply: "Custom" }, named("Submit answers")]);
	const result = await execute("questionnaire", { questions: [q({ label: "Goal" }), q({ id: "scope" })] }, ui.ctx);
	assert.deepEqual(result.details, { answers: { goal: "Custom", scope: "Build" }, cancelled: false });
	ui.complete();
});

test("RPC review can replace Other with a listed answer", async () => {
	const ui = dialogs([pick(2), { method: "input", reply: "Custom" }, pick(0), named("Edit 1. Q1"), pick(1), named("Submit answers")]);
	const result = await execute("questionnaire", { questions: [q(), q({ id: "scope" })] }, ui.ctx);
	assert.deepEqual(result.details.answers, { goal: "Review", scope: "Build" });
	ui.complete();
});

test("RPC option labels cannot collide with actions or duplicate labels", async () => {
	const ui = dialogs([pick(1)]);
	const result = await execute("questionnaire", { questions: [q({ options: [{ label: "Other / write your own", value: "first" }, { label: "Other / write your own", value: "second" }] })] }, ui.ctx);
	assert.equal(result.details.answers.goal, "second");
	ui.complete();
});

test("RPC allowOther=false does not offer custom input", async () => {
	const ui = dialogs([{ reply: ({ options }) => { assert.equal(options.length, 2); return options[0]; } }]);
	const result = await execute("questionnaire", { questions: [q({ allowOther: false })] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Build");
	ui.complete();
});

test("RPC free-text-only question works", async () => {
	const ui = dialogs([pick(0), { method: "input", reply: "Write it" }]);
	const result = await execute("questionnaire", { questions: [q({ options: [] })] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Write it");
	ui.complete();
});

test("RPC ignores unrecognized client responses", async () => {
	const ui = dialogs([{ reply: "not a choice" }, pick(0)]);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Build");
	ui.complete();
});

for (const steps of [[{ reply: undefined }], [pick(0), { reply: undefined }], [pick(0), pick(1), { reply: undefined }]]) {
	test(`RPC cancellation after ${steps.length} dialogs is not reported as submitted`, async () => {
		const ui = dialogs(steps);
		const result = await execute("questionnaire", { questions: [q(), q({ id: "scope" })] }, ui.ctx);
		assert.equal(result.details.cancelled, true);
		assert.match(result.content[0].text, /cancelled.*unsubmitted/);
		ui.complete();
	});
}

test("RPC question cancellation keeps its null answer contract", async () => {
	const ui = dialogs([{ reply: undefined }]);
	const result = await execute("question", { question: "Choose", options: [{ label: "Build" }] }, ui.ctx);
	assert.equal(result.details.answer, null);
	assert.equal(result.details.cancelled, true);
	ui.complete();
});

test("RPC pre-aborted calls never open a dialog", async () => {
	const ui = dialogs([]);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx, AbortSignal.abort());
	assert.equal(result.details.cancelled, true);
	ui.complete();
});

test("RPC propagates abort signals and ignores a late answer", async () => {
	const controller = new AbortController();
	const ui = dialogs([{ reply: ({ options, config }) => {
		assert.equal(config.signal, controller.signal);
		controller.abort();
		return options[0];
	} }]);
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx, controller.signal);
	assert.deepEqual(result.details, { answers: {}, cancelled: true });
	ui.complete();
});

for (const mode of ["print", "json"]) {
	for (const name of ["question", "questionnaire"]) {
		test(`${mode} ${name} fails clearly without inventing an answer`, async () => {
			const ctx = { mode, hasUI: false, ui: new Proxy({}, { get() { assert.fail("Headless mode must not prompt"); } }) };
			const result = await execute(name, name === "question" ? { question: "Choose", options: [] } : { questions: [q()] }, ctx);
			assert.equal(result.isError, true);
			assert.equal(result.details.cancelled, true);
			assert.match(result.content[0].text, /RPC client/);
		});
	}
}

test("invalid questionnaires fail before any UI opens", async () => {
	const ui = dialogs([]);
	for (const questions of [[q({ id: "" })], [q(), q()], [q({ options: [], allowOther: false })]]) {
		await assert.rejects(execute("questionnaire", { questions }, ui.ctx));
	}
	assert.equal((await execute("questionnaire", { questions: [] }, ui.ctx)).isError, true);
	ui.complete();
});

test("question IDs such as __proto__ remain own answer keys", async () => {
	for (const ctx of [dialogs([pick(0)]).ctx, terminal(["\r"]).ctx]) {
		const result = await execute("questionnaire", { questions: [q({ id: "__proto__" })] }, ctx);
		assert.equal(Object.hasOwn(result.details.answers, "__proto__"), true);
		assert.equal(result.details.answers.__proto__, "Build");
	}
});

test("terminal single-choice screen stays custom and maps stable values", async () => {
	const ui = terminal(["\u001b[B", "\r"]);
	const result = await execute("question", { question: "Choose", options: [{ label: "Build", value: "feature" }, { label: "Review", value: "review" }] }, ui.ctx);
	assert.equal(result.details.answer, "review");
	assert.equal(ui.calls(), 1);
});

test("terminal tabs, review, and editing preserve answers", async () => {
	const ui = terminal(["\r", "\u001b[B", "\r", "\t", "\u001b[B", "\r", "\t", "\r"]);
	const result = await execute("questionnaire", { questions: [q(), q({ id: "scope" })] }, ui.ctx);
	assert.deepEqual(json(result.details), { answers: { goal: "Review", scope: "Review" }, cancelled: false });
});

test("terminal multi-select still uses Space toggles and explicit submission", async () => {
	const ui = terminal([" ", "\u001b[B", " ", "\r", "\r"]);
	const result = await execute("questionnaire", { questions: [q({ multiSelect: true })] }, ui.ctx);
	assert.deepEqual(json(result.details), { answers: { goal: ["Build", "Review"] }, cancelled: false });
});

test("terminal Other replaces an earlier single selection", async () => {
	const ui = terminal(["\r", "\r", "\t", "\u001b[B", "\u001b[B", "\r", "Custom", "\r", "\t", "\r"]);
	const result = await execute("questionnaire", { questions: [q(), q({ id: "scope" })] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Custom");
});

test("terminal listed option replaces an earlier Other answer", async () => {
	const ui = terminal(["\u001b[B", "\u001b[B", "\r", "Custom", "\r", "\r", "\t", "\u001b[A", "\r", "\t", "\r"]);
	const result = await execute("questionnaire", { questions: [q(), q({ id: "scope" })] }, ui.ctx);
	assert.equal(result.details.answers.goal, "Review");
});

test("terminal render fits a phone-width terminal and includes descriptions", async () => {
	const ui = terminal(["\u001b"], { after(component) {
		const lines = component.render(30);
		assert.ok(lines.every((line) => visibleWidth(line) <= 30));
		assert.match(lines.join("\n"), /description/);
	} });
	const result = await execute("questionnaire", { questions: [q({ options: [{ label: "A long option for wrapping", description: "Long description for wrapping" }] })] }, ui.ctx);
	assert.equal(result.details.cancelled, true);
});

test("terminal abort closes its screen", async () => {
	const controller = new AbortController();
	const ui = terminal([], { after() { controller.abort(); } });
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx, controller.signal);
	assert.equal(result.details.cancelled, true);
});

test("missing terminal custom result is safely cancelled", async () => {
	const ui = terminal([], { customResult: () => undefined });
	const result = await execute("questionnaire", { questions: [q()] }, ui.ctx);
	assert.equal(result.details.cancelled, true);
});

// Exercise real Pi RPC serialization in a disposable child, without an LLM call.
// The command runs the registered tool directly; ui.select/input are Pi's real
// implementation, not mocks. This is the transport Paseo consumes.
test("real Pi RPC emits standard dialogs and receives submitted answers", { timeout: 15000 }, async (t) => {
	const dir = await mkdtemp(resolve(tmpdir(), "pi-questionnaire-rpc-"));
	t.after(() => rm(dir, { recursive: true, force: true }));
	const fixture = resolve(dir, "smoke.ts");
	await writeFile(fixture, `
		import questionnaire from ${JSON.stringify(extensionPath)};
		export default function (pi) {
			const definitions = new Map();
			questionnaire({ registerTool(tool) { definitions.set(tool.name, tool); pi.registerTool(tool); } });
			pi.registerCommand("questionnaire-smoke", { handler: async (_args, ctx) => {
				const result = await definitions.get("questionnaire").execute("smoke", {
					questions: [
						{ id: "goal", prompt: "Goal?", options: [{ label: "Build", value: "feature" }] },
						{ id: "scope", prompt: "Scope?", options: ["Code", "Tests"], multiSelect: true },
					],
				}, undefined, undefined, ctx);
				pi.sendMessage({ customType: "questionnaire-smoke-result", content: JSON.stringify(result), display: true });
			} });
		}
	`);
	const child = spawn(process.execPath, [resolve(packageDir, "dist/cli.js"),
		"--mode", "rpc", "--agent-dir", resolve(dir, "agent"), "--no-session", "--no-extensions",
		"--no-skills", "--no-prompt-templates", "--no-context-files", "--no-mcp", "--offline", "-e", fixture,
	], { cwd: dir, stdio: ["pipe", "pipe", "pipe"] });
	// Always reap our disposable child, including failed assertions and timeouts.
	const exited = new Promise((done) => child.once("exit", done));
	t.after(async () => { child.kill("SIGTERM"); await exited; });
	let stderr = "";
	child.stderr.on("data", (chunk) => { stderr += chunk; });
	const steps = [
		pick(0), pick(0), pick(2), { method: "input", reply: "Docs" },
		named("Done selecting"), named("Submit answers"),
	];
	let index = 0;
	const requests = [];
	const lines = createInterface({ input: child.stdout });
	t.after(() => lines.close());
	const completed = new Promise((done, reject) => {
		child.once("error", reject);
		child.once("exit", (code) => reject(new Error(`Pi exited before its result (${code}): ${stderr}`)));
		lines.on("line", (line) => {
			try {
				const event = JSON.parse(line);
				if (event.type === "extension_ui_request") {
					assert.ok(["select", "input"].includes(event.method));
					assert.ok(event.id);
					assert.ok(!requests.some((request) => request.id === event.id));
					requests.push(event);
					const step = steps[index++];
					assert.ok(step, `Unexpected RPC dialog ${event.title}`);
					assert.equal(event.method, step.method ?? "select");
					const value = typeof step.reply === "function" ? step.reply(event) : step.reply;
					child.stdin.write(JSON.stringify({ type: "extension_ui_response", id: event.id, value }) + "\n");
				} else if (event.type === "message_end" && event.message?.customType === "questionnaire-smoke-result") {
					done(JSON.parse(event.message.content));
				} else if (event.type === "response" && event.success === false) {
					reject(new Error(event.error));
				}
			} catch (error) { reject(error); }
		});
	});
	child.stdin.write(JSON.stringify({ type: "prompt", id: "smoke", message: "/questionnaire-smoke" }) + "\n");
	const result = await completed;
	assert.equal(index, steps.length);
	assert.deepEqual(result.details, { answers: { goal: "feature", scope: ["Code", "Docs"] }, cancelled: false });
});
