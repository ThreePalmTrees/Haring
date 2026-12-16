---
name: haring-create-task
description: Write a new task with basic context and mark it not refined. Use when the user types /haring-create-task, or asks to write down, add or create a task or ticket for later. A request to build goes to the haring skill.
---

# Haring create task

## What this mode does not do

Start no challenger, chief or worker.
Run no `haring-*` command unless the user requests refinement (see Refinement).
Do no Haring planning.

## Basic context

Start with the user's request.
Limit investigation to a few quick reads identifying files or areas.

## Where the task goes

Find the task board in project instructions, global user instructions and harness memories.
Use the specified tool and follow the board's rules for new items.
Unless the user asks for an estimate, points or refinement, omit estimates and story points even if the board requires them.
A missing estimate can signal unfinished refinement.
If the tool fails, follow the user's failure instructions.
If it fails without such instructions or the board is absent or unclear, tell the user and give the task text in chat.

## The task's description

Open the description with `Not refined yet.` on its own line.
Add one sentence saying this is only the user's request without Haring planning.
Omit both only if the user requests refinement or extra context.
Gather any requested context before writing.

## Refinement

If asked to refine, create the task first, then run haring-refine on it in the same run.
Load the skill if possible to register hooks.
Otherwise read and follow `$(haring-root)/skills/haring-refine/SKILL.md`.

## End

Tell the user in one line which task you created and where, then resume prior work.
