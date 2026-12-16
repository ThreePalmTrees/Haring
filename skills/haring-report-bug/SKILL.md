---
name: haring-report-bug
description: Write a bug report from the user's words or the conversation without reproducing, diagnosing or suggesting a fix. Use when the user types /haring-report-bug, or asks to note, log, file or create a bug while working on something else. A request to fix or investigate a bug goes to the haring skill.
---

# Haring report bug

This mode writes a bug report quickly while the user works on something else.

## What this mode does not do

This mode starts no challenger, no chief and no worker.
It runs no `haring-*` command.
It selects no job and does not touch a job or pulse already running.

## The report's content

With a description given, use what the user said.
With none, use the conversation's context.
Collect only enough context to describe what the user said the problem is.
Do not reproduce it, verify it, diagnose it or suggest a fix, and spend no extra time.

The report carries this exact sentence on a line of its own:

This is not a diagnosis nor does it suggest the fix.

## Where the report goes

Find where the user manages tasks in the user's own instructions: the project's instruction files, the user's global instructions and any memories the harness keeps.
Use the tool those instructions name and follow that board's own bug format and rules for a new item, when it has them.
Set no estimate or story points, even when the board's rules ask for one, unless the user asked for one.
An item that has not been refined carries no estimate, so a missing estimate is one sign that it still needs refining.
When those instructions say what to do if the board's tool fails, do that; otherwise tell the user and give the report text in the conversation.

When there is no board, or it is unclear where to write, tell the user so and give the report text in the conversation.

## End

Give the user one line naming the report and where it was written, then go back to whatever was in progress.
