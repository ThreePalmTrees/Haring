# Haring

<br/>
<p align="center">
    <img src="Haring.png" width="200" style="display:flex;justify-self:center;"/>
</p>
<br/>
<br/>

A wrapper for using sub-agents, so you don't repeat the same setup every time.

The idea is: you have 2 different subscriptions, one is the manager, and one is the worker.

My personal setup is:
**Manager:** Codex CLI.<br/>
**Worker:** `codex`, a Codex CLI subagent that inherits the manager's model.

This branch's supported setup is a Codex CLI manager with `codex` subagents by
default, or OpenCode workers (see
[Choose a different worker](#choose-a-different-worker)). Another worker harness can be added with the
`haring-add-worker` skill and `workers/README.md`; another manager harness with the
`haring-add-manager` skill. Other harnesses are not maintained here.

## This branch is the Codex fork

<details>
<summary>Read how the Codex fork works</summary>

This branch runs haring with Codex CLI as the manager and every kind's driver. The
default driver for every kind is `codex`, subagents the manager starts with `spawn_agent`
(`agent_type: "haring-<kind>"`). A codex agent
with no saved model takes the manager's model; `haring-model --worker codex --kind <kind>
--model <model>` saves one and reinstalls the agent. Every Codex subagent holds a shell
and `apply_patch`, so qa is read only by its agent's instructions,
not by the harness. While a worker runs, the manager follows it with the pulse, steers it with `send_message`, continues it with `followup_task` and stops it with
`interrupt_agent`. `haring-pulse` adopts the subagent as a run from its rollout file
under `~/.codex/sessions`; Codex encrypts the manager's task in that file, so the run's
`prompt.md` says so instead of holding the task. `haring-session` reads only Claude Code
transcripts, so under a Codex manager it reports nothing. Run `./install.sh` again after
editing kinds/, because the subagent copies carry the rules and schema. The Claude Code
subagents stay in the repository, but only a Claude Code manager can start them.

To use OpenCode workers under this Codex manager, start Codex with `codex -p haring`.
The profile keeps the sandbox on; it only turns on network access, because OpenCode's
model is remote, and lets OpenCode write its own folders.
`workers/codex/agents-config install` writes the profile. Running Codex subagents needs
plain `codex`.
</details>

## Branches

Each branch is for one manager. `codex` and `copilot` contain everything in `main`, plus
the changes for their own manager.

| Branch | Manager | Workers (default first) |
|---|---|---|
| `main` | Claude Code | OpenCode, or Claude Code subagents |
| `codex` | Codex CLI | Codex CLI subagents, or OpenCode |
| `copilot` | GitHub Copilot CLI | Copilot CLI subagents, or OpenCode |

To change branch, check it out and install again:
`git checkout codex && ./install.sh`. If you check out a branch and do not install
again, `/haring` stops and shows the command to run.

## Why Haring

1. Built for long-horizon work (can work autonomously)
2. Not having to repeat instructions
3. Using one subscription for everything consumes limits quickly

Manager: Plans, architects, orchestrates, and reviews.<br/>
Worker: Implements.<br/>
QA: Finds anything missed.

## Prerequisites

* Codex CLI on your PATH as `codex`, signed in
* Optional: an [OpenCode](https://opencode.ai/console/go) subscription, only if you choose the OpenCode worker

## Install Haring

1. Clone Haring anywhere and check out this branch: `git checkout codex`.

2. Navigate inside and run the installer:
```
cd haring-harness && ./install.sh
```
> It links the skills into `~/.claude/skills` and `~/.agents/skills`, and install keeps a record that uninstall reads<br/>
> Haring scripts into `~/.local/bin`<br/>
> OpenCode agents into `~/.config/opencode/agents`<br/>
> `workers/codex/agents-config` writes `~/.codex/agents/haring-<kind>.toml` copies with the rules and schema inlined; run `./install.sh` again after editing kinds/.

That's it.

## Use Haring

Just mention `/haring` in your prompt

    /haring The app is crashing. Fix it.

## What Haring writes into your project

    .haring/runs/{stamp}-{kind}-{id}/
      prompt.md      // what the worker was asked to do
      report.json    // what the worker returned
      events.jsonl   // the run's events, from the worker's own stream
      stats.txt      // model, tokens, cache reads, turns, seconds
      meta           // what the run was, so it can be continued
      PROGRESS.md    // the worker's progress
      stderr.txt     // only when something went wrong

    .haring/FACTS.md // short list of learned facts about the project

The first time haring writes a run into a repository it adds `.haring/` to that repository's `.gitignore`.<br/>
Nothing in there needs maintaining. It is a record, not a document.

To see every run in a project as one page, run:

```
haring-stats-page
```

It writes `stats.html` in the project's `.haring` folder and prints the path. Open that
file in a browser; the page needs no server and no network. `--out <file>` writes it
somewhere else, and naming a project writes the page for that project.

When the manager is a Claude Code session and starts a subagent while `haring-pulse` is
running, the pulse records the subagent as a run under `.haring/runs/`. When the
subagent ends, the pulse copies its transcript into the run folder and writes
`report.json` and `stats.txt` from it.

When the manager is a Codex CLI session and starts a subagent with `spawn_agent` while
`haring-pulse` is running, the pulse records it as a run the same way, from its rollout
file under `~/.codex/sessions`, and writes `report.json` and `stats.txt` when it ends.
Codex encrypts the manager's task in that file, so the run's `prompt.md` says so instead
of holding the task.

## Choose a different worker

<details>
<summary>Read how to choose a driver or a model (optional)</summary>

- `haring-agent-driver` prints each kind's driver. `--kind <kind> --driver <driver>`
  sets one; `--driver <driver>` sets both. `--project` writes the choice for the
  current project only.
- The default driver for every kind is `codex`, a Codex CLI subagent the manager starts
  with `spawn_agent`. `opencode` chooses the OpenCode worker, started with
  `haring-agent`; `claude` chooses the Claude Code subagent driver, which only a
  Claude Code manager can start.
- `haring-model` prints each kind's driver and model and where the model comes from.
  `--worker <name> --kind <kind> --model <model>` writes a saved model; `--clear` in
  place of `--model` removes it.

A worker runs one of two ways. One harness is both manager and workers: a Codex CLI
manager starts `codex` subagents by default, and a Claude Code manager starts its own
subagents. Or a manager runs another harness's command-line workers: a Codex CLI or
Claude Code manager runs OpenCode workers through `haring-agent`.

Each kind's driver is the folder under `workers/` that runs it: `codex`, `opencode` or
`claude`. It settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, then
the default: `codex` for every kind. Each kind's model is a line in the untracked
`<haring-root>/models`, written with
`haring-model --worker <name> --kind <kind> --model <model>` and removed with `--clear`
in place of `--model`, so changing it leaves the repo untouched; without a line, it is
the `model:` line of `workers/<driver>/agents/<kind>.md`. A codex agent with no saved
model takes the manager's model; `haring-model --worker codex --kind <kind> --model
<model>` saves one and reinstalls the agent. For the Claude driver, `haring-model`
reinstalls the agent as a generated copy carrying that model. The OpenCode driver runs
every kind on `opencode-go/deepseek-v4.1-flash`; the Claude driver runs the worker on
`claude-sonnet-5-5`, and qa on `claude-opus-5-5`.

A model for one run, or for the rest of the session, is passed at launch: `spawn_agent`'s
`model` for a codex subagent, the Agent tool's `model` parameter for the Claude driver,
and `--model` on `haring-agent` otherwise; it is not a settings change, and a session
request holds for every launch in that session.
A fresh run settles each kind's driver from
`<project>/.haring/drivers`, then `<haring-root>/drivers`, then the default: `codex` for
every kind. A continue keeps the driver recorded in the run's `meta`. A QA pass runs only
when you ask for one, and its kind settles like every other: a codex QA pass is the
subagent route, an OpenCode qa run uses `haring-agent qa`, and a Claude qa run needs a
Claude Code manager.
`workers/README.md` section 6 gives the full rule.

**Running OpenCode workers under a Codex manager.** Switch with
`haring-agent-driver --driver opencode`, or `--kind <kind>` for one kind. That route
runs `haring-agent` and `opencode` from the Codex manager's shell, so start the manager
with `codex -p haring`. The sandbox stays on: the profile only turns on network access,
because OpenCode's model is remote, and lets OpenCode write its own folders under your
home. `workers/codex/agents-config install` writes the profile to
`~/.codex/haring.config.toml`, or `$CODEX_HOME/haring.config.toml` when `CODEX_HOME` is
set; `agents-config remove` deletes it when it carries the profile's marker. Running
Codex subagents needs plain `codex`.

Another worker harness is added with the `haring-add-worker` skill and `workers/README.md`.
Another manager harness is added with the `haring-add-manager` skill.
</details>

## Uninstall Haring

<details>
<summary>Read how to uninstall Haring</summary>

To remove haring, run:

```
./uninstall.sh
```

It removes every link that points into this repository: the skill links, the Claude QA
agent, each worker's agent links and the `haring-*` scripts in `~/.local/bin`. It leaves
plain files and links to other places alone, and lists plain `haring*` files to delete by
hand. It does not touch a project's `.haring` folder or `.gitignore`.

To remove only one worker's agent links, run:

```
./uninstall.sh --worker <name>
```

It removes that worker's agent links and leaves every other link in place.
</details>

<br/>
<p align="center">
    <img src="Haring_d.png" width="200" style="display:flex;justify-self:center;"/>
</p>
<br/>

## Development and contributing

### Structure

| Folder | File | What it does |
|---|---|---|
| `installed-links` | | the record of links `install.sh` made, which `uninstall.sh` reads |
| `uninstall.sh` | | remove the links that `install.sh` made |
| `checks/` | `no-signals` | fail when haring signals or runs `ps` against another shell's process instead of reading the run folder's heartbeat and stop request |
| `bin/` | `haring-agent` | start a worker, or continue one |
| | `haring-agent-driver` | print each kind's driver; `--kind <kind> --driver <driver>` sets one, `--driver <driver>` sets all, and `--project` writes the project's choice |
| | `haring-model` | print each kind's driver and model; `--worker <name> --kind <kind> --model <model>` writes a model and `--clear` in place of `--model` removes it |
| | `haring-pulse` | each live worker's newest steps that fit one notification, the end line first, and how each run ended; older steps name `haring-transcript` and the run, and the pace is retunable |
| | `haring-kill` | stop a running worker on purpose |
| | `haring-say` | say a word to a running worker |
| | `haring-ask` | a worker's question to its manager, asked at once and answered at the worker's next turn |
| | `haring-report` | print a report, with the empty parts removed, the run's Read, Glob, Grep and Bash calls listed above it, and a warning when it made no such call |
| | `haring-transcript` | print what a run did, in the order it did it: every tool call, thought and line of speech, read from `events.jsonl` |
| | `haring-stats` | one line of numbers from a run |
| | `haring-stats-page` | write one self-contained HTML page of every run, openable from disk with no server |
| | `haring-session` | what this manager session has cost |
| | `haring-prompt` | build a worker's system prompt |
| | `haring-root` | print where haring is installed |
| `skills/haring/` | `SKILL.md` | everything the manager needs, in one file |
| `skills/haring-add-worker/` | `SKILL.md` | how to add another worker harness |
| `skills/haring-add-manager/` | `SKILL.md` | how to add another manager harness |
| `kinds/` | `rules.md` | the rules every worker gets |
| | `<kind>/rules.md` | one file per kind of task, added to `rules.md` |
| | `<kind>/schema.json` | the shape of that kind's report |
| `lib/` | `haring_events.py` | reads a run's stream for every reader |
| | `haring_report.py` | turns the stream into `report.json`, and checks the report against its schema |
| | `haring_run.py` | the numbers a run's report holds, shared by `haring-stats` and `haring-stats-page` |
| `workers/` | `README.md` | the contract a worker harness must meet, and how a run chooses its worker |
| `workers/claude/` | `events.py` | reads a Claude Code subagent's transcript and turns it into haring's entries and summary |
| | `agents-config` | install, remove and check the Claude Code agent links |
| | `agents/<kind>.md` | one Claude Code agent per kind; its `model:` line is the kind's default model |
| `workers/codex/` | `events.py` | reads a Codex CLI subagent's rollout file and turns it into haring's entries and summary |
| | `agents-config` | install, remove and check the generated Codex subagent copies, with the rules and schema inlined, and write or remove the `haring` Codex profile |
| | `agents/<kind>.md` | one Codex subagent per kind; its `model: auto` line is left out of the copy, so the subagent takes the manager's model unless `haring-model` saved one |
| `workers/opencode/` | `events.py` | reads OpenCode's event stream and turns it into haring's entries and summary |
| | `start` | run one worker turn and write the event stream |
| | `steer` | send a message into a live session |
| | `stop` | interrupt a live session |
| | `agents-config` | install, remove and check the OpenCode agent links |
| | `api.py` | one request to the OpenCode server, used by `steer` and `stop` |
| | `workers/opencode/agents/worker.md` | the OpenCode agent for worker runs |
| | `workers/opencode/agents/qa.md` | the read-only OpenCode agent for QA runs |

Everything is linked, not copied, so editing a file here takes effect at once, with two
exceptions. The `workers/codex/` agents are generated copies, so run `./install.sh` after
editing them or kinds/. An agent in `workers/opencode/agents/<kind>.md`: the OpenCode service does not notice that edit, so run
`opencode reload` (or `./install.sh`) after one, or its old rules stay in force. Editing a
rule or a schema applies to the next worker you start, except in the codex copies.
Editing `SKILL.md` needs a fresh manager session. Run `./install.sh` again only
when you add a script to `bin/` or move this directory.

<p align="center">
    <img src="Haring_fish.png" width="200" style="display:flex;justify-self:center;"/>
</p>

## License and responsibility

Haring is released under the [MIT License](LICENSE).

Haring is provided as is. It runs other tools (coding agents and their command-line
programs) under your own accounts. You are responsible for how you use it, and for
reading and complying with the terms of service of each tool and model provider you
connect to it.
