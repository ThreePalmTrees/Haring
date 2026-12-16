---
name: add-haring-manager
description: Add support for another coding-agent harness to haring as the manager. Use when the user wants to run haring from a fourth harness (Claude Code, Codex CLI and GitHub Copilot CLI are the managers today). The skill measures the harness on a real run, chooses the worker routes it can carry, and says where each answer goes.
---

# Add a manager harness to haring

The manager loads `skills/haring/SKILL.md` and runs the `haring-*` commands.
One tree supports Claude Code, Codex CLI and GitHub Copilot CLI as managers.

Read `workers/README.md` for the worker contract.
If this skill and `workers/README.md` disagree, `workers/README.md` wins, because it describes the code as it is.

## 1. Read first

Run:

    ROOT=$(haring-root)

If `haring-root` is missing or prints nothing, stop and tell the user haring is not installed.
Do not guess where it is.

Read these files in `$ROOT`:

- `workers/README.md` sections 1, 3, "A worker the manager starts" and 6.
- `skills/haring/SKILL.md`, the whole of it.
- `skills/haring/guide/`, all of it.
  `haring-meta` prints `manager-<name>.md` for the running manager and `driver-<driver>.md` for each selected driver.
- `lib/haring_driver.py`: `manager()` names the running manager, `default_driver()` its default worker, and `settle_driver()` the drivers file order.
- `install.sh`: the `--flavor` argument, `skill_dir()`, `flavor_worker()` and the `installed-flavor` record.
- `bin/haring-root --check`, which maps the running manager to its flavor.
- `bin/haring-meta`, for `MANAGER_SECTION` and `guide()`.
- `workers/claude/agents/`, `workers/claude/agents-config`, `workers/claude/events.py` and `workers/claude/adopt.py`.
  `workers/codex/` and `workers/copilot-cli/` are the other two subagent workers.
- `bin/haring-pulse`, for `load_adopter()` and `MANAGER = haring_driver.manager()`.

## 2. Know what a manager is

A command-line worker has a `workers/<name>/start` program, as in `workers/opencode/`.
`haring-agent` runs it as a separate process under any manager, even another harness.
`skills/add-haring-worker` covers this route.

A manager-started worker is a subagent of the manager's own session, as in `workers/claude/`.
The manager uses its own tool.
`haring-pulse` adopts the subagent as a run and reads its transcript.
This route requires the same harness for both.

Choose a kind's driver with:

    haring-agent-driver --kind <kind> --driver <driver>
    haring-agent-driver --driver <driver>

Add `--project` to write the choice for one project only.
With no argument it prints each kind's driver.

Build the subagent route first when the harness can start its own subagents from agent files.
That route is the goal of making the harness both manager and worker; make it the default driver in `default_driver()` in `lib/haring_driver.py`, qa included.
The command-line worker is an optional extra: it is how this harness serves as a worker under another manager, never a substitute for the subagent route.
The adoption module is `workers/<name>/adopt.py` (item l).
It is a worker file this skill writes, not a change beside another manager's code, and needing it is not a reason to leave the route out.

## 3. Measure on a real run

Read the harness's own current documentation and its help commands first.
Do not rely on memory, because harnesses change.
The run below checks what the documentation says.

Make a scratch git repository under `/tmp`.
Never measure in the user's project.

Run the harness's one-shot mode with its machine-readable output.
Give it a session id up front if it accepts one, and give it `/dev/null` on standard input so it never waits for a terminal.

In the prompt, ask the model to do five things:

1. Print the names, never the values, of its environment variables that mention the harness or a session.
2. List the exact names of the tools it holds.
3. Start a custom agent defined in the scratch repository, once normally and once in the background.
4. Send that running agent one message.
5. Start one shell command in the background and say whether it is told when the command ends.

Then read the harness's own session log on disk.
The model's account of what it did is not evidence.
The log is.

A run costs the user's plan.
Keep the probes few and small.
Ask the user only for choices, such as which models their plan allows.
At the end, say what the probes left behind: sessions, the scratch folder, and anything else.

## 4. The checklist

For each item, find the answer, put it where the item says, and take the fallback when the harness has nothing there.

**a. Skill folder.**
Find where the harness reads personal skills, and whether it reads folders that hold a `SKILL.md`.
Add the flavor's folder to `skill_dir()` in `install.sh`, keyed by the flavor, and add the flavor to the `for flavor in claude codex copilot` loops, which link the skills and record what is installed.
Recorded links need no change to `uninstall.sh` because it reads `installed-links`.
For stale links, `uninstall.sh` uses its own flavor list and `skill_dir()`.
Fallback: a personal instructions file that can point at `skills/haring/SKILL.md`.
With neither, stop: the harness cannot be a manager.

**b. Shell.**
The manager must run shell commands and find the `haring-*` commands on `PATH`.
Missing: stop.
The manager's shell may be a login shell (Codex runs `zsh -lc`), so `haring-*` resolves through the user's `PATH`, which points at the one tree `./install.sh` last linked.
When measuring a harness before its flavor is installed, name the commands by full path in `$ROOT/bin`, so the probe uses this tree and not whichever install is on `PATH`.

**c. Following a run is the pulse.**
No separate background command needs to signal the end.
`haring-pulse` prints the stream and an `ended` line naming `haring-report <run>` for a valid report.

**d. A wake-up on each output line of a running command.**
Claude Code's Monitor tool delivers pulse lines during the run.
By default `haring-agent` refuses to launch without a live pulse.

If only command completion wakes the manager, `haring-pulse --once` waits for a worker and exits after the first pass that prints output.
It saves the reader position in each run folder.
The next poll prints only new output.
The manager starts it as a background command before the worker and starts it again each time the end of that command wakes it while a run is live.
Use `haring-stats` as a check, not as the poll.
Say plainly that the manager then learns of a worker gone wrong only when the command ends.

Some harnesses offer no wake-up but can wait for more shell output (Codex `write_stdin`).
Then keep one `haring-pulse` running and loop one long read of its session, as long as the pulse's pace, 300 seconds.
When the last worker ends, the pulse exits and the read returns immediately.
No one-pass pulse is needed.
Codex used one model request per pass this way.
`wait_agent` used 3.3 because each subagent message also ended the wait.
Measure the longest a single shell-read call can hold (Codex: `exec_command` returned after 30 seconds at most; one `write_stdin`, with the code cell's wait also set to 300 seconds, held 275 seconds, until the command ended).

**e. The manager's session id, visible to its shell commands.**
`lib/haring_driver.py` checks `CODEX_SESSION_ID`, then `COPILOT_AGENT_SESSION_ID`, then defaults to Claude Code.
Adoption needs the session id (item l).
Add the new harness's variable to `manager()`, before the final `return "claude"`, and give the manager the name of its own worker folder, because `bin/haring-pulse` loads `workers/<that name>/adopt.py`.
Fallback: none for the subagent route; use command-line workers.

**f. Custom subagent definitions.**
Find the folder, the file name pattern, and the frontmatter keys for name, description, tools and model.
Put one file per kind at `workers/<harness>/agents/<kind>.md`, with an `agents-config` shaped like `workers/claude/agents-config`; `install.sh` walks every `agents-config` under `workers/`.
When the worker's agent files belong to this flavor alone, add its worker name to `flavor_worker()` in `install.sh`.
Each kind's limits must be enforced by the harness where the harness can: `qa` is read only, and the worker holds a shell and an edit tool.
Test the `qa` limit with a real write from a real subagent, not by reading the documentation: a harness may ignore a sandbox or tool key in an agent file without saying so (Codex ignored `sandbox_mode = "read-only"`, and the subagent kept the parent's sandbox and wrote a file), and an unknown key may make the whole agent file fail to load.
Where the harness cannot enforce a limit, write the limit in the agent's instructions and say in `skills/haring/guide/manager-<name>.md` that the harness does not enforce it.
Subagent agent files and command-line worker agent files usually live in the same agent folder of the harness, so give them different names: for example `haring-<kind>` for the subagents and `haring-cli-<kind>` for the command-line worker.
Fallback: no custom agents means no subagent route; use command-line workers.

**g. Files outside the project.**
Test with a real subagent whether it can read haring's own files, `$ROOT/kinds/rules.md` and the kind's rules and schema, without a permission prompt.
If it cannot, install generated copies of the agent files instead of links, with the rules (`bin/haring-prompt <kind>`) and the kind's schema written in.
`workers/codex/agents-config` writes these copies today.
Put a marker naming the source in each copy, so `remove` deletes only its own copies, and have `check` report a copy that is out of date.
Say that `./install.sh` must be run again after editing `kinds/`.

**h. Each kind's model.**
Find whether the `model:` line takes effect.
The subagent start event often names the model and its source.
Find which names the user's plan accepts.
A plan may accept no named model at all, only the harness's automatic choice; then say so to the user and record it.
A refused model prevents startup.
Even an automatic setting can fail if the harness converts it to a named model.
In that case leave the model line out of the installed copy, so the subagent runs on the manager's model; a named model written by the user stays.
For fresh command-line runs, `haring-agent` uses `--model`, then the worker and kind's entry in `<haring-root>/models`, then the agent file's `model:` line.
`chief` never uses the agent file's model.

**i. Starting a subagent in the background, and being told when it ends.**
Claude Code runs the Agent tool in the background.
Put the harness's form in `skills/haring/guide/manager-<name>.md` (item r).
Fallback: a subagent that blocks the manager still works, but nothing can be steered or watched while it runs.

**j. Sending a message to a running subagent.**
Claude Code uses SendMessage.
`haring-say` already exits 1 for a manager-started worker and names the run's `agent_id`; the manager uses its own tool, named in `skills/haring/guide/manager-<name>.md`.
Fallback: none.
Correct after the report with a continued run.

**k. Stopping a running subagent.**
Claude Code uses TaskStop.
Fallback: let the subagent finish, and say so in `skills/haring/guide/manager-<name>.md`.

**l. Subagent transcripts.**
Find where they are written and their shape.
`workers/codex/adopt.py` reads one rollout per subagent.
`workers/copilot-cli/adopt.py` reads lines tagged with the agent id between start and end events in the manager's log.
Find the final message and the token usage.
Put the reader in `workers/<harness>/events.py`, with the shapes in `workers/README.md` section 3, including `alive()`.
Put the adoption in `workers/<harness>/adopt.py`, with `session()`, `before_scan()`, `adopt()`, `finish()`, `grown()` and `reopen()`, and the shared helpers in `lib/haring_adopt.py`.
The pulse calls the last two for continued subagents, though `workers/README.md` lists only the first four.
Every manager needs `adopt.py` because the pulse loads it at startup.
Without subagents, `session()` returns `""` and the other functions do nothing.

When the manager and its subagents share one session log, create the run only once both the subagent's start event and its first prompt line are in the log.
A harness may encrypt the manager's task in that log (Codex writes `encrypted_content`); then wait for no prompt line, create the run on the start event, and have the run's `prompt.md` say the task is encrypted.
A forked subagent's file may first replay the parent's history; read only the lines carrying the child's own thread id.
Write a real `events.jsonl` that holds only that agent's lines and only ever grows, because the readers follow it by byte position.
Remember a byte offset into the shared log instead of reading the whole log on every pass, because a manager's log grows for the whole session and the pulse looks every second.

**m. Nesting.**
A subagent must never start haring workers, and nothing marks it as nested: `HARING_NESTED` is set only by `haring-agent`.
Every agent file must say so, as `workers/claude/agents/` do.

**n. Manager cost.**
`bin/haring-session` reads Claude Code transcripts, Codex rollouts (`report_codex()`) and Copilot logs (`report_copilot()`).
Find where the harness records per-call token usage, add a reader, and add its branch in the manager dispatch with its name in `MANAGER_LABELS`.
Add a fixture case to `checks/session-managers`.
If the harness records no per-call usage, make its branch say so and exit 1 rather than print a number that is not real.

**o. The default driver.**
`default_driver()` returns the manager's name for every kind outside Claude Code, so a fresh run defaults to its own worker (section 2).
Under Claude Code it returns `claude` for qa, challenger and chief, and `opencode` for worker.
`bin/haring-meta`, `bin/haring-model`, `bin/haring-agent` and `bin/haring-agent-driver` all use that default and need none of their own.
A project can override it with `haring-agent-driver --kind qa --driver <name> --project`.

**p. A sandbox around the manager's shell.**
An OS sandbox may hide the files haring's commands read: this tree under `$ROOT`, the `haring-*` links in `~/.local/bin`, and the project's `.haring/`.
Command-line runs use a heartbeat file instead of signals or `ps` (`checks/no-signals`), so file access determines whether Haring can see a live run.
Measure it with the harness's own sandbox runner (Codex: `codex sandbox -- sh -c 'haring-root'`).
The subagent route does not need it.
Whether to lift the sandbox is the user's security decision.

**q. Private paths.**
`kinds/rules.md` lists `~/.claude/` for worker and qa tasks.
The agent files under `workers/opencode/agents/` deny shell commands on `*/.claude`.
Add the new harness's own folder, with its sessions and credentials, to the rules and, where the harness has permission rules, to its agent files.

**r. The manager's instructions.**
Every manager shares `skills/haring/SKILL.md`.
Write the new manager's section in `skills/haring/guide/manager-<name>.md`: its tool names for starting a subagent, the Monitor or the fallback from item d, sending a message, and stopping one.
Keep every rule, and write the fallback chosen above wherever a capability is missing.
Add the section to `MANAGER_SECTION` in `bin/haring-meta` as `"<name>": "manager-<name>"`, which is how `guide()` chooses the text to print.
When this skill adds the manager's own subagent worker, its driver section is `skills/haring/guide/driver-<worker>.md`.
`haring-meta` prints it when selected and names it if missing.
Do not write the harness's tool names into `skills/haring/SKILL.md`.

**s. Skill reload.**
Find whether the harness reads skills only when a session starts.
`install.sh` warns that editing `SKILL.md` may need a fresh session.

**t. Flavor.**
Pick the flavor name, and use the same word in `install.sh` and in `bin/haring-root --check`.

In `install.sh`, add it to the `--flavor` usage line, the default `flavors` list and the `case` that validates each name (see item a for the loops and `skill_dir()`).
For a flavor-specific worker (item f), the `wflavor` case maps installation failures to its flavor.

`install.sh` records the flavors it made in `installed-flavor`, and `bin/haring-root --check` compares the running manager's flavor with that record.
Add the manager's name from `manager()` to the `case` that maps it to a flavor.
Add the flavor to the `grep -E '^(claude|codex|copilot)$'` filter and the `for name in claude codex copilot` loop so the installed and install lists include it.

Add the manager's row to the managers table in `README.md`, under `## Supported managers`.

## 5. Hard stops

Stop and tell the user this harness cannot be a manager when either is true:

- It has no shell.
- It has no way at all to load the manager's instructions.

## 6. Test in a scratch project

Use a small scratch project under `/tmp`.
Do not test in the user's project.

1. Run `./install.sh` in the haring root.
2. Open the harness in the scratch project in an interactive session, and start the haring skill.
   One-shot mode can wait for background work differently, so it is not enough.
3. Run `haring-meta`.
4. Start `haring-pulse`, using the fallback from item d when the harness has no wake-up per line.
5. Send one small question task through each route the harness supports.
6. Read each run with the pulse's `ended` line and `haring-report <run>`.
7. Follow one subagent worker end to end: `haring-pulse` adopts it, the pulse or the one-pass poll shows it, its `ended` line names `haring-report <run>`, and `report.json` is a valid report of the kind's schema.
8. Check that the run folder has `report.json`, that `haring-transcript` reads the run in order, and that `haring-stats` shows it.

9. Check the flavor.
   Run `./install.sh --flavor <name>`, export the new manager's session variable with any non-empty value, and run `haring-root --check`: it prints nothing and exits 0.
   Then remove `<name>` from `installed-flavor` in the haring root and run it again: it prints `Install it with ... ./install.sh --flavor ...` and exits 1.
   Run `./install.sh --flavor <name>` again after.

10. Add the new manager's case to `checks/pulse-adopt`: a fixture subagent in its own session, a `check` call for it alone, and a mixed case where its session variable sits beside Claude's.
    Name it in the check's header comment, which lists the cases.
    Run it and check every line says ok.
    When the manager has a cost reader, run `checks/session-managers` too (item n).

If a check fails, fix the files this skill names.
Do not hide a failure by changing the core in a way `workers/README.md` does not describe.

## 7. Report to the user

Tell the user:

- the harness;
- the routes it supports;
- each capability from the checklist, with what the harness has or the fallback chosen;
- the files changed;
- what is left undone.

Say "the harness lacks X" only when a measured run showed it.
Something haring has no code for yet is work to do, not a limit: build it or ask the user before leaving it out.
Each answer about a message to a running worker, a stop or a wake-up names the run or log line that settled it.
