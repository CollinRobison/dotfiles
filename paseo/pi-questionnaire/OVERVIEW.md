# Pi questionnaire

Personal companion to the dotfiles Pi questionnaire extension. Shows one form in the Paseo chat with revisitable question tabs, retained selections and custom text, and a single final submission. Terminal Pi keeps its existing questionnaire UI.

Requires Paseo app and daemon 0.23.2 or newer, macOS or Linux, and the matching dotfiles Pi extension. Open a fresh Pi agent after installation. The form is Owner-only and uses a private local Unix socket; no questionnaire data goes to an external service. Cancelling, stopping Pi, or unloading the plugin discards the pending submission.
