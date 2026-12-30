# Worker contract

haring has two parts.

The core is `bin/` and `lib/`.
It starts runs, reads their event streams, builds reports, watches live runs, steers them and stops them.

A worker is everything under `workers/<name>/`.
It knows one coding-agent harness: how to start it, how to send a message to it, how to stop it, and what its event stream means.
A worker the orchestrator starts with its own tools may leave out the start, steer and stop programs; the core then reads the transcript those tools write and tells the orchestrator to use its own tools.

The core calls the worker folder by path.
It does not import the harness and does not read the harness's own configuration.
This file describes what a worker folder must provide and what the core does with it today.
`workers/codex-cli/` and `workers/antigravity-cli/` are headless examples; `workers/opencode/` has its own programs too.
`workers/codex-cli/` runs each turn in its own `codex app-server`, sandboxed; `workers/claude/` launches headlessly for every kind, and Claude Code may also start it with its Agent tool; `workers/copilot-cli/` launches headlessly for a queued item and for continuing such a run, and a direct launch uses its orchestrator's own tool; `workers/codex/` is native only.

## The file boundary

haring talks to a process outside its own shell only through files in the run folder.
A run is alive while `<run>/alive` is fresh, read with `fresh()` in `lib/haring_live.py`; a stop is the `<run>/stopped` request, written with `request_stop()` in `lib/haring_live.py`.
No command sends a signal to, or runs `ps` against, a process another shell call started, because a Codex orchestrator's sandbox refuses those signals.
The one exception is the runner ending the worker it started, after it sees the request.

## 1. What a worker folder is

A worker folder lives at `workers/<name>/` under the haring root.
A fresh run settles its kind's driver from the project's own setup in `<project>/.haring/models`, then `<haring-root>/drivers`, and the kind is not set when neither names it.
A continued run uses the `worker=` line in the run it continues, or `opencode` when that line is absent.
Section 6 gives the full rule.

The core uses these files.

- `events.py` is a Python module with three functions.
  Every command that reads a run's event stream loads it.
- `start` is optional.
  When present, it runs one worker turn and writes the event stream.
  A worker the orchestrator starts with its own tools has none.
- `steer` is optional.
  When present, it delivers a message into a live session.
- `stop` is optional.
  When present, it interrupts a live session.
- `agents-config` installs, removes and checks the worker's harness-side files.
  `install.sh` and `uninstall.sh` call its `install` and `remove`; `haring-agent` calls `check` before it launches a worker with a `start` program.
  A worker the orchestrator starts still has one, for the agent files the orchestrator's tool loads, but `haring-agent` refuses that worker before the check.
- `agents/<kind>.md` is one file per kind.
  It sets the kind's tools and limits; a line for that worker and kind in `<haring-root>/models` supplies its model, and an agent file's `model:` line is not a default.
  A fresh launch of a role with no saved model is refused as not set.
  A native worker's `agents-config` (claude, codex, copilot-cli) installs the file into its harness only when the role's model is saved, as a generated copy carrying that model; opencode links its agents, codex-cli installs none, and antigravity-cli writes its agents and settings into its data folder.
- `efforts` is optional.
  It names the effort levels the worker takes, one space-separated line, used when the worker has no `variants` program or that program fails; `haring-model` and `haring-agent` refuse any other level, and a worker with neither takes no effort.
  `haring-model --effort` saves one beside the worker's model.
- `variants` is optional.
  It prints a model's levels for the core to check; without it the efforts file is used.
  `workers/codex/variants` reads the list Codex keeps in its home folder, and `workers/codex-cli/variants` links to it.
- `tools` is optional.
  It lists the neutral tool names the driver supports for `haring-agent --tools`, one space-separated line.
  Five drivers support `--tools`: `workers/opencode/tools` lists `read glob grep shell edit`; `workers/antigravity-cli/tools` lists `read shell edit` because Antigravity has no glob or grep tool for these agents; `workers/codex-cli/tools` lists `read shell edit`; `workers/claude/tools` and `workers/copilot-cli/tools` each list `read glob grep shell edit` for headless runs.
  `workers/opencode/tools.py` implements the opencode-only `instructions <workdir>` check for `haring-agent --untrusted-instructions`, refusing a workdir whose tree or ancestor folders up to `$HOME` hold an `AGENTS.md` or OpenCode config; other launches read those files and `--tools` does not remove them.
  `workers/antigravity-cli/tools.py` implements `check <kind> <tools> <workdir>` for the antigravity-cli driver, refusing a kept tool the kind lacks and a workdir symlink leaving the workdir through the shared `lib/haring_tools.py` check; start writes a narrowed agent file and records the kept set per session in the data folder.
  `workers/codex-cli/tools.py` implements `check <kind> <tools> <workdir>` for the codex-cli driver, requiring both `read` and `shell` because Codex cannot drop its shell and refusing a kept tool the kind lacks and a workdir symlink leaving the workdir through the shared `lib/haring_tools.py` check; start uses the read-only sandbox on fresh and resumed turns when a worker's kept list lacks `edit`, keeps workspace-write for an interrogator so `haring-ask` can write questions, and keeps `qa` and `chief` read-only. In a git repository a worker with `edit` runs under a permission profile that also opens the repository's git folders, and the linked worktrees when it starts in the main checkout.
  `workers/claude/tools.py` and `workers/copilot-cli/tools.py` use the same shared checks and `lib/haring_tools.py` private path list.
- `lib/haring_mailbox.py` is how `steer` and `stop` reach a live `start` that holds its harness on a private pipe; codex-cli and antigravity-cli use it.
- `api.py` is a helper module used by the OpenCode `steer`, `stop` and `variants`.
  The core never reads it.
- `adopt.py` is the module for a worker whose harness is also an orchestrator here.
  The watcher loads `workers/<orchestrator>/adopt.py` for the running orchestrator alone.
  It defines `session()`, `before_scan(project, settled)`, `adopt(project, known)` and `finish(run, meta)`, described in "A worker the orchestrator starts".
  `workers/antigravity-cli/adopt.py` returns `""` from `session()` and adopts nothing because Antigravity has no native Haring subagent driver.
  A worker that is never the orchestrator has none.

A worker folder may hold other files.
The core ignores them.

A program that is present must be executable.
`events.py` must be readable.

The OpenCode example has this shape.

- `workers/opencode/events.py` reads OpenCode part events and maps its tool names to the labels haring's readers show.
- `workers/opencode/start` names a new session, writes its id to the file given with `--session-file`, and runs `opencode run`.
- `workers/opencode/steer` asks the OpenCode server to deliver a message with steer delivery.
- `workers/opencode/stop` asks the OpenCode server to interrupt a session.
- `workers/opencode/agents-config` links `agents/<kind>.md` into `~/.config/opencode/agents` as `haring-<kind>.md` and asks OpenCode to reload its configuration only when an agent link or file changed since the last reload.
- `workers/opencode/agents/worker.md`, `qa.md` and `interrogator.md` are the OpenCode agents, one for each kind.
  `respondent.md` is the one agent that is not a kind: it has no tools at all, and `haring-ask --to` forks a finished worker's session under it so the worker answers an interrogator from what it already knows.
- `workers/opencode/api.py` builds the one `opencode api` request used by `steer`, `stop` and `variants`.

The Claude Code example has this shape.
The orchestrator starts it natively with Claude Code's Agent tool, and haring reads the transcript the subagent writes. `haring-agent` also launches it headlessly, under any orchestrator.

- `workers/claude/start`, `tools` and `tools.py` run the headless shape with `claude -p --output-format stream-json --verbose` and the message on stdin.
  A run gets the project's instructions from the working folder and its parents, the user's global CLAUDE.md, and the project's deny and ask rules, through `--add-dir`, `--append-system-prompt`, `--append-system-prompt-file` and `--settings`.
  It does not get settings files, hooks (including ones that block something), settings env, saved memories, MCP servers or skills.
  Worker gets Read,Glob,Grep,Bash,Edit,Write; other kinds get no Edit or Write, and the chief gets no Bash.
  Every turn carries per-kind `--tools` and `--allowedTools`, shared private `--disallowedTools` Read, Edit and Bash rules, fresh `--session-id`, continuation `--resume --fork-session`, retry `--resume`, and a child environment without the calling Claude session's markers and with saved memories turned off.
  A narrowed list applies on every turn.
  `checks/claude-headless --real <model>` runs a real Claude check of this clean start.
- `workers/claude/events.py` reads both a subagent transcript and the headless stream: its user and assistant turns, `session_id`, and token totals from assistant and result events.
- `workers/claude/agents-config` installs `agents/<kind>.md` into `~/.claude/agents` as a generated copy named `haring-<kind>.md` when the role's claude model is saved; `check` needs claude on PATH and the source kind file.
- `workers/claude/agents/worker.md`, `qa.md` and `interrogator.md` are the Claude Code agents, one for each kind.
- It has no `steer` or `stop`.
  Claude Code steers a subagent of its own Agent tool with SendMessage, stops it with TaskStop and continues it itself; `haring-agent continue` takes only a run it started.
  `haring-watch` adopts the subagent as a run, and the run has no pid, so its liveness comes from the module's `alive()` function.

The Codex example has this shape.
The orchestrator starts it with Codex CLI's `spawn_agent`, and haring reads the rollout file the subagent writes.

- `workers/codex/events.py` reads a rollout file under `HARING_CODEX_SESSIONS`, or `<codex home>/sessions`; `lib/haring_homes.py` gives that home as `CODEX_HOME` or `~/.codex`.
  It turns the file into haring's entries and summary.
- `workers/codex/agents-config` writes `agents/<kind>.md` into `<codex home>/agents` as generated `haring-<kind>.toml` copies carrying the rules and schema.
  It also writes `haring.config.toml` in that home, the profile the orchestrator starts Codex with, and keeps the lines you add to it.
- `workers/codex/agents/worker.md`, `qa.md` and `interrogator.md` are the Codex agents, one for each kind.
- It has no `start`, `steer` or `stop`.
  The orchestrator starts the subagent with `spawn_agent`, steers it with `send_message`, continues it with `followup_task` and stops its current turn with `interrupt_agent`.
  `haring-watch` adopts the subagent as a run, and the run has no pid, so its liveness comes from the module's `alive()` function.

The Copilot CLI example has this shape.
The orchestrator starts it natively with Copilot CLI's `task` tool, and haring reads the lines the subagent writes into the orchestrator's session log. Haring also launches it headlessly for the cases the last bullet lists.

- `workers/copilot-cli/start`, `tools` and `tools.py` run the headless shape: `copilot -p <prompt> --output-format json` with stdin closed, per-kind `--available-tools` (view, glob, grep, bash/read_bash/write_bash/stop_bash, and edit/create only for worker), `--add-dir` only for the project's `.haring` folder and the workdir, shared private `--deny-tool read`/`write` rules, fresh `--session-id`, and `--resume=<session>` for both continuation and retry because Copilot has no fork. A prompt over 100,000 bytes becomes a short prompt naming the message file to read. The child environment drops `COPILOT_AGENT_SESSION_ID`.
- `workers/copilot-cli/events.py` reads both the adopted session log and the headless stream: its session from `session.start`/`session.resume`, assistant messages and tool lines, token totals from `result` or usage events, and the adopted log's liveness.
- `workers/copilot-cli/agents-config` writes `agents/<kind>.md` into `<copilot home>/agents` as generated `haring-<kind>.agent.md` copies carrying the rules and schema; `lib/haring_homes.py` gives that home as `COPILOT_HOME` or `~/.copilot`; `check` needs copilot on PATH and the source kind file.
- `workers/copilot-cli/agents/worker.md`, `qa.md` and `interrogator.md` are the Copilot agents, one for each kind.
- It has no `steer` or `stop`.
  The orchestrator starts a direct subagent with the `task` tool and steers it with `write_agent`; no Copilot tool stops a running subagent, so `haring-kill` and `haring-say` exit 1 and name the agent id.
  `haring-watch` adopts the subagent as a run, and the run has no pid, so its liveness comes from the module's `alive()` function.

`lib/haring_driver.py` states three facts for each driver in its table: how it launches (`native`, `headless` or `both`), whether it takes a per-launch effort policy (`orchestrator-decides`), and whether its live session can receive an answer while running. The core reads those facts instead of inferring them from files or names.

## 2. Thinking, fork and steering

The core decides these from the worker folder's programs and from the run's event stream.
No file in the worker folder configures them.

`thinking`: a reader claims the worker is thinking only when the stream has carried a thought — a `thinking` entry, or a reasoning-token count above 0.
`haring-watch` prints its thinking line on that evidence alone.
A worker whose stream has not carried a thought yet gets the plain "nothing new" line instead, with no claim about thinking.

`fork`: a continued run always asks the worker's `start` program to fork, passing `--fork`.
A `start` program that cannot fork resumes the same session instead, so the run it continues and the new run share that transcript.

`steer` and `stop`: a worker the orchestrator starts with its own tools has neither program.
`haring-say` and `haring-kill` then reach nothing.
They exit 1 with one line, the same for every worker, saying this worker has no steer (or stop) program and the orchestrator steers (or stops) it with its own tools.
When the run's `meta` has an `agent_id`, the line ends with that id in parentheses.

## 3. events.py

`events.py` is loaded from the run's worker folder by file path.
It is loaded once per process and kept for later reads of the same path.
The module must define three functions with these names.
A worker whose runs carry no pid in `meta` may also define `alive(run, meta)`, described after the three.

### session(event)

`session(event)` receives one decoded event object from `events.jsonl`.
It returns the session id that event names, as a string, or `None` when the event names no session.

The core uses this in `live_session` to find the session a run is working in.
It reads the event stream first, then the run's `session` file, then an older `session_id=` line in `meta`.

### entries(event, seen)

`entries(event, seen)` receives one decoded event object and a set of part ids already reported.
It returns a list of entry objects.
It returns an empty list when the event adds nothing.

The module owns the part ids.
It adds an id to `seen` when it reports that part, and returns nothing for an id already in `seen`.
The core creates the set and passes it back unchanged.
The core does not add ids itself.

An entry object is a dict with a `kind` key and the fields for that kind.

- `{"kind": "retry", "ts": <string or null>}` is one retry notice.
  The core counts it and prints an `api_retry` line on the first, second, fourth, eighth and later doublings.
- `{"kind": "thinking_tokens", "count": <integer>}` adds to the run's reasoning-token count.
  It prints no line.
- `{"kind": "thinking", "text": <string>, "ts": <string or null>}` is one block of the worker's reasoning.
- `{"kind": "says", "text": <string>, "ts": <string or null>}` is one block of the worker's speech.
- `{"kind": "tool", "name": <string>, "args": <object>, "ts": <string or null>}` is one tool call.
  The core renders `args` into one line.
  It adds `"error": <string>` only when the call was refused or failed.

`ts` is an ISO 8601 time string with a `Z` suffix, or `null`.
The ordinary OpenCode module makes it from the event's `timestamp` in epoch milliseconds.
The core does not require that field name; the module decides.

The core's reader uses `ts` to place each line in time.
A `null` time is allowed.
The core then uses the time it read the event.

After `entries` returns, the core reads the `kind` of each entry.
A tool entry is printed under its `name`, with `args` rendered by the shared `render_args`.
A `thinking` or `says` block is printed as one block.
The core keeps the ids in `seen` for the whole run, so a part must have an id that is unique across all part kinds.

### summary(events)

`summary(events)` receives the whole stream as a list of decoded event objects.
It returns one dict with exactly these keys.

- `session`: the last session id the stream names, as a string or `None`.
- `final`: the text of the last message that carried text, as a string.
  An empty string when no message carried text.
- `error`: the text of the last error event, as a string, or `None`.
- `reason`: the reason from the last finished step, as a string, or `None`.
- `steps`: the number of finished steps, as an integer.
- `tokens`: an object with integer keys `input`, `output`, `reasoning`, `cache_read` and `cache_write`.
- `cost`: the sum of the step costs, as a number.
- `first`: the first event time in the stream, in epoch milliseconds, or `None`.
- `last`: the last event time in the stream, in epoch milliseconds, or `None`.

The core uses `final` and `error` to build `report.json`.
It also calls `summary` on one event at a time from the end of the stream, to learn whether the last word was text or an error.
A run that ended on an error and has no matching report gets that error as `run_error` in `report.json`, and the watcher says so instead of naming a schema problem.
It uses the other keys for the report's counts: `session` becomes `session_id`, `steps` becomes `num_turns`, `reason` becomes `stop_reason`, `tokens` becomes `usage`, `cost` becomes `costUSD`, and `first` and `last` become the duration.
`bin/haring-session` also loads a worker's `events.py` and uses `summary()` for a Codex CLI or Copilot CLI orchestrator session; an Antigravity CLI session reads its transcript directly; `checks/session-orchestrators` holds one log per orchestrator and checks the numbers.
A worker whose stream reports running thread totals may also define `totals(events)`, which returns the token totals after the last finished turn in the same keys as `tokens`, or `None` when no turn finished, for a continued run to pass as `base`.
Such a worker's `summary(events, base=None)` also takes `base`, the thread's token totals before this stream began in the same keys as `tokens`; the core passes it, read from the run named by the meta's `resumed_from`, only to a worker that defines `totals`.

For a known kind without `--no-answer`, when the final message and the error text are both empty, `haring_report.py` exits with status 2 and writes no report.
The no-schema mode — a schema file of `-`, or no schema argument — writes the final text as a success with no `structured_output`; a run with no answer gets one error report with an empty result.
`--no-answer` writes that error report instead of exiting 2.
`haring-watch` uses the no-schema mode for an adopted subagent of an unknown kind, and `--no-answer` for an adopted run that ended with no answer.
`--data` (opencode only) gives a run its own `<run>/schema.json` with the kind's schema plus a required top-level `data` object, used for the first message and every report check and retry.

### alive(run, meta)

A run's `meta` names a pid when the core started the worker as a process of its own.
When it does not, the core asks the run's worker module whether the run is still going: a module that defines `alive(run, meta)` answers, and the run is alive only when that function returns True.
A module without the function cannot say a pid-less run is alive, so the run reads as ended.
`workers/claude/events.py` answers from the sidecar meta file Claude Code writes beside a subagent transcript, which carries `"finished": true` once the subagent has ended.
The module also reads a transcript that has not been written for fifteen minutes as ended, because a Claude Code session that dies mid-subagent never writes that flag.

The core's one liveness function is `run_alive` in `lib/haring_events.py`.
When `meta` has a pid it asks `run_pid_alive`, which reads the age of `<run>/alive`: the runner touches that file every second, and a run that never wrote one reads as not alive.
The pid in `meta` is information about the process, not a test.
When `meta` has no pid it calls the module's `alive(run, meta)`.

### started=

A run that haring starts as a process has no `started=` line in `meta`; its meta file's own time is its start.
`haring-watch` writes `started=` when it adopts a subagent whose transcript began earlier than the run folder.
`run_started` in `lib/haring_events.py` reads that value when it is there, and falls back to the meta file's time when it is not.
`haring-transcript`, `haring-watch`, `haring-stats-page` and the duration in `report.json` measure from `run_started`.

### Real examples

These examples come from the OpenCode run `2026-10-30-121033-errand-14554` in the reference run folder.
The run was recorded when haring had more than two kinds, so its own names are left as the stream wrote them.

The event below is shortened to the fields the functions read.
Its real values are unchanged.

    {"type": "text",
     "timestamp": 1793358638295,
     "sessionID": "ses_haring24df989f93984f43846a",
     "part": {"id": "prt_18c812c610011hnPgzZcIB31J4",
              "messageID": "msg_18c812809001ZwXIYwdjc3Rtao",
              "text": "The file rules/kinds/errand.md has 37 lines."}}

`session(event)` returns:

    "ses_haring24df989f93984f43846a"

`entries(event, set())` returns:

    [{"kind": "says",
      "text": "The file rules/kinds/errand.md has 37 lines.",
      "ts": "2026-10-30T11:10:38.295Z"}]

A real Read call from the same stream, with its event shortened the same way:

    {"type": "tool_use",
     "timestamp": 1793358637032,
     "sessionID": "ses_haring24df989f93984f43846a",
     "part": {"id": "call_1a5fefcf0d83477aba04b7b8",
              "tool": "read",
              "state": {"status": "completed",
                        "input": {"path": "rules/kinds/errand.md"}}}}

`entries(event, set())` returns:

    [{"kind": "tool",
      "name": "Read",
      "args": {"path": "rules/kinds/errand.md"},
      "ts": "2026-10-30T11:10:37.032Z"}]

`summary(events)` for the whole stream returns:

    {"session": "ses_haring24df989f93984f43846a",
     "final": "{\"task_as_i_read_it\":\"Count the lines in rules/kinds/errand.md and report the number.\",\"narrowest_reading\":\"\",\"followups\":[],\"result\":[{\"key\":\"line_count\",\"value\":\"37\"}],\"found\":true,\"where\":\"rules/kinds/errand.md\",\"redacted\":false}",
     "error": null,
     "reason": "stop",
     "steps": 3,
     "tokens": {"input": 10741,
                "output": 130,
                "reasoning": 148,
                "cache_read": 24448,
                "cache_write": 0},
     "cost": 0.0,
     "first": 1793358635752,
     "last": 1793358640596}

## 4. start, steer, stop and agents-config

The core calls each program by its full path.
A program must not depend on the current directory.
`start` runs with the run's work directory as its current directory.
`steer` and `stop` run in whatever directory the orchestrator's command runs in.

### start

The core calls `start` in three forms.

For a fresh run:

    workers/<name>/start --kind <kind> --model <model> [--effort <level>] \
        [--tools <list>] --session-file <path> <message-file>

For a continued run:

    workers/<name>/start --kind <kind> --model <model> [--effort <level>] \
        --resume <session> [--fork] <message-file>

For a report retry:

    workers/<name>/start --kind <kind> --model <model> [--effort <level>] \
        --resume <session> <message-file>

The arguments are:

- `--kind`: one of `worker`, `qa`, `interrogator` or `chief`.
- `--model`: the model this kind runs on, from `<haring-root>/models` when it has a line for the driver and kind, or the caller's one-run override.
  An agent file's `model:` line is not a default.
- `--effort`: a level the worker takes for the model, from its `variants` program or else its `efforts` file.
  The core passes the effort saved with the model for the kind, or the caller's one-run `--effort` when given.
- `--tools`: the comma list of neutral tools a narrowed fresh run keeps; the driver writes its narrowed setup and verifies it before the harness starts.
  A narrowed continue rebuilds the named kind's narrowed setup for the kept tools on its fork, verified before the harness starts on the new id.
- `--session-file`: the path where a fresh run may record its session id.
- `--resume`: the session to continue.
- `--fork`: start a new session as a copy of the resumed one; a `start` that cannot fork ignores it and resumes the session.
- the last argument: the path of a file that holds the whole message.

A run's `meta` records `tools=<kept list>`, `data=1` or `untrusted_instructions=1` when those options apply; a continue keeps `tools`, keeps `data=1` only for the same kind or when `--data` is given again, and does not inherit `untrusted_instructions=1`.

The core gives `start` no input on standard input.
Standard input is `/dev/null`.
The program must not wait for input.

Standard output is the event stream.
Each line must be one JSON object.
The core appends this output to the run's `events.jsonl`.
A program must write nothing else to standard output.

Standard error is for errors.
The core appends it to the run's `stderr.txt`.

The exit code is the harness's own.
The core does not branch on it.
When `start` fails, the run normally writes no events and no report, and the run folder is left with an empty `report.json`.

A fresh `start` may write the session id to the `--session-file` path before it launches the harness.
This is optional.
Write it only when the harness accepts a session id chosen up front, and never write an id that is not the real session.
The core reads the event stream first and the file second.
Without the file, `haring-say` and `haring-kill` cannot reach the session until the first event names it.

A continued `start` must continue the session given with `--resume`.
When `--fork` is present, it must put the continued work in a new session; a `start` that cannot fork ignores `--fork` and resumes the same session.
The core does not pass `--session-file` on a continue, because only the stream knows the new id.

### steer

The core calls:

    workers/<name>/steer <session> <message>

The message is one argument.
It can contain spaces and newlines.
The program must deliver it to the live session and return.

The core does not read standard output.
It reads standard error when the exit code is not 0, and shows that text to the orchestrator.
The core passes no input on standard input.

Exit 0 means the session accepted the message.
Exit 1 means it did not, with the reason on standard error.
Exit 2 means the call was wrong, with a usage line on standard error.

`haring-say` calls `lib/haring_say.py` and exits 1 when `steer` returns non-zero.

### stop

The core calls:

    workers/<name>/stop <session>

The program must interrupt the session and return.

The core does not read standard output.
It reads standard error when the exit code is not 0.
The core passes no input on standard input.

Exit 0 means the session was interrupted.
Exit 1 means it was not, with the reason on standard error.
Exit 2 means the call was wrong, with a usage line on standard error.

`haring-kill` writes the run's stop request and calls `stop` for a clean interrupt.
The run's runner calls `stop` too when it sees the request, then ends the run's process group.
The stall watchdog inside the run calls `stop` when the event stream has been silent for the stall limit of observed time.
The watchdog counts only observed silence: an interval over 60 seconds between checks appends a `from=... to=...` line to `<run>/gaps` and is not counted, and `haring-watch` prints each gap.
The watchdog ignores both output and exit code.
The request is a file, so `haring-kill` itself sends no signal; the runner is the one exception and ends the worker it started.

### A worker the orchestrator starts

A direct launch of a harness that runs inside the orchestrator's own session starts with the harness's tool, and haring only reads the transcript.
`workers/codex/` is native only.
`workers/copilot-cli/` uses this native path for direct launches and its `start` program for the headless cases in section 1; `workers/claude/` takes either.

Such a worker has no `steer` or `stop`; `workers/codex/` also has no `start`.
`haring-agent` refuses a direct launch of it: a driver with no `start` program, or one that launches both ways outside the headless cases in section 1, exits 2 and creates no run folder.
A Codex CLI orchestrator starts the run with `spawn_agent` and steers it with `send_message`; `followup_task` continues it and `interrupt_agent` stops its current turn.
A Copilot CLI orchestrator starts a `copilot-cli` with the `task` tool and steers it with `write_agent`; no Copilot tool stops a running subagent, so `haring-kill` and `haring-say` exit 1 for one and name the agent id.
A Claude Code orchestrator starts a `claude` subagent with its own Agent tool, steers it with SendMessage and stops it with TaskStop.

When a worker has no `steer` or `stop`, `haring-say` and `haring-kill` do not try to reach it.
They exit 1 with one line, the same for every worker: this worker has no steer (or stop) program, and the orchestrator steers (or stops) it with its own tools.
When the run's `meta` has an `agent_id`, the same line ends with that id in parentheses.

An adopted run belongs to the orchestrator that is running.
`bin/haring-watch` reads `orchestrator()` in `lib/haring_driver.py` once and loads only `workers/<orchestrator>/adopt.py`.
The other orchestrators' session variables are ignored, so a Claude variable beside a Codex one does not make one watcher adopt both.
`checks/watch-adopt` runs one fixture per orchestrator, an Antigravity case that adopts nothing, and mixed cases.

A worker whose harness is an orchestrator provides `adopt.py` with four functions, and two optional ones the watcher calls when they exist.
`session()` takes no arguments and returns the orchestrator's session id from the environment, or `""` when it names none; with `""` the watcher adopts nothing and says so once.
`before_scan(project, settled)` runs before each scan; `settled` is the set of run folders the watcher has finished with, and the Copilot module uses the call to read new log lines and mirror live runs.
`adopt(project, known)` runs after every scan; `known` is the set of agent ids the watcher has seen, and it returns the run folders it created.
`finish(run, meta)` runs for an ended adopted run before its report is written: it makes `events.jsonl` whole, by copying a separate transcript or appending the last log lines, and returns True when the run is ready.
`grown(run, meta)` runs for a reported adopted run and returns True when the subagent's transcript holds more than the run's `events.jsonl`, which means the orchestrator continued it.
`reopen(run, meta)` runs for a grown run that is still alive and links the run to its transcript again, so the watcher follows the continued turn as it is written.
A run whose `worker=` names an orchestrator that is not the running one is made whole by `whole_events()` in `lib/haring_adopt.py` instead.
The rest of the shared code is in `lib/haring_adopt.py`: timestamps, message text, the kind name, landing and run-folder creation.

Under a Claude Code orchestrator, the watcher records the subagents of its own session as runs.
It looks only in the session named by `CLAUDE_CODE_SESSION_ID`, under the folder named by `HARING_CLAUDE_PROJECTS` or, when that is unset, `~/.claude/projects`.

The watcher scans the runs folder once each pass and keeps what it learned about a run.
A run that has reported, whose worker is gone, or whose worker module cannot be loaded is not read again by that watcher: no meta is parsed and no worker module is loaded.
A run whose module cannot be loaded gets one warning naming the run and the file, and the watcher keeps reporting the other runs.

For each subagent the watcher creates `<project>/.haring/runs/<job>/agents/<stamp>-<kind>-<agent id>/`, under the job selected when the subagent started.
Its `meta` holds `kind`, `workdir`, `model`, `worker=claude`, `parent_run_id`, `agent_id`, `agent_type`, `transcript` and `started`.
Its `prompt.md` holds the first user message.
Its `events.jsonl` is a link to the transcript.
A subagent still going is reported like any other live run.

When the subagent has ended, the watcher replaces the link with a copy of the transcript, writes `report.json`, and writes `stats.txt` with `haring-stats`.
A known kind is checked against `kinds/<kind>/schema.json`; a report that does not match is kept as the raw final text with `--final`.
An unknown kind gets a report with the raw final text and no schema.
A run that ended with no answer gets one error report saying so.

The run has no pid.
Its liveness comes from the worker module's `alive()`, which reads the `"finished"` flag in the sidecar meta file beside the transcript.
A transcript not written for fifteen minutes also reads as ended, so a session that dies mid-subagent does not leave a run live for ever; such a run is finished as any other ended run is.

Under a Codex CLI orchestrator, `workers/codex/adopt.py` adopts the subagents named by `CODEX_SESSION_ID`, under `HARING_CODEX_SESSIONS` or `<codex home>/sessions`; `lib/haring_homes.py` gives that home as `CODEX_HOME` or `~/.codex`.
Its `events.py` reads a rollout file under the same root.
Codex encrypts the orchestrator's task in the rollout, so an adopted run's `prompt.md` says so rather than holding the task.
The run has no pid, and `alive()` reads the last `task_started` and the file's age, because Codex writes no sidecar.

Under a Copilot CLI orchestrator, `workers/copilot-cli/adopt.py` does the same for Copilot CLI subagents.
It reads the orchestrator's log at `$HARING_COPILOT_STATE/<session>/events.jsonl`, where `HARING_COPILOT_STATE` defaults to `<copilot home>/session-state`; `lib/haring_homes.py` gives that home as `COPILOT_HOME` or `~/.copilot`.
Each `subagent.started` with a `user.message` becomes `<project>/.haring/runs/<job>/agents/<stamp>-<kind>-<agent id>/`, with `worker=copilot-cli` and the started event's time.
Its `events.jsonl` is a real file holding only that agent's lines, appended in log order as the log grows; it is never a copy of the whole session log.
An ended Copilot run is finished with `report.json` and `stats.txt` and no copy step.
Its liveness comes from `workers/copilot-cli/events.py` `alive()`, which reads the same log for that agent's `subagent.completed` or `subagent.failed` line and reads a log not written for fifteen minutes as ended.

Under an Antigravity CLI orchestrator, `workers/antigravity-cli/adopt.py` returns `""` from `session()` and adopts nothing; every kind runs through `haring-agent`.

A watcher started with `--once` is a poll.
It exits 0 after the first pass that printed anything, and otherwise exits as a plain watcher does: when the workers it took on have ended, or about two minutes after starting if none appeared.
It writes each live run's reader byte position to `<run>/watch.pos` on exit, and a later `--once` starts its reader there, so a restarted poll prints only what is new.
It keeps the ask position in `<run>/ask.pos` so a question is printed by one poll.
A question written in the run's last second is read before the run's ended line, so it is printed once and not lost; `checks/watch-asks` holds that case and a question written while the run is live.
An orchestrator-target question is surfaced on a look that sees no run at all, because it belongs to a conversation folder rather than to a run.
A watcher started in an OpenCode or Antigravity CLI orchestrator shell, named by `OPENCODE_SESSION_ID` or `ANTIGRAVITY_CONVERSATION_ID`, is a poll without the flag, since an OpenCode or Antigravity background shell notifies only when its command exits; the orchestrator starts the next poll after reading the one that just ended.
An explicit `--once` is a poll whatever the environment names, including when another orchestrator's session variable is inherited beside `OPENCODE_SESSION_ID` or `ANTIGRAVITY_CONVERSATION_ID`.
A Claude Code, Codex or Copilot session keeps the ordinary watcher and its output modes.
A poll that ends for an orchestrator question while a Claude hand-back is still pending names that held run and asks for the next poll, without calling it a live worker.
Without `--once` the watcher keeps its output and exit as before.

A command-line run this watcher watched live is held through a heartbeat gap of up to `HEARTBEAT_GRACE` seconds before it is called gone.
A heartbeat that comes back on a later look puts the run back among the live ones under the reader it already had, so its steps continue in the same watcher.
A report, a `stopped` marker or a `stalled` marker ends it by the ordinary path at once, and a run an earlier poll already ended is not held again; the latest still-fresh heartbeat governs that ordinary path.
`checks/watch-asks` holds both a recovered gap and a genuinely dead run.

### agents-config

The core calls:

    workers/<name>/agents-config check <kind>

`haring-agent` calls this before it creates a run folder for a worker it launches.
Exit 0 means this kind can start here.
Any other exit code stops the launch, and `haring-agent` exits 1.
The program should print the reason to standard error.

`install.sh` calls:

    workers/<name>/agents-config install

`uninstall.sh` calls:

    workers/<name>/agents-config remove

Only the installer and the uninstaller call these two forms.
A non-zero exit from `install` marks the whole install as failed.
A non-zero exit from `remove` marks the uninstall as failed.

The core gives no input on standard input and does not parse standard output or standard error from any form.
A wrong call exits 2 with a usage line on standard error.
A `check` that returns 0 while its harness is not ready lets a run start and then fail.

## 5. What the core does when something is missing or fails

A missing `events.py` stops every command that reads the run's stream.
The core prints:

    haring: no events module for worker '<name>': <path> is missing

The affected commands are `haring-watch`, `haring-transcript`, `haring-report`, `haring-kill` and `haring-say`.
`haring-stats` loads the module only for a run with no pid and no report, because a pid-less live run is the one its worker has to answer for; a run with a pid is read without the module and still reports what it can.
A missing module stops `haring-kill` before it signals anything.
On a run, a worker with no `events.py` makes `lib/haring_report.py` exit 1, which the launcher reads as a bad report and retries twice before `--final`.

A module that exists but fails to import raises its own traceback.
The core names only a missing file.
A module without `session`, `entries` or `summary` raises `AttributeError` when that function is called.

A missing `start` stops a launch before the run folder exists: `haring-agent` exits 2 and names the path.
A worker the orchestrator starts with its own tools has no `start` program; the orchestrator starts it with its own tool instead.

A missing `steer` makes `haring-say` exit 1 before waiting, with the line that says this worker has no steer program and the orchestrator steers it with its own tools, followed by the run's `agent_id` from `meta` when there is one.
A missing `stop` makes `haring-kill` exit 1 before it writes a stop request, with the same line for stop; it writes no `stopped` marker.
The watchdog ignores a missing `stop`'s output and exit code and still kills the run's process group.

A missing or unusable `agents-config` stops a fresh launch with exit 1.
`install.sh` and `uninstall.sh` skip a worker folder that has no `agents-config`; `uninstall.sh --driver <name>` does not list that folder and refuses the name with exit 2.

A fresh launch stops with exit 2 as not set when `<haring-root>/models` has no line for the driver and kind and no one-run `--model` is given.
`haring-meta` prints not set and names each missing role in its setup block.

A missing worker folder makes `haring-agent` stop with exit 2 before it creates the run folder.
A run whose `meta` names a worker folder that has since been removed has no event module and no programs, so its readers fail on the missing `events.py`.

A `start` that exits non-zero is not detected as a failure.
The core records the exit code nowhere.
A `steer` or `stop` that exits non-zero is reported by the command that called it.

## 6. How the core chooses the driver

The settle order lives in `settle_driver()` in `lib/haring_driver.py`.
`bin/haring-meta` imports it, and `bin/haring-agent`, `bin/haring-model` and `bin/haring-agent-driver` run `lib/haring_driver.py settle <project> <kind>`.

A fresh run settles its kind's driver from two files.
It reads the last line for the kind in the project's own setup, `<project>/.haring/models`, then in `<haring-root>/drivers`; the project wins when it names the kind.
The project's file holds one `<kind> <driver> <model> [<effort>]` per line, and linked worktrees use the main checkout's file.
A role the project sets always starts with `haring-agent`, so its driver needs a `start` program; `copilot-cli` then uses its headless path.
A drivers file holds one `<kind> <driver>` per line; blank lines and lines whose first word starts with # are ignored, and the last line for a kind wins.
When neither file names the kind, the kind is not set.
A saved driver that launches natively (`codex`) or both ways (`copilot-cli`) cannot run its direct path under a named orchestrator other than its own; its headless runs work as in section 1.

The settled name must be a folder under `workers/`.
When it is not, `haring-agent` stops before it creates the run folder.
It exits 2, prints where the name came from, and lists the worker folders that exist.
An unset driver is refused as not set before this check.

`haring-agent` writes the chosen name as `worker=<name>` in the run's `meta` file before it launches anything.

A continued run uses the worker, model and effort recorded in the run it continues, whatever is saved now.
If that `meta` has no `worker=` line, it uses `opencode`.
The new run records the same name in its own `meta`.
A missing worker folder is refused the same way, with the run's `meta` named as the source.

Every command that reads the event stream finds the driver from the run's `meta`.
It reads the `worker=` line, or uses `opencode` when the line is absent.
It then loads `workers/<name>/events.py`.
The commands that need a program call it in `workers/<name>/`.

`haring-model` and `haring-meta` answer before a run exists.
They settle each kind's driver the same way a fresh run does.
Each kind's model comes from the project's own setup, else from its line in `<haring-root>/models`; an agent file's `model:` line is not a default.
`haring-meta` prints one line, `Drivers and models: ...`, with every kind's driver and model or not set.

`haring-agent-driver` prints each kind's driver or not set.
`--kind <kind> --driver <driver>` sets one kind and `--driver <driver>` sets every kind, Haring-wide; `--project` saves a run setting in `<project>/.haring/drivers` and is refused with `--driver`.
A name with no folder under `workers/` is refused.

A fresh run's model is the project setup's when it names that driver for the kind, else the line for its driver and kind in `<haring-root>/models`; an agent file's `model:` line is not a default.
It is read after the driver settles and before the run folder is created.
The models file is untracked, so changing a model there leaves the repo untouched.
A fresh role with no saved model and no one-run `--model` stops with exit 2 as not set before any driver check or file write.
`haring-agent --model` is a one-run override, passed through unchecked, and a continue keeps the worker, model and effort recorded in the run it continues.

`haring-model` with no argument prints each kind's driver, its model and where the model came from, or not set, or `<driver>, model not set`.
`haring-model --kind <kind> --model <model> [--effort <level>]` writes only the kind's model line in `<haring-root>/models` using the kind's driver from `<haring-root>/drivers`, and reinstalls that worker's agents; it is refused with exit 2 when that driver is not set.
`haring-model --driver <name> --kind <kind> --model <model> [--effort <level>]` writes that driver's model for that kind and saves that driver as the kind's driver in `<haring-root>/drivers`, so it applies in every directory, terminal and session unless a project sets that kind itself, which the write then notes.
`haring-model --project` shows, sets, copies a profile into (`--use`) and clears (`--clear`) the project's own setup; it reinstalls no agents.

`install.sh` takes `--flavor claude,codex,copilot,antigravity`, or all four with no argument.
In a person's terminal with no argument it first opens the setup flow of `lib/haring_setup.py`, which also saves the run settings and can leave `workers/opencode` out.
It links the skills into each chosen flavor's folder and runs `agents-config install` for the workers those flavors own: `workers/claude` for `claude`, `workers/codex` for `codex`, and `workers/copilot-cli` for `copilot`; `antigravity` owns no worker.
The workers with no flavor of their own, `workers/opencode`, `workers/codex-cli` and `workers/antigravity-cli`, are installed for every flavor.
It marks the install as failed if an `install` returns non-zero, and a worker folder without `agents-config` is skipped.
The flavors it installed go into `installed-flavor`; a flavor from an earlier run stays in that record, because its links are still in place.
`bin/haring-root --check` reads the record.

`uninstall.sh` walks every folder under `workers/` that has an `agents-config` and runs `agents-config remove` for each one, whatever flavor installed it.
Its `--driver <name>` form runs only that driver's `agents-config remove`.
A name that has no folder with an `agents-config` is refused with exit 2, and the message lists the drivers that exist.
The plain form removes the core's links too; the worker part is that loop over worker folders.

## 7. An interrogator's conversations

An interrogator is a worker of the `interrogator` kind, started like any other on its kind's driver.
Its one way to reach the one it questions is `haring-ask --to`, which carries one question and waits for the answer.
The waiting is what lets every driver, a subagent included, hold a conversation: `haring-ask` returns at once and its answer arrives by steering, which a subagent cannot take.

Each conversation is a folder, `<project>/.haring/questions/<name>/`, laid out in `lib/haring_question.py`.
It keeps every question and answer verbatim in `transcript.jsonl` and `transcript.md`.

- A finished run made by `haring-agent` (opencode, codex-cli, antigravity-cli) is questioned through a fork of its session, run by `lib/haring_respondent.py`.
  OpenCode forks it under the `haring-respondent` agent, which has no tools; Codex forks it in the read-only sandbox; Antigravity forks it with a tool-less agent and deletes only the fork's files.
  The fork's id is the conversation's `respondent_session=`, and later questions continue it, so the run's own session is never changed.
  A copilot-cli, Claude or Codex run has no session it can fork from outside the orchestrator's session, so it is questioned from a replay of its `events.jsonl` in a fresh session with no tools: Copilot CLI, `claude -p`, or a read-only `codex exec`, with Claude and Codex replaying from a folder outside the project.
- The orchestrator is questioned through files, as the file boundary requires.
  `haring-ask` writes `pending`; `haring-watch` prints it as `<conversation> ask Q<n>: <question>` and writes `shown`, so it is printed once even across `--once` polls; `haring-say <conversation> "<answer>"` writes `answer`; `haring-ask` reads it, appends the pair to the transcript and removes both files.
  A question waits five minutes by default, then exits 3, and `--wait` keeps waiting for the same one.

One interrogator run questions one target; a `haring-agent` run asking a second is refused.
The `interrogate` line in the drivers files chooses whether automatic interrogation runs.
`orchestrator-only` (the default) questions the orchestrator's plan during planning and nothing after a worker run; `worker-only` questions each finished worker run when it can be questioned, and says when it cannot without substituting the orchestrator; `both` does both; `none` starts none.
The choice never stops the client from asking for an interrogation of either target.
The `qa-pass` setting chooses when a QA pass runs; README.md lists its values under `--qa-pass`.

`checks/interrogator-questions` plays both sides of a conversation with the orchestrator offline.
