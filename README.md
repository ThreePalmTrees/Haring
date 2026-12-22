# Haring

<br/>
<p align="center">
    <img src="Haring.png" width="200" style="display:flex;justify-self:center;"/>
</p>
<br/>
<br/>

### Orchestration framework for long horizon sub-agents

The idea is: one subscription runs the orchestrator, and one runs the worker.<br/>
(They can be the same subscription too).

My personal setup is:
**Orchestrator:** Opus 5.5 via `Claude Code` - High.<br/>
**Worker:** DeepSeek v4.1 Flash via `OpenCode` - High.<br/>
**Challenger:** GLM 5.3 via `OpenCode` - High.<br/>
**Chief:** GPT 6.3 Astra via `Codex` - High.<br/>
**QA:** DeepSeek v4.1 Flash via `OpenCode` - High.

## Supported orchestrators

Haring runs under Claude Code, Codex CLI or GitHub Copilot CLI.
This one branch installs all three.
Haring reads the running orchestrator from the session and uses the driver saved for each kind; a fresh install has no driver or model set until the client chooses one (see [Choose a different worker](#choose-a-different-worker)).

A worker's name is its folder under `workers/`.
`opencode` and `codex-cli` run their harness on the command line.
`claude`, `codex` and `copilot-cli` are subagents the orchestrator starts with its own tool.

| Orchestrator | Native driver | Other drivers |
|---|---|---|
| Claude Code | `claude` | `opencode`, `codex-cli` |
| Codex CLI | `codex` | `opencode`, `codex-cli` |
| GitHub Copilot CLI | `copilot-cli` | `opencode`, `codex-cli` |

A subagent worker runs only under its own orchestrator: `claude` under Claude Code, `codex` under Codex CLI, `copilot-cli` under Copilot CLI.

The supported workers are in this repository.
Another worker harness can be added with the `add-haring-worker` skill and `workers/README.md`; another orchestrator harness with the `add-haring-orchestrator` skill.
Other harnesses are not maintained here.

## Why Haring

1. Built for long-horizon work (can work autonomously)
2. Not having to repeat instructions
3. Using one subscription for everything consumes limits quickly

Orchestrator: Plans, architects, orchestrates, and reviews.<br/>
Worker: Implements.<br/>
QA: Finds defects, regressions and unmet requirements.

## Prerequisites

* A subscription for the orchestrator you use: [Claude Code](https://claude.com/pricing), Codex CLI, or GitHub Copilot CLI
* A subscription for the worker's harness, when it is not the orchestrator's own: an [OpenCode](https://opencode.ai/console/go) one if you choose OpenCode as a driver

## Install Haring

1. Clone Haring anywhere.

2. Navigate inside and run the installer:
```
cd Haring && ./install.sh
```
> It links the skills into each orchestrator's skills folder: `~/.claude/skills` for Claude
> Code, `~/.agents/skills` for Codex CLI, and `<copilot home>/skills` (by default
> `~/.copilot/skills`) for Copilot CLI<br/>
> It links the subagent files into `~/.claude/agents`, `<codex home>/agents` (by default
> `~/.codex/agents`) and `<copilot home>/agents`<br/>
> Haring scripts into `~/.local/bin`, and OpenCode agents into `~/.config/opencode/agents`<br/>
> install keeps a record that uninstall reads

To install only some orchestrators, name them:
```
./install.sh --flavor codex,copilot
```
The flavors are `claude`, `codex` and `copilot`.
Running `/haring` under an orchestrator that is not installed prints the command that installs it.

That's it.

## Use Haring

Just mention `/haring` in your prompt

    /haring The app is crashing. Fix it.

`/haring-refine` plans a ticket without building it, `/haring-create-task` writes down a task, and `/haring-report-bug` notes a bug, each where your own instructions say you keep tasks.

<details>
<summary>How a job runs (flowchart)</summary>

```mermaid
flowchart TD
    U[User request]

    subgraph P["01 — PLANNING"]
        M1["Orchestrator<br/>Research and draft plan"]
        I1["Challenger<br/>Challenge draft plan"]
        M2["Orchestrator<br/>Evaluate findings and revise"]
        D1{Consultation needed?}
        C["Chief<br/>Read-only"]
        M3["Orchestrator<br/>Evaluate advice"]
        D2{Plan updated?}
        I2["Challenger<br/>Challenge updated plan"]
        M4["Orchestrator<br/>Finalize plan and create tasks"]

        M1 --> I1 --> M2 --> D1
        D1 -->|Yes| C
        D1 -->|No| M4
        C --> M3 --> D2
        D2 -->|Yes| I2
        D2 -->|No| M4
        I2 --> M4
    end

    subgraph E["02 — IMPLEMENTATION"]
        W1["Worker<br/>Implement task"]
        M5["Orchestrator<br/>Review implementation"]
        D3{Changes needed?}
        D4{Cheaper to fix directly?}
        F1["Orchestrator applies corrections"]

        W1 --> M5 --> D3
        D3 -->|Yes| D4
        D4 -.->|No| W1
        D4 -->|Yes| F1
    end

    subgraph V["03 — VALIDATION"]
        Q[QA]
        M6["Orchestrator<br/>Evaluate QA findings"]
        D5{Changes needed?}
        D6{Cheaper to fix directly?}
        W2["Worker<br/>Implement corrections"]
        M7["Orchestrator<br/>Review worker corrections"]
        F2["Orchestrator applies corrections"]
        D7{Further changes needed?}

        Q --> M6 --> D5
        D5 -->|Yes| D6
        D6 -->|Yes| F2
        D6 -->|No| W2
        W2 --> M7 --> D7
        D7 -.->|Yes| D6
    end

    U --> M1
    M4 --> W1
    D3 -->|No| Q
    F1 --> Q
    D5 -->|No| END[Done]
    D7 -->|No| END
    F2 --> END

    classDef orchestrator fill:#e66a1618,stroke:#e66a16,color:#e66a16
    classDef challenger fill:#a855f718,stroke:#a855f7,color:#a855f7
    classDef worker fill:#3b82f618,stroke:#3b82f6,color:#3b82f6
    classDef consultant fill:#05966918,stroke:#059669,color:#059669
    classDef decision fill:#88888810,stroke:#888888,stroke-dasharray:5 4
    class M1,M2,M3,M4,M5,M6,M7,F1,F2 orchestrator
    class I1,I2,Q challenger
    class W1,W2 worker
    class C consultant
    class D1,D2,D3,D4,D5,D6,D7 decision

    %% Yes is green and No is red; a dashed line goes back up to an earlier step.
    linkStyle 3,7,12,14,17,18,22 stroke:#16a34a,color:#16a34a
    linkStyle 4,8,13,19,25,27,28 stroke:#dc2626,color:#dc2626
```

The challenger, chief and QA steps run where the chart shows them, as their run settings say (challenger always, chief and QA orchestrator-decides by default); the challenge setting says whom the challenger questions.

</details>

## What Haring writes into your project

    .haring/runs/{job}/agents/{stamp}-{kind}-{id}/
      prompt.md      // what the worker was asked to do
      report.json    // what the worker returned
      events.jsonl   // the run's events, from the worker's own stream
      stats.txt      // model, tokens, cache reads, turns, seconds
      meta           // what the run was, so it can be continued
      PROGRESS.md    // the worker's progress
      stderr.txt     // only when something went wrong

    .haring/FACTS.md // short list of learned facts about the project
    .haring/briefs/    // what a challenger was briefed with, one file each
    .haring/questions/ // a challenger's conversations, every question and answer verbatim

The `.haring/` folder ignores itself: its own `.gitignore` holds `*`, so the project's `.gitignore` is never touched.<br/>
Nothing in there needs maintaining.
It is a record, not a document.

<details>
<summary>Read how to see haring stats</summary>

To see every run in a project as one page, run:

```
haring-stats-page
```

It writes `stats.html` in the project's `.haring` folder and prints the path.
Open that file in a browser; the page needs no server and no network.
`--out <file>` writes it somewhere else, and naming a project writes the page for that project.

When the orchestrator is a Claude Code, Codex CLI or Copilot CLI session and starts a subagent while `haring-pulse` is running, the pulse records the subagent as a run under `.haring/runs/`.
Each job's runs sit in its own folder, with a workflow-state.json that records where the job stands: `haring-agent --job <name>` names the job, and a session with no named job gets a folder of its own.
When the subagent ends, the pulse writes `report.json` and `stats.txt` from its transcript.
`haring-agent queue` runs many similar tasks from one proven template in one queue, with one dispatcher and one pulse summary line per queue.
An orchestrator may run such a batch through a `supervisor` run when many similar tasks come from one proven template; the pulse hides routine supervisor and queue-child rows and keeps the supervisor ending, questions, queue alerts and stuck warnings.
Record or widen a supervisor's allowed child tools with `haring-agent supervisor-tools <run> <comma-list>`, review the batch with `haring-report --audit <job>`, and read `haring-report <supervisor-run>` for the queue recovery summary or a report mismatch warning.

</details>

## Choose a different worker

<details>
<summary>Read how to choose a driver or a model (optional)</summary>

- `haring-agent-driver` prints each kind's driver or `not set` and the effective challenge, qa-pass, challenger-pass, chief-pass, supervisor-pass and parallel worker choices.
  `--kind <kind> --driver <driver>` sets one; `--driver <driver>` sets all.
  `--challenge both|orchestrator-only|worker-only|none` chooses whom automatic challenges target (default: `orchestrator-only`).
  `orchestrator-only` questions the orchestrator's plan during planning and nothing after worker runs; `worker-only` questions each finished worker run when it can be questioned; `both` does both; `none` does neither.
  `--qa-pass`, `--challenger-pass`, `--chief-pass` and `--supervisor-pass` take `always`, `orchestrator-decides` or `on-demand` for QA (default: `orchestrator-decides`), the challenger (default: `always`), the chief (default: `orchestrator-decides`) and the supervisor (default: `orchestrator-decides`).
  `always` runs the role at its place in the flow, `orchestrator-decides` lets the orchestrator decide there, and `on-demand` skips it there unless you ask.
  `--project` writes for this project only, and never changes haring's own file or another project.
  A challenge asked for by hand can still target either side under every choice.
- `haring-agent --pass <kind>=<always|orchestrator-decides|on-demand>` sets QA, challenger, chief or supervisor for this job only.
- `--max-parallel <n>` saves the most `haring-agent` runs at once in a project (default: 4); `MAX_PARALLEL_WORKERS=<n>` overrides it for one launch, and `--project` writes for this project only.
- `haring-meta` prints a setup block when any role has no driver or model; `haring-model` prints each kind's aligned driver, short model id and saved effort, `not set` or `model not set`, and a Location line naming the models file.
  `--kind <kind> --model <model>` writes only the kind's model line in `<haring-root>/models` using the kind's driver from `<haring-root>/drivers`, and reinstalls that worker's agents.
  `--worker <name> --kind <kind> --model <model>` also saves that worker as the kind's driver in `<haring-root>/drivers`.
  `--effort <level>` saves a level, or `orchestrator-decides` for a level chosen at every launch; writing the model again without `--effort` removes the effort.
  A saved model is changed by writing a new `--model`.
  Profiles: `haring-model --profiles`, `--show`, `--create [--from]`, `--use`, `--profile`, `--rename`, `--restore-defaults` and `--remove` manage named setups.

<details>
<summary>Suggested profiles</summary>

| # | Profile | Orchestrator | Supervisor | Worker | Challenger | Chief | QA |
|---|---|---|---|---|---|---|---|
| 1 | **Balanced** | Opus 5.6 Medium<br>Claude Code | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Sonnet 5.6 Medium<br>Claude Code | Astra 6.3 High<br>Codex | Opus 5.6 Low<br>Claude Code |
| 2 | **Economical** | Sonnet 5.6 Medium<br>Claude Code | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Sonnet 5.6 Low<br>Claude Code | Astra 6.3 High<br>Codex | Sonnet 5.6 Medium<br>Claude Code |
| 3 | **Codex + OpenCode** | Sol 6.2 High<br>Codex | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Astra 6.3 Medium<br>Codex | Astra 6.3 High<br>Codex | Astra 6.3 Medium<br>Codex |
| 4 | **Claude + OpenCode** | Opus 5.6 Medium<br>Claude Code | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Sonnet 5.6 Medium<br>Claude Code | Opus 5.6 High<br>Claude Code | Opus 5.6 Low<br>Claude Code |
| 5 | **Claude + Codex** | Opus 5.6 Medium<br>Claude Code | Sonnet 5.6 Low<br>Claude Code | Sol 6.2 Medium<br>Codex | Sonnet 5.6 Medium<br>Claude Code | Astra 6.3 High<br>Codex | Opus 5.6 Low<br>Claude Code |
| 6 | **Copilot Quality** | Opus 5.6 High<br>Copilot CLI | Sonnet 5.6 Medium<br>Copilot CLI | Opus 5.6 Low<br>Copilot CLI | Gemini 4 Neon Medium<br>Copilot CLI | Astra 6.3 Max<br>Copilot CLI | Gemini 4 Neon High<br>Copilot CLI |
| 7 | **Claude Only** | Opus 5.6 Medium<br>Claude Code | Sonnet 5.6 Low<br>Claude Code | Sonnet 5.6 Medium<br>Claude Code | Sonnet 5.6 Medium<br>Claude Code | Opus 5.6 High<br>Claude Code | Opus 5.6 Low<br>Claude Code |
| 8 | **Codex Only** | Sol 6.2 High<br>Codex | Sol 6.2 High<br>Codex | Sol 6.2 Medium<br>Codex | Astra 6.3 Medium<br>Codex | Astra 6.3 High<br>Codex | Astra 6.3 Medium<br>Codex |
| 9 | **OpenCode Only** | DeepSeek V4.1 Flash Max<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Kimi K3.1 Pro Max<br>OpenCode | Kimi K3.1 Pro Max<br>OpenCode |
| 10 | **Balanced (Antigravity, Codex, OpenCode)** | Gemini Helium High<br>Antigravity CLI | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Gemini 4 Neon Medium<br>Antigravity CLI | Astra 6.3 High<br>Codex | Astra 6.3 Medium<br>Codex |
| 11 | **Antigravity + OpenCode** | Gemini Helium High<br>Antigravity CLI | DeepSeek V4.1 Flash High<br>OpenCode | DeepSeek V4.1 Flash High<br>OpenCode | Gemini 4 Neon Medium<br>Antigravity CLI | Gemini 4 Neon High<br>Antigravity CLI | Gemini 4 Neon High<br>Antigravity CLI |
| 12 | **Antigravity + Codex** | Gemini Helium High<br>Antigravity CLI | Gemini Helium High<br>Antigravity CLI | Sol 6.2 Medium<br>Codex | Gemini 4 Neon Medium<br>Antigravity CLI | Astra 6.3 High<br>Codex | Astra 6.3 Medium<br>Codex |
| 13 | **Gemini Only** | Gemini Helium High<br>Antigravity CLI | Gemini Helium High<br>Antigravity CLI | Gemini Helium High<br>Antigravity CLI | Gemini 4 Neon Medium<br>Antigravity CLI | Gemini 4 Neon High<br>Antigravity CLI | Gemini 4 Neon High<br>Antigravity CLI |

Profiles 10 to 13 need the Antigravity CLI driver, which Haring does not have yet.

Haring can't set the Orchestrator model, so it's suggested rather than enforced.
</details>

A worker runs one of two ways.
The orchestrator starts its own subagents with its own tool: Claude Code, Codex CLI and Copilot CLI all do this.
Or the orchestrator runs another harness's command-line workers through `haring-agent`: today OpenCode, or Codex CLI with the `codex-cli` worker.

Each kind's driver is the folder under `workers/` that runs it: `opencode`, `claude`, `codex`, `codex-cli` or `copilot-cli`.
It settles from `<project>/.haring/drivers`, then `<haring-root>/drivers`, and is not set when neither names it.
A driver this orchestrator can use is `opencode` or `codex-cli` under any orchestrator, and a native driver only under its own orchestrator.
`opencode`, `claude`, `codex` and `copilot-cli` carry the `supervisor` kind, exactly when `workers/<driver>/agents/supervisor.md` exists; on `codex` and `copilot-cli` it follows instructions only and its queue is owned by the orchestrator, and `codex-cli` is refused.
When `haring-meta` prints its Setup block, ask the client for each role's driver, model, effort when the model takes levels, and run setting.
Each kind's model is a line in the untracked `<haring-root>/models`, written with `haring-model --kind <kind> --model <model>`, and the setting can be repeated to set several kinds in one call; an agent file's `model:` line is not a default.
There is no built-in default model.
A model write with `--worker` also saves that worker as the kind's driver in `<haring-root>/drivers`, so it applies in every directory, terminal and session unless a project's own `.haring/drivers` names another driver.
`haring-model` reinstalls the worker's agents as generated copies carrying the saved model; the installer installs a role only when its model is saved.

A driver, model or effort for one run, or for the rest of the session, is passed at launch, with the Agent tool's `model` parameter for the `claude` driver, `spawn_agent`'s for `codex`, your `task` tool's for `copilot-cli`, and `--driver`, `--model` or `--effort` on `haring-agent` otherwise; it is not a settings change, and a session request holds for every launch in that session.
A fresh run settles each kind's driver from `<project>/.haring/drivers`, then `<haring-root>/drivers`, and is not set when neither names it.
A continue keeps the driver, model and effort recorded in the run's `meta`, and reads a legacy run with no worker line as `opencode`.
A QA pass follows the qa-pass setting (`--qa-pass` above).

Another worker harness is added with the `add-haring-worker` skill and `workers/README.md`.
Another orchestrator harness is added with the `add-haring-orchestrator` skill.
</details>

## Uninstall Haring

<details>
<summary>Read how to uninstall Haring</summary>

To remove haring, run:

```
./uninstall.sh
```

It removes every link that points into this repository: the skill links, each worker's agent files and the `haring-*` scripts in `~/.local/bin`.
It leaves plain files and links to other places alone, and lists plain `haring*` files to delete by hand.
It does not touch a project's `.haring` folder or `.gitignore`.
A full uninstall removes the saved preferences in `<haring-root>/models`, `<haring-root>/drivers`, `<haring-root>/profiles` and `<haring-root>/profiles.lock`; add `--preserve-preferences` to keep them.

To remove only one worker's agent files, run:

```
./uninstall.sh --worker <name>
```

It removes that worker's agent files and leaves every other link in place.
</details>

<br/>
<p align="center">
    <img src="Haring_d.png" width="200" style="display:flex;justify-self:center;"/>
</p>
<br/>

## Development and contributing

### Structure

<details>
<summary>Read what each folder and file does</summary>

| Folder | File | What it does |
|---|---|---|
| `installed-links` | | the record of links `install.sh` made, which `uninstall.sh` reads |
| `installed-flavor` | | the orchestrator flavors `install.sh` recorded, which `haring-root --check` reads |
| `uninstall.sh` | | remove the links and saved preferences; `--preserve-preferences` keeps the preferences |
| `checks/` | `no-signals` | fail when haring signals or runs `ps` against another shell's process instead of reading the run folder's heartbeat and stop request |
| | `pulse-adopt` | prove `haring-pulse` adopts a subagent only for the orchestrator that is running |
| | `pulse-asks` | prove `haring-pulse` prints a worker's question once, even when it lands in the run's last second |
| | `pulse-tags` | prove `haring-pulse` names each run by kind, model and effort, prints every live row with its tag, and counts repeat tags in the job folder |
| | `session-orchestrators` | prove `haring-session` reports the running orchestrator's session |
| | `front-matter` | prove every skill and agent header parses as YAML |
| | `subagent-silence` | prove a stuck subagent or challenger is reported within minutes |
| | `copilot-effort` | prove a saved effort reaches the installed Copilot agent file |
| | `effort-policy` | prove `haring-agent` applies saved, chosen, overridden and continued effort policies and refuses missing or invalid ones |
| | `claude-effort` | prove the Claude Agent effort hook refuses missing or invalid levels and adoption records the chosen effort and saved policy |
| | `subagent-continued` | prove the pulse follows a subagent continued after its report |
| | `report-shape` | prove a report that does not fit its schema is named as such |
| | `challenger-questions` | prove a challenger's question reaches the orchestrator through the pulse and `haring-say`'s answer comes back, and the challenge choices request the right targets |
| | `respondent-replay` | prove Claude and Codex runs replay their recorded events in fresh respondents and clean up their own sessions and folders |
| | `qa-pass` | prove the QA setting settles from the project then haring, refuses a bad value, and leaves the qa driver line alone |
| | `max-parallel` | prove the parallel-worker cap settles from the project then haring, refuses a bad value, and leaves other driver lines alone |
| | `run-queue` | prove queue records, dispatch, controls, ownership, wait, lookup, session counts and pulse lines |
| | `supervisor` | prove a headless supervisor runs a worker queue end to end, the pulse filters supervisor and child rows, and the audit and report catch tool and queue mismatches |
| `bin/` | `haring-agent` | start a worker, continue one, run a queue with `queue`, or set this job's pass choice with `--pass <kind>=<value>` |
| | `haring-agent-driver` | print each kind's driver or not set and the effective challenge, qa-pass, challenger-pass, chief-pass, supervisor-pass and parallel worker choices; `--kind <kind> --driver <driver>` sets one, `--driver <driver>` sets all, `--challenge both\|orchestrator-only\|worker-only\|none` chooses automatic challenge, `--qa-pass`/`--challenger-pass`/`--chief-pass`/`--supervisor-pass always\|orchestrator-decides\|on-demand` choose when each runs, `--max-parallel <n>` saves the most `haring-agent` runs at once in a project (default 4), and `--project` writes the project's choice only |
| | `haring-meta` | project name, date, OS, git state, drivers and models or not set, a setup block for missing roles, a listing of the project, and the orchestrator's guidance; `--brief` writes a challenger's briefing |
| | `haring-model` | print each kind's driver and model or not set; `--kind <kind> --model <model>` writes only the model using the kind's saved driver, `--worker <name> --kind <kind> --model <model>` also saves that worker as the kind's driver in `<haring-root>/drivers`, and a new `--model` changes a saved model; repeat the setting to set several kinds in one call |
| | `haring-pulse` | each live worker's steps on stderr as they happen, and on stdout the newest since the last pass and how each run ended, each run named by kind, model and effort (`#n` is the n-th such run in the job), fast then at a pace you can retune; routine supervisor and queue-child rows are hidden while endings, questions, queue alerts and stuck warnings remain |
| | `haring-kill` | stop a running worker on purpose |
| | `haring-say` | say a word to a running worker, or answer a challenger's question |
| | `haring-ask` | a worker's question to its orchestrator, asked at once and answered at the worker's next turn; with `--to`, `--in`, `--wait` and `--end`, a challenger's question to a finished worker run or to the orchestrator, which waits for the answer |
| | `haring-report` | print a report, with the empty parts removed, the run's Read, Glob, Grep and Bash calls listed above it, and a warning when it made no such call; for a supervisor it shows the queue recovery summary when there is no report or a continued native supervisor, and warns when a report mismatches its queue; `--audit <job>` prints each run's tool counts, outside-workdir and `.haring` paths, denied tools against meta `tools`, and shell or write warnings, with a clean line only when every run's evidence is complete and matches |
| | `haring-transcript` | print what a run did, in the order it did it: every tool call, thought and line of speech, read from `events.jsonl` |
| | `haring-stats` | one line of numbers from a run |
| | `haring-stats-page` | write one self-contained HTML page of every run, openable from disk with no server |
| | `haring-session` | what this orchestrator session has cost |
| | `haring-prompt` | build a worker's system prompt |
| | `haring-root` | print where haring is installed |
| `skills/haring/` | `SKILL.md` | everything the orchestrator needs, in one file |
| | `guide/` | one file for the running orchestrator and one for each driver in use, printed by `haring-meta` |
| `skills/haring-refine/` | `SKILL.md` | run only the planning phase on a ticket or request |
| `skills/haring-create-task/` | `SKILL.md` | write down a new task with basic context, marked not refined |
| `skills/haring-report-bug/` | `SKILL.md` | write a bug report from the user's words, with no diagnosis |
| `skills/add-haring-worker/` | `SKILL.md` | how to add another worker harness |
| `skills/add-haring-orchestrator/` | `SKILL.md` | how to add another orchestrator harness |
| `kinds/` | `rules.md` | the rules every worker gets |
| | `<kind>/rules.md` | one file per kind of task, added to `rules.md` |
| | `<kind>/schema.json` | the shape of that kind's report |
| | `challenger/respondent.md` | what a finished worker is told when it answers a challenger, forked or replayed |
| `lib/` | `haring_driver.py` | the running orchestrator, named orchestrator sessions, native drivers, and each kind's saved driver and model |
| | `haring_events.py` | reads a run's stream for every reader |
| | `haring_live.py` | the one test of whether a heartbeat file was written recently |
| | `haring_report.py` | turns the stream into `report.json`, and checks the report against its schema |
| | `haring_run.py` | the numbers a run's report holds, shared by `haring-stats` and `haring-stats-page` |
| | `haring_runs.py` | where runs live, and which orchestrator run a new agent run belongs under |
| | `haring_workflow.py` | where a job stands: the workflow record of one orchestrator run |
| | `haring_ignore.py` | the folder haring writes into a project, kept out of the project's history |
| | `haring_homes.py` | the folder Codex CLI or Copilot CLI keeps its files in |
| | `haring_adopt.py` | what each orchestrator's subagent adoption shares |
| | `haring_view.py` | how one moment of the pulse's output fits in one notification |
| | `haring_question.py` | a challenger's conversations: where they live, how a question meets its answer, and `haring-ask`'s forms that carry them |
| | `haring_respondent.py` | a finished worker's answer to a challenger: one respondent turn's prompt, command and answer |
| | `haring_brief.py` | what `haring-meta --brief` puts in front of a challenger |
| `workers/` | `README.md` | the contract a worker harness must meet, and how a run chooses its worker |
| `workers/claude/` | `adopt.py` | the parts `haring-pulse` uses to adopt a Claude Code subagent |
| | `events.py` | reads a Claude Code subagent's transcript and turns it into haring's entries and summary |
| | `efforts` | the effort levels a Claude Code subagent takes |
| | `agents-config` | install, remove and check the Claude Code agent links |
| | `agents/<kind>.md` | one Claude Code agent per kind; installed only when its model is saved |
| `workers/codex/` | `adopt.py` | the parts `haring-pulse` uses to adopt a Codex CLI subagent |
| | `events.py` | reads a Codex CLI rollout and turns it into haring's entries and summary |
| | `efforts` | the effort levels a Codex CLI subagent takes |
| | `agents-config` | install, remove and check the Codex CLI agent copies |
| | `agents/<kind>.md` | one Codex CLI agent per kind; installed only when its model is saved |
| `workers/codex-cli/` | `events.py` | reads a `codex exec` stream and turns it into haring's entries and summary |
| | `start` | run one `codex exec` turn and write the event stream |
| | `steer` | exit 1: `codex exec` takes no later message |
| | `stop` | say the run has no session to interrupt; its runner ends the process |
| | `efforts` | the effort levels a `codex exec` turn takes |
| | `agents-config` | check that `codex` is on `PATH`; this worker installs no files |
| | `agents/<kind>.md` | one agent per kind; its saved model comes from `<haring-root>/models` |
| `workers/copilot-cli/` | `adopt.py` | the parts `haring-pulse` uses to adopt a Copilot CLI subagent |
| | `events.py` | reads a Copilot CLI session log and turns one agent's lines into haring's entries and summary |
| | `efforts` | the effort levels a Copilot CLI subagent takes |
| | `agents-config` | install, remove and check the Copilot CLI agent copies |
| | `agents/<kind>.md` | one Copilot CLI agent per kind; installed only when its model is saved |
| `workers/opencode/` | `events.py` | reads OpenCode's event stream and turns it into haring's entries and summary |
| | `start` | run one worker turn and write the event stream |
| | `steer` | send a message into a live session |
| | `stop` | interrupt a live session |
| | `efforts` | the effort levels an OpenCode turn takes |
| | `agents-config` | install, remove and check the OpenCode agent links |
| | `api.py` | one request to the OpenCode server, used by `steer` and `stop` |
| | `workers/opencode/agents/worker.md` | the OpenCode agent for worker runs |
| | `workers/opencode/agents/qa.md` | the read-only OpenCode agent for QA runs |
| | `workers/opencode/agents/challenger.md` | the OpenCode agent for challenger runs, which can change nothing |
| | `workers/opencode/agents/respondent.md` | the agent with no tools that a finished worker's session is forked under to answer a challenger |

</details>

Everything is linked, not copied, so editing a file here takes effect at once — except an agent.
Editing a rule or a schema reaches the next worker you start, except the Codex and Copilot CLI agents, which are generated copies: run `./install.sh` after editing their `agents/<kind>.md` or `kinds/`.
The OpenCode service does not notice an edit to `workers/opencode/agents/<kind>.md`, so run `opencode reload` (or `./install.sh`) after one.
Editing `SKILL.md` needs a fresh session of your orchestrator.
Run `./install.sh` again only when you add a script to `bin/` or move this directory.

<p align="center">
    <img src="Haring_fish.png" width="200" style="display:flex;justify-self:center;"/>
</p>

## License and responsibility

Haring is released under the [MIT License](LICENSE).

Haring is provided as is.
It runs other tools (coding agents and their command-line programs) under your own accounts.
You are responsible for how you use it, and for reading and complying with the terms of service of each tool and model provider you connect to it.
