# The Codex driver

The run's `prompt.md` says Codex keeps the manager's task encrypted in its session log.
`haring-report`, `haring-transcript` and `haring-stats` read the run like any other.
A `haring-agent` launch of this worker is refused: it has no `start` program, because the manager starts it with `spawn_agent`.

**A tool call shows up when it finishes, not when it starts.**
OpenCode reports completed parts, so a four-minute command produces four quiet minutes, then one line.
Codex also reports completed calls only.
A quiet worker is usually running a long command.
Its reasoning and, for command-line workers, the last `PROGRESS.md` line identify it.
A single command can exhaust `haring-agent`'s fifteen-minute silence limit.
Native subagents have no watchdog.

Naming the kind on a continue is how you set the tools for that continuation.
It does not have to be the kind the run started as.
A worker that checked a claim can be continued to change the code that follows from it, and it keeps everything it learned while looking.
A `haring-agent` continuation forks the session into a new run folder, leaving the original available to continue again.
A start program that cannot fork resumes the same session, and the two runs share that transcript.
A codex subagent is continued with `followup_task`, which gives it the next task.

Each kind works in the project, even when Codex starts in the manager's folder.
OpenCode uses `workers/opencode/agents/<kind>.md`.
A deny rule removes the tool from the session.
A `worker` gets `Read`, `Glob`, `Grep`, a shell and the edit tools, because one task may need any of them.
A `qa` worker gets `Read`, `Glob`, `Grep` and a shell, and no edit tool, since a QA that could write could fix what it should only report.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
`workers/codex/agents/<kind>.md` sets limits by instruction.
Every Codex subagent has a shell and `apply_patch`, so only instructions enforce read-only tasks and QA.
The client's private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.
OpenCode's global configuration denies reads and edits there unless project settings override it.
Agent shell rules match command text.
A Codex subagent is held to those paths by its instructions, which carry the kind's rules.
Measured on OpenCode: `wc -l ~/.zsh_history`, `ls ~/.ssh` and a python one-liner opening the history file are all refused, and a command that builds the path while it runs would not be.
This prevents accidental access, but a rule inside the process cannot prevent deliberate evasion.
OpenCode otherwise allows external access, including Haring's source, sibling repositories and `/tmp`.
Only the worker's rules keep it out of Haring's source on other projects.

Write down which branch the project is on, because that is where the work goes back to, then create yours.

A `haring-agent` run records `prompt.md`, `report.json`, `stats.txt`, `meta` and the live stream in `events.jsonl`.
`stderr.txt` remains only if nonempty.
`worker` and `qa` append to `PROGRESS.md`.
The prompt requires the method on the first line of `PROGRESS.md` so the plan is on disk before work starts.
Adopted `codex` and `claude` subagents keep `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt` without `PROGRESS.md`.
`ask.jsonl` records each question and its time.
`said.jsonl` records each delivered `haring-say` message and its delivery time.
A killed worker still leaves the question, the progress, and the events it got to.
`haring-kill` leaves `stopped` to distinguish a deliberate stop from a crash.

**The chief is installed only when a model is saved** for `codex` and chief; without one the install prints a skip line and removes any chief agent an earlier install left.
Codex cannot enforce a read-only sandbox per agent, so a Codex chief is read-only by its instructions: no file changes, no `apply_patch`, and the shell only for reading.
