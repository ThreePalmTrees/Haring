---
name: haring-report-bug
description: Write a bug report from the user's words or the conversation without reproducing, diagnosing or suggesting a fix. Use when the user types /haring-report-bug, or asks to note, log, file or create a bug while working on something else. A request to fix or investigate a bug goes to the haring skill.
---

# Haring report bug

## What this mode does not do

Start no interrogator, chief or worker.
Run no `haring-*` command.
Select no job and leave running jobs and watchers alone.

## The report's content

Use the user's description or, if absent, the conversation.
Gather only enough context to describe the reported problem.
Do not reproduce, verify, diagnose, suggest a fix or spend extra time.
Open an ordinary bug report with this exact sentence on its own line.

This is not refined yet.

Include this separate exact sentence on its own line.

This is not a diagnosis nor does it suggest the fix.

## Where the report goes

Follow [Ticket board routing](../haring-create-task/ticket-board-routing.md), relative to this skill's directory in the installed skills directory or source checkout.
Follow the board's bug format while preserving this skill's opening sentences.
Unless the user requests an estimate or points, omit both even if the board requires them.
A missing estimate can signal unfinished refinement.

## End

Tell the user in one line which report you created and where, then resume prior work.
