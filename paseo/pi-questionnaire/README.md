# Personal Paseo questionnaire plugin

Companion to [the Pi extension](../../.pi/extensions/pi-questionnaire.ts). Adds a native chat form with question tabs, multi-select, custom answers, and one final Submit. No Paseo fork or upstream patch is required.

## Install

Requires macOS or Linux, Node 22.18+ for the tests, and Paseo app and daemon 0.23.2+. Install the dotfiles Pi configuration first, then enable plugins in Paseo Settings → Plugins and run:

```bash
paseo plugin install /absolute/path/to/dotfiles/paseo/pi-questionnaire
```

For the macOS bundled CLI, use `/Applications/Paseo.app/Contents/Resources/bin/paseo` if `paseo` is not on PATH. Open a fresh Pi agent after installation. Existing running turns are not interrupted; Paseo applies launch-environment changes when it can safely reopen an idle session.

The plugin is installed only on the selected daemon. It is not published to a registry. Source edits require `paseo plugin reload pi-questionnaire`; do not restart the daemon.

## Behavior and limits

The server hook injects a per-agent socket path and random session credential into interactive Pi launches. The matching Pi extension posts the complete questionnaire to that private Unix socket. The client renders the form in the chat footer and submits structured option indices and custom text through Owner-only plugin RPCs. Socket directories have mode `0700`; sockets have mode `0600`. No network listener or external service is used.

All questions must be answered before Submit is enabled. Switching question tabs preserves answers. Cancelling or aborting a tool discards the form without submitting partial answers. Simultaneous questionnaires on different agents are independent; a second pending questionnaire on the same agent is rejected. Reopening a chat receives any still-pending questions, but unsent edits are client-local and reset if the form unmounts. Responses are validated again on the server and in Pi.

This form is not a Paseo permission request, so the agent can still display its normal running indicator while waiting for input. The plugin supports the owner's personal setup, not collaborator accounts. Terminal Pi never uses the socket. Other RPC clients without the injected environment retain the standard select/input fallback. An agent with a stale plugin socket reports an error; open a fresh agent instead of silently repeating a possibly submitted form.

## Validate

```bash
cd paseo/pi-questionnaire
npm ci
npx playwright install chromium
npm run typecheck
PI_PACKAGE_DIR=/path/to/node_modules/@earendil-works/pi-coding-agent npm test
```

The suite tests private socket permissions, authorization, answer validation, cancellation, concurrent requests, reconnects and shutdown. A headless Chromium test exercises the actual React Native Web form at phone width. With `PI_PACKAGE_DIR`, an integration test loads the actual dotfiles extension through Pi and submits through the socket. That integration test is skipped if Pi is not supplied. All dependencies are development-only; Paseo supplies runtime packages.

To disable or uninstall:

```bash
paseo plugin disable pi-questionnaire
paseo plugin remove pi-questionnaire
```

Disabling cancels pending forms. Existing agents may need a fresh session to remove the old socket environment. The dotfiles source remains intact.
