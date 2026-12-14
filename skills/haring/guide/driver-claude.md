# The Claude driver

- **`claude`** — start the Claude Code agent with the Agent tool,
  `subagent_type: "haring-qa"`. Pass no `model` parameter unless the client asks for a
  different model on that one pass; then pass the Agent tool's `model` parameter. The
  saved model `haring-model` prints is installed in `haring-qa`. The agent reads the QA
  rules and the report schema itself; your prompt is the pointer to the task file, as
  "Every task is a file" says, and the file is written as you would write any worker's,
  with the base and head commits and the project path. Its final message is the report,
  as JSON. Run it in the background and carry on. The pulse
  records the subagent as a run too, so the pulse follows its run folder and its ended
  line names its report.
- **`opencode`** — start it with `haring-agent qa <workdir> <prompt-file>`, and follow
  it like any other run.

A model the client names for the pass ("QA it with sonnet") is passed at launch, not
saved: the Agent tool's `model` parameter for `claude`, `--model` on `haring-agent` for
`opencode`. A request for the session holds for every launch in it.

### Run a Claude Code agent

When the kind's driver is `claude`, a task of any kind is a Claude Code subagent, not a
`haring-agent` run. Start `haring-pulse` first, as for any worker: the pulse turns the
subagent into a run. Then start it with the Agent tool as
`subagent_type: "haring-<kind>"`. Pass no `model` parameter unless the client asks for
one; then pass the Agent tool's `model` parameter for that run, or for every launch in
the session when the client says so. The saved model is the one `haring-model` prints,
installed in the agent. Your prompt is the pointer to the task file, as "Every task is a
file" says. Steer it with SendMessage to its agent id, and stop it with TaskStop. Its run
folder is read with the same haring commands as any other run.

A `haring-agent` launch of this worker is refused: it has no `start` program, because
the manager starts it with the Agent tool.

**The chief is installed only when a model is saved** for `claude` and chief; without one
the install prints a skip line and removes any chief agent an earlier install left. Its
agent has only `Read`, `Glob` and `Grep`, with no shell or edit tool, and its rules and
schema paths are filled in at install, so the missing tools themselves are its read-only
means.
