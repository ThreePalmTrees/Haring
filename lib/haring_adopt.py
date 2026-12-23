"""What the orchestrator adoption modules share: timestamps, message text, kind, run folders.

Each orchestrator's subagent adoption lives in workers/<orchestrator>/adopt.py, and bin/haring-pulse
loads the one for the orchestrator that is running. The code those modules share lives here:
turning a transcript timestamp into epoch seconds, reading the text of a message content,
naming an agent's haring kind, creating a run folder, and making an ended run's
events.jsonl whole before its report is written.
"""
import os, shutil, time
from datetime import datetime

import haring_profiles
import haring_runs
import haring_workflow

HARING = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

KINDS = ("worker", "qa", "challenger", "chief", "supervisor")
# The workers whose subagent adoption creates a run folder with an agent_id. A run of any
# other worker is a normal worker run and does not go through the report handover.
WORKERS = ("claude", "codex", "copilot-cli")
# The workers whose transcript is a separate file named in the run's meta, so an ended run
# keeps a copy of it. A Copilot run writes its own events.jsonl and has nothing to copy.
COPIED = ("claude", "codex")


def epoch_seconds(ts):
    """A transcript timestamp as epoch seconds, or None when it is not a moment."""
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return float(ts)
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def message_text(content):
    """The text of one message content: a string as it stands, or the text blocks of a
    list joined. A tool result carries no text block and comes back empty."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text") or "" for block in content
                         if isinstance(block, dict) and block.get("type") == "text")
    return ""


def agent_kind(agent_type):
    """The haring kind an agent type names, or agent for anything else."""
    if isinstance(agent_type, str) and agent_type.startswith("haring-"):
        kind = agent_type[len("haring-"):]
        if kind in KINDS:
            return kind
    return "agent"


def landed(run):
    """Whether a run has written a report: its report.json exists and holds something."""
    report = os.path.join(run, "report.json")
    return os.path.exists(report) and os.path.getsize(report) > 0


def run_path(project, started, kind, agent_id):
    """The run folder a subagent gets: under the orchestrator run in effect at its start."""
    stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(started))
    parent = haring_runs.parent_for(project, when=started)
    return os.path.join(parent, "agents", f"{stamp}-{kind}-{agent_id}")


def parent_id(run):
    """The orchestrator-run id an agent run folder sits under."""
    return os.path.basename(os.path.dirname(os.path.dirname(os.path.abspath(run))))


def make_run(run, fields, prompt, transcript=None):
    """Create a run folder from what an adopter learned about its subagent.

    fields are the meta's (key, value) pairs in the order they are written, prompt is the
    text for prompt.md, and transcript, when named, is linked as events.jsonl so the run
    reads the subagent's own stream. A worker gets the worker pulse default when its fields
    name no pulse; any other kind gets no pulse line. Raises OSError; the caller removes
    what was made.

    A chief or qa run takes its observed workflow step once its meta is in place, unless
    it has already reported. launched catches its own faults, so a workflow problem never
    fails the adoption.
    """
    field_map = dict(fields)
    if field_map.get("kind") == "worker" and "pulse" not in field_map:
        fields = list(fields) + [("pulse", haring_profiles.default_worker_pulse(HARING))]
    os.makedirs(run)
    prompt_tmp = os.path.join(run, ".prompt.tmp")
    with open(prompt_tmp, "w") as f:
        f.write(prompt)
    os.replace(prompt_tmp, os.path.join(run, "prompt.md"))
    if transcript:
        os.symlink(transcript, os.path.join(run, "events.jsonl"))
    meta_tmp = os.path.join(run, ".meta.tmp")
    with open(meta_tmp, "w") as f:
        for key, value in fields:
            f.write(f"{key}={value}\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(meta_tmp, os.path.join(run, "meta"))
    if dict(fields).get("kind") in haring_workflow.OBSERVED:
        haring_workflow.launched(run)


def copy_transcript(run, meta):
    """Replace a run's link to its transcript with a copy, so it keeps its own evidence.

    True when the copy was written; a run whose meta names no readable transcript is left
    for the caller to set aside.
    """
    transcript = str(meta.get("transcript") or "").strip().strip("'")
    if not transcript or not os.path.isfile(transcript):
        return False
    events = os.path.join(run, "events.jsonl")
    try:
        if os.path.islink(events) or os.path.exists(events):
            os.remove(events)
        shutil.copyfile(transcript, events)
    except OSError:
        return False
    return True


def copy_grown(run, meta):
    """Whether a reported run's transcript holds more than the copy its report was made
    from: the orchestrator has continued the subagent since. The copy is a byte prefix of the
    transcript, which only grows, so comparing sizes is the whole test."""
    transcript = str(meta.get("transcript") or "").strip().strip("'")
    events = os.path.join(run, "events.jsonl")
    if not transcript or os.path.islink(events):
        return False
    try:
        return os.path.getsize(transcript) > os.path.getsize(events)
    except OSError:
        return False


def relink(run, meta):
    """Point a reported run's events.jsonl at its transcript again, so the pulse reads a
    continued turn as it is written. True when the link was made."""
    transcript = str(meta.get("transcript") or "").strip().strip("'")
    events = os.path.join(run, "events.jsonl")
    if not transcript or not os.path.isfile(transcript):
        return False
    try:
        if os.path.islink(events) or os.path.exists(events):
            os.remove(events)
        os.symlink(transcript, events)
    except OSError:
        return False
    return True


def whole_events(run, meta):
    """Make a run's events.jsonl whole when its orchestrator's module is not the loaded one.

    A run left by another orchestrator's earlier session still gets its report: a worker whose
    transcript is a separate file keeps a copy of it, and a Copilot run already owns its
    events.jsonl. True when the file is ready for the report.
    """
    if meta.get("worker") in COPIED:
        return copy_transcript(run, meta)
    return os.path.isfile(os.path.join(run, "events.jsonl"))
