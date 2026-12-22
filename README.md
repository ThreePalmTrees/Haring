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
| Orchestrator | Opus 5.6 Medium | <img src="logos/claude.svg" width="14" alt="Claude">&nbsp;Claude&nbsp;Code |
| Supervisor | DeepSeek V4.1 Flash High | <img src="logos/opencode.svg" width="14" alt="OpenCode">&nbsp;OpenCode |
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

Haring works with Claude Code, Codex CLI and GitHub Copilot CLI. Workers can also run on OpenCode.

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

### Suggested profiles

Haring can't set the orchestrator's model, so choose that yourself.

```mermaid
---
config:
  look: classic
---
block-beta
    columns 7
    h0["Profile"] h1["Orchestrator"] h2["Supervisor"] h3["Worker"] h4["Challenger"] h5["Chief"] h6["QA"]
    p0["Balanced"] c00["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Medium"] c01["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c02["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c03["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c04["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c05["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Low"]
    p1["Economical"] c10["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c11["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c12["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c13["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Low"] c14["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c15["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"]
    p2["Codex + OpenCode"] c20["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Sol 6.2 High"] c21["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c22["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c23["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 Medium"] c24["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c25["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 Medium"]
    p3["Claude + OpenCode"] c30["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Medium"] c31["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c32["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c33["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c34["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 High"] c35["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Low"]
    p4["Claude + Codex"] c40["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Medium"] c41["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Low"] c42["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Sol 6.2 Medium"] c43["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c44["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c45["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Low"]
    p5["Copilot Quality"] c50["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/copilot.svg' width='14' height='14'/> Opus 5.6 High"] c51["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/copilot.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c52["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/copilot.svg' width='14' height='14'/> Opus 5.6 Low"] c53["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/copilot.svg' width='14' height='14'/> Gemini 4 Neon Medium"] c54["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/copilot.svg' width='14' height='14'/> Astra 6.3 Max"] c55["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/copilot.svg' width='14' height='14'/> Gemini 4 Neon High"]
    p6["Claude Only"] c60["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Medium"] c61["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Low"] c62["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c63["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Sonnet 5.6 Medium"] c64["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 High"] c65["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/claude.svg' width='14' height='14'/> Opus 5.6 Low"]
    p7["Codex Only"] c70["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Sol 6.2 High"] c71["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Sol 6.2 High"] c72["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Sol 6.2 Medium"] c73["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 Medium"] c74["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c75["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 Medium"]
    p8["OpenCode Only"] c80["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash Max"] c81["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c82["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c83["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c84["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> Kimi K3.1 Pro Max"] c85["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> Kimi K3.1 Pro Max"]
    p9["Balanced<br/>(Antigravity, Codex, OpenCode)"] c90["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c91["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c92["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c93["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon Medium"] c94["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c95["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 Medium"]
    p10["Antigravity + OpenCode"] c100["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c101["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c102["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/opencode.svg' width='14' height='14'/> DeepSeek V4.1 Flash High"] c103["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon Medium"] c104["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon High"] c105["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon High"]
    p11["Antigravity + Codex"] c110["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c111["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c112["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Sol 6.2 Medium"] c113["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon Medium"] c114["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 High"] c115["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/openai.svg' width='14' height='14'/> Astra 6.3 Medium"]
    p12["Gemini Only"] c120["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c121["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c122["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini Helium High"] c123["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon Medium"] c124["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon High"] c125["<img src='https://raw.githubusercontent.com/ThreePalmTrees/Haring/main/logos/antigravity.svg' width='14' height='14'/> Gemini 4 Neon High"]
    classDef claude fill:#d9775722,stroke:#d97757,color:#d97757
    classDef openai fill:#10a37f22,stroke:#10a37f,color:#10a37f
    classDef opencode fill:#7d859022,stroke:#7d8590,color:#7d8590
    classDef copilot fill:#8957e522,stroke:#8957e5,color:#8957e5
    classDef antigravity fill:#3186ff22,stroke:#3186ff,color:#3186ff
    class c00,c03,c05,c10,c13,c15,c30,c33,c34,c35,c40,c41,c43,c45,c60,c61,c62,c63,c64,c65 claude
    class c01,c02,c11,c12,c21,c22,c31,c32,c80,c81,c82,c83,c84,c85,c91,c92,c101,c102 opencode
    class c04,c14,c20,c23,c24,c25,c42,c44,c70,c71,c72,c73,c74,c75,c94,c95,c112,c114,c115 openai
    class c50,c51,c52,c53,c54,c55 copilot
    class c90,c93,c100,c103,c104,c105,c110,c111,c113,c120,c121,c122,c123,c124,c125 antigravity
```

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
./uninstall.sh --worker opencode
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
