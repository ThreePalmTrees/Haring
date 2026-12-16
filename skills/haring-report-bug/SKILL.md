---
name: haring-report-bug
description: Write a bug report from the user's words or the conversation without reproducing, diagnosing or suggesting a fix. Use when the user types /haring-report-bug, or asks to note, log, file or create a bug while working on something else. A request to fix or investigate a bug goes to the haring skill.
---

# Haring report bug

## What this mode does not do

Start no challenger, chief or worker.
Run no `haring-*` command.
Select no job and leave running jobs and pulses alone.

## The report's content

Use the user's description or, if absent, the conversation.
Gather only enough context to describe the reported problem.
Do not reproduce, verify, diagnose, suggest a fix or spend extra time.
Include this exact line on its own.

This is not a diagnosis nor does it suggest the fix.

## Where the report goes

Find the task board in project instructions, global user instructions and harness memories.
Use the specified tool and follow the board's bug format and rules for new items.
Unless the user requests an estimate or points, omit both even if the board requires them.
A missing estimate can signal unfinished refinement.
If the tool fails, follow the user's failure instructions.
If it fails without such instructions or the board is absent or unclear, tell the user and give the report text in chat.

## End

Tell the user in one line which report you created and where, then resume prior work.
