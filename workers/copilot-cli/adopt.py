"""Adoption of Copilot CLI subagents as haring runs.

When the environment names a Copilot CLI session in COPILOT_AGENT_SESSION_ID, every
subagent of that session is adopted as a run of its own. The session log is
$HARING_COPILOT_STATE/<session>/events.jsonl, and HARING_COPILOT_STATE defaults to
$COPILOT_HOME/session-state or ~/.copilot/session-state, which is what points a check at a
fixture instead. The log is read by byte offset, so each one-second look reads only the
complete lines added since the one before; the module keeps each agent's
subagent.started and first user.message, and its lines wait until its run exists. A
subagent is made a run once both lines are in the log. The meta names worker=copilot-cli,
the agent id, its type, model and transcript, and prompt.md holds the user.message.
events.jsonl is a real file holding only that agent's lines, appended in log order as the
log grows. An ended Copilot run is finished with a report from lib/haring_report.py and
stats.txt, with no copy of the transcript.

bin/haring-pulse loads this module for a Copilot orchestrator alone and calls session() once,
before_scan() every one-second look, adopt() after every scan, and finish() for an ended
run whose events.jsonl must be made whole before its report is written.
"""
import json, os, shutil

import haring_adopt, haring_homes, haring_runs

SESSION = os.environ.get("COPILOT_AGENT_SESSION_ID") or ""
STATE = os.environ.get("HARING_COPILOT_STATE") or os.path.join(
    haring_homes.copilot(), "session-state")
LOG = os.path.join(STATE, SESSION, "events.jsonl") if SESSION else ""


def session():
    """The Copilot CLI session this pulse belongs to, or "" when it names none."""
    return SESSION


class Log:
    """What this pulse has learned from the orchestrator's Copilot session log.

    The log grows for the whole session, so it is read by byte offset: each look reads
    only the complete lines added since the one before, and a line still being written
    is left for the next look. Adoption needs each agent's subagent.started and first
    user.message; mirroring needs its lines, which wait here until its run exists.
    """

    def __init__(self, path):
        self.path = path
        self.pos = 0
        self.starts = {}    # agent id -> its subagent.started event
        self.prompts = {}   # agent id -> its first user.message event
        self.pending = {}   # agent id -> complete log lines not yet in the agent's run
        self.written = {}   # run -> log lines its events.jsonl is known to hold
        self.count = {}     # agent id -> how many log lines it has
        self.held = {}      # run -> lines a reported, unmirrored events.jsonl holds

    def look(self):
        """Keep the complete lines added since the last look."""
        if not self.path:
            return
        try:
            size = os.path.getsize(self.path)
            with open(self.path, "rb") as f:
                if size < self.pos:
                    # The log is shorter than the offset remembered: a new log has taken
                    # its place, so read it from the beginning again.
                    self.pos = 0
                    self.starts.clear()
                    self.prompts.clear()
                    self.pending.clear()
                    self.written.clear()
                    self.count.clear()
                    self.held.clear()
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return
        end = data.rfind(b"\n")
        if end < 0:
            return   # no complete line yet; the next look reads the whole of it
        self.pos += end + 1
        for line in data[:end + 1].split(b"\n")[:-1]:
            self.learn(line + b"\n")

    def learn(self, line):
        """Keep what one complete log line says, if it names a subagent."""
        try:
            event = json.loads(line.decode(errors="replace"))
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        agent_id = event.get("agentId")
        if not agent_id:
            return
        if event.get("type") == "subagent.started":
            self.starts[agent_id] = event
        elif event.get("type") == "user.message" and agent_id not in self.prompts:
            self.prompts[agent_id] = event
        self.pending.setdefault(agent_id, []).append(line)
        self.count[agent_id] = self.count.get(agent_id, 0) + 1


log = Log(LOG)


def agent_line_count(path):
    """How many lines a mirrored events.jsonl already holds."""
    try:
        with open(path, errors="replace") as f:
            return sum(1 for _ in f)
    except OSError:
        return 0


def mirror_run(run, meta):
    """Append this agent's log lines that the run's events.jsonl does not hold yet.

    The file only grows, because the pulse reads it by byte position. Counting its
    lines on the first look at a run is how a pulse that arrives after an earlier one
    skips what that pulse wrote; what the skip leaves is all the run still needs, so it
    is kept as pending and a later look in this process appends it once.
    """
    agent_id = str(meta.get("agent_id") or "").strip().strip("'")
    if not agent_id:
        return
    events = os.path.join(run, "events.jsonl")
    lines = log.pending.get(agent_id) or []
    if run not in log.written:
        held = agent_line_count(events)
        log.written[run] = held
        lines = lines[min(held, len(lines)):]
        log.pending[agent_id] = lines
    if not lines:
        return
    try:
        with open(events, "ab") as f:
            for line in lines:
                f.write(line if line.endswith(b"\n") else line + b"\n")
    except OSError:
        return
    log.written[run] += len(lines)
    log.pending[agent_id] = []


def before_scan(project, settled):
    """Read the log's new lines and mirror every live Copilot run.

    The mirror runs before the scan decides what is alive, and skips a run this pulse has
    already settled and one whose report has landed, unless the orchestrator has continued it:
    a reported run holding a `continued` marker is mirrored like a live one.
    """
    if not SESSION:
        return
    log.look()
    for run in haring_runs.agent_runs(project):
        meta_path = os.path.join(run, "meta")
        if run in settled or (haring_adopt.landed(run)
                              and not os.path.exists(os.path.join(run, "continued"))):
            continue
        try:
            with open(meta_path) as f:
                meta = dict(l.strip().split("=", 1) for l in f if "=" in l)
        except OSError:
            continue
        if meta.get("worker") == "copilot-cli":
            mirror_run(run, meta)


def adopt(project, known):
    """Create a run for every Copilot subagent of this session that has none.

    The log is the orchestrator's own, and a subagent becomes a run only once its
    subagent.started and user.message lines are both there. The run starts at the
    started event's time, and events.jsonl is a real file holding only that agent's
    lines, so the pulse can append to it and the run keeps its own evidence. What the
    log says is already kept by log, so this needs no read of its own. known holds the
    agent ids this pulse has already seen and is added to here; the run folders it
    created are returned.
    """
    if not SESSION:
        return []
    created = []
    for agent_id, started in log.starts.items():
        if agent_id in known:
            continue
        prompt_event = log.prompts.get(agent_id)
        if prompt_event is None:
            continue
        data = started.get("data") if isinstance(started.get("data"), dict) else {}
        agent_type = data.get("agentType") or ""
        kind = haring_adopt.agent_kind(agent_type)
        if kind == "supervisor":
            # Native Copilot supervisors are withdrawn; only native Claude carries the supervisor kind.
            continue
        began = haring_adopt.epoch_seconds(started.get("timestamp"))
        if began is None:
            continue
        run = haring_adopt.run_path(project, began, kind, agent_id)
        if os.path.exists(run) or any(
                os.path.basename(existing).endswith(f"-{agent_id}")
                for existing in haring_runs.agent_runs(project)):
            known.add(agent_id)
            continue
        prompt_data = (prompt_event.get("data")
                       if isinstance(prompt_event.get("data"), dict) else {})
        prompt = haring_adopt.message_text(prompt_data.get("content"))
        if not prompt:
            continue
        try:
            haring_adopt.make_run(run, [
                ("kind", kind),
                ("workdir", f"'{project}'"),
                ("model", data.get("model") or ""),
                ("worker", "copilot-cli"),
                ("launch", "native"),
                ("parent_run_id", haring_adopt.parent_id(run)),
                ("agent_id", agent_id),
                ("agent_type", agent_type),
                ("transcript", LOG),
                ("started", f"{began:.3f}"),
            ], prompt)
        except OSError:
            shutil.rmtree(run, ignore_errors=True)
            continue
        created.append(run)
        known.add(agent_id)
    return created


def finish(run, meta):
    """Append this agent's last log lines and say whether events.jsonl is there."""
    log.look()   # a line added since the pass's look still belongs in the run
    mirror_run(run, meta)
    return os.path.isfile(os.path.join(run, "events.jsonl"))


def grown(run, meta):
    """Whether this session's log has more lines for a reported run's agent than its
    events.jsonl holds: the orchestrator has continued the subagent since. Only a run of this
    session's log can be continued from here; its line count is read once and kept."""
    agent_id = str(meta.get("agent_id") or "").strip().strip("'")
    transcript = str(meta.get("transcript") or "").strip().strip("'")
    if not SESSION or not agent_id or transcript != LOG:
        return False
    held = log.written.get(run)
    if held is None:
        held = log.held.get(run)
        if held is None:
            held = log.held[run] = agent_line_count(os.path.join(run, "events.jsonl"))
    return log.count.get(agent_id, 0) > held


def reopen(run, meta):
    """Nothing to relink: the run owns its events.jsonl, and the mirror appends to it."""
    log.held.pop(run, None)
    return True
