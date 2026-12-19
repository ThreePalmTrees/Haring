---
name: haring-refine
description: "Run only Haring's planning phase on a ticket or a request and start no worker. Use when the user types /haring-refine, or asks to plan, refine or prepare a ticket without building it. A request to build goes to the haring skill."
hooks:
  PreToolUse:
    - matcher: "Bash|Monitor"
      hooks:
        - type: command
          command: 'python3 "$(haring-root)/skills/haring/hooks/pulse-guard.py"'
  SessionStart:
    - matcher: "compact"
      hooks:
        - type: command
          command: 'python3 "$(haring-root)/skills/haring/hooks/compact-reminder.py"'
---

# Haring refine

## Start

Run `haring-root --check` first.
If it prints anything, show it verbatim and stop.
A message means Haring cannot identify the orchestrator or lacks its installation record.

Run `haring-meta` once and read all output.
Then read `$(haring-root)/skills/haring/SKILL.md` and act as its orchestrator.

## Planning only

Follow `Planning` and its linked sections in `skills/haring/SKILL.md` up to but excluding task writing.
Name the job with `haring-agent --job <ticket identifier>` or use a short name without a ticket.
Follow the `Chief:` setting: `always` consults, `orchestrator-decides` lets you decide, and `on-demand` skips consultation unless the user asks.
If the chief role is not set, say so from the Setup block and skip consultation.
Record steps with `haring-agent --step` through `planning.finalization` as the skill directs.
Leave `planning.taskCreation` pending and the phase at `planning`.

## Stop rule

Write no worker task and never start implementation, even with a ready plan.
Launch only the challenger and chief called for in planning.
Change project files only under `.haring/`, where the challenger plan goes.

## Where the result goes

Find the task board in project instructions, global user instructions and harness memories.
Use the specified tool and follow the board's comment rules.
If the tool fails, follow the user's failure instructions.
If the tool fails without such instructions, tell the user and keep the plan in chat.

With a ticket, post the refined plan as a comment.
If the board requires an estimate, set it from the plan as part of refinement.
Name the job folder under `.haring/runs/` in the comment so later jobs can use `haring-agent --job <folder name>`.
If the description contains `Not refined yet.`, replace only that marker with one line confirming refinement and pointing to the comment.

With a board but no ticket, offer to create one and wait for the user.
If the board is absent or unclear, or the user clearly wants no ticket, keep the plan in chat and explain why.

## End

End with one short summary telling the user what the plan settles, what remains open and where you wrote it.
