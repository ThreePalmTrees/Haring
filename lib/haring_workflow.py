"""Where a job stands: the workflow record of one orchestrator run.

An orchestrator run holds <orchestrator-run>/workflow-state.json in the shape the owner's spec names:

    {"phase": "planning",
     "planning": {"research", "draft", "challenge", "challengeEvaluation", "chief",
                  "chiefEvaluation", "revisedPlanChallenge", "revisedPlanEvaluation",
                  "finalization", "taskCreation"},
     "implementation": {"execution", "orchestratorReview"},
     "validation": {"qa", "findingsEvaluation", "corrections", "finalReview"},
     "updatedAt": null}

A job may also hold an optional "passes" map with one job-only choice per role, such as {"qa": "on-demand"}.
A record without the map is read as having no job choices, and every write keeps the map it read.

Every step is a plain status: pending, in_progress, completed or skipped. The phase is
planning, implementation, validation or completed. updatedAt is the ISO time of the last
write. Who last set each step lives beside the JSON in
<orchestrator-run>/workflow-state.owners, one "<section.step> orchestrator" or
"<section.step> haring <agent run id>" line, so the JSON keeps the spec's shape and
nothing in it is a count or a report.

The record is made with the orchestrator run. An orchestrator run made before this module gets one
on its first write; a read shows it as every step pending and creates nothing.

Haring observes two steps. A chief launch takes planning.chief and a qa launch takes
validation.qa, under the rule in claim; their report completes the step, under the rule
in complete. A launch after an orchestrator skipped a step takes it, while a step the orchestrator
completed is never taken. An orchestrator write through update always applies and makes the
owner orchestrator, so a late report never replaces a later orchestrator decision. A report
completes a step only when its own run took it, so an older run's report never completes
a step a newer run holds.

    python3 haring_workflow.py init <orchestrator-run folder>
    python3 haring_workflow.py show <orchestrator-run folder>
    python3 haring_workflow.py set <project> [--phase P] [--pass <kind>=<choice>] <section.step>=<status>...
    python3 haring_workflow.py set-job <project> <label|orchestrator-run id> [--phase P] [--pass <kind>=<choice>] <section.step>=<status>...
    python3 haring_workflow.py launch <agent-run folder>

Every write takes an exclusive lock on <orchestrator-run>/workflow-state.lock, reads, applies,
stamps updatedAt, and replaces the file in one move. launched and reported are called
from a launch and from a report, so each catches every error and writes it to standard
error: workflow bookkeeping never reaches the launch or the report beside it.
"""
import contextlib, datetime, fcntl, json, os, sys

import haring_driver
import haring_runs

SECTIONS = {
    "planning": ("research", "draft", "challenge", "challengeEvaluation", "chief",
                 "chiefEvaluation", "revisedPlanChallenge", "revisedPlanEvaluation",
                 "finalization", "taskCreation"),
    "implementation": ("execution", "orchestratorReview"),
    "validation": ("qa", "findingsEvaluation", "corrections", "finalReview"),
}
STEPS = tuple(f"{section}.{step}" for section, steps in SECTIONS.items()
              for step in steps)
STATUSES = ("pending", "in_progress", "completed", "skipped")
PHASES = ("planning", "implementation", "validation", "completed")
# The steps Haring observes rather than the orchestrator: the kind that takes one, and the
# step it takes.
OBSERVED = {"chief": "planning.chief", "qa": "validation.qa"}
USAGE = ("usage: haring_workflow.py init <orchestrator-run folder> | "
         "show <orchestrator-run folder> | set <project> [--phase P] [--pass <kind>=<choice>] <step>=<status>... | "
         "set-job <project> <label|orchestrator-run id> [--phase P] [--pass <kind>=<choice>] <step>=<status>... | "
         "launch <agent-run folder>")
PASS_REMINDERS = {
    "qa": "QA: orchestrator-decides — the summary says in one line whether QA ran and why.",
    "challenger": "Challenger: orchestrator-decides — the summary says in one line whether a challenger ran and why.",
    "chief": "Chief: orchestrator-decides — the summary says in one line whether the chief ran and why.",
    "supervisor": "Supervisor: orchestrator-decides — the summary says in one line whether a supervisor ran and why.",
}


class WorkflowError(Exception):
    """A refusal the command-line entry prints and exits 2 on."""


def state_path(folder):
    return os.path.join(folder, "workflow-state.json")


def owners_path(folder):
    return os.path.join(folder, "workflow-state.owners")


def lock_path(folder):
    return os.path.join(folder, "workflow-state.lock")


def default_state():
    state = {}
    state["phase"] = "planning"
    for section, steps in SECTIONS.items():
        state[section] = {step: "pending" for step in steps}
    state["updatedAt"] = None
    return state


def parent_of(run):
    """The orchestrator-run folder an agent run belongs to, read from its own path.

    A run lives at <orchestrator-run>/agents/<run>, so the parent is that path and never a
    selection that may have moved since: the run keeps the job it started under.
    """
    path = os.path.abspath(run)
    agents, name = os.path.split(path)
    if os.path.basename(agents) != "agents":
        raise WorkflowError(f"not an agent run under an orchestrator run: {path}")
    return os.path.dirname(agents)


def run_id(run):
    return os.path.basename(os.path.abspath(run))


@contextlib.contextmanager
def locked(folder):
    """Hold the orchestrator run's workflow lock for one read and write."""
    fd = os.open(lock_path(folder), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _valid_steps(steps):
    out = {}
    for name, status in steps.items():
        if name not in STEPS:
            raise WorkflowError(f"unknown step: {name} — the steps are: {', '.join(STEPS)}")
        if status not in STATUSES:
            raise WorkflowError(f"bad status for {name}: {status} — "
                                f"the statuses are: {', '.join(STATUSES)}")
        out[name] = status
    return out


def _valid_phase(phase):
    if phase not in PHASES:
        raise WorkflowError(f"bad phase: {phase} — the phases are: {', '.join(PHASES)}")
    return phase


def _read_state(folder):
    """The state file as the spec's shape, or None when it has not been made."""
    try:
        with open(state_path(folder)) as f:
            raw = json.load(f)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        raise WorkflowError(f"cannot read {state_path(folder)}: {exc}")
    if not isinstance(raw, dict):
        raise WorkflowError(f"{state_path(folder)} does not hold an object")
    state = {"phase": _valid_phase(raw.get("phase"))}
    for section, steps in SECTIONS.items():
        values = raw.get(section)
        if not isinstance(values, dict):
            raise WorkflowError(f"{state_path(folder)} has no {section} section")
        state[section] = {}
        for step in steps:
            status = values.get(step)
            if status not in STATUSES:
                raise WorkflowError(f"{state_path(folder)} has a bad {section}.{step}: "
                                    f"{status!r}")
            state[section][step] = status
    stamp = raw.get("updatedAt")
    if stamp is not None and not isinstance(stamp, str):
        raise WorkflowError(f"{state_path(folder)} has a bad updatedAt: {stamp!r}")
    state["updatedAt"] = stamp
    raw_passes = raw.get("passes")
    if raw_passes is not None:
        if not isinstance(raw_passes, dict):
            raise WorkflowError(f"{state_path(folder)} has a bad passes map: {raw_passes!r}")
        passes = {}
        for kind, choice in raw_passes.items():
            if kind not in haring_driver.PASS_KINDS:
                raise WorkflowError(f"{state_path(folder)} has a bad pass kind: {kind!r}")
            if haring_driver.canonical_pass(choice) is None:
                raise WorkflowError(f"{state_path(folder)} has a bad pass value for {kind}: {choice!r}")
            passes[kind] = choice
        state["passes"] = passes
    return state


def pass_overrides(folder):
    """The job's own pass choices, read without writing, or {} when it has none."""
    try:
        state = _read_state(folder)
    except (WorkflowError, OSError):
        return {}
    if not state:
        return {}
    return dict(state.get("passes", {}))


def _read_owners(folder):
    """The owner of each step that has one, as ("orchestrator", None) or ("haring", run id)."""
    owners = {}
    try:
        with open(owners_path(folder)) as f:
            for line in f:
                fields = line.split()
                if len(fields) == 2 and fields[0] in STEPS and fields[1] == "orchestrator":
                    owners[fields[0]] = ("orchestrator", None)
                elif (len(fields) == 3 and fields[0] in STEPS
                      and fields[1] == "haring"):
                    owners[fields[0]] = ("haring", fields[2])
    except OSError:
        pass
    return owners


def _stamp():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def _write_state(folder, state):
    tmp = state_path(folder) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
        f.write("\n")
    os.replace(tmp, state_path(folder))


def _write_owners(folder, owners):
    if not owners:
        return
    tmp = owners_path(folder) + ".tmp"
    with open(tmp, "w") as f:
        for step in STEPS:
            if step not in owners:
                continue
            who, by = owners[step]
            f.write(f"{step} {who}" + (f" {by}" if by else "") + "\n")
    os.replace(tmp, owners_path(folder))


def _read_or_init(folder):
    """The state and owners, making the record when the orchestrator run predates it."""
    state = _read_state(folder)
    if state is not None:
        return state, _read_owners(folder)
    state = default_state()
    _write_state(folder, state)
    return state, {}


def _change(folder, change):
    """Apply a change under the lock and return what it returned.

    change gets the state and owner dicts and edits them in place; a false return means
    the change made no difference, so nothing is stamped or rewritten. An orchestrator run with
    no record still gets one here.
    """
    with locked(folder):
        state, owners = _read_or_init(folder)
        result = change(state, owners)
        if result:
            state["updatedAt"] = _stamp()
            _write_state(folder, state)
            _write_owners(folder, owners)
        return result


def _status(state, step):
    section, name = step.split(".", 1)
    return state[section][name]


def _set(state, step, status):
    section, name = step.split(".", 1)
    state[section][name] = status


def init(folder):
    """Make the record with every step pending and the phase planning, if it is missing."""
    with locked(folder):
        _read_or_init(folder)


def update(folder, steps=None, phase=None, by="orchestrator", passes=None):
    """Apply orchestrator writes and say whether the record was written.

    by is "orchestrator" or ("haring", run id); an orchestrator write always applies and makes the owner orchestrator.
    Unknown step names, statuses, phases and pass choices are errors.
    A pass choice merges into the job's optional passes map, keeping the other choices.
    """
    changes = _valid_steps(steps or {})
    if phase is not None:
        _valid_phase(phase)
    valid_passes = {}
    for kind, choice in (passes or {}).items():
        if kind not in haring_driver.PASS_KINDS:
            raise WorkflowError(f"bad pass kind: {kind} — the kinds are: "
                                f"{', '.join(haring_driver.PASS_KINDS)}\n{USAGE}")
        if haring_driver.canonical_pass(choice) is None:
            raise WorkflowError(f"bad pass value for {kind}: {choice} — the values are: "
                                f"{', '.join(haring_driver.PASS)}\n{USAGE}")
        valid_passes[kind] = choice
    if by == "orchestrator":
        owner = ("orchestrator", None)
    elif (isinstance(by, tuple) and len(by) == 2 and by[0] == "haring" and by[1]):
        owner = ("haring", by[1])
    else:
        raise WorkflowError(f"bad writer: {by!r}")
    if not changes and phase is None and not valid_passes:
        raise WorkflowError("nothing to write: name a step, a phase or a pass")

    def change(state, owners):
        for name, status in changes.items():
            _set(state, name, status)
            owners[name] = owner
        if phase is not None:
            state["phase"] = phase
        if valid_passes:
            state.setdefault("passes", {}).update(valid_passes)
        return True

    return _change(folder, change)


def claim(folder, step, run_id, resumed_from=None):
    """Take an observed step for a run, when Haring's rule lets this run take it.

    It takes the step when the step is pending or skipped, or in_progress with the orchestrator
    as its owner (the orchestrator reopened it), or owned by the run this one continues, or
    completed by an earlier Haring run (a second run of the kind). It never takes a step
    the orchestrator marked completed.
    """
    def change(state, owners):
        status = _status(state, step)
        owner = owners.get(step)
        by_haring = bool(owner) and owner[0] == "haring"
        if status == "completed" and not by_haring:
            return False
        if not (status in ("pending", "skipped")
                or (status == "in_progress" and owner == ("orchestrator", None))
                or (status == "completed" and by_haring)
                or (resumed_from and owner == ("haring", resumed_from))):
            return False
        _set(state, step, "in_progress")
        owners[step] = ("haring", run_id)
        return True

    return _change(folder, change)


def complete(folder, step, run_id):
    """Complete an observed step for its own run, and never for any other writer.

    It completes the step when this run owns it, or when it is pending with no owner (a
    run adopted after it already reported). An orchestrator write to completed or skipped, or
    a newer run's take, is left as it stands.
    """
    def change(state, owners):
        status = _status(state, step)
        owner = owners.get(step)
        if status in ("completed", "skipped"):
            return False
        if not (owner == ("haring", run_id) or (status == "pending" and owner is None)):
            return False
        _set(state, step, "completed")
        owners[step] = ("haring", run_id)
        return True

    return _change(folder, change)


def observed_step(run):
    """The step a run observes, by the kind in its meta, or None.

    read as data: a missing meta, or one with no kind, observes nothing. A queued run,
    whose meta carries a queue key, observes nothing and claims or completes no step.
    """
    kind = None
    queued = False
    try:
        with open(os.path.join(run, "meta")) as f:
            for line in f:
                key, sep, value = line.rstrip("\n").partition("=")
                if not sep:
                    continue
                if key == "kind":
                    kind = value.strip()
                elif key == "queue":
                    queued = True
    except OSError:
        return None
    if queued:
        return None
    return OBSERVED.get(kind)


def resumed_from(run):
    """The run id this run continues, read from its meta, or None."""
    try:
        with open(os.path.join(run, "meta")) as f:
            for line in f:
                key, sep, value = line.rstrip("\n").partition("=")
                if sep and key == "resumed_from":
                    value = value.strip()
                    if len(value) > 1 and value[0] == value[-1] == "'":
                        value = value[1:-1]
                    return os.path.basename(value) if value else None
    except OSError:
        return None
    return None


def _landed(run):
    report = os.path.join(run, "report.json")
    return os.path.exists(report) and os.path.getsize(report) > 0


def _fault(run, exc):
    print(f"haring: workflow state not updated for {run}: {exc}", file=sys.stderr)


def launched(run):
    """Take the observed step for a chief or qa run that is starting or being adopted.

    The step is taken only when the run has not reported yet: a run that reported before
    it was adopted gets its completion from that report instead.
    """
    try:
        step = observed_step(run)
        if not step or _landed(run):
            return False
        return claim(parent_of(run), step, run_id(run), resumed_from(run))
    except Exception as exc:
        _fault(run, exc)
        return False


def reported(run, report):
    """Complete the observed step of a chief or qa run whose report is in place.

    Only a matching report counts: one with structured_output and is_error false. A
    schema failure or a no-answer report leaves the step as it was.
    """
    try:
        step = observed_step(run)
        if not step or report.get("is_error") or "structured_output" not in report:
            return False
        return complete(parent_of(run), step, run_id(run))
    except Exception as exc:
        _fault(run, exc)
        return False


def show(folder):
    """The job's state as lines: the orchestrator-run id and phase, then every step that is
    not pending, in_progress ones first and the rest in the spec's order.

    It only reads: a caller that shows the state, haring-meta above all, makes no file
    and takes no lock. An orchestrator run with no record reads as every step pending.
    """
    state = _read_state(folder) or default_state()
    lines = [f"Job: {os.path.basename(os.path.abspath(folder))} — phase {state['phase']}"]
    shown = []
    for section, steps in SECTIONS.items():
        for step in steps:
            name = f"{section}.{step}"
            if state[section][step] != "pending":
                shown.append((name, state[section][step]))
    shown.sort(key=lambda item: item[1] != "in_progress")
    lines.extend(f"  {name} {status}" for name, status in shown)
    return lines


def parse_set(args):
    """The steps, phase and pass choices of a set invocation, or a WorkflowError."""
    steps, phase, passes = {}, None, {}
    i = 0
    while i < len(args):
        arg = args[i]
        if arg in ("--step", "--phase", "--pass"):
            if i + 1 >= len(args):
                raise WorkflowError(f"{arg} needs a value")
            value = args[i + 1]
            i += 2
        elif arg.startswith("--"):
            raise WorkflowError(f"unknown option: {arg}")
        else:
            value = arg
            i += 1
        if arg == "--phase":
            phase = _valid_phase(value)
            continue
        if arg == "--pass":
            kind, sep, choice = value.partition("=")
            if not sep or not kind:
                raise WorkflowError(
                    f"a pass is <kind>=<always|orchestrator-decides|on-demand>, not {value!r}\n{USAGE}")
            if kind not in haring_driver.PASS_KINDS:
                raise WorkflowError(f"bad pass kind: {kind} — the kinds are: "
                                    f"{', '.join(haring_driver.PASS_KINDS)}\n{USAGE}")
            if haring_driver.canonical_pass(choice) is None:
                raise WorkflowError(f"bad pass value for {kind}: {choice} — the values are: "
                                    f"{', '.join(haring_driver.PASS)}\n{USAGE}")
            passes[kind] = choice
            continue
        name, sep, status = value.partition("=")
        if not sep or not name:
            raise WorkflowError(f"a step is <section.step>=<status>, not {value!r}")
        steps[name] = status
    if not steps and phase is None and not passes:
        raise WorkflowError("nothing to write: name a step, a phase or a pass")
    return steps, phase, passes


def set_current(project, args):
    """Write the session's current job from a --step/--phase/--pass invocation.

    With no session in the environment the write is refused: parent_for would make a
    throwaway orchestrator run, and the state would land where the orchestrator never looks.
    """
    steps, phase, passes = parse_set(args)
    harness, session = haring_runs.harness_session()
    if not session:
        raise WorkflowError("no orchestrator session in the environment, so the write would "
                            "land in a throwaway job. Run it from the orchestrator's session.")
    folder = haring_runs.parent_for(project)
    return update(folder, steps, phase, passes=passes), folder, phase


def set_job(project, label, args):
    """Validate a combined --job write, select the job, and write its workflow record.

    Every step, status, phase, pass value and the orchestrator session are checked before
    selection, so a bad invocation leaves the session's selected job unchanged.
    """
    steps, phase, passes = parse_set(args)
    steps = _valid_steps(steps)
    harness, session = haring_runs.harness_session()
    if not session:
        raise WorkflowError("no orchestrator session in the environment, so the write would "
                            "land in a throwaway job. Run it from the orchestrator's session.")
    if label == "none":
        raise WorkflowError("--job none cannot be combined with --step, --phase or --pass")
    try:
        folder = haring_runs.select(project, label)
    except haring_runs.RunError as exc:
        raise WorkflowError(str(exc))
    update(folder, steps, phase, passes=passes)
    return folder, phase


def qa_lines(project, phase, overrides=None):
    """The pass lines a --step/--phase write prints after the job lines.

    A validation phase prints the effective QA setting on the same QA line haring-meta prints, using the job's choice when it has one.
    A completed phase reminds the summary about each role whose effective choice is orchestrator-decides.
    Other phases print nothing.
    """
    if phase not in ("validation", "completed"):
        return []
    haring = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    if phase == "validation":
        choice, _ = haring_driver.settle_pass(project, haring, "qa", overrides)
        if haring_driver.job_pass(overrides, "qa"):
            saved, _ = haring_driver.settle_pass(project, haring, "qa")
            return [f"QA: {choice} for this job (saved: {saved})"]
        return [f"QA: {choice} ({haring_driver.PASS_WORDS['qa'][choice]})"]
    lines = []
    for kind in haring_driver.PASS_KINDS:
        choice, _ = haring_driver.settle_pass(project, haring, kind, overrides)
        if choice == "orchestrator-decides":
            lines.append(PASS_REMINDERS[kind])
    return lines


def main(argv):
    command = argv[1] if len(argv) > 1 else ""
    try:
        if command == "init" and len(argv) == 3:
            init(argv[2])
            return 0
        if command == "show" and len(argv) == 3:
            print("\n".join(show(argv[2])))
            return 0
        if command == "set" and len(argv) >= 3:
            _, folder, phase = set_current(argv[2], argv[3:])
            print("\n".join(show(folder)))
            try:
                for line in qa_lines(argv[2], phase, pass_overrides(folder)):
                    print(line)
            except Exception as exc:
                print(f"haring: pass line not printed: {exc}", file=sys.stderr)
            return 0
        if command == "set-job" and len(argv) >= 5:
            folder, phase = set_job(argv[2], argv[3], argv[4:])
            print(folder)
            print("\n".join(show(folder)))
            try:
                for line in qa_lines(argv[2], phase, pass_overrides(folder)):
                    print(line)
            except Exception as exc:
                print(f"haring: pass line not printed: {exc}", file=sys.stderr)
            return 0
        if command == "launch" and len(argv) == 3:
            launched(argv[2])
            return 0
    except (WorkflowError, OSError) as exc:
        print(f"haring: {exc}", file=sys.stderr)
        return 2
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
