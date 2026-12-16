# The OpenCode driver

`haring-agent` puts `Quick: ` at the front of every prompt it hands over, fresh or continued.
You do not write it — typing it as well makes the prompt open `Quick: Quick:`.
It also prepends the `haring-meta` block to a fresh worker's prompt, and to nothing else: a continue already has one from the run it continues.
You never paste the block into a task yourself.
No kind ships with a saved effort.
A fresh `haring-agent` run uses the effort saved with `haring-model` or the model's default.
`--model` bypasses the saved effort.
A continuation keeps the run's effort.
The optional `--effort` overrides the effort for one run.
The OpenCode worker takes low, high and max, the model's OpenCode variants.
These measurements apply to `glm-5.3-flash` under the Claude Code launcher and may differ on other models.
For one fact, low was correct three times and twice as fast (9, 12 and 9 seconds against 18, 14 and 26).
For several numbered questions, low and medium gave non-answers of about 180 characters where the default answered fully.
One real lookup at low returned an empty report without a tool call.
Low is for one fact from one file, and for nothing with several numbered questions.

**A tool call shows up when it finishes, not when it starts.**
OpenCode reports completed parts, so a four-minute command produces four quiet minutes, then one line.
A quiet worker is usually running a long command.
Its recorded reasoning and last `PROGRESS.md` line identify it.
The run stops itself after fifteen minutes with no new event, and a single command that long counts.

**Saying something to a worker that is running is `haring-say <run-folder> "<message>"`.**
It is for a correction the worker can act on without starting over.
`haring-say` sends the message to an active OpenCode session and records delivery in `said.jsonl`.
The worker takes it at its next step and answers before the run ends.
Exit 0 means delivered, 1 means delivery failed or the run ended, and 2 means incorrect usage.
A worker cannot call it, the same as `haring-kill`.

Naming the kind on a continue is how you set the tools for that continuation.
It does not have to be the kind the run started as.
A worker that checked a claim can be continued to change the code that follows from it, and it keeps everything it learned while looking.
A continuation forks the session into a new run folder, leaving the original available to continue again.
A start program that cannot fork resumes the same session, and the two runs share that transcript.

Every kind runs in the project as its own OpenCode agent, `workers/opencode/agents/<kind>.md`.
A deny rule removes the tool from the session.
A `worker` gets `Read`, `Glob`, `Grep`, a shell and the edit tools, because one task may need any of them.
A `qa` worker gets `Read`, `Glob`, `Grep` and a shell, and no edit tool, since a QA that could write could fix what it should only report.
Every kind is denied `question`, `subagent`, `skill`, `webfetch` and `websearch`.
The client's private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.
OpenCode's global configuration denies reads and edits there unless project settings override it.
Agent shell rules match command text.

Measured: `wc -l ~/.zsh_history`, `ls ~/.ssh` and a python one-liner opening the history file are all refused, and a command that builds the path while it runs would not be.
This prevents accidental access, but a rule inside the process cannot prevent deliberate evasion.
OpenCode otherwise allows external access, including Haring's source, sibling repositories and `/tmp`.
Only the worker's rules keep it out of Haring's source on other projects.

**The `chief` is read-only in its agent.**
The agent keeps `Read`, `Glob` and `Grep` but denies edits and all shell commands, so the chief cannot run commands or change files.
A chief run gets no `PROGRESS.md` and no instruction to write one.
Without a saved chief model for this driver, launch stops before creating a run folder.

Write down which branch the project is on, because that is where the work goes back to, then create yours.

A `haring-agent` run records `prompt.md`, `report.json`, `stats.txt`, `meta` and the live stream in `events.jsonl`.
`stderr.txt` remains only if nonempty.
`worker` and `qa` append to `PROGRESS.md`.
The prompt requires the method on the first line of `PROGRESS.md` so the plan is on disk before work starts.
`ask.jsonl` records each question and its time.
`said.jsonl` records each delivered `haring-say` message and its delivery time.
A killed worker still leaves the question, the progress, and the events it got to.
`haring-kill` leaves `stopped` to distinguish a deliberate stop from a crash.

`haring-say` puts a correction in front of a worker that is on the right task by the wrong route, and costs one message.
`haring-kill` is for a worker on the wrong task, where no message can put it back and every further minute goes on work you will throw away.

Read `PROGRESS.md` first, then the run's own `events.jsonl`, which is written entry by entry as it happens.
The pulse reads the same stream.
OpenCode emits no events during API retries or commands, so both look silent.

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

When the pulse shows a worker's question, the worker needs your decision.
Answer with `haring-say`, promptly.
The worker has gone on with whatever did not depend on the answer, and stops and reports blocked when that runs out.
An unanswered question can leave the run blocked.
