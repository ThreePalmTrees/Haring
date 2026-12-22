"""Adoption of Claude Code subagents as haring runs.

When the environment names a Claude Code session in CLAUDE_CODE_SESSION_ID, every subagent
of that session under <CLAUDE_CODE projects root>/*/<session>/subagents/ is adopted as a
run of its own: the run folder takes its name and start from the transcript's first
timestamp, its meta names the transcript, agent id and model, the sidecar's effort when
it is a non-empty string, and the saved effort policy for the kind, and prompt.md holds the
first user message. The projects root is ~/.claude/projects unless HARING_CLAUDE_PROJECTS
names another folder, which is what points a check at a fixture instead.

bin/haring-pulse loads this module for a Claude orchestrator alone and calls session() once,
before_scan() every one-second look, adopt() after every scan, and finish() for an ended
run whose events.jsonl must be made whole before its report is written.
"""
import glob, json, os, shutil

import haring_adopt
import haring_driver
import haring_identity

HARING = os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.realpath(__file__))))
PROJECTS = (os.environ.get("HARING_CLAUDE_PROJECTS")
            or os.path.expanduser("~/.claude/projects"))
SESSION = os.environ.get("CLAUDE_CODE_SESSION_ID") or ""


def session():
    """The Claude Code session this pulse belongs to, or "" when it names none."""
    return SESSION


def before_scan(project, settled):
    """Nothing to read or mirror before the scan: the sidecars are read by adopt()."""


def meta_files():
    """Every subagent sidecar in this pulse's Claude Code session, oldest path first.

    The projects root holds one folder per project and each session folder beneath it;
    only the session named by CLAUDE_CODE_SESSION_ID is looked in, so a subagent of
    another session is never seen.
    """
    if not SESSION:
        return []
    return sorted(glob.glob(os.path.join(PROJECTS, "*", SESSION,
                                         "subagents", "agent-*.meta.json")))


def transcript_facts(path):
    """What adoption needs from a transcript: its first moment and cwd, the first user
    text and the first assistant model. None when any of them has not been written yet,
    so an agent still starting is looked at again on the next look."""
    started = cwd = model = prompt = None
    try:
        with open(path) as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict):
                    continue
                if started is None:
                    started = haring_adopt.epoch_seconds(d.get("timestamp"))
                if cwd is None and isinstance(d.get("cwd"), str):
                    cwd = d["cwd"]
                message = d.get("message") if isinstance(d.get("message"), dict) else {}
                if d.get("type") == "user" and prompt is None:
                    prompt = haring_adopt.message_text(message.get("content")) or None
                elif d.get("type") == "assistant" and model is None:
                    name = message.get("model")
                    model = name if isinstance(name, str) and name else None
                if started is not None and cwd is not None and model is not None \
                        and prompt is not None:
                    break
    except OSError:
        return None
    if started is None or cwd is None or model is None or not prompt:
        return None
    return {"started": started, "cwd": cwd, "model": model, "prompt": prompt}


def adopt(project, known):
    """Create a run for every subagent of this session that has none.

    A run is created at the moment the transcript's first line was written, so its
    elapsed times are the subagent's own rather than the pulse's. The meta holds the
    transcript to read, the id the orchestrator needs to steer or stop it, the start the
    readers measure from, the sidecar's non-empty effort, and the saved effort policy for
    the kind or none. A subagent with no run and a transcript not yet readable is left for
    the next look. known holds the agent ids this pulse has already seen and is added to
    here; the new run folders are returned.
    """
    if not SESSION:
        return []
    created = []
    for meta_path in meta_files():
        name = os.path.basename(meta_path)
        agent_id = name[len("agent-"):-len(".meta.json")]
        if not agent_id or agent_id in known:
            continue
        try:
            with open(meta_path) as f:
                state = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(state, dict):
            continue
        transcript = os.path.abspath(meta_path[:-len(".meta.json")] + ".jsonl")
        facts = transcript_facts(transcript)
        if facts is None:
            continue
        kind = haring_adopt.agent_kind(state.get("agentType"))
        if kind == "supervisor":
            try:
                event = {"session_id": SESSION, "transcript_path": transcript,
                         "agent_id": agent_id}
                run, _ = haring_identity.ensure_native_run(event)
            except haring_identity.IdentityError:
                continue
            created.append(run)
            known.add(agent_id)
            continue
        with haring_identity.adoption_lock(project):
            run = haring_adopt.run_path(project, facts["started"], kind, agent_id)
            if os.path.exists(run):
                continue
            effort = state.get("effort")
            saved_effort = haring_driver.saved_model(HARING, "claude", kind)[1] or "none"
            fields = [
                ("kind", kind),
                ("workdir", f"'{facts['cwd']}'"),
                ("model", facts["model"]),
                ("worker", "claude"),
                ("launch", "native"),
                ("parent_run_id", haring_adopt.parent_id(run)),
                ("agent_id", agent_id),
                ("agent_type", state.get("agentType") or ""),
                ("transcript", transcript),
                ("started", f"{facts['started']:.3f}"),
            ]
            if isinstance(effort, str) and effort:
                fields.append(("effort", effort))
            fields.append(("effort_policy", saved_effort))
            created_here = not os.path.exists(run)
            try:
                haring_adopt.make_run(run, fields, facts["prompt"], transcript)
            except FileExistsError:
                continue
            except OSError:
                if created_here:
                    shutil.rmtree(run, ignore_errors=True)
                continue
        created.append(run)
        known.add(agent_id)
    return created


def finish(run, meta):
    """Replace the run's link to its transcript with a copy of it."""
    return haring_adopt.copy_transcript(run, meta)


def grown(run, meta):
    """Whether a reported run's transcript has more in it than its copy: a continued turn."""
    return haring_adopt.copy_grown(run, meta)


def reopen(run, meta):
    """Link the run to its transcript again, so a continued turn is read as it is written."""
    return haring_adopt.relink(run, meta)
