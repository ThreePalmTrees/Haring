---
name: add-haring-orchestrator
description: Add support for another coding-agent harness to haring as the orchestrator. Use when the user wants to run haring from another harness (Claude Code, Codex CLI, GitHub Copilot CLI and Antigravity CLI are the orchestrators today). The skill measures the harness on a real run, chooses the worker routes it can carry, and says where each answer goes.
---

# Add an orchestrator harness to haring

Orchestrators load `skills/haring/SKILL.md` and run `haring-*` commands.
One tree supports Claude Code, Codex CLI, GitHub Copilot CLI and Antigravity CLI.
The worker contract in `workers/README.md` takes precedence because it describes the code.

## 1. Read first

Run `ROOT=$(haring-root)`.

If `haring-root` is missing or prints nothing, stop and tell the user haring is not installed.
Never guess the path.

Read these under `$ROOT`.

- `workers/README.md` sections 1, 3, "A worker the orchestrator starts" and 6.
- All of `skills/haring/SKILL.md` and `skills/haring/guide/`.
  `haring-meta` prints the current `orchestrator-<name>.md` and each selected `driver-<driver>.md`.
- `lib/haring_driver.py` for `orchestrator()`, `named_orchestrator()`, `DRIVER_FACTS` and driver file order in `settle_driver()`.
- `install.sh` for `--flavor`, `skill_dir()`, `flavor_worker()` and `installed-flavor`.
- `bin/haring-root --check` for orchestrator to flavor mapping.
- `bin/haring-meta` for `ORCHESTRATOR_SECTION` and `guide()`.
- `workers/claude/agents/`, `workers/claude/agents-config`, `workers/claude/events.py` and `workers/claude/adopt.py`.
  Other subagent workers are `workers/codex/` and `workers/copilot-cli/`.
- `bin/haring-watch` for `load_adopter()` and `ORCHESTRATOR = haring_driver.orchestrator()`.

## 2. Know what an orchestrator is

- Command-line workers run under any orchestrator.
  `haring-agent` starts `workers/<name>/start` separately (see `workers/opencode/` and `skills/add-haring-worker`).
- Subagents require the orchestrator's own harness.
  The orchestrator starts them with its session tool as in `workers/claude/`.
  `haring-watch` adopts each as a run and reads its transcript.

Choose a driver for one kind or all kinds.

    haring-agent-driver --kind <kind> --driver <driver>
    haring-agent-driver --driver <driver>

For one project only use `haring-model --project --driver <driver> --kind <kind> --model <model>`.
Without arguments the command lists each kind's driver.

If the harness starts subagents from agent files, build that route first.
For that route, use the worker folder name for the harness and add it to `DRIVER_FACTS` in `lib/haring_driver.py` with `"launch": "native"` so it is usable only under this orchestrator.
No driver is a default: a fresh install has no driver or model set, and the client chooses one.
This lets the harness manage its own workers.
An optional command-line worker serves other orchestrators and cannot replace subagents.
Write `workers/<name>/adopt.py` (item l) in the worker folder, separate from other orchestrators.
Never skip subagents because they need this module.

## 3. Measure on a real run

Harnesses change, so never rely on memory.
First read current harness documentation and command help.
Check the documentation in a new scratch git repository under `/tmp`, never the user's project.
Run one-shot mode with machine-readable output, a preset session id if supported and `/dev/null` on stdin to avoid waiting for a terminal.

Ask the model to do all five.

1. Print only names of environment variables mentioning the harness or a session, never values.
2. List exact tool names.
3. Start a custom agent defined in the scratch repository once normally and once in the background.
4. Message the running agent once.
5. Start one background shell command and report whether completion triggers a notification.

Read the session log on disk because the model's account is no proof.
Keep probes few and small because they use the user's plan.
Ask the user only for choices such as allowed models.
At the end list sessions, scratch folder and all other leftovers.

## 4. The checklist

Find and apply each answer where specified, using the fallback for missing capabilities.

**a. Skill folder.**
Locate personal skills and check whether the harness reads folders containing `SKILL.md`.
In `install.sh` add the flavor's folder to `skill_dir()` under its name and extend the `for flavor in claude codex copilot` loops that link skills and record installs.
`uninstall.sh` reads `installed-links` for recorded links and uses its own flavor list and `skill_dir()` for stale links.
If needed, use a personal instructions file pointing to `skills/haring/SKILL.md`.
Without either, stop (section 5).

**b. Shell.**
Stop if the orchestrator cannot run commands or find `haring-*` on `PATH`.
A login shell like Codex's `zsh -lc` may resolve commands to the last tree linked by `./install.sh`.
Before installing the flavor, probe with full paths under `$ROOT/bin` to use this tree.

**c. Following a run is the watcher.**
`haring-watch` prints the stream and an `ended` line naming `haring-report <run>` for valid reports.
No separate background completion signal is needed.

**d. A wake-up on each output line of a running command.**
Claude Code's Monitor delivers watcher lines during runs.
By default `haring-agent` requires a live watcher.

If only command completion wakes the orchestrator, `haring-watch --once` waits for a worker and exits after the first pass that prints output.
It saves positions per run folder so polls show only new output.
Start it in the background before the worker and restart on each completion while a run is live.
Use `haring-stats` only as a check.
Warn that the orchestrator learns of trouble only when the command ends.

Without wake-ups, if shell reads can wait (Codex `write_stdin`), keep one `haring-watch` running.
Repeat a single 300-second read of its session per watcher interval.
The last worker's exit ends the watcher and returns the read immediately.
This takes one Codex request per pass versus 3.3 with `wait_agent`, which also wakes on subagent messages.
Measure the longest single shell read, and whether new output ends it early.
Codex `exec_command` stopped at 30 seconds, but `write_stdin` held 275 seconds until completion with the code cell wait also set to 300 seconds.
Codex `write_stdin` returns new output only when its wait ends, so use 30-second reads while an interrogator questions the orchestrator, because `haring-ask` stops waiting after 300 seconds.

**e. The orchestrator's session id, visible to its shell commands.**
`lib/haring_driver.py` has `named_orchestrator()` check `CODEX_SESSION_ID`, then `COPILOT_AGENT_SESSION_ID`, then `CLAUDE_CODE_SESSION_ID`.
Add the new session variable to `named_orchestrator()` before `return None` because adoption needs the id (item l) and native driver usability names the orchestrator.
`orchestrator()` returns that name or `claude`; keep it for adoption, session reporting and the orchestrator guide.
Add the harness's native driver to `DRIVER_FACTS` in `lib/haring_driver.py` with `"launch": "native"`.
Use the worker folder name for the orchestrator so `bin/haring-watch` loads `workers/<that name>/adopt.py`.
Without an id use command-line workers.

**f. Custom subagent definitions.**
Find the folder, filename pattern and frontmatter keys for name, description, tools and model.
Create `workers/<harness>/agents/<kind>.md` per kind and model `agents-config` on `workers/claude/agents-config`.
`install.sh` walks every `agents-config` under `workers/`.
Add flavor-exclusive workers to its `flavor_worker()`.
Enforce limits in the harness wherever possible.
Keep `qa` read only and give the worker a shell and edit tool.
Test a real write by a real `qa` subagent because unknown keys can prevent loading or be silently ignored.
Codex ignored `sandbox_mode = "read-only"` and wrote under the parent's sandbox.
Put unenforceable limits in agent instructions and disclose them in `skills/haring/guide/orchestrator-<name>.md`.
Use distinct names such as `haring-<kind>` for subagents and `haring-cli-<kind>` for command-line workers because they often share a folder.
Without custom agents use command-line workers.

**g. Files outside the project.**
Test whether a real subagent reads `$ROOT/kinds/rules.md` and its kind's rules and schema without permission prompts.
If a prompt is needed or access fails, install generated agent copies instead of links.
Embed `bin/haring-prompt <kind>` output and schema as `workers/codex/agents-config` does.
Mark each copy with its source so `remove` deletes only its own copies.
Have `check` report stale copies.
Say to rerun `./install.sh` after editing `kinds/`.

**h. Each kind's model.**
Check whether `model:` takes effect.
The start event often shows model and source.
Find which names the user's plan accepts.
If the plan allows only automatic selection, tell the user and record it.
Rejected names prevent startup, even when generated by an automatic setting.
If automatic selection fails this way, omit the installed model line to inherit the orchestrator's model, keeping any name the user wrote.
For fresh command-line runs `haring-agent` uses `--model`, else the worker and kind entry in `<haring-root>/models`; an agent file's `model:` line is not a default.
A fresh run with neither `--model` nor a saved model is refused as not set.

**i. Starting a subagent in the background, and being told when it ends.**
Claude Code runs Agent in the background.
Document the harness's method in `skills/haring/guide/orchestrator-<name>.md` (item r).
Blocking subagents work but prevent watching or steering during the run.

**j. Sending a message to a running subagent.**
`haring-say` exits 1 for orchestrator-started workers and gives the `agent_id`.
Use the orchestrator tool (Claude Code SendMessage) named in `skills/haring/guide/orchestrator-<name>.md`.
Without one, correct by continuing after the report.

**k. Stopping a running subagent.**
Claude Code uses TaskStop.
Without a stop tool let the subagent finish and document this in `skills/haring/guide/orchestrator-<name>.md`.

**l. Subagent transcripts.**
Find transcript location, format, final message and token usage.
`workers/codex/adopt.py` reads one rollout per subagent.
`workers/copilot-cli/adopt.py` reads lines tagged with its id between start and end events in the orchestrator log.
Write `workers/<harness>/events.py` following `workers/README.md` section 3, including `alive()`.
Implement `session()`, `before_scan()`, `adopt()`, `finish()`, `grown()` and `reopen()` in `workers/<harness>/adopt.py` using `lib/haring_adopt.py` helpers.
The watcher needs the last two for continued subagents though `workers/README.md` lists only four.
Every orchestrator needs `adopt.py` because the watcher loads it at startup.
Without subagents return `""` from `session()` and do nothing in the other functions.

- For shared logs wait for both subagent start and first prompt line before creating the run.
- For encrypted tasks (Codex `encrypted_content`), create the run on start without waiting and note encryption in `prompt.md`.
- Forks may replay parent history, so read only lines with the child's thread id.
- Write a real, append-only `events.jsonl` containing only that agent's lines because readers track byte positions.
- Save the shared log byte offset to avoid rereading a growing session every second.

**m. Nesting.**
Subagents must never start haring workers.
Only `haring-agent` sets `HARING_NESTED`, so subagents have no nesting marker.
State both in every agent file as in `workers/claude/agents/`.

**n. Orchestrator cost.**
`bin/haring-session` reads Claude Code transcripts, Codex rollouts (`report_codex()`) and Copilot logs (`report_copilot()`).
Locate per-call token usage, add a reader and dispatch branch and name the orchestrator in `ORCHESTRATOR_LABELS`.
Add a `checks/session-orchestrators` fixture.
If per-call usage is missing, have the branch explain and exit 1 to avoid false counts.

**o. Driver choices and native drivers.**
There is no default driver and no session default: a fresh install has no driver or model set.
`haring-agent-driver --driver <driver>` saves every role's driver, `--kind <kind> --driver <driver>` saves one, both Haring-wide.
Add the harness's native driver to `DRIVER_FACTS` in `lib/haring_driver.py` with `"launch": "native"` so it is refused under another named orchestrator.
`bin/haring-meta`, `bin/haring-model`, `bin/haring-agent` and `bin/haring-agent-driver` share `settle_driver()` and `settle_model()`.

**p. A sandbox around the orchestrator's shell.**
Measure access to `$ROOT`, `haring-*` links in `~/.local/bin` and the project's `.haring/` using the harness sandbox runner (Codex `codex sandbox -- sh -c 'haring-root'`).
The sandbox can hide heartbeat files that identify live command-line runs without signals or `ps` (`checks/no-signals`).
Subagents need no such heartbeat.
Only the user decides whether to lift the sandbox.

**q. Private paths.**
`kinds/rules.md` lists `~/.claude/` for worker and qa tasks.
`workers/opencode/agents/` denies shell commands on `*/.claude`.
Add the harness folder holding sessions and credentials to `kinds/rules.md` and, if the harness supports permission rules, to its agent files.

**r. The orchestrator's instructions.**
Keep harness tool names out of the shared `skills/haring/SKILL.md`.
In `skills/haring/guide/orchestrator-<name>.md` name tools for starting subagents, Monitor or item d's fallback, messaging and stopping.
Keep every rule and document each chosen fallback.
Add `"<name>": "orchestrator-<name>"` to `ORCHESTRATOR_SECTION` in `bin/haring-meta` so `guide()` prints it.
For a new subagent worker write `skills/haring/guide/driver-<worker>.md`.
`haring-meta` prints the selected section or names the missing one.

**s. Skill reload.**
Check whether the harness reads skills only at session start.
`install.sh` warns that `SKILL.md` edits may require a new session.

**t. Flavor.**
Use one flavor name in `install.sh` and `bin/haring-root --check`.

- In `install.sh` extend `--flavor` usage, default `flavors` and the validation `case` (also see item a).
  For flavor-specific workers map install failures to the flavor in the `wflavor` case (item f).
- In `lib/haring_setup.py` add the flavor and its label to `install_targets()`.
- `bin/haring-root --check` compares the orchestrator flavor with `installed-flavor` written by `install.sh`.
  Add the `orchestrator()` name to the flavor `case`.
  Extend `grep -E '^(claude|codex|copilot)$'` and `for name in claude codex copilot` so both installed and install lists include it.
- Add the orchestrator to the first line under `## Install Haring` in `README.md`.

## 5. Hard stops

If the harness lacks a shell or cannot load orchestrator instructions, stop and tell the user this harness cannot be an orchestrator.

## 6. Test in a scratch project

Use a small scratch project under `/tmp`, never the user's project.

1. Run `./install.sh` in the haring root.
2. Open an interactive harness session in the scratch project and start the haring skill because one-shot mode may wait differently for background work.
3. Run `haring-meta`.
4. Start `haring-watch` using item d's fallback if lines cannot wake the orchestrator.
5. Send one small question task through each supported route.
6. Read each run using the watcher's `ended` line and `haring-report <run>`.
7. Follow one subagent from `haring-watch` adoption through watcher or one-pass display.
   Check its `ended` line names `haring-report <run>` and `report.json` matches the kind's schema.
8. Check the run folder contains `report.json`, `haring-transcript` reads the run in order and `haring-stats` shows it.
9. Run `./install.sh --flavor <name>` and export the new orchestrator's session variable with any non-empty value.
   Check `haring-root --check` prints nothing and exits 0.
   Remove `<name>` from `installed-flavor` in the haring root and repeat the check.
   Expect `Install it with ... ./install.sh --flavor ...` and exit 1.
   Rerun `./install.sh --flavor <name>`.
10. Add a `checks/watch-adopt` fixture subagent in its own session, a `check` call for it alone and a mixed case with its session variable alongside Claude's.
    Name the new orchestrator in the header comment.
    Run the check and verify every line says ok.
    If the orchestrator has a cost reader, also run `checks/session-orchestrators` (item n).

Fix failures in the files named here.
Never hide failures with core changes outside `workers/README.md`'s contract.

## 7. Report to the user

Tell the user the harness, supported routes, each checklist capability or chosen fallback, changed files and unfinished work.
Say "the harness lacks X" only after a measured run proves it.
Build missing haring support or ask the user before omitting it.
For each answer about messaging a running worker, stopping or waking, cite the run or log line that proved it.
