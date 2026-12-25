"""Adoption of Codex CLI subagents as haring runs.

When the environment names a Codex CLI session in CODEX_SESSION_ID, every subagent of that
session that wrote a rollout file in today's or yesterday's date folder under the Codex
sessions root is adopted as a run of its own: the run folder takes its name and start from
the file's first line, its meta names the rollout, thread id, role and model, and
prompt.md says Codex keeps the orchestrator's task encrypted in its session log. The sessions
root is ~/.codex/sessions unless HARING_CODEX_SESSIONS names another folder.
CODEX_HOME/sessions takes the place of ~/.codex/sessions when CODEX_HOME is set.

bin/haring-watch loads this module for a Codex orchestrator alone and calls session() once,
before_scan() every one-second look, adopt() after every scan, and finish() for an ended
run whose events.jsonl must be made whole before its report is written.
"""
import glob, json, os, shutil
from datetime import datetime, timedelta

import haring_adopt, haring_homes

SESSIONS = (os.environ.get("HARING_CODEX_SESSIONS")
            or os.path.join(haring_homes.codex(), "sessions"))
SESSION = os.environ.get("CODEX_SESSION_ID") or ""
PROMPT = ("Codex keeps the orchestrator's message encrypted in its session log, so this "
          "file cannot hold it. The task is the file under .haring/tasks/ that the "
          "message points to; the worker's own reading is the report's "
          "task_as_i_read_it.\n")
# Rollout files already examined: not this session's, or already adopted. A file judged
# once is never read again.
judged = set()


def session():
    """The Codex CLI session this watcher belongs to, or "" when it names none."""
    return SESSION


def before_scan(project, settled):
    """Nothing to read or mirror before the scan: the rollouts are read by adopt()."""


def rollout_files():
    """Every rollout file in today's and yesterday's date folders not judged before.

    Codex files a rollout under <sessions root>/YYYY/MM/DD/ by local date, so a session
    that started before midnight is found in yesterday's folder. A file already read and
    found not to be one of this session's subagents is left out, so the watcher never reads
    it again.
    """
    if not SESSION:
        return []
    today = datetime.now()
    folders = []
    for day in (today, today - timedelta(days=1)):
        folders.append(os.path.join(SESSIONS, f"{day.year:04d}",
                                    f"{day.month:02d}", f"{day.day:02d}"))
    found = set()
    for folder in folders:
        found.update(glob.glob(os.path.join(folder, "*.jsonl")))
    return sorted(path for path in found if path not in judged)


def model(path, agent_id):
    """The model of this thread's first applied settings, or None until it is written.

    A forked file can replay the parent's settings. Only a settings line naming this
    thread is the child's; a line with no thread id is taken as the child's.
    """
    try:
        with open(path) as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or d.get("type") != "event_msg":
                    continue
                p = d.get("payload") if isinstance(d.get("payload"), dict) else {}
                if p.get("type") != "thread_settings_applied":
                    continue
                if p.get("thread_id") not in (None, agent_id):
                    continue
                settings = (p.get("thread_settings")
                            if isinstance(p.get("thread_settings"), dict) else {})
                name = settings.get("model")
                if isinstance(name, str) and name:
                    return name
    except OSError:
        pass
    return None


def adopt(project, known):
    """Create a run for every subagent of this watcher's Codex session that has none.

    A run is created at the moment the subagent's session_meta line was written, its meta
    holds the rollout to read, the thread id and the start, and a subagent whose model is
    not written yet is left for the next look. known holds the agent ids this watcher has
    already seen and is added to here; the new run folders are returned.
    """
    if not SESSION:
        return []
    created = []
    for path in rollout_files():
        transcript = os.path.abspath(path)
        try:
            with open(transcript) as f:
                d = json.loads(f.readline())
        except (OSError, ValueError):
            continue
        p = d.get("payload") if isinstance(d, dict) else None
        p = p if isinstance(p, dict) else {}
        if (not isinstance(d, dict) or d.get("type") != "session_meta"
                or p.get("session_id") != SESSION
                or not p.get("parent_thread_id")):
            judged.add(transcript)
            continue
        agent_id = p.get("id")
        if not isinstance(agent_id, str) or not agent_id:
            judged.add(transcript)
            continue
        if agent_id in known:
            judged.add(transcript)
            continue
        started = haring_adopt.epoch_seconds(p.get("timestamp"))
        cwd = p.get("cwd")
        if started is None or not isinstance(cwd, str) or not cwd:
            continue
        model_name = model(transcript, agent_id)
        if model_name is None:
            continue
        if haring_adopt.other_project(project, agent_id, cwd=cwd):
            known.add(agent_id)
            judged.add(transcript)
            continue
        role = p.get("agent_role")
        kind = haring_adopt.agent_kind(role)
        run = haring_adopt.run_path(project, started, kind, agent_id)
        if os.path.exists(run):
            judged.add(transcript)
            continue
        try:
            haring_adopt.make_run(run, [
                ("kind", kind),
                ("workdir", f"'{cwd}'"),
                ("model", model_name),
                ("worker", "codex"),
                ("parent_run_id", haring_adopt.parent_id(run)),
                ("agent_id", agent_id),
                ("agent_type", role if isinstance(role, str) else ""),
                ("transcript", transcript),
                ("started", f"{started:.3f}"),
            ], PROMPT, transcript)
        except OSError:
            shutil.rmtree(run, ignore_errors=True)
            continue
        created.append(run)
        known.add(agent_id)
        judged.add(transcript)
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
