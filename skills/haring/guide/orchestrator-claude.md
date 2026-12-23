No driver or model is set until the client chooses one.
A driver this orchestrator can use is `opencode`, `codex-cli` or `antigravity-cli` under any orchestrator, and `claude` only under Claude Code.
For `claude` use the Agent tool as in "Run a Claude Code agent".
Start `opencode`, `codex-cli` and `antigravity-cli` only through `haring-agent`.

## Watching a run under Monitor

Before the first worker, make one Monitor call with exactly `cd <project> && haring-pulse --monitor` and `timeout_ms` 1800000.
When the pulse prints its stopping line before Monitor's 30-minute limit, start the same Monitor command again.
Use Monitor only for this.
Use exactly "haring pulse" as the description because the client sees it in the task list.
Never run the pulse through Bash with `run_in_background: true` or start another Monitor on `tail -f` or a file.
Keep stdout and stderr separate.
Never use `2>&1` because stdout wakes you and stderr shows the client live progress.
`haring-agent` refuses launches without a pulse.
After the last run check the background list and confirm the pulse exited.
Monitor's "x" stops only the pulse.

The skill's PreToolUse hook blocks direct `haring-pulse` in background Bash and Monitor calls without `--monitor` or `timeout_ms` 1800000, and gives the Monitor command.
It allows other Bash calls and Monitor commands.
Claude Code documents that skill hooks stay active through compaction.
The SessionStart `compact` hook repeats the Monitor command and cleanup rule.
If the reminder is missing, reread this section before starting a watcher.

A project that wants to stop the orchestrator from reading a folder of untrusted material can add Claude Code `permissions.deny` Read rules for that folder in its own settings.
Those rules cover the Read, Grep and Glob tools but not shell commands such as cat or grep, so they catch mistakes and are not a wall.
Haring adds no hook for this.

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
A requested headless driver (`opencode`, `codex-cli` or `antigravity-cli`) launches through `haring-agent --driver <name>` even when the saved role is native; start a requested native driver with the Agent tool and the named model, without `--driver`.
Use the Agent tool's `model` for `claude` or `--model` on `haring-agent`.

A `worker` has a shell and edit tools on every driver.
Record the starting branch before creating yours so you know where to return the work.
When QA is due, check its driver and model with `haring-model` or `haring-meta` and use that driver.
QA tries to break the reviewed change and reports only defects.

- `haring-report <run-folder>` lists Read, Glob, Grep and Bash calls before the compact report.
  If the call list is empty, check every claim against the project.
- `haring-report --audit <job>` prints each run's tool counts, denied tools against meta `tools`, and shell, edit or write warnings, and ends `clean:` only when every run's evidence is complete and matches.
  For a supervisor it also prints the queue recovery summary when there is no report or it is a continued native Claude supervisor, lists each attempt's challenge status, findings, and fixed commit with its files, and warns when a report mismatches its queue or fixed commits.
  For a supervisor-launched challenger it keeps tool counts, violations and artifact references while hiding shell text and challenge dialogue.
  For a supervised run it hides the text of ask, say and pass-on calls while keeping their shell lines and tool counts.
- `haring-stats <run-folder>` gives one line of numbers.
- `haring-stats-page [project] [--out file]` shows all runs in one offline HTML page.
- `haring-session [dir] [-l|-n N]` gives this orchestrator session's cost so far.

`haring-pulse [dir] [--first S] [--every S]` controls reporting.
The client's `[stderr]` panel shows steps within about a second and prints `waiting` each idle minute.
It groups repeated tools and shows only the last lines of long blocks.
Passes with step rows mark them `── Pulse received from <kind> ──`, naming each kind once.
Each stdout line wakes you, with lines within 200 milliseconds grouped into one notification.
Each pass covers all live workers, including new ones, and excludes your own shell commands.
Endings, questions, cadence changes and quiet lines print first in full.
Next come the newest steps that fit since launch or the last pass.
They show thoughts, speech and calls with arguments in order, without tool output.
If steps were omitted, the pulse names the run and missing character count.
Read `haring-transcript <run>` for the rest.
Give the client one short sentence per pass naming what the worker is doing.
A quiet worker prints only its ending, question, sleep gaps and a stuck line; say in the launch line when a worker is quiet.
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
After a native Claude supervisor's adopted run appears, or to widen its child tools, run `haring-agent supervisor-tools <run> <comma-list>`.
For stopped, stalled or missing runs, read the indicated `PROGRESS.md` before relying on the work.
On nonzero exit read the pulse's stdout for the error and usage.
Never replace the pulse with a report watcher because the client loses sight of progress.
Once the pulse watches a run, never check it by hand.
Repeated checks show only elapsed time and a second pulse refuses to start.

Stop `haring-agent` runs with `haring-kill <run-folder>`.
Ending the pulse only hides progress and signalling the launcher leaves the session running.
`haring-kill` reports what it stopped and writes `stopped` in the run folder.
The file works even where sandboxes block signals.
It distinguishes a deliberate stop from a crash when both leave empty reports.
The runner checks every second and on request calls the driver's stop program, then ends the process group.

A worker may treat `haring-say` as the entire task, so follow "A steering message names what is still unfinished".
When correcting one item after a report, say nothing remains in progress.
Name the item and one command proving the fix and say nothing else reopens.
A precise correction saves repeating the whole check and commit.
The pulse shows a direct worker's, challenger's or supervisor's question on an `ask` line immediately, before the next pass; a supervised worker's question stays in its queue.
