# The codex-cli driver

Like OpenCode, this driver runs one foreground turn per `haring-agent` start, using `codex exec`.
Codex receives the prompt unchanged on standard input, including the kind's rules and report schema.
`codex` must be on `PATH` and `workers/codex-cli/agents/<kind>.md` must exist.
`workers/codex-cli/agents-config install` installs no files because the rules and schema travel in the prompt.

The models file's worker and kind entry overrides the agent's `model:` line, except that a chief needs a saved model.
`--effort` takes `minimal`, `low`, `medium`, `high` or `xhigh`, the levels in `workers/codex-cli/efforts`; `haring-agent` refuses any other.
No kind ships with a saved effort, so a run without one goes at the model's own default.

**The sandbox is the kind's limit, and Codex enforces it.**
`qa` runs `read-only` and `worker` runs `workspace-write`, given to `codex exec` as `-s`, and to a resumed or forked turn as the config value `sandbox_mode`, because `resume` takes no `-s`.
So a `qa` turn cannot change a file whatever its prompt says, and a `worker` turn can.
Only the sandbox restricts tools.
The kind's other limits, including private paths and where it may read and write, are prompt instructions.

**The `chief` runs `read-only` too**, enforced by the sandbox as for qa, and its shell is for reading only.
A chief run gets no `PROGRESS.md` and no instruction to write one.
It has no default model: a launch with no chief models line stops before a run folder exists.

**`haring-say` cannot reach a running turn.**
`codex exec` reads standard input once before the turn and has no session server for later messages.
`workers/codex-cli/steer` exits 1 and says so, so `haring-say` exits 1 for a codex-cli run.
A correction is `haring-kill` and a new run whose prompt carries what the report established.
A codex-cli worker can call `haring-ask`.
The pulse shows you the question from `ask.jsonl`, but your answer cannot reach the worker.
Treat the question as the end of the run.
`workers/codex-cli/stop` has no session to interrupt.
On a `haring-kill` request, the runner ends the process it started.

**A tool call shows up when it finishes, not when it starts.**
`codex exec --json` writes one JSON object per line, and the start program passes each line into the run's `events.jsonl` as it arrives.
`thread.started` names the thread, `item.started` and `item.completed` carry the turn's items, and `turn.completed` carries the usage.
Each item appears once.
A four-minute command produces four quiet minutes, then one `Bash` line with any failure text.
A file change shows as `Write` for an added file and `Edit` otherwise, and a message as a line the worker said.
The stream has no timestamps, so the core records when it read each entry.
Codex reports no cost.
The run stops itself after fifteen minutes with no new event, and a single command that long counts.
The report is the last completed `agent_message`; a turn that failed is `turn.failed` or a top-level `error` line, and that is where the run's error comes from.

A `haring-agent` run leaves `prompt.md`, `report.json`, `stats.txt`, `meta` and Codex's live stream in `events.jsonl`.
`session` holds a fresh turn's thread id.
Only `worker` and `qa` get `PROGRESS.md`.
`stderr.txt` is there when Codex wrote anything to standard error.
A continue runs `codex exec fork`, so it gets its own run folder while the run it came from keeps its transcript.
A run whose worker asked you a question leaves `ask.jsonl`.
`said.jsonl` never appears, because no message can be delivered.
One stopped with `haring-kill` also leaves `stopped`.
