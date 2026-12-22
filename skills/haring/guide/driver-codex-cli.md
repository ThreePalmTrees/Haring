# The codex-cli driver

Each `haring-agent` launch runs one foreground `codex exec` turn.
It needs `codex` on `PATH` and `workers/codex-cli/agents/<kind>.md`.
`workers/codex-cli/agents-config install` installs nothing because stdin carries the prompt, rules and schema.

Never add `Quick: ` or the `haring-meta` block yourself.
`haring-agent` adds `Quick: ` to every task and the block only on fresh runs.
Continuations already have it.
No kind ships with saved effort.
`--model` bypasses saved effort.
A continuation keeps its effort.
A saved `<worker> <kind>` line in `<haring-root>/models` supplies the model; there is no built-in default model.
`--effort` accepts only `minimal`, `low`, `medium`, `high` or `xhigh` from `workers/codex-cli/efforts`.
Its effort levels come from `workers/codex-cli/efforts` only.

Codex enforces `workspace-write` for `worker` and `supervisor` and `read-only` for `qa` and `chief`, regardless of prompt.
`--tools` narrows a run to the neutral tools `read`, `shell` and `edit`; a list must keep both `read` and `shell` because Codex cannot drop its shell.
A narrowed `worker` without `edit` uses the read-only sandbox on fresh and resumed turns, while a `worker` with `edit` uses `workspace-write`; `qa` and `chief` stay read-only.
A headless supervisor keeps `workspace-write` without network even without `edit`, because its queue requests and `haring-ask` questions need writes.
With `edit`, `start` adds only the run folder and the project's `.haring` as writable roots when they lie outside the workdir, and a run with `edit` may also write the repository's git folders, hooks and config included.
Without `edit`, `start` starts Codex with its working folder set to the project's `.haring` folder on fresh, resumed and forked turns, in the same workspace-write sandbox without network, so requests and questions can be written while project files stay read-only; the prompt names the project folder.
`workers/codex-cli/start` stays outside the sandbox while `codex exec` runs inside it. For the supervisor kind it serves a queue request bridge in the run folder: `haring-agent queue ...` called inside the sandbox writes its arguments and folder there as a request file, and `start` runs the same queue command with the supervisor's identity and environment. Every queue command, including a blocking `queue wait`, goes this way and runs side by side. Only queue commands passed as an argument list are accepted, never through a shell. Requests fail clearly when the start program is gone, and the dispatcher and running workers outlive the supervisor.
The chief's shell is for reading only.
Fresh turns use `-s` and resumed or forked turns use `sandbox_mode` because `resume` lacks `-s`.
The sandbox and `--tools` restrict tools.
Private paths and other limits depend on instructions.
Without a saved model or a one-launch `--model`, launch stops before creating a run folder and asks the client for its driver and model.
The chief gets no `PROGRESS.md` or instruction to write one, and a worker narrowed without `edit` also gets none.

`codex exec` reads stdin once and has no session server.
`workers/codex-cli/steer` and `haring-say` therefore exit 1.
The pulse shows `haring-ask` questions from `ask.jsonl`.
Treat a question as the end of the run because replies cannot reach the worker.
To correct work, use `haring-kill` and start fresh with the report's findings in the prompt.
`workers/codex-cli/stop` has no session to interrupt, so the runner ends its process.

`codex exec --json` streams one object per line into `events.jsonl`.
`thread.started` names the thread, `item.started` and `item.completed` carry items and `turn.completed` carries usage.
The core timestamps entries on receipt because Codex supplies neither timestamps nor cost.
Each item appears once.
Commands show as `Bash` on completion with any failure text.
New files show as `Write`, other changes as `Edit` and messages as speech.
Even one command can trigger the stop after 15 minutes without events.
The last completed `agent_message` is the report.
Read failures from `turn.failed` or a top-level `error`.

Runs keep `prompt.md`, `report.json`, `stats.txt`, `meta` and live `events.jsonl`.
Only nonempty `stderr.txt` remains.
Only `worker` appends to `PROGRESS.md`, giving its method first so you can intervene before work starts.
A `qa` run gets none because its sandbox is read-only.
`session` holds the fresh thread id.
Continue a claim check for directly related changes to retain unreported findings.
`codex exec fork` gives the continuation its own run folder and preserves the original transcript.
Name the kind on every `haring-agent` continuation, because it sets the run's limits even if it changes; a narrowed run keeps its own tool list.
No `said.jsonl` appears because delivery is impossible.
`haring-kill` leaves `stopped`.
