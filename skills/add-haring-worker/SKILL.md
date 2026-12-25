---
name: add-haring-worker
description: Add support for another coding-agent harness to haring. Use when the user wants haring workers to run through a harness that is not the built-in OpenCode worker, or asks to add a folder under workers/. The skill reads the harness's own documentation, builds the worker folder against workers/README.md, and tests a real run.
---

# Add a worker harness to haring

Haring starts one coding agent per run.
Each `workers/` folder tells the core (`bin/` and `lib/`) how to start a harness, reach it and read events.
`workers/README.md` takes precedence because it describes the code.

## 1. Read the contract first

Run `ROOT=$(haring-root)`.

If `haring-root` is missing or prints nothing, stop and tell the user haring is not installed.
Never guess the path.
Read all of `$ROOT/workers/README.md`.
Study `$ROOT/workers/opencode/` and copy only its structure, never its OpenCode commands.

## 2. Find out how the harness works

Harnesses change, so never rely on memory.
Read current harness documentation and run help commands for gaps.
Ask the user only about choices.
Record these answers for the next step.

- One-shot command for `start` that takes one prompt, runs without a terminal, prints the result and exits.
- Model flag or setting and exact names.
  Ask the user which models the user's plan allows.
- Live machine-readable stream naming session, steps, tool calls, text and run end.
  Check whether it includes thinking.
- Commands or options to resume a session and fork a copy.
  Find the new id and where it appears.
- Can you set the id before launch?
  The optional session file lets haring reach it before the first event.
- How to forbid edits for one turn.
  Of `worker`, `qa`, `interrogator` and `chief`, `qa` must be read only.
  Enforce this with harness settings or flags, never in the prompt.
- Commands or APIs to message and interrupt a running session and what each returns on success and failure.
- How the user signs in beforehand because workers have no terminal.
- Does the harness read stdin before starting?
  It must see EOF immediately, so the core supplies `/dev/null`.

## 3. Build the worker folder

Create `workers/<name>/` beside `workers/opencode/` using the lowercase harness name without spaces.
Follow `workers/README.md` sections 1 to 4 for every file.
Keep model names and harness commands in the worker folder.
Never edit `bin/` or `lib/`.
Add helpers only as needed.

- Set tools and limits in one `agents/<kind>.md` per kind.
  For fresh runs `haring-agent` uses `--model`, else the worker and kind entry in `<haring-root>/models`; the agent's `model:` line is never a default.
  Without either, the role is not set and the launch is refused.
  Otherwise `start` receives `--model`.

- `events.py` implements `session(event)`, `entries(event, seen)` and `summary(events)` with the exact entry and summary shapes in `workers/README.md` section 3.
  Map matching tools to `Read`, `Glob`, `Grep`, `Bash`, `Edit`, `Write`, `Patch`, `TodoWrite`.
  `haring-report` counts the first four as evidence.
  Keep unmatched tool names and never invent calls missing from the stream.

- `start` accepts the arguments in `workers/README.md` section 4.
  On fresh runs write only the real session id to the `--session-file` path and only if the harness accepts a preset id.
  Resume on continue and fork only with `--fork`.
  Write only one JSON object per line to stdout and errors to stderr.
  Pass through the harness exit code.
  Never read stdin.

- `steer` and `stop` use the exact arguments and exit codes in `workers/README.md` section 4.
  Return 0 only for accepted requests.

- `agents-config` implements `check <kind>`, `install` and `remove`.
  `check` exits 0 only if the kind can start now with the harness on `PATH`, signed in and per-kind files installed.
  Otherwise explain on stderr and exit non-zero.
  Make `install` and `remove` safe to repeat.

## 4. When the harness lacks something

Never fake capabilities.
Follow `workers/README.md` and the core.

- No thinking.
  Emit neither `thinking` nor `thinking_tokens`.
  `haring-watch` shows calls and speech but reports thinking only after a thought or thinking token count, otherwise inactivity.
- No fork.
  Continues always pass `--fork` to `start`.
  If unable to fork, resume the same session so both runs share the transcript.
- No steering.
  Never return 0 without delivery.
  Omit `steer` or have it explain the limitation and exit 1.
  Without `steer`, `haring-say` exits 1 saying this worker has no steer program and the orchestrator steers it with its own tools.
  Runs still work without `haring-say`.
- No stop.
  Without `stop`, `haring-kill` cannot interrupt the session.
  It exits 1, directs the orchestrator to its own tools and writes no stop request.
  Never return 0 without interrupting.
  Omit `stop` or have it explain why and exit 1.
  With `stop` and a session id, both `haring-kill` and the runner call `stop`.
  The runner ends the process group on request and leaves the `stopped` marker.
- No machine-readable event stream.
  Stop and tell the user this harness cannot be a haring worker.
  Without events you cannot build `events.py` or report the run.

## 5. Test a real run

Use a small scratch project under `/tmp`, never the user's project.

1. Install per-kind files with `./install.sh` in the haring root or `workers/<name>/agents-config install`.
2. Run `haring-model --project --driver <name> --kind worker --model <model>` to set `<project>/.haring/models` (`workers/README.md` section 6).
3. Start `haring-watch` first or use `--no-watch` for one test run.
   Start a small question task with `haring-agent` asking for one fact from one file.
   It prints the run folder.
4. Use `haring-transcript <run-folder>` to check that calls, speech and any thinking appear in stream order.
5. Read the run's `report.json` and check that the final message is a report with real counts and session id.
6. Continue once and check that the conversation remains, a fork gets a new id and the old run still reads.
7. Test each implemented steer or stop on a live run.
   Every request returning 0 must reach the harness.

Fix failures in the worker folder.
Never change the core to hide them.

On success tell the user the worker name, models, supported and missing capabilities and tested run folder.
