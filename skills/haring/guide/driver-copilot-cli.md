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
Private paths outside the project include `~/.claude/`, `~/.codex/`, `~/.copilot/`, `~/.gemini/`, Haring's Antigravity data folder `~/.local/share/haring-antigravity/`, `~/.ssh/`, `~/.aws/`, `~/.config/gcloud/`, `~/.zsh_history` and `~/.bash_history`.

Adopted runs keep `prompt.md`, `meta`, `events.jsonl`, `report.json` and `stats.txt` without `PROGRESS.md`.

### Headless runs

`haring-agent` uses the headless path for a queued item, a supervised challenger, the `supervisor` kind and a continuation of such a run.
A direct launch stays native through the `task` tool.
A headless Copilot run can reach only its workdir, the `.haring` folder named by its message path, and the temp folder, so its workdir must be the worktree it edits.
Private paths are denied with `--deny-tool read` and `write` rules.
A headless run's stream reports only `outputTokens` on each `assistant.message`, not input tokens, so the driver sums those once per message id; a result's usage wins only when it carries token counts, and otherwise usage events and the summed message counts supply the totals.
The installer installs a role only with a saved `copilot-cli` model, counting an explicit `auto`, and otherwise prints a skip line and removes only its own generated copy.
There is no built-in default model.
With `strict-tools-list` true, the chief gets only `read` and `search`, no shell or edits.
