import assert from "node:assert/strict";
import { createServer } from "node:http";
import { build } from "esbuild";
import { chromium } from "playwright";
import test from "node:test";

// Real component, React, React Query and React Native Web; only the host RPC/subscription hooks are mocked.
test("tabbed native form retains choices, validates all questions, and submits once", async (t) => {
  const mockHost = `
    import { useEffect } from 'react';
    export function useRpc() { return async (value) => { globalThis.submissions.push(value); return {accepted:true}; }; }
    export function useSubscription(contract, input, receive) {
      useEffect(() => { receive(globalThis.pending); }, []);
      return {status:'live'};
    }
  `;
  const bundle = await build({
    stdin: { contents: `
      import React from 'react';
      import { createRoot } from 'react-dom/client';
      import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
      import { QuestionnaireFooter } from './client/questionnaire';
      globalThis.submissions = [];
      globalThis.pending = {id:'form-1',questions:[
        {id:'goal',label:'Goal',prompt:'Choose a goal',options:[{value:'first',label:'Build'},{value:'second',label:'Review'}],multiSelect:false,allowOther:true},
        {id:'scope',label:'Scope',prompt:'Choose scope',options:[{value:'a',label:'Server'},{value:'b',label:'App'}],multiSelect:true,allowOther:true},
        {id:'finish',label:'Finish',prompt:'Final choice',options:[{value:'yes',label:'Ready'}],multiSelect:false,allowOther:false}
      ]};
      const theme={colors:{foreground:'#eee',foregroundMuted:'#aaa',surface1:'#222',surface2:'#333'},fontSize:{base:14,sm:12}};
      createRoot(document.getElementById('root')).render(<QueryClientProvider client={new QueryClient()}><QuestionnaireFooter agentId='agent-one' theme={theme} layout={{compact:true}} /></QueryClientProvider>);
    `, resolveDir: process.cwd(), loader: "tsx" },
    bundle: true, write: false, format: "iife", platform: "browser",
    alias: { "react-native": "react-native-web" },
    define: { "process.env.NODE_ENV": '"test"', "__DEV__": "false" },
    plugins: [{ name: "host", setup(build) {
      build.onResolve({ filter: /^@getpaseo\/plugin\/client$/ }, () => ({ path: "host", namespace: "host" }));
      build.onLoad({ filter: /.*/, namespace: "host" }, () => ({ contents: mockHost, loader: "js", resolveDir: process.cwd() }));
    } }],
  });
  const server = createServer((req, res) => {
    if (req.url === "/bundle.js") res.writeHead(200, { "content-type": "text/javascript" }).end(bundle.outputFiles[0].text);
    else res.writeHead(200, { "content-type": "text/html" }).end('<html><body style="background:#111"><div id="root"></div><script src="/bundle.js"></script></body></html>');
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  t.after(() => new Promise((resolve) => server.close(resolve)));
  const browser = await chromium.launch({ headless: true });
  t.after(() => browser.close());
  const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.goto(`http://127.0.0.1:${server.address().port}`);
  const submit = page.getByRole("button", { name: "Submit all answers" });
  await submit.waitFor();
  assert.equal(await submit.isDisabled(), true);
  await page.getByRole("radio", { name: /Build/ }).click();
  await page.getByRole("tab", { name: "Scope" }).click();
  await page.getByRole("checkbox", { name: /Server/ }).click();
  await page.getByRole("checkbox", { name: /App/ }).click();
  await page.getByRole("textbox", { name: "Other / write your own" }).fill("custom, text");
  await page.getByRole("tab", { name: /Goal/ }).click();
  assert.equal(await page.getByRole("radio", { name: /Build/ }).getAttribute("aria-checked"), "true");
  await page.getByRole("textbox", { name: "Other / write your own" }).fill("Instead");
  assert.equal(await page.getByRole("radio", { name: /Build/ }).getAttribute("aria-checked"), "false");
  await page.getByRole("radio", { name: /Review/ }).click();
  assert.equal(await page.getByRole("textbox").inputValue(), "");
  await page.getByRole("tab", { name: /Scope/ }).click();
  assert.equal(await page.getByRole("checkbox", { name: /Server/ }).getAttribute("aria-checked"), "true");
  assert.equal(await page.getByRole("textbox").inputValue(), "custom, text");
  assert.equal(await submit.isDisabled(), true);
  await page.getByRole("tab", { name: "Finish" }).click();
  assert.equal(await page.getByRole("textbox").count(), 0);
  await page.getByRole("radio", { name: /Ready/ }).click();
  await submit.click();
  const submissions = await page.evaluate(() => globalThis.submissions);
  assert.deepEqual(submissions, [{ agentId: "agent-one", id: "form-1", responses: [
    { selectedOptions: [1], otherText: "" },
    { selectedOptions: [0, 1], otherText: "custom, text" },
    { selectedOptions: [0], otherText: "" },
  ] }]);
  assert.deepEqual(errors, []);
});
