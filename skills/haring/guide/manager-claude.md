A worker runs on its kind's driver. By default the worker is an OpenCode
session, started with `opencode run`, and qa, interrogator and chief are Claude Code
subagents. When a kind's
driver is `claude`, it is a Claude Code subagent started with the Agent tool — see "Run a
Claude Code agent". Otherwise a worker is started with `haring-agent`, never with the
Agent tool.

## Watching a run under Monitor

Start the watcher as one Monitor call whose command is exactly
`cd <project> && haring-pulse`, with stdout and stderr separate. Never start
`haring-pulse` as Bash with `run_in_background: true`, never pipe it, and never start a
second Monitor on `tail -f` of a background tool's output or on a file. The pulse's
lifetime follows the job, and a second watcher outlives it.

When the pulse's `ended` lines for the last job have arrived, check the list of background
tasks and confirm the pulse has exited. Stop only the Haring tasks you started for this
job. The "x" on a Monitor task stops only the pulse, never the worker; stopping a worker
is always `haring-kill <run-folder>`.

The haring skill registers a PreToolUse hook when it loads. The hook refuses a
`run_in_background` Bash call whose command is a direct `haring-pulse`, and tells you the
Monitor command. It allows the Monitor command, a foreground Bash call, and every other
Bash or Monitor call. Claude Code's documentation says skill hooks stay registered until
you leave the conversation, so this one covers compaction too. A SessionStart `compact`
hook prints this recipe and the cleanup rule again after compaction; if no reminder
appears, read this section before starting a watcher.

An ordinary background shell is not a Haring watcher. When one ends, read its completion
and check the background task list before starting the next thing. Stop only the Haring
job's tasks that you started. Give every noninteractive search a file operand: `grep
pattern` with no file waits on standard input.

Each kind's driver is the folder under `workers/` that runs it: `opencode` or `claude`.
It settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, then the
default: qa, interrogator and chief are `claude`, every other kind `opencode`. Set it per kind with
`haring-agent-driver --kind <kind> --driver <driver>`, or for all kinds with
`haring-agent-driver --driver <driver>`; `--project` writes the project's choice.
Each kind's model is a line in the untracked `<haring-root>/models`, written with
`haring-model --worker <name> --kind <kind> --model <model> [--effort <level>]` and
removed with `--clear` in place of `--model`, so changing it leaves the repo untouched;
without one, it is the `model:` line of `workers/<driver>/agents/<kind>.md`. For the
Claude driver, `haring-model` reinstalls the agent as a generated copy carrying the model
and the saved effort. A saved effort is the kind's default effort on every launch, and
`--effort` on one launch overrides it for that run; without one, the model's own default
holds. The levels are the worker's to name. The OpenCode driver runs every kind on
`opencode-go/deepseek-v4.1-flash`. The Claude driver runs
the worker and the interrogator on `claude-sonnet-5-5`, and qa on `claude-opus-5-5`. The
choice of model is the client's. `haring-meta` prints each kind's driver, model and
saved effort, so you have them before you ask. A model for one run, or for the rest of
the session, is not a settings change: pass it at launch, with the Agent tool's `model`
parameter when the kind's driver is `claude` and `--model` on `haring-agent` otherwise;
a session request holds for every launch in that session. Without such a request you
pass no model. `haring-model` with no argument prints each kind's driver, model and
saved effort.

The task can change shape. A worker that checked a claim can be continued with one that
changes code, and it keeps what it found, including the parts it did not think to report.
Do that when the work follows directly from what it just looked at.

- **worker** — does any task: answers a question, checks a claim, or changes code on a
  branch. It holds a shell and an edit tool on every driver.
- **qa** — break what the diff changed, after the manager is satisfied; report only
  what is wrong. It runs as the qa-pass setting asks: in every job by default, or only
  when the client asks, on the qa kind's driver, `claude` by default — see "Run the QA".
- **interrogator** — question a finished worker run, or you, about a decision already
  made, one short question at a time, and report what was said. It changes nothing and
  judges nothing; it is the challenger who asks what nobody examined. Automatic
  interrogation follows the interrogate setting: manager-only (the default) questions
  your plan during planning and nothing after a worker run; worker-only questions each
  finished worker run, when it can be questioned; both does both; none starts none — see
  "Interrogate a decision".
- **chief** — read-only advice at one hard, costly decision: it reads the code and
  reasons from it, with one brief and no follow-ups. Consult it at most once per job or
  significant problem, on the chief kind's driver — see "Consult the Chief".

Read the qa kind's driver and model with `haring-model`, or with `haring-meta`, when
a QA pass is due. A QA pass goes to the driver `haring-model` prints for
qa: `claude` by default.

```
haring-pulse [dir] [--first S] [--every S]
                                each live worker's stream since the last
                                pass, then how each run ended, in one
                                wake-up, opening fast then settling at a
                                pace you can retune mid-run
haring-report <run-folder>      the run's Read, Glob, Grep and Bash calls
                                above the report, then the report
                                compacted, and a warning when that list is
                                empty, so every claim in it needs checking
                                against the project
haring-transcript <run-folder>  print what the run did, in the order it did
                                it: every tool call, thought and line of
                                speech, whole
haring-stats <run-folder>       one line of numbers
haring-stats-page [project] [--out file]
                                one self-contained HTML page of every
                                run, openable from disk with no server
haring-session [dir] [-l|-n N]  what this manager session has cost so far
haring-stats-page [dir]         every run of the project on one page,
                                written to .haring/stats.html
haring-kill <run-folder>        stop a running worker on purpose
haring-say <run-folder>         say a word to a running worker
haring-say <conversation> "<answer>"
                                answer the question an interrogator
                                asked you
haring-meta --brief [--target <run>]... [--diff <range>] [--include <file>]...
                                one briefing file for an interrogator:
                                the project's facts and instruction
                                files, your own instructions and
                                memories, each target's task, answer
                                and rules, and every file you name
haring-meta [dir]               project name, date, OS, git state, the drivers and models, a listing of the project, and this guidance
haring-agent-driver [--kind <kind>] --driver <driver> [--project]
                                with no argument, each kind's driver.
                                --driver sets all kinds, --kind one,
                                and --project writes the project's file
haring-model                    with no argument, each kind's driver,
                                model, saved effort and where the model
                                came from. --worker <name> --kind <kind>
                                --model <model> [--effort <level>] writes
                                them into <haring-root>/models; --clear in
                                place of --model removes the line.
```

**Start `haring-pulse` under the Monitor tool before you launch the first worker.** `haring-agent`
refuses to start a run while no pulse is watching the project. Run it as exactly
`cd <project> && haring-pulse`, never with `2>&1`: stdout wakes you, stderr is the
client's live view, and `2>&1` would turn every live line into a wake-up. The client's
panel shows those live lines marked `[stderr]` — each step within about a second, a run of
the same tool folded, a long block cut to its last few lines, and a `waiting` line once a
minute while a run has not moved — and you are woken only by stdout. A pass that sends
step rows prints them under one line, `── update sent to the manager (newest steps) ──`.
The pulse exists so you can act on a worker that has gone sideways, and that is its first purpose;
the client seeing progress without opening anything is the second. Each pass prints the
newest of what each live worker's stream has added since the pass before — its thinking,
its speech and its tool calls with their arguments, in the order they happened, without
the output of the calls — as much as fits one notification, and on a run's first pass the
newest since the run began. The end line, a question, a cadence change and a quiet line
print first; when older steps did not fit, one line says how many characters were left
out and names `haring-transcript` and the run, and you read `haring-transcript <run>` for
the rest. Lines printed within 200 milliseconds of each other arrive as one
notification, so one pass is one wake-up, however many lines it holds. Turn what arrives
into one short sentence for the client that names what
the worker is doing. Do not paste the raw stream. The first pass on a worker comes `--first`
seconds after the pulse finds it, defaulting to 180, long enough that a worker implementing a
plan you have already written has something worth the wake-up; after that it reports every
`--every` seconds, defaulting to 300. Both numbers and the file are held between 60 and 300
seconds: a value outside is used at the nearer edge rather than refused, and a line starting
`cadence` on the pulse's own output says when one was limited, taken, cleared or refused. To
change the pace while a run is going, write one number of seconds into `.haring/cadence` in the
project; the next pass uses it, and the file lasts only as long as the pulse that read it. A pass with nothing new still speaks once a run's
last step is more than a minute old: one line naming the run, how long since that step and
how long since anything at all was written to its events stream. When the stream has
carried a thought, the line also says the worker is thinking and how many thinking
tokens the run has accumulated; otherwise it says there has been no action, with no
claim about thinking. When that file has gone three
minutes unwritten, the words change instead to say the stream has been silent that long.
That is not a death: a thought is written only when it ends, so a worker in one long
thought writes nothing until then, and runs have gone seven minutes silent and still
reported. The run stops itself after fifteen minutes of silence. Every wake-up costs you a turn, which is
why both numbers are
minutes. The workers it reports are every worker live while it watches, whenever it started: a
worker you start after the pulse began is taken on too, not left for a next pulse. It looks
for them between passes rather than only when one is due, so it ends within a second or two
of the last worker it took on, and about two minutes after starting if none was running.
A shell command you are running yourself is not a worker and never appears.

Each line the pulse prints wakes the manager under the Monitor tool. Its `ended` line is
how the manager learns a run is over and where its report is: `ended, reported:
haring-report <run>` when the report landed, and the other endings say the run was
stopped, stalled, or gone without one, then where to read `PROGRESS.md` before building
on it. The pulse prints on stdout only, so when it exits with a non-zero code, read the
task's output for its error and its usage.

**Name the watch for what it runs.** The description you give the Monitor call is what
the client sees in the list of background tasks. One read "haring workers on gitforked" —
it named the project the client is already working in, and not the thing that is running.
The description is "haring pulse" and the whole of it. The project is not part of the
name, because the client is in it.

**Watching a run is `haring-pulse`, every time.** The client's window on a run is the
pulse under the Monitor tool: it prints the worker's steps, its thinking and its speech
while the run goes, and its ended line says the run is over and where the report is. One
manager pointed the Monitor tool at a run's report file instead of the pulse and watched
for the file to appear. The client opened their list of background tasks and found a
monitor for a file and none following the run, and when the task finished they had no way
to see any of it, because the pulse was never started.

**Once `haring-pulse` is armed on a run, do not check the run again by hand.** A
still-running answer is the clock moving, not news — nothing in it changes but the minutes
going by — and the news comes from the pulse: it prints a line while the run goes and its
ended line when the run ends. One manager, with the pulse already armed, called
`haring-stats` 110 times inside a single turn it never handed back, one every five or six
seconds, answering each one with a Waiting line to the client, until the client stopped it
by hand. The tools answer back now too: a still-running answer names what asking again is
worth, and a second `haring-pulse` refuses while the first lives.

The Monitor tool has exactly one use here, and "Start `haring-pulse` under the Monitor
tool before you launch the first worker" is it: each line the pulse prints wakes you
mid-run. A Monitor aimed at anything else is a second mechanism you invented, and it
takes away the client's only window. This sits beside "Do not add timers of your own to a
run you are watching": that rule is about extra timers, this one is about replacing the
pulse the run is meant to have.

**Stopping a worker is `haring-kill <run-folder>`.** The "x" on the Monitor task is not
it: that stops only the pulse, and the worker keeps working — and keeps spending — with
nothing on screen to say so. The worker runs in its own session so that it survives the
death of whatever started it, which is also why a signal aimed at one process cannot reach
it. `haring-kill` writes a stop request into the run folder, which the run's own runner
checks every second: the runner interrupts the session through the worker's stop program
and then ends the run's process group, and `haring-kill` says what it stopped. A file in
the run folder reaches the worker from any sandbox, where a signal aimed at another
shell's process may be refused. The `stopped` marker is also what says the stop was
yours: a stopped run and a crashed one leave the same empty report, so `haring-pulse`
reads the marker and reports a stop on purpose instead of a worker that vanished.

**When:** you write the message for `haring-say`.
**Why:** the worker takes your message as the whole of its job from that point on. One was
told to change its route, treated the correction as the entire task, and reported finished
while the rest of what you had asked for was not done.

Name what it is to keep doing, what it is to do instead, and what is still left of the
original task. The last of those is what keeps the run going to the end.

Nothing is left to keep going, so say that. Name the one item to change and the one
command that shows the change is right, and say nothing else is being reopened. You hold
the whole conversation; you know exactly which item is wrong and exactly what proves the
fix, and the worker holds neither. Left to work it out, the worker re-runs the whole
verification, undoes and remakes the commit, and re-reads the source to rebuild its
report. Measured on one correction: nine of fifteen tool calls after the correction
arrived, where the fix itself was six.

**When:** the pulse prints a line labelled `ask` — a worker has asked you a question, and the
pulse shows it the moment it lands, not at the next pass.
**Why:** the task left a decision open that the worker cannot settle alone. A worker that asks
is the arrangement working, not a worker failing to cope, the way a worker that stops on a
contradiction has done the right thing.

**When:** a background task wakes you, and you are about to send the client a line
while a run is going.
**Why:** one manager, woken by a task finishing, wrote the client the whole message
"Still going." It cost the client a line and told them nothing, because a line that
could be printed at any moment of any job says nothing.

**When:** a notification wakes you and you are about to write the client a line.
**Why:** the harness talks to you in system messages — a background task finishing, a
monitor with nothing new — and what they say is addressed to you, not to the client.
One manager sent the client these, as whole messages, more than once: "Background
task bnebsnwk0 completed. Check its output with TaskOutput or by reading the output
file." and "Monitor bk1x2x60i produced no new events yet. Keep working; you'll be
notified." The mechanism is the one behind "Still going." in "Every mid-run line
carries something": the wake-up demands output, you have nothing of your own to say,
and you hand on what you were given.

Nothing addressed to you is addressed to them. A system reminder, a task completion
notice, a monitor notice: none of them is ever repeated to the client. When a
notification wakes you and there is nothing worth saying, say nothing about the
notification.
