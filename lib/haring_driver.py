"""The driver and model each kind runs on when its settings are saved.

A kind's driver and model are not set unless a saved line names them.
A project's own setup, one full row per kind in <project>/.haring/models, wins over the Haring-wide drivers and models files.
NOT_SET is the one explicit result settle_driver and settle_model return when no line names the setting; shell callers read the same words from the command-line entry.
Haring runs under a Claude Code orchestrator, a Codex CLI orchestrator, a Copilot CLI orchestrator or an Antigravity CLI orchestrator, and the environment names the session: CODEX_SESSION_ID under Codex CLI, COPILOT_AGENT_SESSION_ID under Copilot CLI, CLAUDE_CODE_SESSION_ID under Claude Code and ANTIGRAVITY_CONVERSATION_ID under Antigravity CLI.
When more than one of those four session variables is set, CODEX wins over COPILOT, both win over Claude, and all three win over Antigravity; an OpenCode session, named by OPENCODE_SESSION_ID, counts only when none of the four is set.
Each driver declares three facts here: how it launches (native, headless or both), whether it takes a per-launch effort policy, and whether its live session can receive an answer while the run is still going. A native launch is usable only under its own orchestrator; a headless launch works under any orchestrator; a driver that launches both ways uses its native path under its own orchestrator and may launch headless elsewhere. claude counts as headless, and Claude Code may also start it with its own Agent tool. A driver outside this table is treated as headless when its start program is executable and native otherwise, so a temporary stub driver in a check keeps working.

The shell commands run this file, and haring-meta imports it, so the choice is made in one place.
"""
import os, subprocess, sys

NOT_SET = "not set"
KINDS = ("worker", "qa", "interrogator", "chief")
HARING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DRIVER_FACTS = {
    "opencode": {"launch": "headless", "effort_policy": True,
                 "answers_while_running": True},
    "antigravity-cli": {"launch": "headless", "effort_policy": True,
                        "answers_while_running": True},
    "codex-cli": {"launch": "headless", "effort_policy": True,
                  "answers_while_running": False},
    "claude": {"launch": "headless", "effort_policy": True,
               "answers_while_running": False},
    "codex": {"launch": "native", "effort_policy": False,
              "answers_while_running": False},
    "copilot-cli": {"launch": "both", "effort_policy": False,
                    "answers_while_running": False},
}


def driver_facts(driver, haring=None):
    """The three facts for a driver, falling back for an unregistered test driver."""
    facts = DRIVER_FACTS.get(driver)
    if facts is not None:
        return dict(facts)
    root = haring or HARING
    start = os.path.join(root, "workers", driver, "start") if driver else ""
    headless = bool(start) and os.path.isfile(start) and os.access(start, os.X_OK)
    return {"launch": "headless" if headless else "native",
            "effort_policy": headless,
            "answers_while_running": True}


def launch_mode(driver, haring=None):
    """How a driver launches: native, headless or both."""
    return driver_facts(driver, haring)["launch"]
# The named session variables in precedence order. OpenCode's variable is
# OPENCODE_SESSION_ID and counts only when none of these is set.
SESSION_VARS = (
    ("codex", "CODEX_SESSION_ID"),
    ("copilot-cli", "COPILOT_AGENT_SESSION_ID"),
    ("claude", "CLAUDE_CODE_SESSION_ID"),
    ("antigravity-cli", "ANTIGRAVITY_CONVERSATION_ID"),
)


def named_orchestrator():
    # The orchestrator a session variable names, or None in a plain terminal.
    # When more than one variable is set, CODEX wins over COPILOT, both win over
    # Claude, and all three win over Antigravity.
    for harness, variable in SESSION_VARS:
        if os.environ.get(variable):
            return harness
    return None


def session_harness():
    """The running harness and its session id, or (None, None).

    The four named session variables follow SESSION_VARS order; OpenCode counts only
    when none of the four is set. An Antigravity subagent carries the root conversation
    id in ANTIGRAVITY_ROOT_CONVERSATION_ID, so that id is used when present to keep the
    subagent in the root's job.
    """
    for harness, variable in SESSION_VARS:
        value = os.environ.get(variable)
        if value:
            if harness == "antigravity-cli":
                value = os.environ.get("ANTIGRAVITY_ROOT_CONVERSATION_ID") or value
            return harness, value
    opencode = os.environ.get("OPENCODE_SESSION_ID")
    if opencode:
        return "opencode", opencode
    return None, None


def orchestrator():
    # Which orchestrator session is running, or Claude Code when the environment names none.
    # Adoption, session reporting and the orchestrator guide use this default; driver_unusable_reason uses named_orchestrator.
    return named_orchestrator() or "claude"


def driver_unusable_reason(driver, haring=None):
    """Why a saved driver cannot run its direct path under a named orchestrator, or None.

    Only drivers in the table have a named host restriction; an unknown folder is left
    for the unknown-driver check, as before.
    """
    named = named_orchestrator()
    if named is None or driver == named or driver not in DRIVER_FACTS:
        return None
    mode = launch_mode(driver, haring)
    if mode in ("native", "both"):
        return f"not usable under this orchestrator ({named})"
    return None


def headless_unusable_reason(driver, haring=None):
    """Why a driver cannot run headlessly under this orchestrator, or None when it can."""
    if driver and launch_mode(driver, haring) in ("headless", "both"):
        start = os.path.join(haring or HARING, "workers", driver, "start")
        if os.path.isfile(start) and os.access(start, os.X_OK):
            return None
    return driver_unusable_reason(driver, haring)


def driver_from_file(path, kind):
    """The last driver line for a kind in one drivers file, or None."""
    driver = None
    try:
        with open(path) as f:
            for line in f:
                fields = line.split()
                if not fields or fields[0].startswith("#"):
                    continue
                if len(fields) >= 2 and fields[0] == kind:
                    driver = fields[1]
    except OSError:
        return None
    return driver


def main_checkout(root):
    """The main checkout a linked git worktree belongs to, or root itself."""
    try:
        with open(os.path.join(root, ".git")) as f:
            word, _, git_dir = f.read().strip().partition(" ")
        if word != "gitdir:":
            return root
        git_dir = os.path.join(root, git_dir)
        with open(os.path.join(git_dir, "commondir")) as f:
            common = os.path.normpath(os.path.join(git_dir, f.read().strip()))
    except OSError:
        return root
    return os.path.dirname(common) if os.path.basename(common) == ".git" else root


def project_models_path(root):
    """The file with a project's own setup, which its linked worktrees share."""
    return os.path.join(main_checkout(root), ".haring", "models")


def project_rows(root):
    """A project's own setup as kind -> (driver, model, effort or None).

    Each line is <kind> <driver> <model> [<effort>]. Blank lines, lines whose first word
    starts with # and lines without a model are skipped, and the last line for a kind wins.
    """
    rows = {}
    try:
        with open(project_models_path(root)) as f:
            for line in f:
                fields = line.split()
                if len(fields) >= 3 and fields[0] in KINDS:
                    rows[fields[0]] = (fields[1], fields[2],
                                       fields[3] if len(fields) >= 4 else None)
    except OSError:
        pass
    return rows


def settle_driver(root, haring, kind):
    """A kind's driver and the file that named it, or NOT_SET and None.

    The project's own setup wins, then <haring-root>/drivers.
    """
    row = project_rows(root).get(kind)
    if row:
        return row[0], project_models_path(root)
    return saved_driver(haring, kind)


def role_unusable_reason(root, haring, kind, driver):
    """Why a kind's settled driver cannot run here, or None.

    A role the project sets always starts with haring-agent, so only its headless path counts.
    """
    if kind in project_rows(root):
        return headless_unusable_reason(driver, haring)
    return driver_unusable_reason(driver, haring)


def saved_driver(haring, kind):
    """A kind's driver from <haring-root>/drivers only, with its path, or NOT_SET and None."""
    path = os.path.join(haring, "drivers")
    driver = driver_from_file(path, kind)
    if driver:
        return driver, path
    return NOT_SET, None


def saved_model(haring, worker, kind):
    """A worker and kind's saved model line from <haring-root>/models.

    Returns (model, effort, path) from the models file only. Blank lines and lines whose
    first word starts with # are skipped, a line needs at least three words, the last
    line for the worker and kind wins, and the effort is the fourth word or None. The
    path is returned even when no line matches, so a caller can name the file.
    """
    path = os.path.join(haring, "models")
    model = None
    effort = None
    try:
        with open(path) as f:
            for line in f:
                fields = line.split()
                if not fields or fields[0].startswith("#"):
                    continue
                if len(fields) >= 3 and fields[0] == worker and fields[1] == kind:
                    model = fields[2]
                    effort = fields[3] if len(fields) >= 4 else None
    except OSError:
        pass
    return model, effort, path


def settle_model(haring, worker, kind, root=None):
    """A worker and kind's saved model, effort and source file, or NOT_SET.

    With root, the project's own setup wins when it names this worker for the kind.
    Otherwise the models file's saved line is the only source; an agent file's model: line is never a default.
    The source is the models file path even when no line is found.
    """
    row = project_rows(root).get(kind) if root else None
    if row and row[0] == worker:
        return row[1], row[2], project_models_path(root)
    models_path = os.path.join(haring, "models")
    if not worker or worker == NOT_SET:
        return NOT_SET, None, models_path
    model, effort, models_path = saved_model(haring, worker, kind)
    if model:
        return model, effort, models_path
    return NOT_SET, None, models_path


def supports_effort_policy(haring, worker):
    """Whether a driver can save the orchestrator-decides effort policy."""
    return bool(driver_facts(worker, haring)["effort_policy"])


def answers_while_running(haring, worker):
    """Whether a worker's live session can receive an answer while it is running."""
    return bool(driver_facts(worker, haring)["answers_while_running"])


def effort_levels(haring, worker, model):
    """The effort levels a worker takes for a model, and the source used.

    Returns (levels, source, warning), with levels a space-separated string. When
    workers/<worker>/variants exists it is run with the model; on exit 0 its output is
    the levels and source is its path. When it exists but fails, the effort levels come
    from workers/<worker>/efforts, source is that file, and warning is one line naming
    the model and saying the efforts file was used instead. A worker without a variants
    program uses its efforts file with no warning.
    """
    variants = os.path.join(haring, "workers", worker, "variants")
    efforts = os.path.join(haring, "workers", worker, "efforts")
    warning = ""
    if os.path.exists(variants):
        try:
            run = subprocess.run([variants, model], capture_output=True, text=True,
                                 timeout=60, stdin=subprocess.DEVNULL)
            if run.returncode == 0:
                return " ".join(run.stdout.split()), variants, warning
        except (OSError, subprocess.TimeoutExpired):
            pass
        warning = (f"warning: could not get effort levels for {model} from {variants}; "
                   f"the efforts file {efforts} was used instead.")
    try:
        with open(efforts) as f:
            levels = " ".join(f.read().split())
    except OSError:
        levels = ""
    return levels, efforts, warning


# Which automatic interrogation the setting asks for. orchestrator-only: the
# orchestrator's plan, during planning, and nothing after a worker run. worker-only: each
# finished worker run, when it can be questioned. both: the orchestrator's plan during
# planning, and each finished worker run when it can be questioned. none: no automatic
# interrogation; the client may still ask for one. It lives in the drivers files as one
# line, `interrogate <choice>`, settled like a kind's driver: the project's file, then
# haring's, then the default.
INTERROGATE = ("both", "orchestrator-only", "worker-only", "none")
INTERROGATE_DEFAULT = "orchestrator-only"


def canonical_interrogate(choice):
    """The canonical choice for a stored or typed interrogate value, or None."""
    return choice if choice in INTERROGATE else None


def settle_interrogate(root, haring):
    for path in (os.path.join(root, ".haring", "drivers"),
                 os.path.join(haring, "drivers")):
        when = None
        try:
            with open(path) as f:
                for line in f:
                    fields = line.split()
                    if len(fields) >= 2 and fields[0] == "interrogate":
                        choice = canonical_interrogate(fields[1])
                        if choice:
                            when = choice
        except OSError:
            continue
        if when:
            return when, path
    return INTERROGATE_DEFAULT, None


# Whether QA, the interrogator and the chief run.
# always: the role runs at its own place in the job flow, unless the client says to skip it.
# orchestrator-decides: the orchestrator decides at that place whether the role runs.
# on-demand: the role runs only when the client asks.
# Each setting lives in the drivers files as one line, `<kind>-pass <choice>`, settled like a kind's driver: the job's own choice, then the project's file, then haring's file, then the default.
# The keys are qa-pass, interrogator-pass and chief-pass, never qa, because `qa <driver>` already names the qa kind's driver.
PASS_KINDS = ("qa", "interrogator", "chief")
PASS = ("always", "orchestrator-decides", "on-demand")
PASS_DEFAULT = {
    "qa": "orchestrator-decides",
    "interrogator": "always",
    "chief": "orchestrator-decides",
}
PASS_WORDS = {
    "qa": {
        "always": "one QA pass in every job that produced commits, unless the client says to skip it",
        "orchestrator-decides": "the orchestrator decides after its review whether a QA pass runs",
        "on-demand": "a QA pass only when the client asks",
    },
    "interrogator": {
        "always": "an interrogator at each place the interrogation setting names, unless the client says to skip it",
        "orchestrator-decides": "the orchestrator decides at each place the interrogation setting names whether an interrogator runs",
        "on-demand": "an interrogator only when the client asks",
    },
    "chief": {
        "always": "the chief reviews each plan in every job, unless the client says to skip it",
        "orchestrator-decides": "the orchestrator decides at planning whether the chief reviews the plan",
        "on-demand": "the chief only when the client asks",
    },
}


def canonical_pass(choice):
    """The canonical choice for a stored or typed pass value, or None."""
    return choice if choice in PASS else None


def job_pass(overrides, kind):
    """A job's own choice for a kind from its override map, or None."""
    if not isinstance(overrides, dict):
        return None
    return canonical_pass(overrides.get(kind))


def settle_pass(root, haring, kind, overrides=None):
    """A kind's effective pass choice and its source.

    A job's own choice wins, then the project's drivers file, then haring's, then the
    kind's default. The source is "job" for a job choice, the file that named the value,
    or None for the default.
    """
    override = job_pass(overrides, kind)
    if override:
        return override, "job"
    key = kind + "-pass"
    for path in (os.path.join(root, ".haring", "drivers"),
                 os.path.join(haring, "drivers")):
        choice = None
        try:
            with open(path) as f:
                for line in f:
                    fields = line.split()
                    if len(fields) >= 2 and fields[0] == key:
                        candidate = canonical_pass(fields[1])
                        if candidate:
                            choice = candidate
        except OSError:
            continue
        if choice:
            return choice, path
    return PASS_DEFAULT[kind], None


# The most haring-agent runs that may be live at once in a project. It lives in the
# drivers files as one line, `max-parallel <n>`, settled like a kind's driver: the
# project's file, then haring's, then the default 4. Within a file the last valid line
# wins; a value that is not a whole number of 1 or more, or is too large for the shell's
# integers that bin/haring-agent compares it with, is ignored.
MAX_PARALLEL_DEFAULT = 4


def settle_max_parallel(root, haring):
    for path in (os.path.join(root, ".haring", "drivers"),
                 os.path.join(haring, "drivers")):
        count = None
        try:
            with open(path) as f:
                for line in f:
                    fields = line.split()
                    if len(fields) >= 2 and fields[0] == "max-parallel":
                        candidate = fields[1]
                        if candidate.isascii() and candidate.isdigit() and 1 <= int(candidate) < 2**63:
                            count = int(candidate)
        except OSError:
            continue
        if count:
            return count, path
    return MAX_PARALLEL_DEFAULT, None


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "settle":
        # Print the driver and the file that named it on one line, separated by a tab,
        # with an empty file when not set. Shell callers read it with a tab as the field
        # separator, so a path with spaces stays one field.
        driver, source = settle_driver(
            sys.argv[2], os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            sys.argv[3])
        print(driver + "\t" + (source or ""))
    elif len(sys.argv) == 5 and sys.argv[1] == "unusable":
        print(role_unusable_reason(
            sys.argv[2], os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            sys.argv[3], sys.argv[4]) or "")
    elif len(sys.argv) == 3 and sys.argv[1] == "saved-driver":
        driver, source = saved_driver(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))), sys.argv[2])
        print(driver + "\t" + (source or ""))
    elif len(sys.argv) == 5 and sys.argv[1] == "model":
        haring = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        if sys.argv[4] == "--saved":
            model, effort, source = saved_model(haring, sys.argv[2], sys.argv[3])
        else:
            model, effort, source = settle_model(haring, sys.argv[2], sys.argv[3], sys.argv[4])
        print(model or "")
        print(effort or "")
        print(source or "")
    elif sys.argv[1:] and sys.argv[1] == "model":
        print("usage: haring_driver.py model <worker> <kind> <project>|--saved", file=sys.stderr)
        sys.exit(2)
    elif len(sys.argv) == 3 and sys.argv[1] == "interrogate":
        when, source = settle_interrogate(
            sys.argv[2], os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        print(when + "\t" + (source or ""))
    elif len(sys.argv) == 4 and sys.argv[1] == "pass" and sys.argv[3] in PASS_DEFAULT:
        choice, source = settle_pass(
            sys.argv[2], os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            sys.argv[3])
        print(choice + "\t" + (source or ""))
    elif len(sys.argv) == 3 and sys.argv[1] == "max-parallel":
        count, source = settle_max_parallel(
            sys.argv[2], os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        print(str(count) + "\t" + (source or ""))
    elif len(sys.argv) == 3 and sys.argv[1] == "launch-mode":
        haring = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        print(launch_mode(sys.argv[2], haring))
    elif len(sys.argv) == 3 and sys.argv[1] == "effort-policy":
        haring = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        print("yes" if supports_effort_policy(haring, sys.argv[2]) else "no")
    elif len(sys.argv) == 4 and sys.argv[1] == "levels":
        haring = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        levels, source, warning = effort_levels(haring, sys.argv[2], sys.argv[3])
        print(levels)
        print(source)
        print(warning)
    else:
        print("usage: haring_driver.py model <worker> <kind> <project>|--saved", file=sys.stderr)
        print("       haring_driver.py unusable <project> <kind> <driver>", file=sys.stderr)
        print("       haring_driver.py settle <project> <kind>", file=sys.stderr)
        print("       haring_driver.py saved-driver <kind>", file=sys.stderr)
        print("       haring_driver.py interrogate <project>", file=sys.stderr)
        print("       haring_driver.py pass <project> <kind>", file=sys.stderr)
        print("       haring_driver.py max-parallel <project>", file=sys.stderr)
        print("       haring_driver.py launch-mode <driver>", file=sys.stderr)
        print("       haring_driver.py effort-policy <worker>", file=sys.stderr)
        print("       haring_driver.py levels <worker> <model>", file=sys.stderr)
        sys.exit(2)
