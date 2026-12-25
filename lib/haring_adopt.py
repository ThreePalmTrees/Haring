"""What the orchestrator adoption modules share: timestamps, message text, kind, run folders.

Each orchestrator's subagent adoption lives in workers/<orchestrator>/adopt.py, and bin/haring-watch
loads the one for the orchestrator that is running. The code those modules share lives here:
turning a transcript timestamp into epoch seconds, reading the text of a message content,
naming an agent's haring kind, creating a run folder, and making an ended run's
events.jsonl whole before its report is written.
"""
import glob, os, re, shutil, time
from datetime import datetime

import haring_live
import haring_runs
import haring_workflow

HARING = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

KINDS = ("worker", "qa", "interrogator", "chief")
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


def haring_project(path):
    """The nearest folder at or above path that holds a .haring folder, or None."""
    path = os.path.abspath(path)
    while True:
        if os.path.isdir(os.path.join(path, ".haring")):
            return os.path.realpath(path)
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


WATCHER_SESSION = "watcher.session"  # beside <project>/.haring/watcher: whose watcher it is
PATH_ENDS = r"\s'\"`<>()\[\]{},;:*"      # characters that end a path written in a prompt


def claim_watch(project):
    """Write whose watcher this project's is, for other_project to read in another project."""
    with open(os.path.join(project, ".haring", WATCHER_SESSION), "w") as f:
        f.write("%s %s\n" % haring_runs.harness_session())


def watched_by_session(project):
    """Whether a live watcher of this same orchestrator session watches a project."""
    folder = os.path.join(project, ".haring")
    if not haring_live.fresh(os.path.join(folder, "watcher")):
        return False
    try:
        with open(os.path.join(folder, WATCHER_SESSION)) as f:
            return f.read().strip() == "%s %s" % haring_runs.harness_session()
    except OSError:
        return False


def other_project(project, agent_id, known, prompt="", cwd=None):
    """The other project whose watcher records this subagent, or None when it is ours.

    One orchestrator session may work in two projects, with a watcher in each, and both see
    every subagent of the session. The subagent belongs to the first project its prompt
    names by path, and to the project of its working folder when the prompt names none.
    Another project counts only when it holds this subagent's run already, or a watcher of
    this same session is live there, so a subagent nobody else records is always ours.
    Only a run already held there settles it and joins known; until then the next look asks
    again, so the subagent is ours after all if that watcher goes before recording it.
    """
    ours = os.path.realpath(project)
    named = {}   # where the prompt names a project -> that project
    for match in re.finditer(rf"/[^{PATH_ENDS}]+", prompt):
        named[match.start()] = haring_project(match.group().rstrip(".!?"))
    # Our own path is searched for whole too, since it may hold a space. A longer sibling
    # name, /p/shop-api for /p/shop, is not our path.
    for name in {ours, os.path.abspath(project)}:
        for match in re.finditer(rf"(?<![\w.-]){re.escape(name)}"
                                 rf"(?=$|[/{PATH_ENDS}]|[.!?](?:\s|$))", prompt):
            named[match.start()] = named.get(match.start()) or ours
    found = [named[at] for at in sorted(named)] + ([haring_project(cwd)] if cwd else [])
    others = [other for other in found if other and other != ours]
    for other in others:
        if glob.glob(os.path.join(glob.escape(haring_runs.runs_root(other)), "*", "agents",
                                  f"*-{glob.escape(agent_id)}")):
            known.add(agent_id)
            return other
    for other in found:
        if other == ours:
            return None
        if other and watched_by_session(other):
            return other
    return None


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
    reads the subagent's own stream. Raises OSError; the caller removes what was made.

    A chief or qa run takes its observed workflow step once its meta is in place, unless
    it has already reported. launched catches its own faults, so a workflow problem never
    fails the adoption.
    """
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
    """Point a reported run's events.jsonl at its transcript again, so the watcher reads a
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
