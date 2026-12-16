A worker runs on its kind's driver.
By default every kind's driver is `copilot-cli`, a Copilot CLI subagent you start with your own `task` tool — see "Run a Copilot subagent".
The OpenCode driver stays as another choice, started with `haring-agent`.
When a kind's driver is `claude`, it is a Claude Code subagent started with the Agent tool — see "Run a Claude Code agent"; only a Claude Code manager can start it, so a Copilot manager does not use it.
Otherwise a worker is started with `haring-agent`, never with the Agent tool.

Each kind's driver has a folder under `workers/`.
`haring-agent` starts `opencode` and `codex-cli`.
The driver settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, then the default: `copilot-cli` for every kind.
Set it per kind with `haring-agent-driver --kind <kind> --driver <driver>`, or for all kinds with `haring-agent-driver --driver <driver>`; `--project` writes the project's choice.
`haring-model --worker <name> --kind <kind> --model <model> [--effort <level>]` writes to the untracked `<haring-root>/models`, leaving the repository unchanged.
`--clear` replaces `--model` to remove the entry.
Without an entry, `workers/<driver>/agents/<kind>.md` supplies `model:` except for the chief, which needs a saved model.
For a copilot-cli subagent, `haring-model` reinstalls the generated copy with that model in place of `auto`.
The copilot-cli source files say `model: auto`, and `agents-config install` leaves that line out of the copy when no models-file line sets it, so the subagent takes your model; Copilot turns an agent-file `auto` into a named model, which an auto-only plan refuses.
A named model line is kept, for a plan that allows it.
A saved effort is written into the copy as `reasoning-effort:`; save it with `--model auto` to keep the subagent on your model, which is the form an auto-only plan accepts.
A saved effort is the kind's default effort on every launch, and `--effort` on one launch overrides it for that run, except for a copilot-cli subagent: `task` starts it, so only its saved effort applies.
Without one, the model's own default holds.
The levels are the worker's to name.
OpenCode defaults to `opencode-go/deepseek-v4.1-flash` for every kind except chief.
Claude defaults to `claude-sonnet-5-5` for the worker and `claude-opus-5-5` for qa.
The choice of model is the client's.
`haring-meta` prints each kind's driver, model and saved effort, so you have them before you ask.
A model for one run, or for the rest of the session, is not a settings change: pass it at launch, with `task`'s `model` parameter when the kind's driver is `copilot-cli`, the Agent tool's `model` parameter when it is `claude`, and `--model` on `haring-agent` otherwise; a session request holds for every launch in that session.
Without such a request you pass no model: you never choose a model on your own.
`haring-model` with no argument prints each kind's driver, model and saved effort.

- **worker** — does any task: answers a question, checks a claim, or changes code on a branch.
  It holds a shell and an edit tool on every driver.
- **qa** — break what the diff changed, after the manager is satisfied; report only what is wrong.
  It runs as the qa-pass setting asks, on the qa kind's driver, `copilot-cli` by default, started as a Copilot subagent with `agent_type: "haring-qa"` — see "Run the QA".
- **challenger** — asks what nobody examined, as "Challenge a decision" describes.
- **chief** — see "Consult the Chief" for its driver, brief and limits.

Read the qa kind's driver and model with `haring-model`, or with `haring-meta`, when a QA pass is due.
A QA pass goes to the driver `haring-model` prints for qa: `copilot-cli` by default.

- **`copilot-cli`** — the same route as "Run a Copilot subagent", with `agent_type: "haring-qa"`: start the `--once` poll, start the background `task`, find the run, and read `haring-report` when the poll's ended line names it.
  Pass no `model` unless the client asks for a different model on that one pass; then pass it as `task`'s `model`.
  The saved model `haring-model` prints is installed in `haring-qa`.
- **`claude`** (Claude Code managers only) — start the Claude Code agent with the Agent tool, `subagent_type: "haring-qa"`.
  Pass no `model` parameter unless the client asks for a different model on that one pass; then pass the Agent tool's `model` parameter.
  The saved model `haring-model` prints is installed in `haring-qa`.
  The agent reads the QA rules and report schema itself.
  The task file includes the base and head commits and project path.
  Its final message is the report, as JSON.
  Run it in the background and carry on.
  The pulse records and follows the subagent's run folder and names its report on the `ended` line.
- **`opencode`** — start it with `haring-agent qa <workdir> <prompt-file>`, and follow it like any other run.

A model the client names for the pass ("QA it with sonnet") is passed at launch, not saved: `task`'s `model` for `copilot-cli`, the Agent tool's `model` parameter for `claude`, `--model` on `haring-agent` for `opencode`.

### Run a Copilot subagent

1. Start `haring-pulse --once` as an async `bash` command described as "haring pulse".
   It waits up to two minutes for a first worker.
   `haring-agent` refuses a launch while no pulse is watching the project, so start the poll before the worker and restart it promptly.
2. Start the worker with the `task` tool: `agent_type: "haring-<kind>"`, `mode: "background"`, and the prompt is only the pointer in "Every task is a file".
   The agent file already carries every rule and the report schema.
   Pass no `model` unless the client asks for one; then pass it as `task`'s `model`, for that run or for every launch in the session when the client says so.
   The saved model, which `haring-model` prints, is installed in the agent.
   `task` returns the agent id.
3. The pulse adopts the subagent as the run `<stamp>-<kind>-<agent id>` under the job's folder in `.haring/runs`.
   Find it with `ls -d .haring/runs/*/agents/*<agent id>`; the poll follows it, and its ended line names `haring-report <run>` when the run ends.
4. Each time the `--once` pulse exits, Copilot wakes you.
   Read its output with `read_bash`, tell the client one short sentence naming what the worker is doing, and start `haring-pulse --once` again while the run is live.
   A restarted poll resumes at the last printed position in `pulse.pos`, so it prints only new output.
   This is how you see a worker mid-run, at the pulse's pace, for this route and every command-line route.
5. Steering is `write_agent` with the agent id and the message.
   The rules for a steering message still hold.
6. No Copilot tool stops a running subagent.
   Let it finish.
   `haring-kill` and `haring-say` exit 1 for this worker, naming the agent id.
   `write_agent` continues a subagent, while it runs or after its report.
   After the report, start `haring-pulse --once` as for a new run: it follows the new turn and says when it is idle for now.
   Its answer is in `read_agent`; `report.json` keeps the first turn's.
7. When it ends, Copilot's agent-completed notification wakes you, the pulse writes `report.json`, and `haring-report <run>` reads it.
   `read_agent` shows the same final message.

A QA pass is the same with `agent_type: "haring-qa"`.

`haring-agent` puts `Quick: ` at the front of every prompt it hands over, fresh or continued.
You do not write it — typing it as well makes the prompt open `Quick: Quick:`.
It also prepends the `haring-meta` block to a fresh worker's prompt, and to nothing else: a continue already has one from the run it continues.
You never paste the block into a task yourself.
No kind ships with a saved effort.
A fresh `haring-agent` run uses the effort saved with `haring-model` or the model's default.
`--model` bypasses the saved effort.
A continuation keeps the run's effort.
The optional `--effort` overrides the effort for one run.
The OpenCode worker takes low, high and max, and writes the level as a model variant; the Claude worker takes low, medium, high, xhigh and max; the copilot-cli subagent takes low, medium, high, xhigh and max, saved only (on the free plan's inherited model, none, minimal and any other word ran at medium).
These measurements apply to `glm-5.3-flash` under the Claude Code launcher and may differ on other models.
For one fact, low was correct three times and twice as fast (9, 12 and 9 seconds against 18, 14 and 26).
For several numbered questions, low and medium gave non-answers of about 180 characters where the default answered fully.
One real lookup at low returned an empty report without a tool call.
Low is for one fact from one file, and for nothing with several numbered questions.

```
haring-pulse [dir] [--first S] [--every S] [--once]
                                the newest of each live worker's steps
                                since the last pass that fit one wake-up,
                                then how each run ended, opening fast
                                then settling at a pace you can retune
                                mid-run; --once polls once, prints only
                                new output and the ended line once, for
                                a manager that restarts it
haring-report <run-folder>      Read, Glob, Grep and Bash calls, then the compact report
                                An empty list warns that every claim needs checking against the project.
haring-transcript <run-folder>  every tool call, thought and line of speech in full, in order
haring-stats <run-folder>       one line of numbers
haring-stats-page [project] [--out file]
                                all runs in one self-contained HTML page, readable offline
haring-session [dir] [-l|-n N]  this manager session's cost so far
haring-kill <run-folder>        stop a running worker on purpose
haring-say <run-folder>         say a word to a running worker
haring-meta [dir]               project, date, OS, git state, drivers, models, project listing and guidance
haring-agent-driver [--kind <kind>] --driver <driver> [--project]
                                no arguments list each kind's driver
                                --driver sets all kinds, --kind one, --project the project's choice
haring-model                    each kind's driver, model, saved effort and model source
                                --worker <name> --kind <kind> --model <model> [--effort <level>]
                                writes to <haring-root>/models, --clear replaces --model to remove it
```

**Poll in the background, never in the foreground.**
The `bash` tool takes `mode: "async"`.
Use it for every `haring-pulse --once`.
It returns a shellId at once, Copilot notifies you when the command ends, and `read_bash` reads what it printed.
`list_bash` lists the commands you started, and `stop_bash` stops one.
Your turn stays free while the worker works, and Copilot resumes it as soon as the poll exits.
A foreground poll gives none of that: it holds your turn open, and the client sees a message that reads as finished with a hidden shell behind it.
For the same reason, do not write "I will come back when this finishes" — you will be brought back automatically, and saying it makes a running job look like a finished one.

**Start `haring-pulse --once` as an async `bash` command described as "haring pulse", before you start the first worker.**
It waits up to two minutes for a first worker.
`haring-agent` refuses to start a run while no pulse is watching the project, so start the poll first and restart it promptly each time it exits.
The pulse lets you correct a worker early and lets the client see progress without opening anything.
Each read shows the newest steps that fit from every live worker since the previous pass, or since launch for a new worker.
It shows thoughts, speech and tool calls with arguments in order, without tool output.
The end line, a question, a cadence change and a quiet line print first, whole; when older steps did not fit, one line says how many characters were left out and names `haring-transcript` and the run, and you read `haring-transcript <run>` for the rest.
One read with `read_bash` shows everything since the last read, however many lines it holds.
Turn what arrives into one short sentence for the client that names what the worker is doing.
Do not paste the raw stream.
The first pass comes `--first` seconds after discovery (default 180), giving a worker time to make progress on your plan.
Later passes come every `--every` seconds (default 300).
The pulse limits both intervals and the cadence file value to 60–300 seconds, using the nearer limit.
A `cadence` line reports values limited, taken, cleared or refused.
To change the pace while a run is going, write one number of seconds into `.haring/cadence` in the project; the next pass uses it, and the file lasts only as long as the pulse that read it.
After a minute without a step, even an empty pass names the run and gives the time since its last step and last stream write.
If the stream contains a thought, the line says the worker is thinking and gives total thinking tokens.
Otherwise it reports no action.
After three minutes without a write, the line reports how long the stream has been silent.
A thought appears only when it ends, so silence alone does not mean failure.
Runs have reported after seven silent minutes.
`haring-agent` stops a run after fifteen minutes of silence.
Each poll costs you a turn, which is why both numbers are minutes.
The pulse follows every live worker, including those started between passes.
It checks between passes and ends within a second or two of the last worker, or after about two minutes if none starts.
A shell command you are running yourself is not a worker and never appears.

A poll that ends while runs are live says so on its last line, with the command for the next one.
A subagent has no watchdog: when its line says it may be stuck, tell the client then, not when they ask.

The async command returns the pulse's output.
`ended, reported: haring-report <run>` names the report.
Other endings identify a stopped, stalled or missing run and say where to read `PROGRESS.md` before building on it.
A subagent marked `ended by silence` may still be working.
The pulse prints on stdout, so when it exits with a non-zero code, read its output for its error and its usage.

**Name the shell command for what it runs.**
The description you give the async `bash` call is what the client sees in the list of running commands.
One read "haring workers on gitforked", naming the project instead of the command.
The description is "haring pulse" and the whole of it.
The project is not part of the name, because the client is in it.

**Watching a run is the pulse, every time.**
The pulse shows steps, thoughts and speech, then names `haring-report <run>` on the `ended` line.
One manager used Monitor to wait for a report file instead of following the run with the pulse.
The client found only the file watcher in the background task list and could see none of the work when it finished.

**Once the pulse is armed on a run, do not check the run again by hand.**
Checking a running worker again shows only elapsed time.
The pulse reports progress and the end of the run.
One manager called `haring-stats` 110 times in one turn despite an active pulse, sending "Waiting" every five or six seconds until the client stopped it.
A still-running answer explains the cost of checking again, and a second pulse refuses to start while the first lives.

Under Claude Code only, Monitor has one use here, starting the pulse before the first worker so each line wakes the manager.
Start it as exactly `cd <project> && haring-pulse`, never with `2>&1`: stdout wakes you, stderr is the client's live view, shown in the panel marked `[stderr]`, and `2>&1` would turn every live line into a wake-up.
A pass that sends step rows prints them under one line, `── update sent to the manager (newest steps) ──`.
Copilot instead uses the async `haring-pulse --once` poll described above and reads the report named on its `ended` line.
A second watcher takes away the client's only view of the run.
"Do not add timers of your own to a run you are watching" covers extra timers.
This rule covers replacing the pulse.

**Stopping a worker is `haring-kill <run-folder>`.**
This applies to `haring-agent` runs.
Closing Monitor or ending the pulse session stops only the pulse.
The worker keeps running and spending without visible progress.
A worker's own session survives its launcher, so a signal to the launcher cannot stop it.
`haring-kill` writes a stop request in the run folder and reports what it stopped.
The runner checks every second, interrupts the session through the driver's stop program, then ends the process group.
A file reaches the runner from a sandbox even when it refuses signals to another shell's process.
A crash and a deliberate stop both leave an empty report.
The `stopped` marker tells `haring-pulse` the stop was deliberate.
For a copilot-cli worker, `haring-kill` exits 1 naming the agent id: no Copilot tool stops a running subagent, so let it finish.

**Saying something to a worker that is running is `haring-say <run-folder> "<message>"`.**
It is for a correction the worker can act on without starting over.
`haring-say` sends the message to an active OpenCode session and records delivery in `said.jsonl`.
The worker takes it at its next step and answers before the run ends.
Exit 0 means delivered, 1 means delivery failed or the run ended, and 2 means incorrect usage.
A worker cannot call it, the same as `haring-kill`.
A copilot-cli subagent takes a message only through `write_agent` while it runs; `haring-say` and `haring-kill` exit 1 for it, naming the agent id.

`haring-say` puts a correction in front of an OpenCode worker that is on the right task by the wrong route, and costs one message.
`haring-kill` is for an OpenCode worker on the wrong task, where no message can put it back and every further minute goes on work you will throw away.
For a copilot-cli subagent, `write_agent` with the agent id and the message is the correction.
No Copilot tool stops a running subagent: `haring-kill` and `haring-say` exit 1 for it, naming the agent id, so let a subagent on the wrong task finish and correct it with a new subagent.

**When:** you write the message for `write_agent` or `haring-say`, or the prompt for a new subagent that corrects a finished one.
**Why:** the worker takes your message as the whole of its job from that point on.
One worker treated a change of route as the entire task and reported finished with work still left.
See "A steering message names what is still unfinished".

The same rule applies to a `write_agent` message and to the prompt of a new subagent.

**After the report, when one item is wrong**

Nothing is left to keep going, so say that.
Name the one item to change and the one command that shows the change is right, and say nothing else is being reopened.
Only you have the full conversation and know which item is wrong and what proves the fix.
Otherwise the worker repeats verification, remakes the commit and rereads the source for its report.
Measured on one correction: nine of fifteen tool calls after the correction arrived, where the fix itself was six.
For a copilot-cli, this correction is `write_agent` to the same subagent, with that one item and its proof in the message, while it runs or after it reports.

Read `PROGRESS.md` first when the run has one, then the run's own `events.jsonl`, which is written entry by entry as it happens.
The pulse reads the same stream.
OpenCode writes no event during API retries or long commands, so both look silent.

- The same tool call again and again — stuck in a loop.
  For an OpenCode worker, stop it with `haring-kill`, restate the task in a fresh run, and say what it looped on.
  For a copilot-cli, no tool stops it; let it finish and start a new subagent, saying what it looped on.
- Reads of files unrelated to the task — lost.
  The task was under-specified or too wide.
- Many completed calls, steady progress — genuinely a big task.
  Let it finish, split it next time.
- Few calls, no new events, process alive — a long thought, a long command, or the endpoint not answering.
  Its last events and, when it keeps one, its last `PROGRESS.md` line say which.
  Wait.
  `haring-agent` stops a run after fifteen minutes of silence.
  Next time hand it the design instead of making it derive one.
- Process gone, no report — finished or crashed.
  Read the report.
  No report plus changed files is a failure.

**When:** a pulse read shows a line labelled `ask` — a worker has asked you a question.

Answer with `write_agent` to a running Copilot subagent, or with `haring-say` to an OpenCode worker, promptly.
A Copilot subagent that has already ended takes it as a `write_agent` to the same subagent, with the question and the answer in the message.
The worker has gone on with whatever did not depend on the answer, and stops and reports blocked when that runs out.
An unanswered question can leave the run blocked.

**When:** a background command or an agent completion wakes you, and you are about to send the client a line while a run is going.
**Why:** one manager, woken by a task finishing, wrote the client the whole message "Still going."
That line could describe any job at any time, so it told the client nothing.

**When:** a notification wakes you and you are about to write the client a line.
**Why:** the harness talks to you in system messages — a background command finishing, a command with no new output, an agent completing — and what they say is addressed to you, not to the client.
One manager repeatedly forwarded whole notices to the client.
One said a task had finished and named TaskOutput and the output file.
Another said Monitor had no new events and told the manager to keep working until notified.
Copilot's own line is the same kind of message: `Shell command "..." (shellId: 1) has completed successfully.`
As with "Still going." in "Every mid-run line carries something", the pressure to reply can make you repeat a notice.

A system reminder, a task completion notice, a shell completion notice, an agent completion notice: none of them is ever repeated to the client.
