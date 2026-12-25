# The codex-cli driver

Each `haring-agent` launch runs one foreground turn in its own `codex app-server`, which ends with it.
It needs `codex` on `PATH` and `workers/codex-cli/agents/<kind>.md`.
`workers/codex-cli/agents-config install` installs nothing because the turn carries the prompt, rules and schema.

Never add `Quick: ` or the `haring-meta` block yourself.
`haring-agent` adds `Quick: ` to every task and the block only on fresh runs.
Continuations already have it.
No kind ships with saved effort.
`--model` bypasses saved effort.
A continuation keeps its effort.
A saved `<worker> <kind>` line in `<haring-root>/models` supplies the model; there is no built-in default model.
`--effort` accepts the levels Codex lists for the model, read by `workers/codex-cli/variants`, or `workers/codex-cli/efforts` with a warning when Codex's list lacks the model.
Codex's `ultra` and `persistent` are left out: `ultra` is `max` plus agents Haring cannot see, and `persistent` goes on past the task.

Codex enforces `workspace-write` for `worker` and `interrogator` and `read-only` for `qa` and `chief`, regardless of prompt.
`--tools` narrows a run to the neutral tools `read`, `shell` and `edit`; a list must keep both `read` and `shell` because Codex cannot drop its shell.
A narrowed `worker` without `edit` uses the read-only sandbox on fresh and resumed turns, while a `worker` with `edit` uses `workspace-write`; `interrogator` keeps `workspace-write` so `haring-ask` can write questions, and `qa` and `chief` stay read-only.
In a git repository a `worker` with `edit` runs under the `haring-worker` permission profile that `workers/codex-cli/start` passes, because Codex keeps `.git` read-only in plain `workspace-write`; the profile adds the repository's git folders on every turn, so the worker commits; hooks and git config stay read-only.
Started in the main checkout, it can also edit and commit in the repository's linked worktrees that exist at launch, so create the worktree first, launch from the project and name the worktree's path in the task.
Started inside a linked worktree, it can edit only that one, and its run folder lands there instead of under the job.
`workers/codex-cli/start` and the app server stay outside the sandbox while the worker's commands run inside it.
The approval policy is `never`, so no command leaves the sandbox, whatever the client's own Codex settings approve.
A project the client has not trusted in Codex stays untrusted, so its own `.codex` settings are not loaded.
The chief's shell is for reading only.
The sandbox and `--tools` restrict tools.
Private paths and other limits depend on instructions.
Without a saved model or a one-launch `--model`, launch stops before creating a run folder and asks the client for its driver and model.
The chief gets no `PROGRESS.md` or instruction to write one, and a worker narrowed without `edit` also gets none.

`haring-say` reaches a running turn, and the worker reads the message at its next step.
A message sent after the turn ended is refused; use `haring-agent continue`.
The watcher shows `haring-ask` questions from `ask.jsonl`; answer them with `haring-say` while the run is working.
`haring-kill` interrupts the turn through `workers/codex-cli/stop`, then the runner ends its process.

`workers/codex-cli/start` writes one object per line into `events.jsonl`, in the shape of `codex exec --json`.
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
A continuation forks the thread into its own run folder and preserves the original transcript.
Haring archives each thread when its turn ends, so runs stay out of the client's Codex history; `codex unarchive <id>` brings one back.
Name the kind on every `haring-agent` continuation, because it sets the run's limits even if it changes; a narrowed run keeps its own tool list.
`said.jsonl` holds what `haring-say` delivered.
`haring-kill` leaves `stopped`.
