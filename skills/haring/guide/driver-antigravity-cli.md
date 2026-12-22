# The antigravity-cli driver

Never add `Quick: ` or the `haring-meta` block yourself.
`haring-agent` adds `Quick: ` to every task and the block only on fresh runs.
Continuations already have it.
No kind ships with saved effort.
`--model` bypasses saved effort.
A continuation keeps its effort.
There is no built-in default model; a role with no saved model is not set.

Each `haring-agent` launch runs one foreground ACP client turn through `workers/antigravity-cli/start`.
It needs `agy` on `PATH`; a launch without it is refused and names what is missing.
Every headless run uses the Haring-owned data folder `~/.local/share/haring-antigravity/` through `--gemini-dir`.
`workers/antigravity-cli/agents-config install` writes the kinds' agent files and the settings file into that folder.
The user's own `~/.gemini` folder gets only the orchestrator flavor's skill links.
The user's global `~/.gemini/GEMINI.md` is copied into the data folder, not linked.
A run also reads the project's `GEMINI.md` and `AGENTS.md`.
`start` opens, resumes or forks the ACP session, sets the model and the thought level, sends the message and writes its own timestamped JSON lines.
It removes `ANTIGRAVITY_*` variables from the child and never removes `HARING_*`.
Model levels come from `workers/antigravity-cli/variants` when `agy models` answers, else from `workers/antigravity-cli/efforts`.

Each kind's limits come from its agent file's `tools` list and `permissions.deny`.
`worker` gets read, shell and edit tools.
`qa`, `challenger` and `chief` get read and shell tools.
`supervisor` gets read and shell tools, and edit when its worker tools include edit and no run in its chain was launched with `--untrusted-instructions`.
Antigravity has no search tool for agents, so they search through the shell.
Every agent also gets `manage_task`; it shows as its own name, is counted under no permitted tool and is not a violation.
A tool call outside the kind's list, `manage_task` excepted, stops the run with an error; an unsuccessful tool call by the tool-less `respondent` instead continues the run.
`permissions.deny` covers the private paths in `kinds/rules.md`, the user's `~/.gemini` folder and the Haring data folder; no allow rule is written.
`start` answers every permission question.
It refuses a tool the kind lacks, a command naming a private path, an outside read when the run has no shell, and anything it does not recognise.
After a refusal ends the turn, `start` sends one message saying the call stays refused and to go on.
An edit to a private path or the data folder is refused by its resolved path.
Other edits are allowed for a kind that has edit, because progress files and worktrees sit outside the start folder.
`qa`, `challenger`, `chief` and a `supervisor` without edit can still change files through the shell, as the rules forbid; this limit depends on instructions.
A launch is refused when the workdir, up to its repository root, holds a `.agents/agents/haring-*.md`, for a new run, a resume and a fork alike.
`start` rewrites the settings file and its agent file by atomic replacement at every launch when they differ from Haring's text, so an edit made by a run does not survive into the next.

`steer` and `stop` use a mailbox folder inside the data folder that the live `start` makes for its session with mode 0700.
`start` empties it at launch and removes it at exit, so no message reaches a later retry or continuation.
A steer is acknowledged only when the running prompt returns `end_turn` and the new prompt is the open one; the run ends when the last open prompt ends.
`steer` waits about 10 seconds, withdraws an untaken message and returns 1.
`haring-say` calls `steer`; delivered messages are timestamped in `said.jsonl`.
`stop` is harmless when called twice, and `haring-kill` writes the `stopped` marker the runner uses.

`--tools` takes `read`, `shell` and `edit`.
The kept set is recorded per session, a resume uses it, and a narrowed resume without a readable record is refused.
A narrowed launch is refused when the workdir holds a symlink pointing outside it; hard links are not detected and the opencode rules for private paths still apply.

`events.py` turns the driver's tool names and arguments into the `Read`, `Bash`, `Write` and `Edit` labels and path fields the queue and `haring-report --audit` read and normalize to `read`, `shell` and `edit`.
`manage_task` is shown as its own name and counted under no permitted tool, without a violation.
Events are timestamped JSON lines of session, thought, tool, text, usage and error.
Input, cached input and output token counts are separate, thoughts are inside output, and there is no cost.
`haring-session` reads the orchestrator transcript rather than the run stream.

Runs keep `prompt.md`, `report.json`, `stats.txt`, `meta` and live `events.jsonl`.
Only nonempty `stderr.txt` remains.
`worker` and `qa` append to `PROGRESS.md`, giving their method first so you can intervene before work starts.
`chief` gets no `PROGRESS.md` or instruction to write one.
`session` holds the fresh session id.
Continue a claim check for directly related changes to retain unreported findings.
A forked continuation gets its own run folder and preserves the original transcript.
Name the kind on every `haring-agent` continuation, because it sets the run's limits even if it changes; a narrowed run keeps its own tool list.
For a wrong task, stop the run with `haring-kill` and start fresh with the report's findings in the prompt.
A finished worker answers a challenger through a fork opened with a tool-less agent; cleanup deletes only the fork's files and checks the fork id differs from the worker's own session.

For slow runs, read `PROGRESS.md` first, then the live `events.jsonl` stream the pulse reads.

- Repeated identical calls mean a loop.
  Stop with `haring-kill` and restate the task in a fresh run, naming the loop.
- Unrelated reads suggest an unclear or oversized task.
- Let large tasks making steady progress finish and split them next time.
- When the process ends, read the report.
