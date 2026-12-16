A worker runs on its kind's driver.
By default the worker is an OpenCode session, started with `opencode run`, and qa, challenger and chief are Claude Code subagents.
When a kind's driver is `claude`, it is a Claude Code subagent started with the Agent tool — see "Run a Claude Code agent".
Otherwise a worker is started with `haring-agent`, never with the Agent tool.

## Watching a run under Monitor

Start the watcher as one Monitor call whose command is exactly `cd <project> && haring-pulse`, with stdout and stderr separate.
Never start `haring-pulse` as Bash with `run_in_background: true`, never pipe it, and never start a second Monitor on `tail -f` of a background tool's output or on a file.

When the job's last run has ended, check the list of background tasks and confirm the pulse has exited.
The "x" on a Monitor task stops only the pulse.
`haring-kill <run-folder>` stops a `haring-agent` worker and TaskStop stops a Claude subagent.

The haring skill registers a PreToolUse hook when it loads.
The hook refuses a `run_in_background` Bash call whose command is a direct `haring-pulse`, and tells you the Monitor command.
It allows the Monitor command, a foreground Bash call, and every other Bash or Monitor call.
Claude Code's documentation says skill hooks stay registered until you leave the conversation, so this one covers compaction too.
A SessionStart `compact` hook prints this recipe and the cleanup rule again after compaction; if no reminder appears, read this section before starting a watcher.

An ordinary background shell is not a Haring watcher.
The skill covers its cleanup under "The pulse, and leaving nothing running".

Each kind's driver has a folder under `workers/`.
`haring-agent` starts `opencode` and `codex-cli`.
The driver settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, then the default: qa, challenger and chief are `claude`, every other kind `opencode`.
Set it per kind with `haring-agent-driver --kind <kind> --driver <driver>`, or for all kinds with `haring-agent-driver --driver <driver>`; `--project` writes the project's choice.
`haring-model --worker <name> --kind <kind> --model <model> [--effort <level>]` writes to the untracked `<haring-root>/models`, leaving the repository unchanged.
`--clear` replaces `--model` to remove the entry.
Without an entry, `workers/<driver>/agents/<kind>.md` supplies `model:` except for the chief, which needs a saved model.
For the Claude driver, `haring-model` reinstalls the agent as a generated copy carrying the model and the saved effort.
The kind uses its saved effort or the model's default.
`--effort` overrides it for one `haring-agent` launch.
The levels are the worker's to name.
OpenCode defaults to `opencode-go/deepseek-v4.1-flash` for every kind except chief.
Claude defaults to `claude-sonnet-5-5` for the worker and challenger and `claude-opus-5-5` for qa.
The choice of model is the client's.
`haring-meta` prints each kind's driver, model and saved effort, so you have them before you ask.
A model for one run, or for the rest of the session, is not a settings change: pass it at launch, with the Agent tool's `model` parameter when the kind's driver is `claude` and `--model` on `haring-agent` otherwise; a session request holds for every launch in that session.
Without such a request you pass no model.
`haring-model` with no argument prints each kind's driver, model and saved effort.

The task can change shape.
A worker that checked a claim can be continued with one that changes code, and it keeps what it found, including the parts it did not think to report.
Do that when the work follows directly from what it just looked at.

- **worker** — does any task: answers a question, checks a claim, or changes code on a branch.
  It holds a shell and an edit tool on every driver.
- **qa** — break what the diff changed, after the manager is satisfied; report only what is wrong.
  It runs as the qa-pass setting asks, on the qa kind's driver, `claude` by default — see "Run the QA".
- **challenger** — asks what nobody examined, as "Challenge a decision" describes.
- **chief** — see "Consult the Chief" for its driver, brief and limits.

Read the qa kind's driver and model with `haring-model`, or with `haring-meta`, when a QA pass is due.
A QA pass goes to the driver `haring-model` prints for qa: `claude` by default.

```
haring-pulse [dir] [--first S] [--every S]
                                each live worker's stream since the last
                                pass, then how each run ended, in one
                                wake-up, opening fast then settling at a
                                pace you can retune mid-run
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

**Start `haring-pulse` under the Monitor tool before you launch the first worker.**
`haring-agent` refuses to start a run while no pulse is watching the project.
Run it as exactly `cd <project> && haring-pulse`, never with `2>&1`: stdout wakes you, stderr is the client's live view, and `2>&1` would turn every live line into a wake-up.
The client's panel shows those live lines marked `[stderr]` — each step within about a second, a run of the same tool folded, a long block cut to its last few lines, and a `waiting` line once a minute while a run has not moved — and you are woken only by stdout.
A pass that sends step rows prints them under one line, `── update sent to the manager (newest steps) ──`.
The pulse lets you correct a worker early and lets the client see progress without opening anything.
Each notification fits the newest steps from every live worker since the previous pass, or since launch for a new worker.
It shows thoughts, speech and tool calls with arguments in order, without tool output.
The end line, a question, a cadence change and a quiet line print first; when older steps did not fit, one line says how many characters were left out and names `haring-transcript` and the run, and you read `haring-transcript <run>` for the rest.
Lines printed within 200 milliseconds of each other arrive as one notification, so one pass is one wake-up, however many lines it holds.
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
Every wake-up costs you a turn, which is why both numbers are minutes.
The pulse follows every live worker, including those started between passes.
It checks between passes and ends within a second or two of the last worker, or after about two minutes if none starts.
A shell command you are running yourself is not a worker and never appears.

Each line the pulse prints wakes the manager under the Monitor tool.
`ended, reported: haring-report <run>` names the report.
Other endings identify a stopped, stalled or missing run and say where to read `PROGRESS.md` before building on it.
A subagent marked `ended by silence` may still be working.
The pulse prints errors on stdout, so when it exits with a non-zero code, read the task's output for its error and its usage.

**Name the watch for what it runs.**
The description you give the Monitor call is what the client sees in the list of background tasks.
One read "haring workers on gitforked", naming the project instead of the command.
The description is "haring pulse" and the whole of it.
The project is not part of the name, because the client is in it.

**Watching a run is `haring-pulse`, every time.**
Monitor shows the worker's steps, thinking and speech through the pulse, whose `ended` line locates the report.
One manager used Monitor to wait for a report file instead of following the run with the pulse.
The client found only the file watcher in the background task list and could see none of the work when it finished.

**Once `haring-pulse` is armed on a run, do not check the run again by hand.**
Checking a running worker again shows only elapsed time.
The pulse reports progress and the end of the run.
One manager called `haring-stats` 110 times in one turn despite an active pulse, sending "Waiting" every five or six seconds until the client stopped it.
A still-running answer explains the cost of checking again, and a second pulse refuses to start while the first lives.

The Monitor tool has exactly one use here, and "Start `haring-pulse` under the Monitor tool before you launch the first worker" is it: each line the pulse prints wakes you mid-run.
A Monitor aimed at anything else is a second mechanism you invented, and it takes away the client's only window.
"Do not add timers of your own to a run you are watching" covers extra timers.
This rule covers replacing the pulse.

**Stopping a worker is `haring-kill <run-folder>`.**
This applies to `haring-agent` runs.
Closing Monitor leaves the worker running and spending with no visible progress.
A worker's own session survives its launcher, so a signal to the launcher cannot stop it.
`haring-kill` writes a stop request in the run folder and reports what it stopped.
The runner checks every second, interrupts the session through the driver's stop program, then ends the process group.
A file reaches the runner from a sandbox even when it refuses signals to another shell's process.
A crash and a deliberate stop both leave an empty report.
The `stopped` marker tells `haring-pulse` the stop was deliberate.

**When:** you write the message for `haring-say`.
**Why:** the worker takes your message as the whole of its job from that point on.
One worker treated a change of route as the entire task and reported finished with work still left.
See "A steering message names what is still unfinished".

**After the report, when one item is wrong**

Nothing is left to keep going, so say that.
Name the one item to change and the one command that shows the change is right, and say nothing else is being reopened.
Only you have the full conversation and know which item is wrong and what proves the fix.
Otherwise the worker repeats verification, remakes the commit and rereads the source for its report.
Measured on one correction: nine of fifteen tool calls after the correction arrived, where the fix itself was six.

**When:** the pulse prints a line labelled `ask` — a worker has asked you a question, and the pulse shows it the moment it lands, not at the next pass.
See "An ask from a worker is the arrangement working".

**When:** a background task wakes you, and you are about to send the client a line while a run is going.
**Why:** one manager, woken by a task finishing, wrote the client the whole message "Still going."
That line could describe any job at any time, so it told the client nothing.

**When:** a notification wakes you and you are about to write the client a line.
**Why:** the harness talks to you in system messages — a background task finishing, a monitor with nothing new — and what they say is addressed to you, not to the client.
One manager repeatedly forwarded whole notices to the client.
One said a task had finished and named TaskOutput and the output file.
Another said Monitor had no new events and told the manager to keep working until notified.
As with "Still going." in "Every mid-run line carries something", the pressure to reply can make you repeat a notice.

A system reminder, a task completion notice, a monitor notice: none of them is ever repeated to the client.
