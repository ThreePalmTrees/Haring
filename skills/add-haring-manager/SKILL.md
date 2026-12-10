---
name: add-haring-manager
description: Add support for another coding-agent harness to haring as the manager. Use when the user wants to run haring from a fourth harness (Claude Code, Codex CLI and GitHub Copilot CLI are the managers today). The skill measures the harness on a real run, chooses the worker routes it can carry, and says where each answer goes.
---

# Add a manager harness to haring

The manager is the agent that loads `skills/haring/SKILL.md` and runs the `haring-*`
commands. Claude Code, Codex CLI and GitHub Copilot CLI are the managers today, and this
one tree installs all three. This skill adds a fourth the same way.

Read `workers/README.md` for the worker contract. If this skill and `workers/README.md` disagree,
`workers/README.md` wins, because it describes the code as it is. `workers/opencode/` is the
worked example of a command-line worker. `workers/claude/` is the worked example of a
worker the manager starts.

## 1. Read first

Run:

    ROOT=$(haring-root)

If `haring-root` is missing or prints nothing, stop and tell the user haring is not
installed. Do not guess where it is.

Read these files in `$ROOT`:

- `workers/README.md` sections 1, 3, "A worker the manager starts" and 6.
- `skills/haring/SKILL.md`, the whole of it. It holds the manager's instructions, shared
  by every manager.
- `skills/haring/guide/`, all of it: `manager-<name>.md` for each manager and
  `driver-<driver>.md` for each worker driver, printed by `haring-meta`.
- `lib/haring_driver.py`: `manager()` names the running manager, `default_driver()` its
  default worker, and `settle_driver()` the drivers file order.
- `install.sh`: the `--flavor` argument, `skill_dir()`, `flavor_worker()` and the
  `installed-flavor` record.
- `bin/haring-root --check`, which maps the running manager to its flavor.
- `bin/haring-meta`, for `MANAGER_SECTION` and `guide()`.
- `workers/claude/agents/`, `workers/claude/agents-config`, `workers/claude/events.py`
  and `workers/claude/adopt.py`. `workers/codex/` and `workers/copilot-cli/` are the other
  two subagent workers.
- `bin/haring-pulse`, for `load_adopter()` and `MANAGER = haring_driver.manager()`.

## 2. Know what a manager is

A manager has two ways to run a worker.

A command-line worker is a folder at `workers/<name>/` with a `start` program.
`haring-agent` starts it as a process of its own. `workers/opencode/` is the example.
Any manager can use it, so a manager of one harness can run another harness's
command-line workers.

A manager-started worker is a subagent of the manager's own session. The manager starts
it with its own tool, and `haring-pulse` adopts it as a run and reads the transcript it
writes. `workers/claude/` is the example. This route exists only when the manager and
the worker are the same harness.

Choose a kind's driver with:

    haring-agent-driver --kind <kind> --driver <driver>
    haring-agent-driver --driver <driver>

Add `--project` to write the choice for one project only. With no argument it prints
each kind's driver.

So the mixes are: one harness as manager and workers, either as its own subagents or
through its own command-line worker; or a manager with another harness's command-line
workers. A command-line worker for the new harness is added by `skills/add-haring-worker`.
This skill points there and does not repeat it.

Build the subagent route first when the harness can start its own subagents from agent
files. That route is the goal of making the harness both manager and worker; make it the
default driver in `default_driver()` in `lib/haring_driver.py`, qa included. The
command-line worker is an optional extra: it is how this harness serves as a worker under
another manager, never a substitute for the subagent route. The adoption is
`workers/<name>/adopt.py`, which `bin/haring-pulse` loads for the running manager. It is a
worker file this skill writes, not a change beside another manager's code, and needing it
is not a reason to leave the route out.

## 3. Measure on a real run

Read the harness's own current documentation and its help commands first. Do not rely
on memory, because harnesses change. The run below checks what the documentation says.

Make a scratch git repository under `/tmp`. Never measure in the user's project.

Run the harness's one-shot mode with its machine-readable output. Give it a session id
up front if it accepts one, and give it `/dev/null` on standard input so it never waits
for a terminal.

In the prompt, ask the model to do five things:

1. Print the names, never the values, of its environment variables that mention the
   harness or a session.
2. List the exact names of the tools it holds.
3. Start a custom agent defined in the scratch repository, once normally and once in the
   background.
4. Send that running agent one message.
5. Start one shell command in the background and say whether it is told when the command
   ends.

Then read the harness's own session log on disk. The model's account of what it did is
not evidence. The log is.

A run costs the user's plan. Keep the probes few and small. Ask the user only for
choices, such as which models their plan allows. At the end, say what the probes left
behind: sessions, the scratch folder, and anything else.

## 4. The checklist

For each item, find the answer, put it where the item says, and take the fallback when
the harness has nothing there.

**a. Skill folder.** Find where the harness reads personal skills, and whether it reads
folders that hold a `SKILL.md`. Add the flavor's folder to `skill_dir()` in `install.sh`,
keyed by the flavor, and add the flavor to the `for flavor in claude codex copilot`
loops, which link the skills and record what is installed. Uninstall needs no change,
because it reads the record `install.sh` writes, `installed-links`. Fallback: a personal
instructions file that can point at `skills/haring/SKILL.md`. With neither, stop: the
harness cannot be a manager.

**b. Shell.** The manager must run shell commands and find the `haring-*` commands on
`PATH`. Missing: stop. The manager's shell may be a login shell (Codex runs `zsh -lc`),
so `haring-*` resolves through the user's `PATH`, which points at the one tree
`./install.sh` last linked. When measuring a harness before its flavor is installed, name
the commands by full path in `$ROOT/bin`, so the probe uses this tree and not whichever
install is on `PATH`.

**c. Following a run is the pulse.** No background command that returns when a run ends
is needed: `haring-pulse` from item d prints the stream while the run goes and an
`ended` line naming `haring-report <run>` when it stops.

**d. A wake-up on each output line of a running command.** Claude Code uses the Monitor
tool, and that is how `haring-pulse` reaches the manager mid-run. `haring-agent` refuses
to launch while no pulse watches the project, so the pulse must run anyway. Fallback:
`haring-pulse --once` is a one-pass mode. It waits for a first worker as a normal pulse
does, exits after the first pass that printed something, and saves each run's reader
position in the run folder; the next one-pass pulse starts from there and prints only
what is new. The manager starts it as a background command before the worker and starts
it again each time the end of that command wakes it while a run is live. Use
`haring-stats` as a check, not as the poll. Say plainly that the manager then learns of a
worker gone wrong only when the command ends. A harness whose notices arrive only when a
command ends falls in this case.

A harness may have no wake-up for a shell command at all, but a shell-read call that
waits for more output (Codex `write_stdin`). Then keep one `haring-pulse` running and loop
one long read of its session, as long as the pulse's pace, 300 seconds. The pulse exits
when the last worker ends, so the read in progress returns at once with the end of the
run. No one-pass pulse is needed. Measured on Codex: one model request per pass. A wait
on a subagent that returns when it finishes (Codex `wait_agent`) costs more, because it
also returns each time the subagent sends the manager a message: 3.3 requests per pass.
Measure the longest a single shell-read call can hold (Codex: `exec_command` returned
after 30 seconds at most; one `write_stdin`, with the code cell's wait also set to 300
seconds, held 275 seconds, until the command ended).

**e. The manager's session id, visible to its shell commands.** `manager()` in
`lib/haring_driver.py` reads it: `CODEX_SESSION_ID`, then `COPILOT_AGENT_SESSION_ID`, then
Claude Code as the fallback. Adoption needs it in item l. Add the new harness's variable
to `manager()`, before the final `return "claude"`, and give the manager the name of its
own worker folder, because `bin/haring-pulse` loads `workers/<that name>/adopt.py`.
Fallback: none for the subagent route; use command-line workers.

**f. Custom subagent definitions.** Find the folder, the file name pattern, and the
frontmatter keys for name, description, tools and model. Put one file per kind at
`workers/<harness>/agents/<kind>.md`, with an `agents-config` shaped like
`workers/claude/agents-config`; `install.sh` walks every `agents-config` under
`workers/`. When the worker's agent files belong to this flavor alone, add its worker
name to `flavor_worker()` in `install.sh`.
Each kind's limits must be enforced by the harness where the harness can: `qa` is read
only, and the worker holds a shell and an edit tool. Test the `qa` limit with a real write
from a real subagent, not by reading the documentation: a harness may ignore a sandbox or
tool key in an agent file without saying so (Codex ignored `sandbox_mode = "read-only"`,
and the subagent kept the parent's sandbox and wrote a file), and an unknown key may make
the whole agent file fail to load. Where the harness cannot enforce a limit, write the
limit in the agent's instructions and say in `skills/haring/guide/manager-<name>.md` that
the harness does not enforce it. Subagent agent files and command-line worker
agent files usually live in the same agent folder of the harness, so give them different
names: for example `haring-<kind>` for the subagents and `haring-cli-<kind>` for the
command-line worker. Fallback: no custom agents means no subagent
route; use command-line workers.

**g. Files outside the project.** Test with a real subagent whether it can read haring's
own files, `$ROOT/kinds/rules.md` and the kind's rules and schema, without a permission
prompt. If it cannot, install generated copies of the agent files instead of links, with
the rules (`bin/haring-prompt <kind>`) and the kind's schema written in.
`workers/codex/agents-config` writes these copies today. Put a marker naming the source
in each copy, so `remove` deletes only its own copies, and have `check` report a copy
that is out of date. Say that `./install.sh` must be run again after editing `kinds/`.

**h. Each kind's model.** Find whether the `model:` line takes effect. The harness's
subagent start event usually names the model and where it came from. Find which names
the user's plan accepts. A plan may accept no named model at all, only the harness's
automatic choice; then say so to the user and record it. A model the plan refuses makes
the subagent fail as it starts. A harness may turn an automatic-model value written in
an agent file into a named model, which a plan that refuses named models then rejects.
In that case leave the model line out of the installed copy, so the subagent runs on the
manager's model; a named model written by the user stays. `haring-agent` needs a
`model:` line in every agent file before a command-line launch.

**i. Starting a subagent in the background, and being told when it ends.** Claude Code
uses the Agent tool run in the background. Put the harness's form in
`skills/haring/guide/manager-<name>.md` (item r). A separate
command that returns when the subagent finishes is not needed to follow it: the pulse
carries the end of the run too, as item d says. Fallback: a subagent that blocks the
manager still works, but nothing can be steered or watched while it runs.

**j. Sending a message to a running subagent.** Claude Code uses SendMessage.
`haring-say` already exits 1 for a manager-started worker and names the run's `agent_id`;
the manager uses its own tool, named in `skills/haring/guide/manager-<name>.md`. Fallback:
none. Correct after the report with a continued run.

**k. Stopping a running subagent.** Claude Code uses TaskStop. Fallback: let the
subagent finish, and say so in `skills/haring/guide/manager-<name>.md`.

**l. Subagent transcripts.** Find where they are written and their shape. Either there
is one file per subagent, or the subagent's lines sit inside the manager's own session
log, tagged with an agent id between a started and an ended event. Find the final
message and the token usage. Put the reader in `workers/<harness>/events.py`, with the
shapes in `workers/README.md` section 3, including `alive()`. Put the adoption in
`workers/<harness>/adopt.py`, with `session()`, `before_scan()`, `adopt()` and `finish()`,
and the shared helpers in `lib/haring_adopt.py`. `workers/codex/adopt.py` is the example
that reads one rollout file per subagent, and `workers/copilot-cli/adopt.py` the one that
reads the manager's log. `bin/haring-pulse` loads the module for the running manager
alone: `MANAGER = haring_driver.manager()` and `load_adopter(MANAGER)` open
`workers/<manager>/adopt.py`, so the manager name from item e must be that folder's name.
Every manager needs this file, because the pulse loads it before anything else; a manager
with no subagents gives it a `session()` that returns `""` and does nothing in the other
three.
When the manager and its subagents share one session log, create the run only once both
the subagent's start event and its first prompt line are in the log. A harness may encrypt
the manager's task
in that log (Codex writes `encrypted_content`); then wait for no prompt line, create the
run on the start event, and have the run's `prompt.md` say the task is encrypted. A
forked subagent's file may first replay the parent's history; read only the lines
carrying the child's own thread id. Write a real `events.jsonl` that holds only that
agent's lines and only ever grows, because the readers follow it by byte
position. Remember a byte offset into the shared log instead of reading the whole log on
every pass, because a manager's log grows for the whole session and the pulse looks
every second.

**m. Nesting.** A subagent must never start haring workers, and nothing marks it as
nested: `HARING_NESTED` is set only by `haring-agent`. Every agent file must say so, as
`workers/claude/agents/` do.

**n. Manager cost.** `bin/haring-session` has one reader per manager: the Claude Code
transcripts, `report_codex()` for a Codex rollout, and `report_copilot()` for the Copilot
log. Find where the harness records per-call token usage, add a reader, and add its
branch in the manager dispatch with its name in `MANAGER_LABELS`. Add a fixture case to
`checks/session-managers`. If the harness records no per-call usage, make its branch say
so and exit 1 rather than print a number that is not real.

**o. The default driver.** It is `default_driver()` in `lib/haring_driver.py`: the
manager's own worker under a Codex or Copilot session, and otherwise `claude` for qa and
`opencode` for every other kind. Add the new manager there, qa included, so a fresh run
under it starts on its own worker. `bin/haring-meta`, `bin/haring-model`,
`bin/haring-agent` and `bin/haring-agent-driver` all settle through
`lib/haring_driver.py`, so they need no default of their own. A project can still set
one kind with `haring-agent-driver --kind qa --driver <name>`.

**p. A sandbox around the manager's shell.** An OS sandbox may hide the files haring's
commands read: this tree under `$ROOT`, the `haring-*` links in `~/.local/bin`, and the
project's `.haring/`. Haring decides a run is alive from a heartbeat file, not a signal or
`ps` (`checks/no-signals` holds that), so the question is whether those files are visible,
not whether signals pass. Measure it with the harness's own sandbox runner (Codex:
`codex sandbox -- sh -c 'haring-root'`). The subagent route does not need it. Whether to
lift the sandbox is the user's security decision.

**q. Private paths.** `kinds/worker/rules.md` and `kinds/qa/rules.md` list `~/.claude/`,
and the agent files under `workers/opencode/agents/` deny shell commands on `*/.claude`.
Add the new harness's own folder, with its sessions and credentials, to the rules and,
where the harness has permission rules, to its agent files.

**r. The manager's instructions.** `skills/haring/SKILL.md` is shared by every manager and
names no harness's tools. Write the new manager's section in
`skills/haring/guide/manager-<name>.md`: its tool names for starting a subagent, the
Monitor or the fallback from item d, sending a message, and stopping one. Keep every rule,
and write the fallback chosen above wherever a capability is missing. Add the section to
`MANAGER_SECTION` in `bin/haring-meta` as `"<name>": "manager-<name>"`, which is how
`guide()` chooses the text to print. When this skill adds the manager's own subagent
worker, its driver section is `skills/haring/guide/driver-<worker>.md`; `haring-meta`
prints it and names it when it is missing. Do not write the harness's tool names into
`skills/haring/SKILL.md`.

**s. Skill reload.** Find whether the harness reads skills only when a session starts.
The closing lines of `install.sh` say so in general terms: editing `SKILL.md` may need a
fresh session of the manager.

**t. Flavor.** A manager is installed from this one tree as a flavor. Pick the flavor
name, and use the same word in `install.sh` and in `bin/haring-root --check`.

In `install.sh`, add it to the `--flavor` usage line, the `case` that validates each
name, the `for flavor in claude codex copilot` loops that link the skills and record
the flavors, and `skill_dir()`. When the manager's own worker is installed only with this
flavor, add its worker name to `flavor_worker()` too.

`install.sh` records the flavors it made in `installed-flavor`, and
`bin/haring-root --check` compares the running manager's flavor with that record. Add the
manager's name from `manager()` in `lib/haring_driver.py` to the `case` that maps it to a
flavor, and to the `grep -E '^(claude|codex|copilot)$'` filter and the `for name in
claude codex copilot` loop that build the installed and install lists; without them the
record cannot name the new flavor.

Add the manager's row to the managers table in `README.md`, under
`## Supported managers`. The install is one tree and one record.

## 5. Hard stops

Stop and tell the user this harness cannot be a manager when either is true:

- It has no shell.
- It has no way at all to load the manager's instructions.

## 6. Test in a scratch project

Use a small scratch project under `/tmp`. Do not test in the user's project.

1. Run `./install.sh` in the haring root.
2. Open the harness in the scratch project in an interactive session, and start the
   haring skill. One-shot mode can wait for background work differently, so it is not
   enough.
3. Run `haring-meta`.
4. Start `haring-pulse`, or its one-pass mode when the harness has no wake-up per line.
5. Send one small question task through each route the harness supports.
6. Read each run with the pulse's `ended` line and `haring-report <run>`.
7. Follow one subagent worker end to end: `haring-pulse` adopts it, the pulse or the
   one-pass poll shows it, its `ended` line names `haring-report <run>`, and
   `report.json` is a valid report of the kind's schema.
8. Check that the run folder has `report.json`, that `haring-transcript` reads the run
   in order, and that `haring-stats` shows it.

9. Check the flavor. Run `./install.sh --flavor <name>`, export the new manager's session
   variable with any non-empty value, and run `haring-root --check`: it prints nothing and
   exits 0. Then remove `<name>` from `installed-flavor` in the haring root and run it
   again: it prints `Install it with ... ./install.sh --flavor ...` and exits 1. Run
   `./install.sh --flavor <name>` again after.

10. Add the new manager's case to `checks/pulse-adopt`: a fixture subagent in its own
    session, a `check` call for it alone, and a mixed case where its session variable sits
    beside Claude's. Name it in the check's header comment, which lists the cases. Run it
    and check every line says ok. When the manager has a cost reader, add its case to
    `checks/session-managers` and run that too.

If a check fails, fix the files this skill names. Do not hide a failure by changing the
core in a way `workers/README.md` does not describe.

## 7. Report to the user

Tell the user:

- the harness;
- the routes it supports;
- each capability from the checklist, with what the harness has or the fallback chosen;
- the files changed;
- what is left undone.

Say "the harness lacks X" only when a measured run showed it. Something haring has no
code for yet is work to do, not a limit: build it or ask the user before leaving it out.
Each answer about a message to a running worker, a stop or a wake-up names the run or log
line that settled it.
