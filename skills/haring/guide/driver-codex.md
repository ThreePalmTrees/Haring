# The Codex driver

Start with `spawn_agent` because this driver has no `start` program for `haring-agent`.
Use `followup_task` to continue.
Continue a claim check for directly related changes to keep even unreported findings.
Every kind works in the project even if Codex starts in the orchestrator's folder.

Codex shows calls only on completion.
Silence often means a long command.
Check recorded reasoning to identify it.

`workers/codex/agents/<kind>.md` sets limits by instruction.
Every subagent has a shell and `apply_patch`, so only instructions enforce read-only tasks, including QA, and private path limits.
Private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.gemini/`, Haring's Antigravity data folder `~/.local/share/haring-antigravity/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.

Adopted runs keep `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt` without `PROGRESS.md`.
`prompt.md` explains that Codex encrypts the orchestrator's task in its session log.
Read the run with `haring-report`, `haring-transcript` and `haring-stats`.

The installer installs a role only with a saved `codex` model, counting an explicit `auto`, and otherwise prints a skip line and removes only its own generated copy.
There is no built-in default model.
The chief must change no files, never use `apply_patch` and use the shell only to read because Codex cannot enforce a per-agent read-only sandbox.
