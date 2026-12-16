# The OpenCode driver

Never add `Quick: ` or the `haring-meta` block yourself.
`haring-agent` adds `Quick: ` to every task and the block only on fresh runs.
Continuations already have it.
No kind ships with saved effort.
`--model` bypasses saved effort.
A continuation keeps its effort.
Every kind except chief defaults to `opencode-go/deepseek-v4.1-flash`.
OpenCode takes low, high and max as model variants.
Use low only for one fact from one file, never for several numbered questions.
On `glm-5.3-flash` under Claude Code, low answered a single fact twice as fast but failed on several questions.
Other models may differ.

For QA run `haring-agent qa <workdir> <prompt-file>` and follow the pulse as usual.
On `haring-agent` continuations, name the kind to set tools even if it differs from the original.
The new run folder keeps its own fork so you can continue the original again.
Without fork support both runs share the resumed session's transcript.
Continue a claim check for directly related changes to retain unreported findings.

Steer an active worker with `haring-say <run-folder> "<message>"` for a correction it can apply without restarting.
The worker takes the message at its next step and answers before finishing.
Exit 0 means delivered, 1 means delivery failed or the run ended and 2 means incorrect usage.
Workers cannot call `haring-say` or `haring-kill`.
Answer worker questions promptly with `haring-say` because the worker reports blocked when independent work runs out.
Stop a wrong task with `haring-kill` to avoid wasting more work.

Each kind runs in the project as `workers/opencode/agents/<kind>.md`.
Deny rules remove tools.
`worker` and `qa` get `Read`, `Glob`, `Grep` and a shell.
`worker` also gets edit tools.
QA has none so it reports defects without fixing them.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
Private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.
Global settings deny reads and edits there unless project settings override them.
Shell rules match command text, so they catch accidental access but can miss paths built at runtime.
OpenCode otherwise allows external access including sibling repositories and `/tmp`.
Only worker rules exclude Haring's source on other projects.

The `chief` gets only `Read`, `Glob` and `Grep`, no shell or edits.
It gets no `PROGRESS.md` or instruction to write one.
Without a saved chief model, launch stops before creating a run folder.

Runs keep `prompt.md`, `report.json`, `stats.txt`, `meta` and live `events.jsonl`.
Only nonempty `stderr.txt` remains.
`worker` and `qa` append to `PROGRESS.md`, giving their method first so you can intervene before work starts.
`ask.jsonl` timestamps questions and `said.jsonl` timestamps delivered `haring-say` messages.
A killed run retains its questions, progress and events.
`haring-kill` leaves `stopped` to distinguish a deliberate stop from a crash.

For a slow run, read `PROGRESS.md` first, then the live `events.jsonl` stream the pulse reads.
API retries are silent and calls appear only on completion, so silence often means a long command.

- Repeated identical calls mean a loop.
  Stop with `haring-kill` and restate the task in a fresh run, naming the loop.
- Unrelated reads suggest an unclear or oversized task.
- Let large tasks making steady progress finish and split them next time.
- With few calls and no new events from a live worker, check the last reasoning and progress line for a long thought, command or unresponsive endpoint.
  Wait because the run stops after 15 minutes without events, even during one command.
  Supply the design next time.
- When the process ends, read the report.
