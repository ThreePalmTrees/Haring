# The copilot-cli driver

Continue a claim check for directly related changes to retain even unreported findings.
Use `write_agent` during the run or after its report.
For a new turn after reporting, start `haring-pulse --once` first.
It follows the turn until idle.
Read the new answer with `read_agent` because `report.json` keeps the first.

Copilot shows the call at launch and the result at completion.
Silence often means a long command.
Check the last call, recorded reasoning and any `PROGRESS.md` to identify it.

Every kind works in the project.
Copilot enforces `tools:` in `workers/copilot-cli/agents/<kind>.md`.
`worker` and `qa` get `read`, `search` and `shell`.
`worker` also gets `edit`.
QA has no edit tool so it reports defects without fixing them.
File tools are limited to the working and temp directories.
Private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.

Adopted runs keep `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt` without `PROGRESS.md`.

Without a saved `copilot-cli` chief model the installer reports a skip and removes any earlier chief.
With `strict-tools-list` true, the chief gets only `read` and `search`, no shell or edits.
