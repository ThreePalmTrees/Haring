# The Claude driver

For QA use `subagent_type: "haring-qa"`.
Include the base and head commits and project path in the task file.
Run QA in the background and carry on.
The agent reads its QA rules and schema and returns JSON as its final message.
The watcher names the report on the `ended` line.

### Run a Claude Code agent

Start `haring-watch` first so it records the subagent as a run.
Use the Agent tool with `subagent_type: "haring-<kind>"` for every `claude` kind, except in the cases under "Headless runs".
Steer with SendMessage to the agent id and stop with TaskStop.
Read the folder with the usual Haring commands.
Adopted runs keep `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt` without `PROGRESS.md`.

`haring-model` reinstalls generated agents including `haring-qa` with the saved model and effort.
The installer installs a role only with a saved `claude` model, counting an explicit `auto`, and otherwise prints a skip line and removes only its own generated copy or link.
There is no built-in default model.
Efforts are low, medium, high, xhigh and max.
Under `orchestrator-decides` the installed agent has no `effort:` line, and the orchestrator passes the Agent tool's `effort`.
The skill's hook refuses a `haring-<kind>` call with an invalid level, and refuses one without a level under `orchestrator-decides`; the adopted run records the level used.
Continue a claim check for directly related changes to retain unreported findings.

### Headless runs

`haring-agent <kind>` starts Claude for every kind, under any orchestrator; a queue does the same for its items.
Under Claude Code use it only when the project sets the role, when the client asks for it, when the run needs `--tools`, or when your session does not list the `haring-<kind>` agent.
It cannot be steered while it runs, and an answer to its question goes in with `haring-agent continue`.
It gets the project's instructions from the working folder and its parents.
It also gets the client's global `CLAUDE.md` and the project's deny and ask rules.
It does not get settings files or hooks, including ones that block something.
It does not get settings env, saved memories, MCP servers or skills.
A headless run reaches its workdir and other folders the session can see, except the private paths denied with `--disallowedTools` Read, Edit and Bash rules.
The shell rules match command text and are not a wall.

The installer fills in rules and schema paths.
The installed chief gets only `Read`, `Glob` and `Grep`, so it cannot edit or run shell commands.
