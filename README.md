# Haring

### Orchestration framework for long-horizon sub-agents

<br/>
<p align="center">
    <img src="Haring.png" width="200" style="display:flex;justify-self:center;"/>
</p>
<br/>
<br/>

Haring is a system of agents with distributed responsibilities. Together they give better and cheaper results than one agent on its own.

My setup is the **Balanced** profile:

| Role | Model | Runs in |
|---|---|---|
| Orchestrator | Opus 5.6 Low | <img src="logos/claude.svg" width="14" alt="Claude">&nbsp;Claude&nbsp;Code |
| Supervisor | Sonnet 5.6 Medium | <img src="logos/claude.svg" width="14" alt="Claude">&nbsp;Claude&nbsp;Code |
| Worker | DeepSeek V4.1 Flash High | <img src="logos/opencode.svg" width="14" alt="OpenCode">&nbsp;OpenCode |
| Challenger | Sonnet 5.6 Medium | <img src="logos/claude.svg" width="14" alt="Claude">&nbsp;Claude&nbsp;Code |
| Chief | Astra 6.3 High | <img src="logos/openai.svg" width="14" alt="OpenAI">&nbsp;Codex |
| QA | Opus 5.6 Low | <img src="logos/claude.svg" width="14" alt="Claude">&nbsp;Claude&nbsp;Code |

## Why Haring

- Works through long jobs on its own
- Spreads the work over several subscriptions, so no single limit runs out quickly
- Uses a suitable model for each role
- Behaves as a process with validations rather than a quick task

## How it works

Every job goes through planning, implementation and validation.

| Role | What it does |
|---|---|
| Orchestrator | Plans, delegates and reviews |
| Challenger | Questions the plan or the implementation |
| Chief | Gives a second opinion on big decisions |
| Worker | Does the work |
| Supervisor | Manages workers for the orchestrator |
| QA | Finds regressions and missed requirements |

```mermaid
---
config:
  layout: dagre
  look: classic
  flowchart:
    wrappingWidth: 400
---
flowchart TD
    U([You]) <--> O["Orchestrator<br/>Plans, delegates and reviews"]:::orchestrator
    O <-.->|optional| H["Challenger<br/>Questions the plan or the implementation"]:::challenger
    O <-.->|optional| C["Chief<br/>Gives a second opinion"]:::chief
    O <-.->|optional| Q["QA<br/>Finds regressions"]:::qa
    O <--> W["Workers<br/>Do the work"]:::worker
    O <-.->|optional| S["Supervisor<br/>Manages workers"]:::supervisor
    S <-.-> W
    H <-.->|optional| W
    classDef orchestrator fill:#e66a1618,stroke:#e66a16,color:#e66a16
    classDef challenger fill:#a855f718,stroke:#a855f7,color:#a855f7
    classDef worker fill:#3b82f618,stroke:#3b82f6,color:#3b82f6
    classDef supervisor fill:#0891b218,stroke:#0891b2,color:#0891b2
    classDef chief fill:#05966918,stroke:#059669,color:#059669
    classDef qa fill:#db277718,stroke:#db2777,color:#db2777
    classDef optional stroke-dasharray:5 4
    class H,C,Q,S optional
```

Dashed means optional.

### Choose when each role runs

You can choose when the challenger, chief, supervisor and QA run. The available options are `always`, `orchestrator-decides` and `on-demand`.

The defaults are:

- Challenger: `always`
- Chief: `orchestrator-decides`
- Supervisor: `orchestrator-decides`
- QA: `orchestrator-decides`

You can also choose who the challenger questions: `orchestrator-only`, `worker-only` or `both`. The default is `orchestrator-only`.

<br/>
<p align="center">
    <img src="Haring_d.png" width="200" style="display:flex;justify-self:center;"/>
</p>
<br/>

## Install Haring

Haring works with Claude Code, Codex CLI, GitHub Copilot CLI and Antigravity CLI. Workers can also run on OpenCode.

1. Clone this repository.
2. Run the installer from inside it:

```
./install.sh
```

Your first `/haring` asks which models to use.

## Use Haring

```
/haring The app is crashing. Fix it.
```

You can use `/haring-create-task` or `/haring-report-bug` to create a ticket (regular task or a bug report). And `/haring-refine` to refine any task or bug.

## Choose your models

Just tell the orchestrator:

- `Switch to profile Balanced`
- `Set haring qa model to Opus 5.6 on low`
- `Run chief only when I ask`
- `Make workers quiet`

### Suggested profiles

Haring can't set the orchestrator's model, so choose that yourself.

<img src="suggested-profiles.svg" width="100%" alt="Suggested profiles, with the model and tool for each role">

You can create a new profile by asking your agent, for example: `Create profile MyProfile from Balanced`.

## What Haring writes into your project

```
.haring/
  FACTS.md
  briefs/
  questions/
  runs/
```

To see stats about your Haring usage, run `haring-stats-page`.

## Uninstall Haring

```
./uninstall.sh
```

To keep your custom profiles:

```
./uninstall.sh --preserve-preferences
```

To remove only one tool's agents:

```
./uninstall.sh --driver opencode
```

<p align="center">
    <img src="Haring_fish.png" width="200" style="display:flex;justify-self:center;"/>
</p>

## License and responsibility

Haring is released under the [MIT License](LICENSE).

Haring is provided as is.
It runs other tools (coding agents and their command-line programs) under your own accounts.
You are responsible for how you use it, and for reading and complying with the terms of service of each tool and model provider you connect to it.

Want to contribute? See [CONTRIBUTING.md](CONTRIBUTING.md).
