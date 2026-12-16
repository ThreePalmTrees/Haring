A worker runs on its kind's driver.
By default every kind's driver is `codex`, a Codex CLI subagent you start with `spawn_agent` — see "Run a Codex subagent".
The OpenCode driver stays as another choice, started with `haring-agent`.
When a kind's driver is `claude`, it is a Claude Code subagent started with the Agent tool — see "Run a Claude Code agent"; only a Claude Code manager can start it, so a Codex manager does not use it.
Otherwise a worker is started with `haring-agent`, never with `spawn_agent` or the Agent tool.

Each kind's driver has a folder under `workers/`.
`haring-agent` starts `opencode` and `codex-cli`.
The driver settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, then the default: `codex` for every kind.
Set it per kind with `haring-agent-driver --kind <kind> --driver <driver>`, or for all kinds with `haring-agent-driver --driver <driver>`; `--project` writes the project's choice.
`haring-model --worker <name> --kind <kind> --model <model> [--effort <level>]` writes to the untracked `<haring-root>/models`, leaving the repository unchanged.
`--clear` replaces `--model` to remove the entry.
Without an entry, `workers/<driver>/agents/<kind>.md` supplies `model:` except for the chief, which needs a saved model.
For a Codex subagent, `haring-model` reinstalls the generated copy carrying that model and the saved effort.
The Codex source files say `model: auto`, and `agents-config install` leaves that line out of the copy when no models-file line sets it, so the subagent takes your model; `haring-model --worker codex --kind <kind> --model <model>` saves one into the installed agent.
The kind uses its saved effort or the model's default.
`--effort` overrides it for one `haring-agent` launch.
The levels are the worker's to name.
For the Claude driver, `haring-model` reinstalls the agent as a generated copy carrying the model and the saved effort.
OpenCode defaults to `opencode-go/deepseek-v4.1-flash` for every kind except chief.
Claude defaults to `claude-sonnet-5-5` for the worker and `claude-opus-5-5` for qa.
The choice of model is the client's.
`haring-meta` prints each kind's driver, model and saved effort, so you have them before you ask.
A model for one run, or for the rest of the session, is not a settings change: pass it at launch, with `spawn_agent`'s `model` parameter when the kind's driver is `codex`, the Agent tool's `model` parameter when it is `claude`, and `--model` on `haring-agent` otherwise; a session request holds for every launch in that session.
Without such a request you pass no model.
`haring-model` with no argument prints each kind's driver, model and saved effort.

The task can change shape.
A worker that checked a claim can be continued with one that changes code, and it keeps what it found, including the parts it did not think to report.
Do that when the work follows directly from what it just looked at.

- **worker** — does any task: answers a question, checks a claim, or changes code on a branch.
  It holds a shell and an edit tool on every driver.
- **qa** — break what the diff changed, after the manager is satisfied; report only what is wrong.
  It runs as the qa-pass setting asks, on the qa kind's driver, `codex` by default, started as a Codex subagent with `agent_type: "haring-qa"` — see "Run the QA".
- **challenger** — asks what nobody examined, as "Challenge a decision" describes.
- **chief** — see "Consult the Chief" for its driver, brief and limits.

Read the qa kind's driver and model with `haring-model`, or with `haring-meta`, when a QA pass is due.
A QA pass goes to the driver `haring-model` prints for qa: `codex` by default.

- **`codex`** — the same route as "Run a Codex subagent", with `agent_type: "haring-qa"`: start the pulse, spawn the subagent, find the run, and read `haring-report` when the pulse's ended line names it.
  Pass no `model` unless the client asks for a different model on that one pass; then pass it as `spawn_agent`'s `model`.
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

A model the client names for the pass ("QA it with sonnet") is passed at launch, not saved: `spawn_agent`'s `model` for `codex`, the Agent tool's `model` parameter for `claude`, and `--model` on `haring-agent` for `opencode`.

### Run a Codex subagent

1. Start `haring-pulse` as an `exec_command` that keeps running.
   It waits up to two minutes for a first worker.
   `haring-agent` refuses a launch while no pulse is watching the project, so start the pulse before the worker, and start a new pulse promptly if this one ends first.
   `exec_command` returns after at most 30 seconds; a pulse still running returns a session id, so keep it.
2. Start the worker with `spawn_agent`: `agent_type: "haring-<kind>"`, a `task_name` of lowercase letters, digits and underscores, and `message` the pointer to the task file, as "Every task is a file" says.
   `fork_turns: "none"`, because the agent file already carries every rule and the report schema and the worker must not inherit your history.
   Pass no `model` unless the client asks for one; then pass it as `spawn_agent`'s `model`, for that run or for every launch in the session when the client says so.
   The saved model, which `haring-model` prints, is installed in the agent.
   `spawn_agent` returns the thread id.
3. The pulse adopts the subagent as the run `<stamp>-<kind>-<thread id>` under the job's folder in `.haring/runs`.
   Find it with `ls -d .haring/runs/*/agents/*<thread id>`.
   For this route the pulse is what follows it: start no separate wait.
4. Follow it in a loop: read the pulse session with `write_stdin`, empty chars and `yield_time_ms: 300000`.
   When the call runs inside a code cell, wait on the cell with `yield_time_ms: 300000` too.
   After each read that brought a pass, tell the client one sentence naming what the worker is doing.
   Nothing wakes you when a shell command ends, so the loop is what keeps the turn open: never end your turn while a worker runs.
   Do not call `wait_agent`: it also returns each time the subagent sends you a message, and every return costs a model request.
   Measured: one request per pulse pass this way, against 3.3 with a `wait_agent` loop.
5. Steering is `send_message` with the thread id and the message.
   The rules for a steering message still hold.
6. `interrupt_agent` stops the subagent's current turn, and `followup_task` gives it a next task, which is how a worker is continued.
   `haring-say` and `haring-kill` do not reach a subagent: both exit 1, naming the thread id.
7. When the subagent finishes, the pulse writes `report.json` and prints the run's `ended` line, so the read in progress returns at once with the last pass.
   The pulse exits when the last run ends.
   Then `haring-report <run>` reads the report.

A QA pass is the same with `agent_type: "haring-qa"`.

When the kind's driver is `opencode`, start `haring-agent`, then follow the run through the pulse alone: read the pulse session with `write_stdin` at `yield_time_ms: 300000`, and the read in progress returns when the pulse prints the run's `ended` line.
Start no separate wait command.
When `haring-agent` refuses an OpenCode launch because Codex cannot write OpenCode's data folder, tell the client to restart Codex with `codex -p haring`.

`haring-agent` puts `Quick: ` at the front of every prompt it hands over, fresh or continued.
You do not write it — typing it as well makes the prompt open `Quick: Quick:`.
It also prepends the `haring-meta` block to a fresh worker's prompt, and to nothing else: a continue already has one from the run it continues.
You never paste the block into a task yourself.
No kind ships with a saved effort.
A fresh `haring-agent` run uses the effort saved with `haring-model` or the model's default.
`--model` bypasses the saved effort.
A continuation keeps the run's effort.
The optional `--effort` overrides the effort for one run.
The levels are the worker's own: the Codex worker takes minimal, low, medium, high and xhigh, the Codex CLI's `model_reasoning_effort` values; the OpenCode worker takes low, high and max, written as a model variant; the Claude worker takes low, medium, high, xhigh and max.
These measurements apply to `glm-5.3-flash` under the Claude Code launcher and may differ on other models.
For one fact, low was correct three times and twice as fast (9, 12 and 9 seconds against 18, 14 and 26).
For several numbered questions, low and medium gave non-answers of about 180 characters where the default answered fully.
One real lookup at low returned an empty report without a tool call.
Low is for one fact from one file, and for nothing with several numbered questions.

```
haring-pulse [dir] [--first S] [--every S]
                                each live worker's newest steps that fit,
                                the end line first, then how each run
                                ended, in one wake-up, opening fast then
                                settling at a pace you can retune mid-run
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

**Keep your turn open while a worker runs.**
`exec_command` returns a session id if the command is still running after at most 30 seconds.
Start the pulse with it, keep the session id, and read the new output with `write_stdin` — empty chars and a `yield_time_ms` of 300000 — which waits for more, up to the pulse's exit.
Nothing wakes you when a shell command ends, so keep reading until the read in progress returns with the run's `ended` line, and do not end your turn while the worker runs.
Under Claude Code each Monitor line wakes the manager.
Start it as exactly `cd <project> && haring-pulse`, never with `2>&1`: stdout wakes you, stderr is the client's live view, and `2>&1` would turn every live line into a wake-up.
The client's `[stderr]` panel groups step rows under `── update sent to the manager (newest steps) ──`.
Clients can open the session to follow progress but will not watch continuously.

Ending your turn leaves nobody reading the pulse.
The client sees a message that looks final, and nothing brings you back when the worker finishes.
For the same reason, do not write "I will come back when this finishes" — nothing will bring you back, and saying it makes a running job look like a finished one.

**Start `haring-pulse` with `exec_command` before you launch the first worker.**
It waits up to two minutes for a first worker.
`haring-agent` refuses to start a run while no pulse is watching the project, so start the pulse first and restart it promptly each time it ends.
The pulse lets you correct a worker early and lets the client see progress without opening anything.
Each notification fits the newest steps from every live worker since the previous pass, or since launch for a new worker.
It shows thoughts, speech and tool calls with arguments in order, without tool output.
The end line, a question, a cadence change and a quiet line print first; when older steps did not fit, one line says how many characters were left out and names `haring-transcript` and the run, and you read `haring-transcript <run>` for the rest.
One read with `write_stdin` shows everything since the last read, however many lines it holds.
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
Native subagents have no watchdog.
Each pass is one read and one sentence to the client, which is why both numbers are minutes.
The pulse follows every live worker, including those started between passes.
It checks between passes and ends within a second or two of the last worker, or after about two minutes if none starts.
A shell command you are running yourself is not a worker and never appears.

One `write_stdin` read covers all workers the pulse follows.

Monitor wakes its manager for each line, while Codex receives lines on the next `write_stdin` read.
`ended, reported: haring-report <run>` names the report.
Other endings identify a stopped, stalled or missing run and say where to read `PROGRESS.md` before building on it.
A subagent marked `ended by silence` may still be working.
When the pulse exits with a non-zero code, read its output for the error and the usage.

**Keep the pulse command short for what it runs.**
The command line is what the client reads in the session.
One read "haring workers on gitforked", naming the project instead of the command.
The command is `haring-pulse` and the whole of it.
The project is not part of the command, because the client is in it.

**Watching a run is the pulse, every time.**
The client's window on a run is the pulse: under a Claude Code manager it runs under the Monitor tool, and under a Codex manager it is the session you read with `write_stdin`.
The pulse shows steps, thoughts and speech, then names `haring-report <run>` on the `ended` line.
One manager used Monitor to wait for a report file instead of following the run with the pulse.
The client found only the file watcher in the background task list and could see none of the work when it finished.
A Codex manager that waits on a report file has the same result.

**Once the pulse is armed on a run, do not check the run again by hand.**
Checking a running worker again shows only elapsed time.
The pulse reports progress and the end of the run.
One manager called `haring-stats` 110 times in one turn despite an active pulse, sending "Waiting" every five or six seconds until the client stopped it.
A still-running answer explains the cost of checking again, and a second pulse refuses to start while the first lives.

Under Claude Code the Monitor tool is only for the pulse before the first worker, using the command and separate streams above.
Under a Codex manager the pulse is the `exec_command` session you read with `write_stdin`, and a watch aimed at anything else is the same mistake.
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
A codex subagent is stopped with `interrupt_agent`, which ends its current turn; `haring-kill` exits 1 for it, naming the thread id.

**Saying something to a worker that is running is `haring-say <run-folder> "<message>"`.**
It is for a correction the worker can act on without starting over.
`haring-say` sends the message to an active OpenCode session and records delivery in `said.jsonl`.
The worker takes it at its next step and answers before the run ends.
Exit 0 means delivered, 1 means delivery failed or the run ended, and 2 means incorrect usage.
A worker cannot call it, the same as `haring-kill`.
A codex subagent takes a message only through `send_message` while it runs; `haring-say` exits 1 for it, naming the thread id.

`haring-say` puts a correction in front of an OpenCode worker that is on the right task by the wrong route, and costs one message.
`haring-kill` is for an OpenCode worker on the wrong task, where no message can put it back and every further minute goes on work you will throw away.
For a codex subagent, `send_message` with the thread id and the message is the correction, and `interrupt_agent` ends a turn on the wrong task; `followup_task` then gives it the task you want instead.

**When:** you write the message for `send_message` or `haring-say`, or the task in a `followup_task` that corrects a finished one.
**Why:** the worker takes your message as the whole of its job from that point on.
One worker treated a change of route as the entire task and reported finished with work still left.
See "A steering message names what is still unfinished".

The same rule applies to a `send_message` message and to a `followup_task`.

**After the report, when one item is wrong**

Nothing is left to keep going, so say that.
Name the one item to change and the one command that shows the change is right, and say nothing else is being reopened.
Only you have the full conversation and know which item is wrong and what proves the fix.
Otherwise the worker repeats verification, remakes the commit and rereads the source for its report.
Measured on one correction: nine of fifteen tool calls after the correction arrived, where the fix itself was six.
For a codex subagent, this correction is a `followup_task` with that one item and its proof in the task.

Read `PROGRESS.md` first when the run has one, then the run's own `events.jsonl`, which is written entry by entry as it happens.
The pulse reads the same stream.
OpenCode writes no event while it retries the endpoint or while a command runs, and a Codex run writes a tool call only when it completes, so a worker waiting on the API and a worker inside a long command look the same: nothing new.

- The same tool call again and again — stuck in a loop.
  For an OpenCode worker, stop it with `haring-kill`, restate the task in a fresh run, and say what it looped on.
  For a codex subagent, `interrupt_agent` ends the turn; then `followup_task` restates the task, saying what it looped on.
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

**When:** a pulse read shows a line labelled `ask` — a worker has asked you a question, and the pulse shows it the moment it lands, not at the next pass.

For OpenCode, answer with `haring-say`, promptly.
The worker has gone on with whatever did not depend on the answer, and stops and reports blocked when that runs out.
An unanswered question can leave the run blocked.
A Codex worker subagent cannot call `haring-ask`, so a question from one arrives as a message it sends you, and the pulse shows that it sent one; answer it with `send_message`.

**When:** a `write_stdin` read tells you something, and you are about to send the client a line while a run is going.
**Why:** one manager, told by a command finishing, wrote the client the whole message "Still going."
That line could describe any job at any time, so it told the client nothing.

**When:** a notice comes back in a `write_stdin` read, and you are about to write the client a line.
**Why:** the harness talks to you in tool output — a command finishing with nothing new, a watcher with nothing to report, an agent finishing — and what it says is addressed to you, not to the client.
One manager sent the client these, as whole messages, more than once: a notice that a command had completed successfully, with the command for reading its output, and a notice that a watcher had produced no new events yet.
As with "Still going." in "Every mid-run line carries something", the pressure to reply can make you repeat a notice.

A system reminder, a command completion notice, an agent completion notice: none of them is ever repeated to the client.
