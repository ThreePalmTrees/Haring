# The OpenCode driver

Never add `Quick: ` or the `haring-meta` block yourself.
`haring-agent` adds `Quick: ` to every task and the block only on fresh runs.
Continuations already have it.
No kind ships with saved effort.
`--model` bypasses saved effort.
A continuation keeps its effort.
There is no built-in default model; a role with no saved model is not set.
OpenCode takes low, high and max as model variants.
A level is checked against the model's own levels, read from the OpenCode server through `workers/opencode/variants`.
When the server cannot answer, `workers/opencode/efforts` is used with a warning.

For QA run `haring-agent qa <workdir> <prompt-file>` and follow the watcher as usual.
Name the kind on every `haring-agent` continuation, because it sets the run's limits even if it changes; a narrowed run keeps its own tool list.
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
`haring-agent --tools` adds session rules that deny every tool, allow each kept tool, and copy every inherited non-allow rule matching a kept tool, so new tools stay denied and private-path denies still win.
`external_directory` stays denied, so a narrowed run reads only inside its workdir.
A narrowed launch is refused when the workdir holds a symlink pointing outside it; hard links are not detected, so a workdir must not contain hard links to private files.
A setup failure stops the launch instead of falling back to an unnarrowed run.
A narrowed continue rebuilds the rules from the kind named on the continue, forks through the API, and reads the rules back before running.
`haring-agent --untrusted-instructions` is an opt-in opencode-only launch flag that refuses a workdir whose tree or ancestor folders up to `$HOME` hold an `AGENTS.md` or OpenCode config; default launches read instructions, and `--tools` does not remove them.
`worker` and `qa` get `Read`, `Glob`, `Grep` and a shell.
`worker` also gets edit tools.
QA has none so it reports defects without fixing them.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
Private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.gemini/`, Haring's Antigravity data folder `~/.local/share/haring-antigravity/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.
Global settings deny reads and edits there unless project settings override them.
Shell rules match command text, so they catch accidental access but can miss paths built at runtime.
OpenCode otherwise allows external access including sibling repositories and `/tmp`.
Only worker rules exclude Haring's source on other projects.

The `chief` gets only `Read`, `Glob` and `Grep`, no shell or edits.
It gets no `PROGRESS.md` or instruction to write one.
Without a saved model or a one-launch `--model`, launch stops before creating a run folder and asks the client for its driver and model.

Runs keep `prompt.md`, `report.json`, `stats.txt`, `meta` and live `events.jsonl`.
Only nonempty `stderr.txt` remains.
`worker` and `qa` append to `PROGRESS.md`, giving their method first so you can intervene before work starts.
`ask.jsonl` timestamps questions and `said.jsonl` timestamps delivered `haring-say` messages.
A killed run retains its questions, progress and events.
`haring-kill` leaves `stopped` to distinguish a deliberate stop from a crash.
`haring-agent --data` (opencode only) gives the run its own `schema.json` with the kind's schema plus a required top-level `data` object, checked and retried like the report; `haring-report` prints it whole (machine location `structured_output.data`).

For a slow run, read `PROGRESS.md` first, then the live `events.jsonl` stream the watcher reads.
API retries appear as `api_retry` lines, and calls appear only on completion, so silence often means a long command.

- Repeated identical calls mean a loop.
  Stop with `haring-kill` and restate the task in a fresh run, naming the loop.
- Unrelated reads suggest an unclear or oversized task.
- Let large tasks making steady progress finish and split them next time.
- With few calls and no new events from a live worker, check the last reasoning and progress line for a long thought, command or unresponsive endpoint.
  Wait because the run stops after 15 minutes of observed silence, even during one command.
  Supply the design next time.
- When the process ends, read the report.

The runner starts `/usr/bin/caffeinate -i` while a run is live to stop idle sleep; closing the lid on battery still sleeps, so keep the lid open or the charger in for long jobs.
A gap over 60 seconds between the watchdog's 15-second checks is recorded in `<run>/gaps` and not counted as silence; `haring-watch` prints a line saying the run was not observed from X to Y (the machine was probably asleep).
