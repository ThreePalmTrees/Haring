# The copilot-cli driver

The task can change shape.
A worker that checked a claim can be continued with one that changes code, and it keeps what it found, including the parts it did not think to report.
Do that when the work follows directly from what it just looked at.
A copilot-cli subagent is continued with `write_agent`, while it runs or after its report.
After the report, start `haring-pulse --once` as for a new run: it follows the new turn and says when it is idle for now.
Its answer is in `read_agent`; `report.json` keeps the first turn's.

**A long command shows nothing new until it ends.**
Copilot writes a tool call when it starts and its result when it finishes, and OpenCode writes each part of a worker's turn to the stream once it is complete, so a command that runs for four minutes is four minutes of nothing in the pulse and then one line.
A quiet worker is usually inside a long command; its last call, its reasoning when the stream carries it, and the `PROGRESS.md` line it wrote before the command tell you which one.
The run stops itself after fifteen minutes with no new event, and a single command that long counts.

Naming the kind on a continue is how you set the tools for that continuation.
It does not have to be the kind the run started as.
A worker that checked a claim can be continued to change the code that follows from it, and it keeps everything it learned while looking.
A continued run gets its own run folder.
OpenCode forks the session, so the run it came from stays whole and can be continued again.
A start program that cannot fork resumes the same session, and the two runs share that transcript.
A copilot-cli subagent is continued with `write_agent`, while it runs or after its report when a correction needs its context.

Every kind runs in the project itself.
On OpenCode it is an agent at `workers/opencode/agents/<kind>.md`, and a kind's limits are that agent's deny rules: a denied tool is not in the session at all.
A `worker` gets `Read`, `Glob`, `Grep`, a shell and the edit tools, because one task may need any of them.
A `qa` worker gets `Read`, `Glob`, `Grep` and a shell, and no edit tool, since a QA that could write could fix what it should only report.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
On Copilot the limits are the `tools:` list of the worker's agent file — `workers/copilot-cli/agents/<kind>.md` — which Copilot enforces: `worker` gets `read`, `search`, `shell` and `edit`; `qa` gets `read`, `search` and `shell`.
What every kind is held to besides is the client's private paths outside the project — `~/.claude/`, `~/.copilot/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history`, `~/.bash_history`: on OpenCode the read and edit tools are refused them by the global configuration, and the shell by the agents' rules, which match the text of each command.
On Copilot the file tools are limited to the working directory and the temp directory.
Measured on OpenCode: `wc -l ~/.zsh_history`, `ls ~/.ssh` and a python one-liner opening the history file are all refused, and a command that builds the path while it runs would not be.
It stops the worker that wanders there, which is what happens; it does not stop one that sets out to get round it, and no rule inside the process could.
Nothing else outside the project is walled: haring's own source, a sibling repository and `/tmp` are all open to every tool, so a worker sent elsewhere is kept out of haring's source by its rules alone.
A worker that changes code works on a branch.
Write down which branch the project is on, because that is where the work goes back to, then create yours:

A haring-agent run leaves `prompt.md`, `report.json`, `stats.txt`, `stderr.txt`, `meta`, `events.jsonl` with the run's events, the worker's own stream as they happen, and a `PROGRESS.md` the worker appends to as it goes.
An adopted `copilot-cli` or `claude` subagent leaves `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt`, and keeps no `PROGRESS.md`.
A run whose worker asked you a question also leaves `ask.jsonl`, one line per question with the moment it was asked.
A run whose manager said something to its worker also leaves `said.jsonl`, one line per message with the moment the worker got it.
The prompt names that file and says its first line must be the method the worker means to use, so the plan is on disk before anything else happens.
A killed worker still leaves the question, the progress, and the events it got to.
One stopped with `haring-kill` also leaves `stopped`, which is what tells it apart from a crash.

**The chief is installed only when a model is saved** for `copilot-cli` and chief; without one the install prints a skip line and removes any chief agent an earlier install left.
Its tools list is `read` and `search` only with `strict-tools-list` true, so it holds no shell or edit tool; those missing tools are its read-only means.
