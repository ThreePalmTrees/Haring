No driver or model is set until the client chooses one.
A driver this orchestrator can use is `copilot-cli`, `opencode`, `codex-cli` or `antigravity-cli`; `claude` and `codex` are not usable under Copilot CLI.
Launch `copilot-cli` with `task`.
Start `opencode`, `codex-cli` and `antigravity-cli` only with `haring-agent`.

Each driver has a folder under `workers/`.
For each kind use `<project>/.haring/drivers`, then `<haring-root>/drivers`; a kind with no driver named there is not set.
`haring-agent-driver` lists drivers.
Use `haring-agent-driver --kind <kind> --driver <driver>` for one kind or `haring-agent-driver --driver <driver>` for all.
Add `--project` for this project only.
`haring-agent-driver --qa-pass`, `--challenger-pass`, `--chief-pass` and `--supervisor-pass` set `always`, `orchestrator-decides` or `on-demand` for QA (default `orchestrator-decides`), the challenger (default `always`), the chief (default `orchestrator-decides`) and the supervisor (default `orchestrator-decides`).
`haring-agent --pass <kind>=<value>` sets the same choice for this job only.

`haring-meta [dir]` and `haring-model` show each kind's driver, model and saved effort, or that it is not set.
`haring-model` also shows the source.
`haring-model --kind <kind> --model <model> [--effort <level>]` writes only the kind's model line in untracked `<haring-root>/models` using the driver saved for that kind in `<haring-root>/drivers`, and reinstalls that worker's agents; repeat the setting to set several kinds in one call.
`haring-model --driver <name> --kind <kind> --model <model> [--effort <level>]` also saves that driver as the kind's driver in `<haring-root>/drivers`, so it applies in every directory, terminal and session unless a project's own `.haring/drivers` names another driver.
Change a model by writing a new `--model`; an agent file's `model:` line supplies no default.
Each driver defines effort levels.
Effort defaults to the saved level or the model's own.
`--effort` applies to one `haring-agent` launch.
Saving `haring-model --driver <name> --kind <kind> --model <model> --effort orchestrator-decides` sets the policy for that kind, which a one-launch `--model` skips; `claude`, `opencode`, `codex-cli` and `antigravity-cli` take it, and `codex` and `copilot-cli` refuse it.
Saving the model again without `--effort` removes the policy.

Only the client chooses models.
Pass no model unless asked.
Pass temporary choices at launch without saving them, once for a single run or at every launch for a session.
A requested headless driver (`opencode`, `codex-cli` or `antigravity-cli`) launches through `haring-agent --driver <name>` even when the saved role is native; start a requested native driver with the task tool and the named model, without `--driver`.
Use `task`'s `model` for `copilot-cli` and `--model` on `haring-agent` otherwise.

`haring-model` reinstalls the generated Copilot agents with their saved model and effort; the installer installs a role only when its model is saved, counting an explicit `auto`.
With no saved model, `agents-config install` skips that role and prints the skip line.
`agents-config install` keeps saved named models for plans that allow them.
Copilot treats an explicit `auto` as a named model, which auto-only plans refuse.
Save effort with `--model auto` to keep inheritance even on auto-only plans.
The installed copy records `reasoning-effort:`.
`task` uses only saved effort or the model default.
Supported saved levels are low, medium, high, xhigh and max.
On the free plan's inherited model, none, minimal and other unsupported values ran at medium.

A `worker` has a shell and edit tools on every driver.
Record the starting branch before creating yours so you know where to return the work.
When QA is due, check its driver and model with `haring-model` or `haring-meta` and use that driver.
QA tries to break the reviewed change and reports only defects.
For Copilot QA follow "Run a Copilot subagent" with `agent_type: "haring-qa"`.

### Run a Copilot subagent

1. Before the first worker, start `haring-pulse --once` with `bash` in `mode: "async"`.
   Always use this mode, never the foreground, so Copilot frees your turn and wakes you on exit.
   Use exactly "haring pulse" as the description because the client sees it in the command list.
   `bash` returns a shellId immediately for `read_bash`.
   `list_bash` lists your commands and `stop_bash` stops one.
   Its notice `Shell command "..." (shellId: 1) has completed successfully.` is a system message: never repeat it to the client.
   `haring-agent` refuses launches without a pulse.
2. Start `task` with `agent_type: "haring-<kind>"`, `mode: "background"` and only the task pointer from "Every task is a file".
   The agent file supplies rules and schema.
3. The pulse uses the returned agent id to record `<stamp>-<kind>-<agent id>` under the job in `.haring/runs`.
   Find it with `ls -d .haring/runs/*/agents/*<agent id>`.
4. For subagents and command-line runs, use `read_bash` at each poll's exit to read all new output.
   Restart `haring-pulse --once` promptly while runs are live, as the last line directs.
   `pulse.pos` lets each poll resume with only new output and each ending once.
   Never write "I will come back when this finishes" because it makes ongoing work look finished.
5. Steer only with `write_agent` using the agent id and message.
   `haring-kill` and `haring-say` exit 1 naming the agent id.
   No Copilot tool stops a running subagent, so let it finish.
   Correct a wrong task with a new subagent afterwards.
6. Copilot's agent-completed notification wakes you and the pulse writes `report.json`.
   Read `haring-report <run>` from the `ended` line.
   `read_agent` shows the same final message.

- `haring-report <run-folder>` lists Read, Glob, Grep and Bash calls before the compact report.
  If the call list is empty, check every claim against the project.
- `haring-report --audit <job>` prints each run's tool counts, denied tools against meta `tools`, and shell, edit or write warnings, and ends `clean:` only when every run's evidence is complete and matches.
  For a supervisor it also prints the queue recovery summary when there is no report or it is a continued native Claude supervisor, lists each attempt's challenge status, findings, and fixed commit with its files, and warns when a report mismatches its queue or fixed commits.
  For a supervisor-launched challenger it keeps tool counts, violations and artifact references while hiding shell text and challenge dialogue.
  For a supervised run it hides the text of ask, say and pass-on calls while keeping their shell lines and tool counts.
- `haring-stats <run-folder>` gives one line of numbers.
- `haring-stats-page [project] [--out file]` shows all runs in one offline HTML page.
- `haring-session [dir] [-l|-n N]` gives this orchestrator session's cost so far.

`haring-pulse [dir] [--first S] [--every S] [--once]` controls reporting.
Each pass covers all live workers, including new ones, and excludes your own shell commands.
Endings, questions, cadence changes and quiet lines print first in full.
Next come the newest steps that fit since launch or the last pass.
They show thoughts, speech and calls with arguments in order, without tool output.
If steps were omitted, the pulse names the run and missing character count.
Read `haring-transcript <run>` for the rest.
Give the client one short sentence per pass naming what the worker is doing.
A quiet worker prints only its ending, question, sleep gaps and a stuck line, so the client sees nothing of it until it ends, asks or is stuck.
Never paste the stream.

Each pass costs a turn, so `--first` defaults to 180 seconds from discovery and `--every` to 300 thereafter.
To change pace mid-run, write one number of seconds to the project's `.haring/cadence`.
The next pass uses it and the file lasts only for that pulse.
Both flags and the file use the nearest value within 60–300 seconds.
A `cadence` line reports values limited, taken, cleared or refused.

After one minute without a step, even an empty pass names the run and times since its last step and last stream write.
With a recorded thought it reports thinking and total thinking tokens.
Otherwise it reports no action.
After three minutes without writes, the line gives the silence duration.
Silence alone need not mean failure because thoughts appear only on completion.
`haring-agent` stops runs after 15 silent minutes.
Native subagents have no watchdog and may still be working after `ended by silence`.

The pulse checks between passes and exits within a second or two of the last worker or after about two minutes if none starts.
`ended, reported: haring-report <run>` names the report.
Pulse lines for queues name the queue.
A summary line looks like `queue <id>: 31 done, 2 failed, 4 running, 50 waiting` and prints only when that queue's counts change.
For a queue without a live supervisor, the pulse prints in full a failed, killed or launch-error item, a pause after a launch error with its reason and resume command, a dispatcher that is not running with the resume command, owner loss and cleanup, a queue ending with its status command, and one challenge line per finished queue.
The steps, ending, question dialogue and shell text of supervisor-launched challengers stay out of both pulse streams; evidence counts, violations, artifact references, the supervisor's own status and independent worker asks remain visible.
When a supervisor-bound queue has finished worker attempts without a terminal challenge and the supervisor is gone, the queue recovery line lists those attempts for manual challenges through the worker-run route.
Queued runs and a supervisor hide routine live, final and recovered step rows; a supervisor's own questions, ending and stuck warnings still print.
While a live supervisor handles its queue, the queue's counts, failure and pause alerts, stale-dispatcher line, ending line and its children's questions do not print.
When no live supervisor handles a supervisor-bound queue, the pulse prints its state, each open question and each passed-on question with no answer once from the queue record, plus unchallenged attempts.
A supervisor silent while it has a live child prints the silent warning after 10 minutes.
To widen a supervisor's child tools, run `haring-agent supervisor-tools <run> <comma-list>`.
For stopped, stalled or missing runs, read the indicated `PROGRESS.md` before relying on the work.
On nonzero exit read the pulse's stdout for the error and usage.
Never replace the pulse with a report watcher because the client loses sight of progress.
Once the pulse watches a run, never check it by hand.
Repeated checks show only elapsed time and a second pulse refuses to start.
If a line says a subagent may be stuck, tell the client immediately.

Stop `haring-agent` runs with `haring-kill <run-folder>`.
Ending the pulse only hides progress and signalling the launcher leaves the session running.
`haring-kill` reports what it stopped and writes `stopped` in the run folder.
The file works even where sandboxes block signals.
It distinguishes a deliberate stop from a crash when both leave empty reports.
The runner checks every second and on request calls the driver's stop program, then ends the process group.

Workers may treat a correction as the entire task.
Follow "A steering message names what is still unfinished" for `write_agent`, `haring-say` and a new subagent's corrective prompt.
When correcting one item after a report, say nothing remains in progress.
Name the item and one command proving the fix and say nothing else reopens.
A precise correction saves repeating the whole check and commit.
For a single wrong item, send the item and proof to the same subagent with `write_agent` during or after the run.

For slow runs, read `PROGRESS.md` if present, then the live `events.jsonl` stream the pulse reads.

- Unrelated reads suggest an unclear or oversized task.
- Let a large task making steady progress finish and split it next time.
- If a live run shows few calls and no new events, check its latest events and last progress line if present.
  They can reveal a long thought, command or unresponsive endpoint.
  Wait and supply the design next time.
- When the process ends, read the report.
- For repeated identical calls on a Copilot subagent, let it finish and start a new subagent, naming the loop.

When the pulse shows `ask`, answer a running Copilot subagent promptly with `write_agent`.
The worker reports blocked when independent work runs out.
If the subagent has ended, send it both question and answer with `write_agent`.
