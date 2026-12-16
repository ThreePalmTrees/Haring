# The copilot-cli driver

The task can change shape.
A worker that checked a claim can be continued with one that changes code, and it keeps what it found, including the parts it did not think to report.
Do that when the work follows directly from what it just looked at.
A copilot-cli subagent is continued with `write_agent`, while it runs or after its report when a correction needs its context.
After the report, start `haring-pulse --once` as for a new run: it follows the new turn and says when it is idle for now.
Its answer is in `read_agent`; `report.json` keeps the first turn's.

**A long command shows nothing new until it ends.**
Copilot records the call at the start and the result at the end.
OpenCode reports only completed parts, so a four-minute command produces four quiet minutes, then one line.
A quiet worker is usually running a long command.
Its last call, any recorded reasoning and, when available, `PROGRESS.md` identify it.
A single command can exhaust `haring-agent`'s fifteen-minute silence limit.
Native subagents have no watchdog.

Naming the kind on a continue is how you set the tools for that continuation.
It does not have to be the kind the run started as.
A `haring-agent` continuation gets its own run folder.
OpenCode forks the session, so the run it came from stays whole and can be continued again.
A start program that cannot fork resumes the same session, and the two runs share that transcript.

Every kind runs in the project itself.
OpenCode uses `workers/opencode/agents/<kind>.md`.
A deny rule removes the tool from the session.
A `worker` gets `Read`, `Glob`, `Grep`, a shell and the edit tools, because one task may need any of them.
A `qa` worker gets `Read`, `Glob`, `Grep` and a shell, and no edit tool, since a QA that could write could fix what it should only report.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
Copilot enforces `tools:` in `workers/copilot-cli/agents/<kind>.md`.
`worker` gets `read`, `search`, `shell` and `edit`.
`qa` gets `read`, `search` and `shell`.
The client's private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.
OpenCode's global configuration denies reads and edits there unless project settings override it.
Agent shell rules match command text.
On Copilot the file tools are limited to the working directory and the temp directory.
Measured on OpenCode: `wc -l ~/.zsh_history`, `ls ~/.ssh` and a python one-liner opening the history file are all refused, and a command that builds the path while it runs would not be.
This prevents accidental access, but a rule inside the process cannot prevent deliberate evasion.
OpenCode otherwise allows external access, including Haring's source, sibling repositories and `/tmp`.
Only the worker's rules keep it out of Haring's source on other projects.

Write down which branch the project is on, because that is where the work goes back to, then create yours.

A `haring-agent` run records `prompt.md`, `report.json`, `stats.txt`, `meta` and the live stream in `events.jsonl`.
`stderr.txt` remains only if nonempty.
`worker` and `qa` append to `PROGRESS.md`.
The prompt requires the method on the first line of `PROGRESS.md` so the plan is on disk before work starts.
An adopted `copilot-cli` or `claude` subagent leaves `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt`, and keeps no `PROGRESS.md`.
`ask.jsonl` records each question and its time.
`said.jsonl` records each delivered `haring-say` message and its delivery time.
A killed worker still leaves the question, the progress, and the events it got to.
`haring-kill` leaves `stopped` to distinguish a deliberate stop from a crash.

**The chief is installed only when a model is saved** for `copilot-cli` and chief; without one the install prints a skip line and removes any chief agent an earlier install left.
With `strict-tools-list` true, only `read` and `search` are available, so the chief has no shell or edit tool.
