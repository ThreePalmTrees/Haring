"""Where runs live, and which orchestrator run a new agent run belongs under.

A project's runs live under <project>/.haring/runs/. That folder holds one folder per
orchestrator run, and each orchestrator run holds its agent runs under agents/:

    .haring/runs/<orchestrator-run id>/orchestrator
    .haring/runs/<orchestrator-run id>/agents/<agent run>/meta

The orchestrator file is key=value and holds id, label, harness, session and created. An
orchestrator run never has a meta file, so every reader that takes a folder with meta for an
agent run can never take an orchestrator folder for one.

A session selects its orchestrator run in .haring/jobs/<harness>-<session id>, one line per
change: "<epoch seconds> <orchestrator-run id or ->". A new agent run goes under the orchestrator
run in effect when it started, so an adopted subagent keeps the selection it started
under even when the orchestrator has selected another since.

The shell commands call this file for a path, and the Python callers import it.

    python3 lib/haring_runs.py resolve <run name or path> [cwd]
    python3 lib/haring_runs.py resolve-queue <queue id or folder> [cwd]
    python3 lib/haring_runs.py parent <project> [when]
    python3 lib/haring_runs.py select <project> <label|orchestrator-run id|none> [when]

resolve prints the run folder, resolve-queue the queue folder, parent the orchestrator-run
folder in effect, and select the orchestrator-run folder the new selection names. Each exits
2 on a refusal, with the reason on standard error.
"""
import glob, os, re, subprocess, sys, time

import haring_driver
from haring_ignore import ignore_folder

LABEL = re.compile(r"^[A-Za-z0-9._-]{1,40}$")
USAGE = ("usage: haring_runs.py resolve <run name or path> [cwd] | "
         "resolve-queue <queue id or folder> [cwd] | "
         "parent <project> [when] | select <project> <label|orchestrator-run id|none> [when]")


class RunError(Exception):
    """A refusal the command-line entry prints and exits 2 on."""


def project_of(path):
    """The project a working directory belongs to: its git top level, else itself."""
    top = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True).stdout.strip()
    return top or os.path.abspath(path)


def runs_root(project):
    """The folder every orchestrator run of a project lives under."""
    return os.path.join(os.path.abspath(project), ".haring", "runs")


def project_of_run(run):
    """The project an agent run belongs to, by the .haring component of its path."""
    path = os.path.abspath(run)
    parts = path.split(os.sep)
    for i in range(len(parts) - 1, -1, -1):
        if parts[i] == ".haring":
            return os.sep.join(parts[:i]) or os.sep
    return None


def canonical(path):
    """An absolute canonical path for a run folder or a reference to one."""
    return os.path.realpath(os.path.abspath(path))


def read_meta(run):
    """A run's meta as a string map; quoted values lose one surrounding quote pair."""
    fields = {}
    try:
        with open(os.path.join(run, "meta")) as f:
            for line in f:
                key, sep, value = line.rstrip("\n").partition("=")
                if not sep:
                    continue
                value = value.strip()
                if len(value) > 1 and value[0] == value[-1] == "'":
                    value = value[1:-1]
                fields[key] = value
    except OSError:
        pass
    return fields


def job_of_run(run):
    """The orchestrator-run folder holding an agent run."""
    path = os.path.abspath(run)
    agents, name = os.path.split(path)
    if os.path.basename(agents) != "agents":
        return None
    return os.path.dirname(agents)


def resolve_run_ref(ref, project=None):
    """Resolve a meta resumed_from value to an existing run folder, or None."""
    ref = str(ref or "").strip().strip("'\"")
    if not ref:
        return None
    if os.path.isdir(ref) and os.path.isfile(os.path.join(ref, "meta")):
        return canonical(ref)
    if project and os.sep not in ref:
        found = sorted(glob.glob(os.path.join(
            runs_root(project), "*", "agents", ref, "meta")))
        if len(found) == 1:
            return canonical(os.path.dirname(found[0]))
    return None


def agent_runs(project):
    """Every agent run folder under the project's orchestrator runs, sorted.

    A folder counts only when it holds a meta file, so an orchestrator run folder (which holds
    an orchestrator file and never a meta) is never one of them.
    """
    found = glob.glob(os.path.join(runs_root(project), "*", "agents", "*"))
    return sorted(run for run in found
                  if os.path.isdir(run) and os.path.isfile(os.path.join(run, "meta")))


def resolve_run(arg, cwd=None):
    """An agent run folder from a path or a bare name under the project's runs.

    A path holds its answer when it is a folder with meta. A bare name is searched across
    runs/*/agents/<name>; none and more than one are refusals, the second naming every
    folder it found.
    """
    cwd = os.path.abspath(cwd or os.getcwd())
    name = arg.rstrip("/") or arg
    if os.path.isdir(name) and os.path.isfile(os.path.join(name, "meta")):
        return os.path.abspath(name)
    if "/" in name:
        raise RunError(f"not a haring run folder: {name}")
    project = project_of(cwd)
    found = sorted(run for run in glob.glob(
        os.path.join(runs_root(project), "*", "agents", name))
        if os.path.isdir(run) and os.path.isfile(os.path.join(run, "meta")))
    if not found:
        raise RunError(f"no run named {name} under {runs_root(project)}")
    if len(found) > 1:
        raise RunError("ambiguous run name: %s is in more than one orchestrator run:\n  %s"
                       % (name, "\n  ".join(found)))
    return found[0]


def resolve_job(arg, cwd=None):
    """An orchestrator-run folder from a path or a job name under the project's runs.

    Read-only: it never changes a session's selection and never creates a job. A path
    holds its answer when it is a folder with an orchestrator file. A bare name is a job folder
    name under runs/, or an id or label that names exactly one orchestrator run there.
    """
    cwd = os.path.abspath(cwd or os.getcwd())
    name = arg.rstrip("/") or arg
    if os.path.isdir(name) and os.path.isfile(os.path.join(name, "orchestrator")):
        return os.path.abspath(name)
    if "/" in name:
        raise RunError(f"not a haring job folder: {name}")
    project = project_of(cwd)
    direct = os.path.join(runs_root(project), name)
    if os.path.isdir(direct) and os.path.isfile(os.path.join(direct, "orchestrator")):
        return direct
    matches = []
    for folder in _orchestrator_folders(project):
        fields = _orchestrator_fields(folder)
        if not fields:
            continue
        if fields.get("id") == name or fields.get("label") == name:
            matches.append(folder)
    if not matches:
        raise RunError(f"no job named {name} under {runs_root(project)}")
    if len(matches) > 1:
        raise RunError("ambiguous job name: %s names more than one job:\n  %s"
                       % (name, "\n  ".join(matches)))
    return matches[0]


def job_runs(job):
    """Every agent run folder in one job, sorted by folder name."""
    agents = os.path.join(os.path.abspath(job), "agents")
    try:
        names = sorted(os.listdir(agents))
    except OSError:
        return []
    return [os.path.join(agents, name) for name in names
            if os.path.isdir(os.path.join(agents, name))
            and os.path.isfile(os.path.join(agents, name, "meta"))]


def job_agent_folders(job):
    """Every folder under one job's agents folder, sorted, with or without meta."""
    agents = os.path.join(os.path.abspath(job), "agents")
    try:
        names = sorted(os.listdir(agents))
    except OSError:
        return []
    return [os.path.join(agents, name) for name in names
            if os.path.isdir(os.path.join(agents, name))]


def queues_root(job):
    """The folder one job's queues live under, beside its agents folder."""
    return os.path.join(os.path.abspath(job), "queues")


def resolve_queue(arg, cwd=None):
    """A queue folder from a path or a bare id under the project's jobs.

    A path holds its answer when it is a folder with queue.json. A bare id is searched in
    the current job first, then in every job of the project. More than one queue outside
    the current job is a refusal naming every folder found.
    """
    cwd = os.path.abspath(cwd or os.getcwd())
    name = arg.rstrip("/") or arg
    if os.path.isdir(name) and os.path.isfile(os.path.join(name, "queue.json")):
        return os.path.abspath(name)
    if "/" in name:
        raise RunError(f"not a haring queue folder: {name}")
    project = project_of(cwd)
    current = current_orchestrator(project)
    if current:
        direct = os.path.join(queues_root(current), name)
        if os.path.isdir(direct) and os.path.isfile(os.path.join(direct, "queue.json")):
            return direct
    found = []
    for job in _orchestrator_folders(project):
        if current and os.path.abspath(job) == os.path.abspath(current):
            continue
        candidate = os.path.join(queues_root(job), name)
        if os.path.isdir(candidate) and os.path.isfile(os.path.join(candidate, "queue.json")):
            found.append(candidate)
    if not found:
        raise RunError(f"no queue named {name} under {runs_root(project)}")
    if len(found) > 1:
        raise RunError("ambiguous queue id: %s is in more than one job:\n  %s"
                       % (name, "\n  ".join(found)))
    return found[0]


def harness_session():
    """The running orchestrator's harness and full session id, or (harness, None).

    lib/haring_driver.py decides the harness and session variable from the environment:
    the four named session variables win over OpenCode, and Antigravity uses its root
    conversation id when it is set. With no session variable the harness defaults to
    Claude Code and the id is None.
    """
    harness, session = haring_driver.session_harness()
    if harness:
        return harness, session
    return haring_driver.orchestrator(), None


def selection_file(project, harness, session):
    """The file holding a session's selection, its name safe on every filesystem."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", f"{harness}-{session}")
    return os.path.join(project, ".haring", "jobs", safe)


def selections(project, harness, session):
    """One (epoch seconds, orchestrator-run id or -) per line, oldest first."""
    lines = []
    try:
        with open(selection_file(project, harness, session)) as f:
            for line in f:
                fields = line.split()
                if len(fields) != 2:
                    continue
                try:
                    when = float(fields[0])
                except ValueError:
                    continue
                lines.append((when, fields[1]))
    except OSError:
        pass
    return lines


def _write_selection(project, harness, session, run_id, when):
    ignore_folder(project)
    path = selection_file(project, harness, session)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a") as f:
        f.write(f"{float(when):.3f} {run_id}\n")


def _set_selection(project, harness, session, run_id, when):
    """Append a selection line when the selection changed, and nothing when it did not."""
    history = selections(project, harness, session)
    if history and history[-1][1] == run_id:
        return
    _write_selection(project, harness, session, run_id, when)


def _orchestrator_fields(folder):
    """An orchestrator-run folder's orchestrator file as a dict, or {} when it has none."""
    fields = {}
    try:
        with open(os.path.join(folder, "orchestrator")) as f:
            for line in f:
                if "=" in line:
                    key, value = line.rstrip("\n").split("=", 1)
                    fields[key] = value
    except OSError:
        return {}
    return fields


def _stamp(when):
    return time.strftime("%Y-%m-%d-%H%M%S", time.localtime(when))


def _make_orchestrator(project, label, harness, session, when):
    """Create an orchestrator-run folder with the first free name, and return it.

    The mkdir is exclusive, so two sessions that make the same name at the same second
    get <name>, <name>-2 and so on rather than sharing a folder.
    """
    runs = runs_root(project)
    ignore_folder(project)
    os.makedirs(runs, exist_ok=True)
    base = f"{_stamp(when)}-{label}"
    n = 1
    while True:
        name = base if n == 1 else f"{base}-{n}"
        folder = os.path.join(runs, name)
        try:
            os.mkdir(folder)
            break
        except FileExistsError:
            n += 1
    os.mkdir(os.path.join(folder, "agents"))
    with open(os.path.join(folder, "orchestrator"), "w") as f:
        f.write(f"id={name}\n")
        f.write(f"label={label}\n")
        f.write(f"harness={harness}\n")
        f.write(f"session={session}\n")
        f.write(f"created={float(when):.3f}\n")
    # The job's workflow record is made with its folder, so an orchestrator that lost its
    # context can read where the job stands. The import waits until here because
    # lib/haring_workflow.py imports this module for the --step command. A workflow
    # fault is a note on standard error: the record can be made on its first read or
    # write, and it never stops a run.
    try:
        import haring_workflow
        haring_workflow.init(folder)
    except Exception as exc:
        print(f"haring: no workflow state for {folder}: {exc}", file=sys.stderr)
    return folder


def _orchestrator_folders(project):
    return sorted(glob.glob(os.path.join(runs_root(project), "*")))


def select(project, arg, now=None):
    """Select this session's orchestrator run and return its folder.

    none selects nothing and returns the session fallback. An existing orchestrator-run id is
    selected as it stands. A label this session already has selected stays where it is,
    and one it selected earlier comes back as the latest orchestrator run with that label.
    Any other valid label creates a new orchestrator run.
    """
    project = project_of(project)
    # Rounded to the precision the selection file keeps, so the line written for this
    # selection is never later than the moment it is read back at.
    when = round(time.time() if now is None else float(now), 3)
    harness, session = harness_session()

    if arg == "none":
        if session:
            _set_selection(project, harness, session, "-", when)
        return parent_for(project, when=when)

    existing = os.path.join(runs_root(project), arg) if "/" not in arg else ""
    if existing and os.path.isdir(existing) and _orchestrator_fields(existing):
        if session:
            _set_selection(project, harness, session, arg, when)
        return existing

    if session:
        history = selections(project, harness, session)
        if history and history[-1][1] == arg:
            current = os.path.join(runs_root(project), arg)
            if os.path.isdir(current) and _orchestrator_fields(current):
                return current
        # The latest orchestrator run this session selected under this label comes back.
        for _, run_id in reversed(history):
            if run_id == "-":
                continue
            folder = os.path.join(runs_root(project), run_id)
            if _orchestrator_fields(folder).get("label") == arg:
                _set_selection(project, harness, session, run_id, when)
                return folder

    if not LABEL.match(arg):
        raise RunError("bad label: %r — a label is 1 to 40 characters from "
                       "A-Z a-z 0-9 . _ -" % arg)
    folder = _make_orchestrator(project, arg, harness, session or "", when)
    if session:
        _set_selection(project, harness, session, os.path.basename(folder), when)
    return folder


def _selected_orchestrator(project, harness, session, when):
    """The orchestrator run a session's selections name at when, or None.

    The last selection at or before when wins, unless it is none or names a folder that
    is gone: then the session fallback found by its orchestrator file's session.
    """
    chosen = None
    for selected_at, run_id in selections(project, harness, session):
        if selected_at <= when:
            chosen = run_id
    if chosen and chosen != "-":
        folder = os.path.join(runs_root(project), chosen)
        if _orchestrator_fields(folder):
            return folder

    fallback_label = f"session-{session[:8]}"
    for folder in _orchestrator_folders(project):
        fields = _orchestrator_fields(folder)
        if (fields.get("harness") == harness
                and fields.get("session") == session
                and fields.get("label") == fallback_label):
            return folder
    return None


def session_jobs(project, harness, session):
    """Every orchestrator-run folder a session selected or used as its session fallback."""
    if not session:
        return []
    project = project_of(project)
    names = []
    for _, run_id in selections(project, harness, session):
        if run_id and run_id != "-" and run_id not in names:
            names.append(run_id)
    fallback_label = f"session-{session[:8]}"
    for folder in _orchestrator_folders(project):
        fields = _orchestrator_fields(folder)
        if (fields.get("harness") == harness and fields.get("session") == session
                and fields.get("label") == fallback_label):
            name = os.path.basename(folder)
            if name not in names:
                names.append(name)
    return [os.path.join(runs_root(project), name) for name in names]


def current_orchestrator(project, when=None):
    """The orchestrator-run folder in effect now for this session, or None.

    It follows parent_for's selection rules without making anything: no session variable,
    no selection, a selection of none and a selection naming a folder that is gone all
    come back as None when the session has no fallback folder yet. A reader uses it so
    that asking where the job stands never creates a job.
    """
    project = project_of(project)
    when = time.time() if when is None else float(when)
    harness, session = harness_session()
    if not session:
        return None
    return _selected_orchestrator(project, harness, session, when)


def parent_for(project, when=None):
    """The orchestrator-run folder in effect at when for this session.

    The last selection at or before when wins, unless it is none or names a folder that
    is gone: then the session fallback, made at when on first need and found again by its
    orchestrator file's session. A session with no session variable gets a new orchestrator run of
    its own on every call.
    """
    project = project_of(project)
    when = time.time() if when is None else float(when)
    harness, session = harness_session()

    if not session:
        return _make_orchestrator(project, f"nosession-{os.getpid()}", harness, "",
                             when)

    folder = _selected_orchestrator(project, harness, session, when)
    if folder:
        return folder
    return _make_orchestrator(project, f"session-{session[:8]}", harness, session, when)


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "resolve" and len(argv) in (3, 4):
        try:
            print(resolve_run(argv[2], argv[3] if len(argv) == 4 else None))
        except RunError as exc:
            print(exc, file=sys.stderr)
            return 2
        return 0
    if command == "resolve-queue" and len(argv) in (3, 4):
        try:
            print(resolve_queue(argv[2], argv[3] if len(argv) == 4 else None))
        except RunError as exc:
            print(exc, file=sys.stderr)
            return 2
        return 0
    if command == "parent" and len(argv) in (3, 4):
        print(parent_for(argv[2], argv[3] if len(argv) == 4 else None))
        return 0
    if command == "select" and len(argv) in (4, 5):
        try:
            print(select(argv[2], argv[3],
                         argv[4] if len(argv) == 5 else None))
        except RunError as exc:
            print(exc, file=sys.stderr)
            return 2
        return 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
