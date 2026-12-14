# The codex-cli driver

`haring-agent` starts this worker the same way it starts the OpenCode one: each start is
one `codex exec` turn in the foreground. The prompt is `bin/haring-prompt <kind>`, the kind's
schema in a json fence, then the message, and it is written to Codex's standard input.
`codex` must be on `PATH` and `workers/codex-cli/agents/<kind>.md` must exist.
`workers/codex-cli/agents-config install` has nothing to install: this worker has no
harness-side files, because the rules and the schema travel in the prompt.

The kind's model is the models file's line for the worker and kind, else the `model:` line
of that agent file. `--effort` takes `minimal`, `low`, `medium`, `high` or `xhigh`, the
levels in `workers/codex-cli/efforts`; `haring-agent` refuses any other. No kind ships with
a saved effort, so a run without one goes at the model's own default.

**The sandbox is the kind's limit, and Codex enforces it.** `qa` runs `read-only` and
`worker` runs `workspace-write`, given to `codex exec` as `-s`, and to a resumed or forked
turn as the config value `sandbox_mode`, because `resume` takes no `-s`. So a `qa` turn
cannot change a file whatever its prompt says, and a `worker` turn can. What the kind's
rules say besides that — the client's private paths, where it may read and write — is
prompt text here, not a deny rule: nothing but the sandbox withholds a tool.

**The `chief` runs `read-only` too**, enforced by the sandbox as for qa, and its shell
is for reading only. A chief run gets no `PROGRESS.md` and no instruction to write one.
It has no default model: a launch with no chief models line stops before a run folder
exists.

**`haring-say` cannot reach a running turn.** `codex exec` reads its prompt from standard
input once, before the turn starts, and has no session server that takes a later message.
`workers/codex-cli/steer` exits 1 and says so, so `haring-say` exits 1 for a codex-cli run.
A correction is `haring-kill` and a new run whose prompt carries what the report
established. The same holds for a question: a codex-cli worker can call `haring-ask`, and
the question lands in `ask.jsonl` and reaches you through the pulse, but your answer has no
way back. Treat the question as the end of the run. `workers/codex-cli/stop` has no session
to interrupt either; `haring-kill` still works, because the run's own runner ends the
process it started when it sees the stop request.

**A tool call shows up when it finishes, not when it starts.** `codex exec --json` writes
one JSON object per line, and the start program passes each line into the run's
`events.jsonl` as it arrives. `thread.started` names the thread, `item.started` and
`item.completed` carry the turn's items, and `turn.completed` carries the usage. An item is
shown once, when it completes: a command that runs for four minutes is four minutes of
nothing in the pulse and then one `Bash` line, with its error text when it failed. A file
change shows as `Write` for an added file and `Edit` otherwise, and a message as a line the
worker said. The stream carries no time of its own, so each entry is placed by the moment
the core read it, and Codex reports no cost. The run stops itself after fifteen minutes
with no new event, and a single command that long counts. The report is the last completed
`agent_message`; a turn that failed is `turn.failed` or a top-level `error` line, and that
is where the run's error comes from.

A haring-agent run leaves `prompt.md`, `report.json`, `stats.txt`, `meta`, `PROGRESS.md`,
`events.jsonl` with Codex's own stream as it happens, and `session`, which holds the thread
id a fresh turn wrote. `stderr.txt` is there when Codex wrote anything to standard error. A
continue runs `codex exec fork`, so it gets its own run folder while the run it came from
keeps its transcript. A run whose worker asked you a question leaves `ask.jsonl`.
`said.jsonl` never appears, because no message can be delivered. One stopped with
`haring-kill` also leaves `stopped`.
