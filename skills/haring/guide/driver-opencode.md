# The OpenCode driver

`haring-agent` puts `Quick: ` at the front of every prompt it hands over, fresh or continued.
You do not write it — typing it as well makes the prompt open `Quick: Quick:`.
It also prepends the `haring-meta` block to a fresh worker's prompt, and to nothing else: a continue already has one from the run it continues.
You never paste the block into a task yourself.
`--effort` is optional, and no kind ships with one: a kind runs at the effort saved for it with `haring-model`, and with none saved, at the model's own default.
`--effort` is a one-run override of the saved effort.
The OpenCode worker takes low, high and max, the model's OpenCode variants.
Every number below was measured on `glm-5.3-flash` under the earlier Claude Code launcher, and describes that model, not necessarily another one.
Measured on a single-fact extraction, low was correct all three times and twice as fast: 9, 12 and 9 seconds against 18, 14 and 26.
Measured on a task with several numbered questions, low and medium each came back with a non-answer of about 180 characters where the default answered in full, and one real question task at low effort returned an empty report having made no tool call at all.
Low is for one fact from one file, and for nothing with several numbered questions.

**A tool call shows up when it finishes, not when it starts.**
OpenCode writes each part of a worker's turn to the stream once it is complete, so a command that runs for four minutes is four minutes of nothing in the pulse, and then one line.
A quiet worker is usually inside a long command; its reasoning, which the stream does carry, and the `PROGRESS.md` line it wrote before the command tell you which one.
The run stops itself after fifteen minutes with no new event, and a single command that long counts.

**Saying something to a worker that is running is `haring-say <run-folder> "<message>"`.**
It is for a correction the worker can act on without starting over.
The message is queued into `say.jsonl` in the run folder and answered before the run ends; a worker mid-turn takes it when that turn ends, not in the middle of one.
It exits 0 once the message is handed over, or queued for a worker that will take it, 1 when the run has already finished and there is no worker left to say it to, and 2 when called wrongly.
A worker cannot call it, the same as `haring-kill`.

Naming the kind on a continue is how you set the tools for that continuation.
It does not have to be the kind the run started as.
A worker that checked a claim can be continued to change the code that follows from it, and it keeps everything it learned while looking.
A continued run gets its own run folder and forks the session, so the run it came from stays whole and can be continued again.
A start program that cannot fork resumes the same session, and the two runs share that transcript.

Every kind runs in the project itself, as its own OpenCode agent, `workers/opencode/agents/<kind>.md`, and a kind's limits are that agent's deny rules: a denied tool is not in the session at all.
A `worker` gets `Read`, `Glob`, `Grep`, a shell and the edit tools, because one task may need any of them.
A `qa` worker gets `Read`, `Glob`, `Grep` and a shell, and no edit tool, since a QA that could write could fix what it should only report.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
What every kind is held to besides is the client's private paths outside the project — `~/.claude/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history`, `~/.bash_history`: the read and edit tools are refused them by the global OpenCode configuration, and the shell by the agents' rules, which match the text of each command.

**The `chief` is read-only in its agent.**
That agent denies the edit tool and every shell command, keeping `Read`, `Glob` and `Grep`, so a chief cannot run anything or change a file.
A chief run gets no `PROGRESS.md` and no instruction to write one.
Haring ships no default chief model: with no models line for the worker and kind, the launch stops before a run folder exists.
Measured: `wc -l ~/.zsh_history`, `ls ~/.ssh` and a python one-liner opening the history file are all refused, and a command that builds the path while it runs would not be.
It stops the worker that wanders there, which is what happens; it does not stop one that sets out to get round it, and no rule inside the process could.
Nothing else outside the project is walled: haring's own source, a sibling repository and `/tmp` are all open to every tool, so a worker sent elsewhere is kept out of haring's source by its rules alone.
A worker that changes code works on a branch.
Write down which branch the project is on, because that is where the work goes back to, then create yours:

A run leaves `prompt.md`, `report.json`, `stats.txt`, `stderr.txt`, `meta`, `events.jsonl` with the run's events, OpenCode's own stream as they happen, and a `PROGRESS.md` the worker appends to as it goes.
A run whose worker asked you a question also leaves `ask.jsonl`, one line per question with the moment it was asked.
A run whose manager said something to its worker also leaves `said.jsonl`, one line per message with the moment the worker got it.
The prompt names that file and says its first line must be the method the worker means to use, so the plan is on disk before anything else happens.
A killed worker still leaves the question, the progress, and the events it got to.
One stopped with `haring-kill` also leaves `stopped`, which is what tells it apart from a crash.

`haring-say` puts a correction in front of a worker that is on the right task by the wrong route, and costs one message.
`haring-kill` is for a worker on the wrong task, where no message can put it back and every further minute goes on work you will throw away.

Read `PROGRESS.md` first, then the run's own `events.jsonl`, which is written entry by entry as it happens.
The pulse reads the same stream.
OpenCode writes no event while it retries the endpoint or while a command runs, so a worker waiting on the API and a worker inside a long command look the same: nothing new.

- The same tool call again and again — stuck in a loop.
  Stop it with `haring-kill`, restate the task in a fresh run, and say what it looped on.
- Reads of files unrelated to the task — lost.
  The task was under-specified or too wide.
- Many completed calls, steady progress — genuinely a big task.
  Let it finish, split it next time.
- Few calls, no new events, process alive — a long thought, a long command, or the endpoint not answering.
  Its last reasoning and its last `PROGRESS.md` line say which.
  Wait; the run stops itself after fifteen minutes of nothing.
  Next time hand it the design instead of making it derive one.
- Process gone, no report — finished or crashed.
  Read the report.
  No report plus changed files is a failure.

Answer with `haring-say`, promptly.
The worker has gone on with whatever did not depend on the answer, and stops and reports blocked when that runs out.
An unanswered ask costs the run: once nothing is left that does not depend on the answer, the run sits blocked until yours lands.
