---
name: haring-create-task
description: Write a new task with basic context and mark it not refined. Use when the user types /haring-create-task, or asks to write down, add or create a task or ticket for later. A request to build goes to the haring skill.
---

# Haring create task

This mode writes down a new task quickly, with basic context and no planning.

## What this mode does not do

This mode starts no challenger, no chief and no worker.
It runs no `haring-*` command unless the user asked for refinement, as the Refinement section says.
It does no Haring planning.

## Basic context

Start from the user's request.
Make at most a few quick reads to name the real files or areas involved.
Do no investigation beyond that.

## Where the task goes

Find where the user manages tasks in the user's own instructions: the project's instruction files, the user's global instructions and any memories the harness keeps.
Use the tool those instructions name and follow that board's own rules for a new item.
Set no estimate or story points, even when the board's rules ask for one, unless the user asked for one or for refinement.
An item that has not been refined carries no estimate, so a missing estimate is one sign that it still needs refining.
When those instructions say what to do if the board's tool fails, do that; otherwise tell the user and give the task text in the conversation.

When there is no board, or it is unclear where to write, tell the user so and give the task text in the conversation.

## The task's description

Open the description with the marker line `Not refined yet.`
Follow it with one sentence saying the task holds the user's request only and has not been through Haring's planning.
Leave out the marker and that sentence only when the user asked for refinement or asked for more context to be gathered.
When the user asked for more context to be gathered, gather it before writing the task.

## Refinement

When the user asked for refinement, create the task first.
Then continue in the same run with the haring-refine skill on the new task: load it as a skill where the harness can, so its hooks are registered, and otherwise read and follow `$(haring-root)/skills/haring-refine/SKILL.md`.

## End

Give the user one line naming the task created and where it was written, then go back to whatever was in progress.
