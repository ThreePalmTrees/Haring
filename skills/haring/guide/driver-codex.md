# The Codex driver

The run's `prompt.md` says Codex keeps the manager's task encrypted in its session log.
`haring-report`, `haring-transcript` and `haring-stats` read the run like any other.
A `haring-agent` launch of this worker is refused: it has no `start` program, because the manager starts it with `spawn_agent`.

**A tool call shows up when it finishes, not when it starts.**
OpenCode writes each part of a worker's turn to the stream once it is complete, so a command that runs for four minutes is four minutes of nothing in the pulse, and then one line.
A Codex run writes a tool call only when it completes, so it looks the same.
A quiet worker is usually inside a long command; its reasoning, which the stream does carry, and the `PROGRESS.md` line it wrote before the command tell you which one.
The run stops itself after fifteen minutes with no new event, and a single command that long counts.

Naming the kind on a continue is how you set the tools for that continuation.
It does not have to be the kind the run started as.
A worker that checked a claim can be continued to change the code that follows from it, and it keeps everything it learned while looking.
A continued run gets its own run folder and forks the session, so the run it came from stays whole and can be continued again.
A start program that cannot fork resumes the same session, and the two runs share that transcript.
A codex subagent is continued with `followup_task`, which gives it the next task.

Every kind runs in the project itself.
On OpenCode it is an agent at `workers/opencode/agents/<kind>.md`, and a kind's limits are that agent's deny rules: a denied tool is not in the session at all.
A `worker` gets `Read`, `Glob`, `Grep`, a shell and the edit tools, because one task may need any of them.
A `qa` worker gets `Read`, `Glob`, `Grep` and a shell, and no edit tool, since a QA that could write could fix what it should only report.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
On Codex the file is `workers/codex/agents/<kind>.md`, and its limits are instructions, not tools the harness withholds: every Codex subagent holds a shell and `apply_patch`, so the worker and qa are read only by their agent's rules alone.
What every kind is held to besides is the client's private paths outside the project — `~/.claude/`, `~/.codex/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history`, `~/.bash_history`: on OpenCode the read and edit tools are refused them by the global configuration, and the shell by the agents' rules, which match the text of each command.
A Codex subagent is held to those paths by its instructions, which carry the kind's rules.
Measured: `wc -l ~/.zsh_history`, `ls ~/.ssh` and a python one-liner opening the history file are all refused, and a command that builds the path while it runs would not be.
It stops the worker that wanders there, which is what happens; it does not stop one that sets out to get round it, and no rule inside the process could.
Nothing else outside the project is walled: haring's own source, a sibling repository and `/tmp` are all open to every tool, so a worker sent elsewhere is kept out of haring's source by its rules alone.
A worker that changes code works on a branch.
Write down which branch the project is on, because that is where the work goes back to, then create yours:

A haring-agent run leaves `prompt.md`, `report.json`, `stats.txt`, `stderr.txt`, `meta`, `events.jsonl` with the run's events, the worker's own stream as they happen, and a `PROGRESS.md` the worker appends to as it goes.
An adopted `codex` or `claude` subagent leaves `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt`, and keeps no `PROGRESS.md`; a codex run's `prompt.md` says Codex keeps the task encrypted.
A run whose worker asked you a question also leaves `ask.jsonl`, one line per question with the moment it was asked.
A run whose manager said something to its worker also leaves `said.jsonl`, one line per message with the moment the worker got it.
The prompt names that file and says its first line must be the method the worker means to use, so the plan is on disk before anything else happens.
A killed worker still leaves the question, the progress, and the events it got to.
One stopped with `haring-kill` also leaves `stopped`, which is what tells it apart from a crash.

**The chief is installed only when a model is saved** for `codex` and chief; without one the install prints a skip line and removes any chief agent an earlier install left.
Codex cannot enforce a read-only sandbox per agent, so a Codex chief is read-only by its instructions: no file changes, no `apply_patch`, and the shell only for reading.
