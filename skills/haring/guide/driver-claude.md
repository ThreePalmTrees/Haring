# The Claude driver

For QA use `subagent_type: "haring-qa"`.
Include the base and head commits and project path in the task file.
Run QA in the background and carry on.
The agent reads its QA rules and schema and returns JSON as its final message.
The pulse names the report on the `ended` line.

### Run a Claude Code agent

Start `haring-pulse` first so it records the subagent as a run.
Use the Agent tool with `subagent_type: "haring-<kind>"` for every `claude` kind.
`haring-agent` refuses because this driver has no `start` program.
Steer with SendMessage to the agent id and stop with TaskStop.
Read the folder with the usual Haring commands.
Adopted runs keep `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt` without `PROGRESS.md`.

`haring-model` reinstalls generated agents including `haring-qa` with the saved model and effort.
Defaults are `claude-sonnet-5-5` for worker and challenger and `claude-opus-5-5` for qa.
Efforts are low, medium, high, xhigh and max.
Under `manager-decides` the installed agent has no `effort:` line, and the manager passes the Agent tool's `effort`.
The skill's hook refuses a `haring-<kind>` call without a valid level, and the adopted run records the level used.
Continue a claim check for directly related changes to retain unreported findings.

Without a saved `claude` chief model the installer reports a skip and removes any earlier chief.
The installer fills in rules and schema paths.
The chief gets only `Read`, `Glob` and `Grep`, so it cannot edit or run shell commands.
