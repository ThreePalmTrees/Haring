A worker runs on its kind's driver. By default every kind's driver is `codex`, a Codex
CLI subagent you start with `spawn_agent` — see "Run a Codex subagent". The OpenCode
driver stays as another choice, started with `haring-agent`. When a kind's driver is
`claude`, it is a Claude Code subagent started with the Agent tool — see "Run a Claude
Code agent"; only a Claude Code manager can start it, so a Codex manager does not use it.
Otherwise a worker is started with `haring-agent`, never with `spawn_agent` or the Agent
tool.

Each kind's driver is the folder under `workers/` that runs it: `codex`, `opencode` or
`claude`. It settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, then
the default: `codex` for every kind. Set it per kind with
`haring-agent-driver --kind <kind> --driver <driver>`, or for all kinds with
`haring-agent-driver --driver <driver>`; `--project` writes the project's choice.
Each kind's model is a line in the untracked `<haring-root>/models`, written with
`haring-model --worker <name> --kind <kind> --model <model> [--effort <level>]` and
removed with `--clear` in place of `--model`, so changing it leaves the repo untouched;
without one, it is the `model:` line of `workers/<driver>/agents/<kind>.md`. For a Codex
subagent, `haring-model` reinstalls the generated copy carrying that model and the saved
effort. The Codex
source files say `model: auto`, and `agents-config install` leaves that line out of the
copy when no models-file line sets it, so the subagent takes your model;
`haring-model --worker codex --kind <kind> --model <model>` saves one into the installed
agent. A saved effort is the kind's default effort on every
launch, and `--effort` on one launch overrides it for that run; without one, the model's
own default holds. The levels are the worker's to name. For the Claude driver, `haring-model`
reinstalls the agent as a generated copy carrying the model and the saved effort. The
OpenCode driver runs every kind on
`opencode-go/deepseek-v4.1-flash`. The Claude driver runs the worker on
`claude-sonnet-5-5`, and qa on `claude-opus-5-5`. The choice of model is the client's.
`haring-meta` prints each kind's driver, model and saved effort, so you have them before
you ask. A model for one run, or for the rest of the session, is not a settings change:
pass it at launch, with `spawn_agent`'s `model` parameter when the kind's driver is
`codex`, the Agent tool's `model` parameter when it is `claude`, and `--model` on
`haring-agent` otherwise; a session request holds for every launch in that session.
Without such a request you pass no model. `haring-model` with no argument prints each
kind's driver, model and saved effort.

The task can change shape. A worker that checked a claim can be continued with one that
changes code, and it keeps what it found, including the parts it did not think to report.
Do that when the work follows directly from what it just looked at.

- **worker** — does any task: answers a question, checks a claim, or changes code on a
  branch. It holds a shell and an edit tool on every driver.
- **qa** — break what the diff changed, after the manager is satisfied; report only
  what is wrong. It runs as the qa-pass setting asks: in every job by default, or only
  when the client asks, on the qa kind's driver, `codex` by default, started as a Codex
  subagent with `agent_type: "haring-qa"` — see "Run the QA".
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
qa: `codex` by default.

- **`codex`** — the same route as "Run a Codex subagent", with
  `agent_type: "haring-qa"`: start the pulse, spawn the subagent, find the run, and read
  `haring-report` when the pulse's ended line names it. Pass no `model` unless the client
  asks for a different model on that one pass; then pass it as `spawn_agent`'s `model`.
  The saved model `haring-model` prints is installed in `haring-qa`.
- **`claude`** — start the Claude Code agent with the Agent tool,
  `subagent_type: "haring-qa"`. Pass no `model` parameter unless the client asks for a
  different model on that one pass; then pass the Agent tool's `model` parameter. The
  saved model `haring-model` prints is installed in `haring-qa`. The agent reads the QA
  rules and the report schema itself; your prompt is the pointer to the task file, as
  "Every task is a file" says, and the file is written as you would write any worker's,
  with the base and head commits and the project path. Its final message is the report,
  as JSON. Run it in the background and carry on. The pulse
  records the subagent as a run too, so the pulse follows its run folder and its ended
  line names its report.
- **`opencode`** — start it with `haring-agent qa <workdir> <prompt-file>`, and follow
  it like any other run.

A model the client names for the pass ("QA it with sonnet") is passed at launch, not
saved: `spawn_agent`'s `model` for `codex`, the Agent tool's `model` parameter for
`claude`, and `--model` on `haring-agent` for `opencode`. A request for the session holds
for every launch in it.

### Run a Codex subagent

1. Start `haring-pulse` as an `exec_command` that keeps running. It waits up to two
   minutes for a first worker. `haring-agent` refuses a launch while no pulse is
   watching the project, so start the pulse before the worker, and start a new pulse
   promptly if this one ends first.
   `exec_command` returns after at most 30 seconds; a pulse still running returns a
   session id, so keep it.
2. Start the worker with `spawn_agent`: `agent_type: "haring-<kind>"`, a `task_name` of
   lowercase letters, digits and underscores, and `message` the pointer to the task
   file, as "Every task is a file" says.
   `fork_turns: "none"`, because the agent file already carries every rule and the
   report schema and the worker must not inherit your history. Pass no `model` unless
   the client asks for one; then pass it as `spawn_agent`'s `model`, for that run or for
   every launch in the session when the client says so. The saved model, which
   `haring-model` prints, is installed in the agent. `spawn_agent` returns the thread id.
3. The pulse adopts the subagent as the run `<stamp>-<kind>-<thread id>` under
   `.haring/runs`. Find it with `ls .haring/runs | grep <thread id>`. For this route
   the pulse is what follows it: start no separate wait.
4. Follow it in a loop: read the pulse session with `write_stdin`, empty chars and
   `yield_time_ms: 300000`. When the call runs inside a code cell, wait on the cell with
   `yield_time_ms: 300000` too. After each read that brought a pass, tell the client one
   sentence naming what the worker is doing. Nothing wakes you when a shell command ends,
   so the loop is what keeps the turn open: never end your turn while a worker runs. Do
   not call `wait_agent`: it also returns each time the subagent sends you a message,
   and every return costs a model request. Measured: one request per pulse pass this
   way, against 3.3 with a `wait_agent` loop.
5. Steering is `send_message` with the thread id and the message. The rules for a
   steering message still hold.
6. `interrupt_agent` stops the subagent's current turn, and `followup_task` gives it a
   next task, which is how a worker is continued. `haring-say` and `haring-kill` do not
   reach a subagent: both exit 1, naming the thread id.
7. When the subagent finishes, the pulse writes `report.json`, prints the run's `ended`
   line and exits, so the read in progress returns at once with the last pass. Then
   `haring-report <run>` reads the report.

A QA pass is the same with `agent_type: "haring-qa"`.

The command-line `opencode` worker runs through `haring-agent`. The default `codex`
subagent is started with `spawn_agent` in "Run a Codex subagent". A `claude` subagent is
started with the Agent tool in "Run a Claude Code agent".

When the kind's driver is `opencode`, start `haring-agent`, then follow the run through
the pulse alone: read the pulse session with `write_stdin` at `yield_time_ms: 300000`,
and the read in progress returns when the pulse prints the run's `ended` line. Start no
separate wait command. When `haring-agent` refuses an OpenCode launch because Codex cannot
write OpenCode's data folder, tell the client to restart Codex with `codex -p haring`.

`haring-agent` puts `Quick: ` at the front of every prompt it hands over, fresh or
continued. You do not write it — typing it as well makes the prompt open `Quick: Quick:`.
It also prepends the `haring-meta` block to a fresh worker's prompt, and to nothing
else: a continue already has one from the run it continues. You never paste the block
into a task yourself.
`--effort` is optional, and no kind ships with one: a kind runs at the effort saved for
it with `haring-model`, and with none saved, at the model's own default. `--effort` is a
one-run override of the saved effort. The levels are the worker's own: the Codex worker
takes minimal, low, medium, high and xhigh, the Codex CLI's `model_reasoning_effort`
values; the OpenCode worker takes low, high and max, written as a model variant; the
Claude worker takes low, medium, high, xhigh and max. Every
number below was measured on `glm-5.3-flash` under the earlier Claude Code launcher, and
describes that model, not necessarily another one.
Measured on a single-fact extraction, low was correct all three times and twice as fast:
9, 12 and 9 seconds against 18, 14 and 26. Measured on a task with several numbered
questions, low and medium each came back with a non-answer of about 180 characters where
the default answered in full, and one real question task at low effort returned an empty
report having made no tool call at all. Low is for one fact from one file, and for nothing with
several numbered questions.

```
haring-pulse [dir] [--first S] [--every S]
                                each live worker's newest steps that fit,
                                the end line first, then how each run
                                ended, in one wake-up, opening fast then
                                settling at a pace you can retune mid-run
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

**Keep your turn open while a worker runs.** Under a Codex manager, `exec_command` runs
a command and returns after at most 30 seconds; a command still running returns a session
id. Start the pulse with it, keep the session id, and read the new output with
`write_stdin` — empty chars and a `yield_time_ms` of 300000 — which waits for more, up to
the pulse's exit. Nothing wakes you when a shell command ends, so keep reading until the
read in progress returns with the run's `ended` line, and do not end your turn while the
worker runs. Under a Claude Code manager the pulse runs under the Monitor tool, and each
line it prints wakes you. Start it as exactly `cd <project> && haring-pulse`, never with
`2>&1`: stdout wakes you, stderr is the client's live view, and `2>&1` would turn every
live line into a wake-up. The client's panel shows those live lines marked `[stderr]`, and
a pass that sends step rows prints them under `── update sent to the manager (newest steps) ──`.
Either way the client can open the session and follow the worker
as it happens — they may open it and look; they will not watch.

Ending the turn gives none of that. The client sees a message that reads as finished
while the worker goes on with nobody reading its pulse, and nothing brings you back when
it ends. For the same reason, do not write "I will come back when this finishes" —
nothing will bring you back, and saying it makes a running job look like a finished one.

**Start `haring-pulse` with `exec_command` before you launch the first worker.** It
waits up to two minutes for a first worker. `haring-agent` refuses to start a run while
no pulse is watching the project, so start the pulse first and restart it promptly each
time it ends. The pulse exists so you can act on a worker that has gone sideways, and
that is its first purpose; the client seeing progress without opening anything is the
second. Each pass prints the newest of what each live worker's stream has added since the
pass before — its thinking, its speech and its tool calls with their arguments, in the
order they happened, without the output of the calls — as much as fits one notification,
and on a run's first pass the newest since the run began. The end line, a question, a
cadence change and a quiet line print first; when older steps did not fit, one line says
how many characters were left out and names `haring-transcript` and the run, and you read
`haring-transcript <run>` for the rest. One read with `write_stdin` shows everything
since the last read, however many lines it holds. Turn what arrives into one short sentence for the client
that names what the worker is doing. Do not paste the raw stream. The first pass on a
worker comes `--first` seconds after the pulse finds it, defaulting to 180, long enough
that a worker implementing a plan you have already written has something worth the read;
after that it reports every `--every` seconds, defaulting to 300. Both numbers and the
file are held between 60 and 300 seconds: a value outside is used at the nearer edge
rather than refused, and a line starting `cadence` on the pulse's own output says when
one was limited, taken, cleared or refused. To change the pace while a run is going,
write one number of seconds into `.haring/cadence` in the project; the next pass uses
it, and the file lasts only as long as the pulse that read it. A pass with nothing new
still speaks once a run's last step is more than a minute old: one line naming the run,
how long since that step and how long since anything at all was written to its events
stream. When the stream has carried a thought, the line also says the worker is thinking
and how many thinking tokens the run has accumulated; otherwise it says there has been
no action, with no claim about thinking. When that file has gone three minutes unwritten,
the words change instead to say the stream has been silent that long. That is not a
death: a thought is written only when it ends, so a worker in one long thought writes
nothing until then, and runs have gone seven minutes silent and still reported. The run
stops itself after fifteen minutes of silence. Each pass is one read and one sentence to
the client, which is why both numbers are minutes. The workers it reports are every
worker live while it watches, whenever it started: a worker you start after the pulse
began is taken on too, not left for a next pulse. It looks for them between passes rather
than only when one is due, so it ends within a second or two of the last worker it took
on, and about two minutes after starting if none was running. A shell command you are
running yourself is not a worker and never appears.

A single pulse covers every worker it takes on, so each read of its session with
`write_stdin` shows every pass since your last read. This is how you see a worker
mid-run, at the pulse's pace.

Each line the pulse prints reaches the manager: under the Monitor tool it wakes you, and
under a Codex manager it is in the next `write_stdin` read. Its `ended` line is how the
manager learns a run is over and where its report is: `ended, reported:
haring-report <run>` when the report landed, and the other endings say the run was
stopped, stalled, or gone without one, then where to read `PROGRESS.md` before building
on it. When the pulse exits with a non-zero code, read its output for the error and the
usage.

**Keep the pulse command short for what it runs.** The command line is what the client
reads in the session. One read "haring workers on gitforked" —
it named the project the client is already working in, and not the thing that is running.
The command is `haring-pulse` and the whole of it. The project is not part of the
command, because the client is in it.

**Watching a run is the pulse, every time.** The client's window on a run is the pulse:
under a Claude Code manager it runs under the Monitor tool, and under a Codex manager it
is the session you read with `write_stdin`. It prints the worker's steps, its thinking and
its speech while the run goes, and its ended line says the run is over and where the report
is. One manager pointed the Monitor tool at a run's report file instead of the pulse and
watched for the file to appear. The client opened their list of background tasks and found
a monitor for a file and none following the run, and when the task finished they had no way
to see any of it, because the pulse was never started. A Codex manager that waits on a
report file has the same result.

**Once the pulse is armed on a run, do not check the run again by hand.** A
still-running answer is the clock moving, not news — nothing in it changes but the minutes
going by — and the news comes from the pulse: it prints a line while the run goes and its
ended line when the run ends. One manager, with the pulse already armed, called
`haring-stats` 110 times inside a single turn it never handed back, one every five or six
seconds, answering each one with a Waiting line to the client, until the client stopped it
by hand. The tools answer back now too: a still-running answer names what asking again is
worth, and a second `haring-pulse` refuses while the first lives.

The pulse is the one watcher you start for a run. Under a Claude Code manager the Monitor
tool has exactly one use here: the pulse you start before the first worker, because each
line it prints wakes you mid-run; start it as exactly `cd <project> && haring-pulse`, never
with `2>&1`, so stdout wakes you and stderr stays the client's live view, marked `[stderr]`
in the client's panel, with step rows under `── update sent to the manager (newest steps) ──`.
Under a Codex manager the pulse is the `exec_command`
session you read with `write_stdin`, and a watch aimed at anything else is the same
mistake. A second watcher aimed at anything else is a mechanism you invented, and it takes
away the client's only window. This sits beside "Do not add timers of your own to a run
you are watching": that rule is about extra timers, this one is about replacing the pulse
the run is meant to have.

**Stopping a worker is `haring-kill <run-folder>`.** Stopping the pulse is not it:
closing the Monitor task, or ending the pulse session, stops only the pulse, and the
worker keeps working — and keeps spending — with nothing on screen to say so. The worker
runs in its own session so that it survives the death of whatever started it, which is
also why a signal aimed at one process cannot reach it. `haring-kill` writes a stop request
into the run folder, which the run's own runner checks every second: the runner interrupts
the session through the worker's stop program and then ends the run's process group, and
`haring-kill` says what it stopped. A file in the run folder reaches the worker from any
sandbox, where a signal aimed at another shell's process is refused. The `stopped` marker
is also what says the stop was yours: a stopped run and a crashed one leave the same empty
report, so `haring-pulse` reads the marker and reports a stop on purpose instead of a
worker that vanished. A codex subagent is stopped with `interrupt_agent`, which ends its
current turn; `haring-kill` exits 1 for it, naming the thread id.

**Saying something to a worker that is running is `haring-say <run-folder> "<message>"`.**
It is for a correction the worker can act on without starting over. The message is queued
into `say.jsonl` in the run folder and answered before the run ends; a worker mid-turn
takes it when that turn ends, not in the middle of one. It exits 0 once the message is
handed over, or queued for a worker that will take it, 1 when the run has already finished
and there is no worker left to say it to, and 2 when called wrongly. A worker cannot call
it, the same as `haring-kill`. A codex subagent takes a message only through
`send_message` while it runs; `haring-say` exits 1 for it, naming the thread id.

`haring-say` puts a correction in front of an OpenCode worker that is on the right task
by the wrong route, and costs one message. `haring-kill` is for an OpenCode worker on the
wrong task, where no message can put it back and every further minute goes on work you
will throw away. For a codex subagent, `send_message` with the thread id and the message
is the correction, and `interrupt_agent` ends a turn on the wrong task; `followup_task`
then gives it the task you want instead. `haring-kill` and `haring-say` exit 1 for it,
naming the thread id.

**When:** you write the message for `send_message` or `haring-say`, or the task in a
`followup_task` that corrects a finished one.
**Why:** the worker takes your message as the whole of its job from that point on. One was
told to change its route, treated the correction as the entire task, and reported finished
while the rest of what you had asked for was not done.

Name what it is to keep doing, what it is to do instead, and what is still left of the
original task. The last of those is what keeps the run going to the end. The same rule
applies to a `send_message` message and to a `followup_task`.

Nothing is left to keep going, so say that. Name the one item to change and the one
command that shows the change is right, and say nothing else is being reopened. You hold
the whole conversation; you know exactly which item is wrong and exactly what proves the
fix, and the worker holds neither. Left to work it out, the worker re-runs the whole
verification, undoes and remakes the commit, and re-reads the source to rebuild its
report. Measured on one correction: nine of fifteen tool calls after the correction
arrived, where the fix itself was six. For a codex subagent, this correction is a
`followup_task` with that one item and its proof in the task.

Read `PROGRESS.md` first, then the run's own `events.jsonl`, which is written entry by
entry as it happens. The pulse reads the same stream. OpenCode writes no event while
it retries the endpoint or while a command runs, and a Codex run writes a tool call only
when it completes, so a worker waiting on the API and a worker inside a long command look
the same: nothing new.

- The same tool call again and again — stuck in a loop. For an OpenCode worker, stop it
  with `haring-kill`, restate the task in a fresh run, and say what it looped on. For a
  codex subagent, `interrupt_agent` ends the turn; then `followup_task` restates the
  task, saying what it looped on.
- Reads of files unrelated to the task — lost. The task was under-specified or too wide.
- Many completed calls, steady progress — genuinely a big task. Let it finish, split it
  next time.
- Few calls, no new events, process alive — a long thought, a long command, or the
  endpoint not answering. Its last events and, when it keeps one, its last `PROGRESS.md`
  line say which. Wait; the run stops itself after fifteen minutes of nothing. Next time
  hand it the design instead of making it derive one.
- Process gone, no report — finished or crashed. Read the report. No report plus changed
  files is a failure.

**When:** a pulse read shows a line labelled `ask` — a worker has asked you a question, and
the pulse shows it the moment it lands, not at the next pass.
**Why:** the task left a decision open that the worker cannot settle alone. A worker that asks
is the arrangement working, not a worker failing to cope, the way a worker that stops on a
contradiction has done the right thing.

Answer with `haring-say`, promptly. The worker has gone on with whatever did not depend on the
answer, and stops and reports blocked when that runs out. An unanswered ask costs the run:
once nothing is left that does not depend on the answer, the run sits blocked until yours
lands. A codex subagent cannot call `haring-ask`, so a question from one arrives as a
message it sends you, and the pulse shows that it sent one; answer it with
`send_message`.

**When:** a `write_stdin` read tells you something, and you are
about to send the client a line while a run is going.
**Why:** one manager, told by a command finishing, wrote the client the whole message
"Still going." It cost the client a line and told them nothing, because a line that
could be printed at any moment of any job says nothing.

**When:** a notice comes back in a `write_stdin` read, and you
are about to write the client a line.
**Why:** the harness talks to you in tool output — a command finishing with nothing new, a
watcher with nothing to report, an agent finishing — and what it says is addressed to you,
not to the client.
One manager sent the client these, as whole messages, more than once: a notice that a
command had completed successfully, with the command for reading its output, and a notice
that a watcher had produced no new events yet. The mechanism is the one behind "Still
going." in "Every mid-run line carries something": the read demands output, you have
nothing of your own to say, and you hand on what you were given.

Nothing addressed to you is addressed to them. A system reminder, a command completion
notice, an agent completion notice: none of them is ever repeated to the client. When a
read brings you nothing worth saying, say nothing about it.
