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

This mode runs only Haring's planning phase on a ticket or a request.

## Start

Run `haring-root --check` first, before anything else.
When it prints a message, show the user that message exactly as printed and stop: the installed Haring does not match this skill.

Run `haring-meta` once and read all of what it prints.
Then read `$(haring-root)/skills/haring/SKILL.md` and act as its manager.

## Planning only

Run the `Planning` phase of `skills/haring/SKILL.md`, and the sections it names, up to its last step, writing the task, which this mode never takes.
Follow the effective challenge setting `haring-meta` prints on its `Challenge:` line.
Follow the Chief rules in the Haring skill; when its chief entry has no saved model, there is no consultation, and say so to the user.
Name the job with `haring-agent --job <ticket identifier>`, or with a short name when there is no ticket.
Record planning steps with `haring-agent --step` as the Haring skill says, up to `planning.finalization`.
Leave `planning.taskCreation` pending and the phase at `planning`.

## Stop rule

Write no worker task.
Launch no worker kind except the challenger and the chief the planning phase calls for.
Change no file of the project outside `.haring/`, where the plan file for the challenger goes.
Do not go on to implementation even when the plan looks ready.

## Where the result goes

Find where the user manages tasks in the user's own instructions: the project's instruction files, the user's global instructions and any memories the harness keeps.
Use the tool those instructions name and follow that board's own rules for comments.
When those instructions say what to do if the board's tool fails, do that; otherwise tell the user and keep the plan in the conversation.

With a ticket, post the refined plan as a comment on it.
When the board's rules call for an estimate, set it from the refined plan, because the estimate is part of the refinement.
The comment names the job folder, the folder under `.haring/runs/`, so a later Haring job selects it with `haring-agent --job <folder name>`.
When the ticket's description carries a `Not refined yet.` marker, replace the marker with one line saying the ticket is refined and pointing at the comment, and change nothing else in the description.

With no ticket and a board to hand, offer to create a ticket for it and wait for the user's answer.

When there is no board, the place is unclear, or the user clearly does not want the plan in a ticket, the plan stays in the conversation, and say why.

## End

Finish with one short summary to the user: what the plan settles, what is still open, and where it was written.
