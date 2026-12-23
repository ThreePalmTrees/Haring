"""Queued Haring tasks: the authoritative record, its dispatcher and control commands.

    python3 lib/haring_queue.py start <kind> <workdir> <task-file>... [options]
    python3 lib/haring_queue.py add <queue> <task-file>... [--at <pos>]
    python3 lib/haring_queue.py remove <queue> <item>
    python3 lib/haring_queue.py move <queue> <item> --to <pos>
    python3 lib/haring_queue.py pause <queue>
    python3 lib/haring_queue.py resume <queue>
    python3 lib/haring_queue.py stop <queue> [--kill]
    python3 lib/haring_queue.py stop-item <queue> <item>
    python3 lib/haring_queue.py continue <queue> <item> <task-file>
    python3 lib/haring_queue.py result <queue> <item> <done|failed_check> --detail <text>
    python3 lib/haring_queue.py challenge <queue> <item> <attempt> [--brief <text>] [--skip <reason>] [--effort <level>]
    python3 lib/haring_queue.py say <queue> <item> "<message>" [--answers <Qn>]
    python3 lib/haring_queue.py say <queue> <item> --noted <Qn>
    python3 lib/haring_queue.py pass-on <queue> <Qn> "<question>"
    python3 lib/haring_queue.py close <queue>
    python3 lib/haring_queue.py claim <queue>
    python3 lib/haring_queue.py status <queue> [--json]
    python3 lib/haring_queue.py wait <queue> [--after <seq>] [--timeout S] [--compact]
    python3 lib/haring_queue.py dispatcher <queue>

bin/haring-agent queue forwards here after its nesting guard. Each queue lives at
<job>/queues/<id>/ and owns one queue.json, written under the queue's flock and replaced
by an atomic rename. A detached dispatcher holds <queue>/dispatcher.lock, touches
<queue>/progress once per pass and <queue>/alive every second. The heartbeat thread ends
the dispatcher when <queue>/progress is older than 300 seconds; the environment variable
HARING_QUEUE_PROGRESS_SECONDS overrides that limit. When a run-owned queue loses its
owner, the dispatcher freezes dispatch and requests stops on running children after a
grace period of 300 seconds; HARING_QUEUE_OWNER_GRACE_SECONDS overrides that grace.

Questions asked by queued runs are read once into numbered queue questions (Q1, Q2, ...)
with state open, passed_on, answered or noted, and each answer has delivery delivered,
not_delivered or unknown. The dispatcher records recovered and final questions before an
attempt turns terminal or the queue drains; queue wait and status show open and passed-on
questions. queue say steers an item's latest attempt or answers/notes a question through
the shared live delivery in lib/haring_say.py, and queue pass-on forwards a question to
the supervisor's own ask.jsonl and pauses dispatch. After every change the queue writes
questions.md from queue.json. An ordinary queue without a supervisor binding keeps its
old question event, record and commands unchanged, with no numbered questions,
questions.md or wait progress. A supervisor-bound queue is handled by a live supervisor
only when supervisor_handles_queue() sees its recorded owner or a live continuation of
it; an orchestrator guardian does not count. When no supervisor handles it, the
orchestrator may use queue say. On wait timeout, queue wait prints up to three new steps
per running item or how long it has been unchanged. For a supervisor caller on a
supervisor-bound queue, wait-steps.json also remembers per supervisor run how much of its
said.jsonl a wait announced and which open questions wait or status listed. queue wait
returns 0 at once with one line saying a message for the supervisor has arrived when
said.jsonl holds more than was announced, and without --after returns 0 at once with its
header when an open question was not listed yet. Each message is announced once and an
open question already listed does not end another wait. A worker queue's pulse choice
comes from --quiet or --no-quiet, else the active profile, else all profiles, else normal,
and the settled choice is recorded once in the queue record and used for all its attempts.
"""

import contextlib, errno, fcntl, glob, json, os, re, shutil, subprocess, sys, tempfile, threading, time, uuid

import haring_driver
import haring_events
import haring_identity
import haring_ignore
import haring_live
import haring_question
import haring_runs
import haring_say
import haring_view
import haring_workflow

HARING = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PROGRESS_LIMIT_ENV = "HARING_QUEUE_PROGRESS_SECONDS"
PROGRESS_LIMIT_DEFAULT = 300.0
OWNER_GRACE_ENV = "HARING_QUEUE_OWNER_GRACE_SECONDS"
OWNER_GRACE_DEFAULT = 300.0
CHALLENGE_START_ENV = "HARING_CHALLENGE_START_SECONDS"
CHALLENGE_START_DEFAULT = 30.0
DISPATCHER_INTERVAL = 0.25
HEARTBEAT_INTERVAL = 1.0
WAIT_POLL_INTERVAL = 0.5
KNOWN_TOOLS = ("read", "glob", "grep", "shell", "edit")
SUPERVISOR_OPERATIONS = ("start", "add", "remove", "continue", "result", "stop-item",
                         "pause", "resume", "stop", "wait", "status", "close", "claim",
                         "challenge", "say", "pass-on")
USAGE = """usage: haring-agent queue start <kind> <workdir> <task-file>... [--driver <name>] [--model M] [--effort L] [--tools T] [--data] [--untrusted-instructions] [--quiet|--no-quiet] [--parallel N] [--continuations FILE]
       haring-agent queue add <queue> <task-file>... [--at <pos>] [--tools T]
       haring-agent queue remove <queue> <item>
       haring-agent queue move <queue> <item> --to <pos>
       haring-agent queue pause <queue>
       haring-agent queue resume <queue>
       haring-agent queue stop <queue> [--kill]
       haring-agent queue stop-item <queue> <item>
       haring-agent queue continue <queue> <item> <task-file>
       haring-agent queue result <queue> <item> <done|failed_check> --detail <text>
       haring-agent queue challenge <queue> <item> <attempt> [--brief <text>] [--skip <reason>] [--effort <level>]
       haring-agent queue say <queue> <item> "<message>" [--answers <Qn>]
       haring-agent queue say <queue> <item> --noted <Qn>
       haring-agent queue pass-on <queue> <Qn> "<question>"
       haring-agent queue close <queue>
       haring-agent queue claim <queue>
       haring-agent queue status <queue> [--json]
       haring-agent queue wait <queue> [--after <seq>] [--timeout S] [--compact]"""


class QueueError(Exception):
    """A refusal printed to standard error with the command's exit code."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def canonical(path):
    """Canonical absolute path used for bindings and run identities."""
    return os.path.realpath(os.path.abspath(path))


def caller_info():
    """The current caller's verified identity, or an orchestrator fallback."""
    try:
        info = haring_identity.caller()
    except Exception as exc:
        if os.environ.get("HARING_SUPERVISOR_SESSION") or os.environ.get("HARING_SUPERVISOR_AGENT"):
            raise QueueError(f"the native supervisor marker did not verify: {exc}")
        info = {"kind": "orchestrator", "run": None, "project": None, "job": None}
    if info.get("kind") == "invalid_supervisor":
        raise QueueError("the native supervisor marker did not verify: "
                         f"{info.get('error') or 'invalid marker'}")
    return info


def current_identity():
    """The owner token for this caller: the marked run, native supervisor, else orchestrator."""
    info = caller_info()
    if info.get("kind") == "supervisor" and info.get("run"):
        return info["run"]
    return os.environ.get("HARING_NESTED") or "orchestrator"


def owner_matches(owner, identity):
    """Whether an owner token names this caller."""
    if not owner:
        return False
    if owner == identity:
        return True
    if owner == "orchestrator" or identity == "orchestrator":
        return False
    try:
        return canonical(owner) == canonical(identity)
    except OSError:
        return os.path.abspath(owner) == os.path.abspath(identity)


def parse_queue_tools(value, label="--tools"):
    """Canonical comma list of neutral tools, refusing empty or unknown names."""
    try:
        return haring_identity.parse_tools(value)
    except haring_identity.IdentityError as exc:
        raise QueueError(f"{label}: {exc}")


def supervisor_worker_tools(run):
    """The permitted child tool names recorded on a supervisor run."""
    if not run or not os.path.isdir(run):
        raise QueueError("supervisor run is missing, so its worker_tools cannot be read")
    meta = haring_identity.read_meta(run)
    if meta.get("kind") != "supervisor":
        raise QueueError(f"run is not a supervisor: {run}")
    value = meta.get("worker_tools")
    if not value:
        raise QueueError("supervisor has no worker_tools yet; the orchestrator must run "
                         "haring-agent supervisor-tools <run> <tools> first")
    try:
        return haring_identity.parse_tools(value)
    except haring_identity.IdentityError as exc:
        raise QueueError(f"supervisor worker_tools are invalid: {exc}")


def check_child_tools(driver, kind, tools, workdir, label="--tools"):
    """Refuse a missing list, tools outside a driver's support, or a driver without tools."""
    if not tools:
        raise QueueError(f"{label} needs an explicit non-empty comma list of tools")
    tools_file = os.path.join(HARING, "workers", driver, "tools")
    if not os.path.isfile(tools_file):
        raise QueueError(f"the {driver} child driver does not support {label}")
    with open(tools_file) as f:
        supported = f.read().split()
    for name in tools.split(","):
        if name not in supported:
            raise QueueError(f"the {driver} child driver does not support tool: {name} "
                             f"(supports: {' '.join(supported)})")


def check_tools_against_supervisor(info, tools_text, label="--tools"):
    """Refuse a child tool list that is missing or outside the supervisor's worker_tools."""
    allowed = supervisor_worker_tools(info.get("run"))
    try:
        requested = haring_identity.parse_tools(tools_text)
    except haring_identity.IdentityError as exc:
        raise QueueError(f"{label}: {exc}")
    outside = [name for name in requested if name not in allowed]
    if outside:
        raise QueueError(f"{label} is outside this supervisor's worker_tools: "
                         f"{', '.join(outside)} (allowed: {', '.join(allowed)})")
    return ",".join(requested)


def check_supervisor_command(command, info):
    """Apply the supervisor operation allowlist and worker_tools requirement early."""
    if info.get("kind") != "supervisor":
        return
    if command not in SUPERVISOR_OPERATIONS:
        raise QueueError(f"a supervisor may call only these queue operations: "
                         f"{', '.join(SUPERVISOR_OPERATIONS)}; refused {command}")
    supervisor_worker_tools(info.get("run"))


def validate_supervisor_binding(record):
    """Return a queue's immutable supervisor binding after checking its shape and root."""
    binding = record.get("supervisor_binding")
    if not isinstance(binding, dict):
        raise QueueError("queue has no supervisor binding")
    project = canonical(binding.get("project") or "")
    job = canonical(binding.get("job") or "")
    supervisor_run = canonical(binding.get("supervisor_run") or "")
    supervisor_root = canonical(binding.get("supervisor_root") or "")
    if not project or project != canonical(record.get("project") or ""):
        raise QueueError("supervisor binding project does not match the queue record")
    if not job or job != canonical(record.get("job") or ""):
        raise QueueError("supervisor binding job does not match the queue record")
    run_prefix = canonical(job).rstrip(os.sep) + os.sep + "agents" + os.sep
    if not supervisor_run.startswith(run_prefix) or not supervisor_root.startswith(run_prefix):
        raise QueueError("supervisor binding run is outside the bound job")
    if canonical(haring_identity.chain_root(supervisor_run, project)) != supervisor_root:
        raise QueueError("supervisor binding root is not the original root of its run chain")
    return {"project": project, "job": job,
            "supervisor_run": supervisor_run, "supervisor_root": supervisor_root}


def check_supervisor_binding(record, info, command):
    """Refuse a supervisor acting on a queue outside its immutable binding."""
    if info.get("kind") != "supervisor":
        return
    if not isinstance(record.get("supervisor_binding"), dict):
        raise QueueError(f"queue has no supervisor binding; refusing supervisor {command}")
    binding = validate_supervisor_binding(record)
    run = info.get("run")
    if not run:
        raise QueueError(f"supervisor {command} needs a verified supervisor run")
    if info.get("project") and canonical(info["project"]) != binding["project"]:
        raise QueueError("supervisor caller project does not match the queue binding")
    if info.get("job") and canonical(info["job"]) != binding["job"]:
        raise QueueError("supervisor caller job does not match the queue binding")
    if not haring_identity.chain_reaches(run, binding["supervisor_root"], binding["project"]):
        raise QueueError("supervisor caller is not the bound root or an authorized continuation")


def make_supervisor_binding(info):
    """The immutable binding a supervisor-owned queue records at creation."""
    run = info.get("run")
    if not run:
        raise QueueError("supervisor identity has no run folder")
    root = info.get("root") or haring_identity.chain_root(run)
    project = info.get("project")
    job = info.get("job")
    if not project or not job:
        raise QueueError("supervisor identity has no project or job")
    return {
        "project": canonical(project),
        "job": canonical(job),
        "supervisor_run": canonical(run),
        "supervisor_root": canonical(root),
    }


def owner_entitled(record, run):
    """Whether a run is the bound root or a continuation whose chain reaches it."""
    binding = record.get("supervisor_binding")
    if not isinstance(binding, dict):
        return True
    if not run or run == "orchestrator":
        return False
    root = binding.get("supervisor_root")
    project = binding.get("project") or record.get("project")
    if not root or not project:
        return False
    run = canonical(run)
    if not run.startswith(canonical(project).rstrip(os.sep) + os.sep):
        return False
    return haring_identity.chain_reaches(run, root, project)


def supervisor_guardian_active(record):
    """Whether the orchestrator holds a supervisor-bound queue as explicit guardian."""
    return (isinstance(record.get("supervisor_binding"), dict)
            and record.get("owner") == "orchestrator"
            and bool(record.get("supervisor_guardian")))


def supervisor_bound_owner_live(record):
    """Whether a supervisor-bound queue has a live entitled owner or orchestrator guardian."""
    binding = record.get("supervisor_binding")
    if not isinstance(binding, dict):
        return True
    if supervisor_guardian_active(record):
        return True
    owner = record.get("owner")
    if not owner_entitled(record, owner):
        return False
    if owner_is_lost(record.get("project"), owner):
        return False
    return True


def supervisor_handles_queue(record):
    """Whether a live supervisor handles this queue: its recorded owner or a live continuation.

    Ordinary queues and supervisor-bound queues held by an orchestrator guardian have no
    live supervisor handling them. A recorded owner counts while it is an entitled
    supervisor run that is alive or has a live continuation naming it.
    """
    if not isinstance(record.get("supervisor_binding"), dict):
        return False
    if supervisor_guardian_active(record):
        return False
    owner = record.get("owner")
    if not owner or owner == "orchestrator":
        return False
    if not owner_entitled(record, owner):
        return False
    if owner_is_lost(record.get("project"), owner):
        return False
    if haring_identity.read_meta(owner).get("kind") != "supervisor":
        return False
    return True


def queue_supervisor_worker_tools(record):
    """The worker_tools from the live entitled owner or the bound root."""
    binding = record.get("supervisor_binding")
    if not isinstance(binding, dict):
        return None
    candidates = [record.get("owner"), binding.get("supervisor_run"),
                  binding.get("supervisor_root")]
    for run in candidates:
        if run and os.path.isdir(run):
            value = haring_identity.read_meta(run).get("worker_tools")
            if value:
                return haring_identity.parse_tools(value)
    raise QueueError("supervisor binding has no worker_tools permission")


def continuation_claim_hint(record, identity):
    """A refusal hint naming queue claim for an entitled supervisor continuation."""
    if identity == "orchestrator" or not isinstance(record.get("supervisor_binding"), dict):
        return ""
    if not owner_entitled(record, identity):
        return ""
    queue_name = record.get("id") or "queue"
    return f" A continued supervisor must first run: haring-agent queue claim {queue_name}"


def check_owner(record, command, identity):
    """Refuse a control the caller does not own; pause, resume, stop and claim keep orchestrator power."""
    owner = record.get("owner")
    ownerless = owner is None or owner == ""
    if command == "claim":
        if not ownerless:
            raise QueueError(f"queue already has an owner ({owner}); claim works only on a queue with no owner.")
        return
    if identity == "orchestrator":
        if command in ("pause", "resume", "stop", "stop-item"):
            return
        if owner != "orchestrator":
            raise QueueError(f"only the queue owner can run {command}; this queue is owned by {owner or 'nobody'}.")
        return
    if ownerless or not owner_matches(owner, identity):
        raise QueueError(f"only the queue owner can run {command}; this queue is owned by {owner or 'nobody'}."
                         + continuation_claim_hint(record, identity))


@contextlib.contextmanager
def queue_lock(queue_dir):
    """Hold the queue's flock for one short read-modify-write."""
    lock_path = os.path.join(queue_dir, "queue.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def load_record(queue_dir):
    """Read the queue record."""
    path = os.path.join(queue_dir, "queue.json")
    try:
        with open(path) as f:
            record = json.load(f)
    except (OSError, ValueError) as exc:
        raise QueueError(f"cannot read queue record {path}: {exc}", 1)
    if not isinstance(record, dict):
        raise QueueError(f"queue record {path} is not a JSON object", 1)
    return record


def append_event(record, event_type, message="", **fields):
    """Append one numbered event and return it."""
    events = record.setdefault("events", [])
    seq = max([int(event.get("seq", 0)) for event in events] or [0]) + 1
    event = {"seq": seq, "at": time.time(), "type": event_type}
    if message:
        event["message"] = message
    event.update(fields)
    events.append(event)
    return event


def set_attempt_state(record, item, attempt, new_state, message=None, **extra):
    """Set one attempt's state and append an event for every state change."""
    old_state = attempt.get("state")
    now = time.time()
    attempt["state"] = new_state
    attempt["updated_at"] = now
    if old_state is not None and old_state == new_state:
        return False
    if message is None:
        message = f"{item.get('id')} attempt {attempt.get('id')} {new_state}"
    fields = {"item": item.get("id"), "attempt": attempt.get("id"), "state": new_state}
    if old_state is not None:
        fields["previous"] = old_state
    if attempt.get("run"):
        fields["run"] = attempt.get("run")
    if attempt.get("launch_error"):
        fields["launch_error"] = attempt.get("launch_error")
    fields.update(extra)
    append_event(record, "attempt_state", message, **fields)
    return True


def save_record_locked(queue_dir, record):
    """Bump the revision and atomically replace queue.json under the flock."""
    now = time.time()
    record["revision"] = int(record.get("revision") or 0) + 1
    record["updated_at"] = now
    path = os.path.join(queue_dir, "queue.json")
    fd, tmp = tempfile.mkstemp(prefix=".queue.", suffix=".tmp", dir=queue_dir)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(record, f, indent=2)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if isinstance(record.get("supervisor_binding"), dict):
        write_questions_md(queue_dir, record)
    return record


QUESTION_STATES = ("open", "passed_on", "answered", "noted")
DELIVERY_STATES = ("delivered", "not_delivered", "unknown")


def iso_time(epoch):
    """An epoch time in the UTC ISO form the queue files show."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(float(epoch)))


def write_questions_md(queue_dir, record):
    """Write <queue>/questions.md from the queue record after every change."""
    lines = [f"# Questions for queue {record.get('id') or os.path.basename(queue_dir)}", ""]
    questions = record.get("questions") or []
    if not questions:
        lines.append("No questions.")
    for question in questions:
        lines.append(f"## {question.get('id')}")
        lines.append(f"- item: {question.get('item')}")
        lines.append(f"- attempt: {question.get('attempt')}")
        lines.append(f"- run: {question.get('run') or '-'}")
        lines.append(f"- asked: {iso_time(question.get('asked_at') or 0)}")
        lines.append(f"- source offset: {question.get('source_offset')}")
        lines.append(f"- event: {question.get('event')}")
        lines.append(f"- state: {question.get('state')}")
        lines.append(f"- question: {question.get('question') or ''}")
        if question.get("state") == "passed_on" or question.get("passed_on_at"):
            passed = question.get("passed_question") or question.get("question") or ""
            lines.append(f"- passed on: {iso_time(question.get('passed_on_at') or 0)} "
                         f"by {question.get('passed_on_by') or 'unknown'}: {passed}")
        else:
            lines.append("- passed on: no")
        if question.get("answer") is not None:
            lines.append(f"- answer: {question.get('answer')}")
            lines.append(f"- answered: {iso_time(question.get('answered_at') or 0)} "
                         f"by {question.get('answered_by') or 'unknown'}")
            lines.append(f"- delivery: {question.get('delivery') or '-'}")
            if question.get("delivery_error"):
                lines.append(f"- delivery error: {question.get('delivery_error')}")
        else:
            lines.append("- answer: -")
            lines.append(f"- delivery: {question.get('delivery') or '-'}")
        if question.get("noted_at") is not None:
            lines.append(f"- noted: {iso_time(question.get('noted_at') or 0)} "
                         f"by {question.get('noted_by') or 'unknown'}")
        lines.append("")
    steerings = record.get("steerings") or []
    lines.append("## Steering messages")
    if not steerings:
        lines.append("None.")
    for steering in steerings:
        lines.append(f"- {iso_time(steering.get('at') or 0)} "
                     f"item {steering.get('item')} attempt {steering.get('attempt')} "
                     f"run {steering.get('run') or '-'}: {steering.get('message')}")
    text = "\n".join(lines) + "\n"
    path = os.path.join(queue_dir, "questions.md")
    fd, tmp = tempfile.mkstemp(prefix=".questions.", suffix=".tmp", dir=queue_dir)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def find_question(record, ref):
    """Find one queue question by its stable Qn id."""
    wanted = str(ref or "").strip().upper()
    for question in record.get("questions") or []:
        if str(question.get("id") or "").upper() == wanted:
            return question
    raise QueueError(f"no such question: {ref}")


def next_question_id(record):
    """The next stable question id in the queue, Q1, Q2, ..."""
    highest = 0
    for question in record.get("questions") or []:
        match = re.fullmatch(r"Q(\d+)", str(question.get("id") or ""))
        if match:
            highest = max(highest, int(match.group(1)))
    return f"Q{highest + 1}"


def question_lines(record, states=("open", "passed_on")):
    """Lines for every question in the given states, open and passed-on by default."""
    lines = []
    for question in record.get("questions") or []:
        if question.get("state") not in states:
            continue
        line = (f"  {question.get('id')} item {question.get('item')} "
                f"attempt {question.get('attempt')} {question.get('state')}: "
                f"{question.get('question') or ''}")
        if question.get("state") == "passed_on":
            passed = question.get("passed_question") or ""
            if passed and passed != question.get("question"):
                line += f" (passed on as: {passed})"
        lines.append(line)
    return lines


def open_or_passed_questions(record, item_id=None):
    """Questions still open or passed on, optionally only for one item."""
    found = []
    for question in record.get("questions") or []:
        if question.get("state") not in ("open", "passed_on"):
            continue
        if item_id is not None and str(question.get("item")) != str(item_id):
            continue
        found.append(question)
    return found


def question_label(question):
    """A short label naming a question's id, item and state."""
    return (f"{question.get('id')} ({question.get('item')} "
            f"attempt {question.get('attempt')}, {question.get('state')})")


def unresolved_questions(record):
    """Questions still open, or passed on with no answer yet."""
    found = []
    for question in record.get("questions") or []:
        if question.get("state") == "open":
            found.append(question)
        elif question.get("state") == "passed_on" and not question.get("answer"):
            found.append(question)
    return found


def scan_queue_questions(queue_dir):
    """Take unread ask.jsonl lines into a supervisor-bound queue under its lock.

    Returns the queue record after the scan, or None when the record cannot be read.
    Ordinary queues are left untouched.
    """
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        if not isinstance(record.get("supervisor_binding"), dict):
            return record
        if scan_questions_locked(queue_dir, record):
            save_record_locked(queue_dir, record)
        return record


def detail_names_question(detail, qid):
    """Whether a result detail names one question id as a separate token."""
    pattern = r"(?<![A-Za-z0-9])" + re.escape(str(qid)) + r"(?![A-Za-z0-9])"
    return re.search(pattern, str(detail or ""), re.IGNORECASE) is not None


def resolve_queue_arg(arg):
    """Resolve a queue id or folder through lib/haring_runs.py."""
    try:
        return haring_runs.resolve_queue(arg, os.getcwd())
    except haring_runs.RunError as exc:
        raise QueueError(str(exc), 2)


def copy_task(queue_dir, item_id, source):
    """Copy one task file into the queue folder and return its path relative to the queue."""
    tasks_dir = os.path.join(queue_dir, "tasks")
    os.makedirs(tasks_dir, exist_ok=True)
    base = os.path.basename(source) or "task.md"
    name = f"{item_id}-{base}"
    target = os.path.join(tasks_dir, name)
    shutil.copyfile(source, target)
    return os.path.join("tasks", name)


def find_item(record, ref):
    """Find an item by exact id, or by its number without the item- prefix."""
    for item in record.get("items", []):
        if item.get("id") == ref:
            return item
    if str(ref).isdigit():
        alt = f"item-{ref}"
        for item in record.get("items", []):
            if item.get("id") == alt:
                return item
    raise QueueError(f"no such item: {ref}")


def next_item_number(record):
    """The next item number, never reused within a queue."""
    highest = 0
    for item in record.get("items", []):
        identity = str(item.get("id", ""))
        if identity.startswith("item-") and identity[5:].isdigit():
            highest = max(highest, int(identity[5:]))
    return highest + 1


def next_queue_attempt_id(record):
    """The next attempt id across the whole queue, so attempt lock names stay unique."""
    highest = 0
    for item in record.get("items", []):
        for attempt in item.get("attempts", []):
            identity = attempt.get("id", 0)
            if isinstance(identity, int):
                highest = max(highest, identity)
            elif str(identity).isdigit():
                highest = max(highest, int(identity))
    return highest + 1


def ensure_not_closed(record):
    """Refuse edits to a closed queue."""
    if record.get("state") == "closed":
        raise QueueError("queue is closed and cannot be edited")


def queue_job(project, info=None):
    """The orchestrator-run folder this caller's queue belongs to."""
    info = info or caller_info()
    if info.get("kind") == "supervisor" and info.get("job"):
        return canonical(info["job"])
    nested = os.environ.get("HARING_NESTED") or ""
    if nested and "/.haring/runs/" in nested and "/agents/" in nested:
        parent = nested.split("/agents/", 1)[0]
        if os.path.isdir(parent):
            return os.path.abspath(parent)
    return haring_runs.parent_for(project)


def settle_launch(kind, workdir, task_file, driver, model, effort, tools, data,
                  untrusted_instructions, cwd, pulse=None):
    """Run haring-agent's launch checks once and return its settled settings."""
    command = [os.path.join(HARING, "bin", "haring-agent"), kind, workdir, task_file]
    if driver is not None:
        command += ["--driver", driver]
    if model is not None:
        command += ["--model", model]
    if effort is not None:
        command += ["--effort", effort]
    if tools is not None:
        command += ["--tools", tools]
    if data:
        command.append("--data")
    if untrusted_instructions:
        command.append("--untrusted-instructions")
    if pulse == "quiet":
        command.append("--quiet")
    elif pulse == "normal":
        command.append("--no-quiet")
    env = dict(os.environ)
    for key in ("HARING_NESTED", "HARING_ALLOW_NESTING", "MAX_PARALLEL_WORKERS",
                "HARING_QUEUE_ITEM", "HARING_QUEUE_SETTLE",
                "HARING_SUPERVISOR_SESSION", "HARING_SUPERVISOR_AGENT"):
        env.pop(key, None)
    env["HARING_QUEUE_SETTLE"] = "1"
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)


def require_fresh_pulse(project):
    """Refuse a command that starts a dispatcher unless a fresh pulse watches the project."""
    pulse_file = os.path.join(project, ".haring", "pulse")
    if not haring_live.fresh(pulse_file):
        raise QueueError("refused: nobody is watching this queue's project; a fresh "
                         f"haring-pulse is needed ({pulse_file} is missing or stale). "
                         f"Start it again: haring-pulse {project}")


def live_headless_supervisor_count(project):
    """Live headless supervisor runs in a project, which count against the cap."""
    count = 0
    for meta_path in glob.glob(os.path.join(project, ".haring", "runs", "*", "agents", "*", "meta")):
        fields = {}
        try:
            with open(meta_path) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep:
                        fields[key] = value.strip().strip("'")
        except OSError:
            continue
        if fields.get("kind") != "supervisor" or not str(fields.get("pid") or "").isdigit():
            continue
        run = os.path.dirname(meta_path)
        if haring_live.fresh(os.path.join(run, "alive")):
            count += 1
    return count


def valid_continuation_source(source, kind, project, job, driver):
    """Validate one post-review continuation source run and return its meta."""
    meta = haring_identity.read_meta(source)
    if meta.get("kind") != kind:
        raise QueueError(f"continuation source {source} is {meta.get('kind') or 'unknown'}, not {kind}")
    if haring_runs.project_of_run(source) != canonical(project):
        raise QueueError(f"continuation source {source} is not in the queue project")
    source_job = haring_identity.job_of_run(source)
    if not source_job or canonical(source_job) != canonical(job):
        raise QueueError(f"continuation source {source} is not in the queue job")
    report_path = os.path.join(source, "report.json")
    if not os.path.isfile(report_path) or os.path.getsize(report_path) == 0:
        raise QueueError(f"continuation source {source} has no report")
    try:
        with open(report_path) as f:
            report = json.load(f)
    except (OSError, ValueError) as exc:
        raise QueueError(f"continuation source {source} report is unreadable: {exc}")
    if not isinstance(report, dict) or report.get("is_error") is True \
            or report.get("structured_output") is None:
        raise QueueError(f"continuation source {source} has no successful structured report")
    source_driver = meta.get("worker") or "opencode"
    if source_driver != driver:
        raise QueueError(f"continuation source {source} uses driver {source_driver}, "
                         f"but the queue uses driver {driver}")
    return meta


def parse_start(args):
    """Parse start arguments and its launch options."""
    options = {"driver": None, "model": None, "effort": None, "tools": None, "data": False,
               "untrusted_instructions": False, "parallel": None,
               "continuations": None, "pulse": None}
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--driver", "--model", "--effort", "--tools", "--parallel", "--continuations"):
            if index + 1 >= len(args):
                raise QueueError(f"{arg} needs a value")
            value = args[index + 1]
            if arg == "--parallel":
                if not (value.isascii() and value.isdigit() and 1 <= int(value) < 2**63):
                    raise QueueError("--parallel must be a whole number of 1 or more")
                options["parallel"] = int(value)
            elif arg == "--driver":
                options["driver"] = value
            elif arg == "--model":
                options["model"] = value
            elif arg == "--effort":
                options["effort"] = value
            elif arg == "--tools":
                options["tools"] = value
            else:
                options["continuations"] = value
            index += 2
            continue
        if arg == "--data":
            options["data"] = True
        elif arg == "--untrusted-instructions":
            options["untrusted_instructions"] = True
        elif arg == "--quiet":
            options["pulse"] = "quiet"
        elif arg == "--no-quiet":
            options["pulse"] = "normal"
        elif arg.startswith("-"):
            raise QueueError(f"unknown argument: {arg}")
        else:
            positional.append(arg)
        index += 1
    if len(positional) < 2 or (len(positional) < 3 and options["continuations"] is None):
        raise QueueError("start needs a kind, a workdir and at least one task file")
    return positional[0], positional[1], positional[2:], options


def cmd_start(args):
    """Create a queue record and print its folder."""
    kind, workdir, task_files, options = parse_start(args)
    if kind not in ("worker", "qa"):
        raise QueueError(f"queue start supports worker and qa only, not {kind}")
    if options["pulse"] is not None and kind != "worker":
        raise QueueError("--quiet and --no-quiet are only for worker queues")
    cwd = os.getcwd()
    info = caller_info()
    supervisor = info.get("kind") == "supervisor"
    identity = current_identity()
    if options["continuations"] is not None and info.get("kind") not in ("orchestrator", "supervisor"):
        raise QueueError("--continuations needs an orchestrator-authorized caller")
    if options["tools"] is not None:
        options["tools"] = ",".join(parse_queue_tools(options["tools"]))
    if supervisor:
        if options["tools"] is None:
            raise QueueError("queue start from a supervisor needs an explicit --tools list")
        options["tools"] = check_tools_against_supervisor(info, options["tools"])
    continuation_map = {}
    if options["continuations"] is not None:
        map_path = os.path.abspath(options["continuations"])
        try:
            with open(map_path) as f:
                raw_map = json.load(f)
        except (OSError, ValueError) as exc:
            raise QueueError(f"cannot read continuation map {map_path}: {exc}")
        if not isinstance(raw_map, dict) or not all(
                isinstance(key, str) and isinstance(value, str)
                for key, value in raw_map.items()):
            raise QueueError("--continuations needs a JSON object mapping task files to source runs")
        resolved_map = {}
        for key, value in raw_map.items():
            resolved_key = canonical(os.path.join(cwd, key) if not os.path.isabs(key) else key)
            if resolved_key in resolved_map:
                raise QueueError(f"continuation map names one task file twice: {key}")
            resolved_map[resolved_key] = value
        if task_files:
            for task_file in task_files:
                key = canonical(task_file)
                if key not in resolved_map:
                    raise QueueError(f"continuation map has no source run for task file: {task_file}")
            if len(resolved_map) != len(task_files):
                raise QueueError("continuation map has task files not named on the command line")
        else:
            task_files = list(raw_map.keys())
            if not task_files:
                raise QueueError("continuation map is empty")
        continuation_map = resolved_map
    elif len(task_files) < 1:
        raise QueueError("start needs at least one task file")
    sources = [os.path.abspath(os.path.join(cwd, task_file) if not os.path.isabs(task_file) else task_file)
               for task_file in task_files]
    for source in sources:
        if not os.path.isfile(source):
            raise QueueError(f"no such task file: {source}")
    result = settle_launch(kind, workdir, task_files[0], options["driver"], options["model"],
                           options["effort"], options["tools"], options["data"],
                           options["untrusted_instructions"], cwd, options["pulse"])
    if result.stderr:
        sys.stderr.write(result.stderr)
    if result.returncode != 0:
        if result.stdout:
            sys.stderr.write(result.stdout)
        return result.returncode or 1
    try:
        settled = json.loads(result.stdout)
    except ValueError as exc:
        raise QueueError(f"haring-agent did not print settled settings: {exc}", 1)
    cap = int(settled["max_parallel"])
    parallel = options["parallel"]
    in_order = supervisor and parallel is None
    if supervisor:
        if parallel is None:
            parallel = 1
    else:
        if parallel is not None and parallel > cap:
            raise QueueError(f"--parallel {parallel} cannot exceed the project cap of {cap}")
        if parallel is None:
            parallel = cap
    project = settled["project"]
    workdir = settled["workdir"]
    job = queue_job(project, info)
    if supervisor:
        if canonical(project) != canonical(info.get("project") or ""):
            raise QueueError("supervisor queue project does not match the supervisor project")
        if canonical(job) != canonical(info.get("job") or ""):
            raise QueueError("supervisor queue job does not match the supervisor job")
        headless = live_headless_supervisor_count(project)
        if cap <= headless:
            raise QueueError(f"supervisor queue refused: project cap {cap} leaves no child slot "
                             f"beside {headless} live headless supervisor(s)")
    continuation_sources = []
    if options["continuations"] is not None:
        for source in sources:
            value = continuation_map[canonical(source)]
            try:
                source_run = haring_runs.resolve_run(value, cwd)
            except haring_runs.RunError as exc:
                raise QueueError(f"bad continuation source for {source}: {exc}")
            meta = valid_continuation_source(source_run, kind, project, job,
                                             settled["driver"])
            inherited = meta.get("tools") or ""
            if supervisor:
                if not inherited:
                    raise QueueError(f"continuation source {source_run} has no pinned tools")
                inherited = check_tools_against_supervisor(info, inherited)
            elif inherited:
                inherited = ",".join(parse_queue_tools(inherited))
            check_child_tools(settled["driver"], kind, inherited, settled.get("workdir") or workdir)
            continuation_sources.append(canonical(source_run))
    require_fresh_pulse(project)
    haring_ignore.ignore_folder(project)
    queues_dir = os.path.join(job, "queues")
    os.makedirs(queues_dir, exist_ok=True)
    base = time.strftime("%Y-%m-%d-%H%M%S", time.localtime()) + f"-{os.getpid()}"
    suffix = 1
    while True:
        queue_id = base if suffix == 1 else f"{base}-{suffix}"
        queue_dir = os.path.join(queues_dir, queue_id)
        try:
            os.mkdir(queue_dir)
            break
        except FileExistsError:
            suffix += 1
    try:
        now = time.time()
        items = []
        next_attempt = 1
        for number, source in enumerate(sources, 1):
            item_id = f"item-{number}"
            task = copy_task(queue_dir, item_id, source)
            item = {"id": item_id, "state": "waiting", "task": task,
                    "created_at": now, "updated_at": now, "attempts": []}
            if supervisor:
                item["tools"] = settled["tools"] or ""
            if continuation_sources:
                source_run = continuation_sources[number - 1]
                inherited = haring_identity.read_meta(source_run).get("tools") or ""
                attempt = {"id": next_attempt, "state": "waiting", "run": None,
                           "result": None, "launch_error": None, "correction": False,
                           "continue_from": source_run, "tools": inherited,
                           "created_at": now, "updated_at": now,
                           "ask_pos": 0, "ask_count": 0}
                next_attempt += 1
                item["attempts"].append(attempt)
                item["tools"] = inherited
                item["continuation_from"] = source_run
            items.append(item)
        settings = {
            "driver": settled["driver"],
            "model": settled["model"],
            "effort": settled["effort"],
            "effort_policy": settled["effort_policy"],
            "tools": settled["tools"],
            "data": bool(settled["data"]),
            "untrusted_instructions": bool(settled["untrusted_instructions"]),
        }
        if kind == "worker":
            settings["pulse"] = settled.get("pulse") or "normal"
        record = {
            "id": queue_id,
            "revision": 0,
            "owner": identity,
            "state": "running",
            "kind": kind,
            "workdir": workdir,
            "project": project,
            "job": job,
            "settings": settings,
            "parallel": parallel,
            "in_order": in_order,
            "project_cap": cap,
            "created_at": now,
            "updated_at": now,
            "items": items,
            "events": [],
        }
        if supervisor:
            record["questions"] = []
            record["steerings"] = []
        if supervisor:
            record["supervisor_binding"] = make_supervisor_binding(info)
        append_event(record, "created", f"created queue with {len(items)} item(s)",
                     items=[item["id"] for item in items])
        with queue_lock(queue_dir):
            save_record_locked(queue_dir, record)
    except Exception:
        shutil.rmtree(queue_dir, ignore_errors=True)
        raise
    start_dispatcher(queue_dir)
    print(queue_dir)
    return 0


def parse_add(args):
    """Parse add arguments and the optional --at position and --tools list."""
    options = {"at": None, "tools": None}
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--at", "--tools"):
            if index + 1 >= len(args):
                raise QueueError(f"{arg} needs a value")
            value = args[index + 1]
            if arg == "--at":
                if not (value.isascii() and value.isdigit()):
                    raise QueueError("--at must be a whole number of 1 or more")
                options["at"] = int(value)
            else:
                options["tools"] = value
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        positional.append(arg)
        index += 1
    if len(positional) < 2:
        raise QueueError("add needs a queue and at least one task file")
    return positional[0], positional[1:], options


def cmd_add(args):
    """Copy new task files into the queue and add them in order."""
    queue_arg, task_files, options = parse_add(args)
    sources = [os.path.abspath(task_file) for task_file in task_files]
    for source in sources:
        if not os.path.isfile(source):
            raise QueueError(f"no such task file: {source}")
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    supervisor = info.get("kind") == "supervisor"
    identity = current_identity()
    copied = []
    reopen = False
    try:
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            check_supervisor_binding(record, info, "add")
            check_owner(record, "add", identity)
            ensure_not_closed(record)
            state = record.get("state")
            if state in ("stopping", "closed"):
                raise QueueError(f"cannot add items to a queue in state {state}")
            if supervisor:
                if options["tools"] is None:
                    raise QueueError("queue add from a supervisor needs an explicit --tools list")
                tools_value = check_tools_against_supervisor(info, options["tools"])
                check_child_tools(record.get("settings", {}).get("driver", ""),
                                  record.get("kind"), tools_value, record.get("workdir", ""))
            else:
                if options["tools"] is not None:
                    tools_value = ",".join(parse_queue_tools(options["tools"]))
                    check_child_tools(record.get("settings", {}).get("driver", ""),
                                      record.get("kind"), tools_value, record.get("workdir", ""))
                else:
                    tools_value = record.get("settings", {}).get("tools", "") or ""
            reopen = state == "drained"
            if reopen:
                require_fresh_pulse(record["project"])
            items = record.setdefault("items", [])
            at = options["at"]
            if at is None:
                position = len(items) + 1
            else:
                if not 1 <= at <= len(items) + 1:
                    raise QueueError(f"--at {at} is outside the queue range 1..{len(items) + 1}")
                position = at
            number = next_item_number(record)
            now = time.time()
            new_items = []
            for offset, source in enumerate(sources):
                item_id = f"item-{number + offset}"
                task = copy_task(queue_dir, item_id, source)
                copied.append(os.path.join(queue_dir, task))
                item = {"id": item_id, "state": "waiting", "task": task,
                        "created_at": now, "updated_at": now, "attempts": []}
                if supervisor or options["tools"] is not None:
                    item["tools"] = tools_value or ""
                new_items.append(item)
            index = position - 1
            record["items"] = items[:index] + new_items + items[index:]
            for offset, item in enumerate(new_items):
                append_event(record, "item_added", f"added {item['id']} at position {position + offset}",
                             item=item["id"], position=position + offset, task=item["task"])
            if reopen:
                record["state"] = "running"
                resumed_fields = clear_supervisor_early_stop(record)
                append_event(record, "resumed", "queue resumed by add", requeued=[],
                             **resumed_fields)
            save_record_locked(queue_dir, record)
    except Exception:
        for path in copied:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise
    if reopen:
        start_dispatcher(queue_dir)
    return 0


def cmd_remove(args):
    """Mark one waiting item removed."""
    if len(args) != 2:
        raise QueueError("remove needs a queue and one item")
    queue_dir = resolve_queue_arg(args[0])
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "remove")
        check_owner(record, "remove", identity)
        ensure_not_closed(record)
        item = find_item(record, args[1])
        if item.get("state") != "waiting":
            raise QueueError(f"only waiting items can be removed; {item.get('id')} is {item.get('state')}")
        item["state"] = "removed"
        item["updated_at"] = time.time()
        for attempt in item.get("attempts", []):
            if attempt.get("state") == "waiting":
                set_attempt_state(record, item, attempt, "removed")
        append_event(record, "item_removed", f"removed {item['id']}", item=item["id"])
        save_record_locked(queue_dir, record)
    return 0


def cmd_move(args):
    """Move one waiting item to a final position in the item order."""
    positional = []
    to_value = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--to":
            if index + 1 >= len(args):
                raise QueueError("--to needs a position")
            to_value = args[index + 1]
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        positional.append(arg)
        index += 1
    if len(positional) != 2 or to_value is None:
        raise QueueError("move needs a queue, one item and --to <pos>")
    if not (to_value.isascii() and to_value.isdigit()):
        raise QueueError("--to must be a whole number of 1 or more")
    target = int(to_value)
    queue_dir = resolve_queue_arg(positional[0])
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "move", identity)
        ensure_not_closed(record)
        item = find_item(record, positional[1])
        if item.get("state") != "waiting":
            raise QueueError(f"only waiting items can be moved; {item.get('id')} is {item.get('state')}")
        items = record.get("items", [])
        if not 1 <= target <= len(items):
            raise QueueError(f"--to {target} is outside the queue range 1..{len(items)}")
        old_index = items.index(item)
        from_position = old_index + 1
        rest = items[:old_index] + items[old_index + 1:]
        moved = rest[:target - 1] + [item] + rest[target - 1:]
        record["items"] = moved
        item["updated_at"] = time.time()
        append_event(record, "item_moved", f"moved {item['id']} from position {from_position} to {target}",
                     item=item["id"], **{"from": from_position, "to": target})
        save_record_locked(queue_dir, record)
    return 0


def parse_pause(args):
    """Parse pause arguments: one queue and an optional --contradicts-plan text."""
    contradicts = None
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--contradicts-plan":
            if index + 1 >= len(args):
                raise QueueError("--contradicts-plan needs text")
            contradicts = args[index + 1]
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        positional.append(arg)
        index += 1
    if len(positional) != 1:
        raise QueueError("pause needs a queue")
    if contradicts is not None and not contradicts.strip():
        raise QueueError("--contradicts-plan needs a non-empty text")
    return positional[0], contradicts


def cmd_pause(args):
    """Pause dispatch on the queue, or record a plan contradiction and pause it."""
    queue_arg, contradicts = parse_pause(args)
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "pause")
        check_owner(record, "pause", identity)
        state = record.get("state")
        if contradicts is not None:
            if state in ("stopping", "closed"):
                raise QueueError(f"cannot pause a queue in state {state}")
            record["stopped_early"] = "contradicts_plan"
            record["stop_detail"] = contradicts
            if state == "running":
                record["state"] = "paused"
            append_event(record, "early_return", contradicts,
                         reason="contradicts_plan", stop_detail=contradicts)
            if state == "running":
                append_event(record, "paused",
                             "queue paused on early return: contradicts_plan",
                             reason="contradicts_plan")
            save_record_locked(queue_dir, record)
            return 0
        if state == "paused":
            return 0
        if state != "running":
            raise QueueError(f"cannot pause a queue in state {state}")
        record["state"] = "paused"
        append_event(record, "paused", "queue paused")
        save_record_locked(queue_dir, record)
    return 0


def cmd_resume(args):
    """Resume a paused or orphaned running queue, requeueing launch_error items."""
    if len(args) != 1:
        raise QueueError("resume needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "resume")
        check_owner(record, "resume", identity)
        state = record.get("state")
        if state not in ("paused", "running"):
            raise QueueError(f"cannot resume a queue in state {state}")
        require_fresh_pulse(record["project"])
        record["state"] = "running"
        requeued = []
        now = time.time()
        for item in record.get("items", []):
            attempts = item.get("attempts", [])
            last_state = attempts[-1].get("state") if attempts else None
            if item.get("state") == "launch_error" or (
                    last_state == "launch_error" and item.get("state") not in ("removed", "never_started")):
                item["state"] = "waiting"
                item["updated_at"] = now
                requeued.append(item.get("id"))
        resumed_fields = clear_supervisor_early_stop(record)
        append_event(record, "resumed", "queue resumed", requeued=requeued,
                     **resumed_fields)
        save_record_locked(queue_dir, record)
    start_dispatcher(queue_dir)
    return 0


def mark_stop_requested(record, item, attempt, identity):
    """Record and write a stop request for one running attempt."""
    run = attempt.get("run")
    if not run or attempt.get("state") != "running":
        return False
    changed = False
    if not attempt.get("stop_requested"):
        attempt["stop_requested"] = time.time()
        append_event(record, "stop_requested", f"stop requested for {item.get('id')} attempt {attempt.get('id')}",
                     item=item.get("id"), attempt=attempt.get("id"), run=run,
                     by=identity)
        changed = True
    haring_live.request_stop(run)
    return changed


def parse_stop(args):
    """Parse stop arguments and its optional --kill flag."""
    kill = False
    positional = []
    for arg in args:
        if arg == "--kill":
            kill = True
        elif arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        else:
            positional.append(arg)
    if len(positional) != 1:
        raise QueueError("stop needs a queue")
    return positional[0], kill


def cmd_stop(args):
    """Stop launching new items, mark waiting items never_started and optionally stop running children."""
    queue_arg, kill = parse_stop(args)
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "stop")
        check_owner(record, "stop", identity)
        state = record.get("state")
        if state in ("drained", "closed"):
            raise QueueError(f"cannot stop a queue in state {state}")
        changed = False
        now = time.time()
        if state != "stopping":
            record["state"] = "stopping"
            for item in record.get("items", []):
                if item.get("state") == "waiting":
                    item["state"] = "never_started"
                    item["updated_at"] = now
                for attempt in item.get("attempts", []):
                    if attempt.get("state") == "waiting":
                        set_attempt_state(record, item, attempt, "never_started")
            append_event(record, "stopping", "queue stopping; no new items will start")
            changed = True
        if kill:
            for item in record.get("items", []):
                for attempt in item.get("attempts", []):
                    if attempt.get("state") == "starting":
                        if not attempt.get("stop_requested"):
                            attempt["stop_requested"] = now
                            append_event(record, "stop_requested",
                                         f"stop requested for {item.get('id')} attempt {attempt.get('id')}",
                                         item=item.get("id"), attempt=attempt.get("id"),
                                         by=identity)
                            changed = True
                    elif mark_stop_requested(record, item, attempt, identity):
                        changed = True
        if changed:
            save_record_locked(queue_dir, record)
    return 0


def cmd_stop_item(args):
    """Stop one item's running run by writing its stopped file."""
    if len(args) != 2:
        raise QueueError("stop-item needs a queue and one item")
    queue_dir = resolve_queue_arg(args[0])
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "stop-item")
        check_owner(record, "stop-item", identity)
        item = find_item(record, args[1])
        stopped = []
        changed = False
        for attempt in item.get("attempts", []):
            if attempt.get("state") == "running" and attempt.get("run"):
                stopped.append(attempt)
                if mark_stop_requested(record, item, attempt, identity):
                    changed = True
        if stopped:
            if changed:
                save_record_locked(queue_dir, record)
            return 0
        if item.get("state") == "waiting":
            item["state"] = "removed"
            item["updated_at"] = time.time()
            for attempt in item.get("attempts", []):
                if attempt.get("state") == "waiting":
                    set_attempt_state(record, item, attempt, "removed")
            append_event(record, "item_removed", f"removed {item['id']}", item=item["id"])
            save_record_locked(queue_dir, record)
            return 0
        raise QueueError(f"item {item.get('id')} has no running run to stop")


def meta_value(run, key):
    """One unquoted key=value line from a run's meta, or None."""
    try:
        with open(os.path.join(run, "meta")) as f:
            for line in f:
                name, sep, value = line.rstrip("\n").partition("=")
                if sep and name == key:
                    value = value.strip()
                    if len(value) > 1 and value[0] == value[-1] == "'":
                        value = value[1:-1]
                    return value
    except OSError:
        pass
    return None


def cmd_continue(args):
    """Continue one item's last run with a new task copy on the same item id."""
    if len(args) != 3:
        raise QueueError("continue needs a queue, one item and a task file")
    source = os.path.abspath(args[2])
    if not os.path.isfile(source):
        raise QueueError(f"no such task file: {source}")
    queue_dir = resolve_queue_arg(args[0])
    info = caller_info()
    supervisor = info.get("kind") == "supervisor"
    identity = current_identity()
    copied = None
    try:
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            check_supervisor_binding(record, info, "continue")
            check_owner(record, "continue", identity)
            state = record.get("state")
            if state == "closed":
                raise QueueError("queue is closed and cannot be continued")
            if state == "stopping":
                raise QueueError("cannot continue an item while the queue is stopping")
            if state in ("running", "drained"):
                require_fresh_pulse(record["project"])
            item = find_item(record, args[1])
            changed = reconcile_challenges_locked(queue_dir, record)
            if scan_questions_locked(queue_dir, record):
                changed = True
            if isinstance(record.get("supervisor_binding"), dict):
                blocked = open_or_passed_questions(record, item.get("id"))
                if blocked:
                    if changed:
                        save_record_locked(queue_dir, record)
                    raise QueueError(f"cannot continue item {item.get('id')} while it has an "
                                     "open or passed-on question: "
                                     + ", ".join(question_label(question) for question in blocked))
            pending = item_pending_challenges(item)
            if pending:
                save_record_locked(queue_dir, record)
                raise QueueError("cannot continue while a challenge is pending: "
                                 + ", ".join(pending))
            attempts = item.get("attempts", [])
            for existing in attempts:
                if existing.get("state") in ("waiting", "starting"):
                    raise QueueError(f"item {item.get('id')} already has a "
                                     f"{existing.get('state')} attempt; wait for it before continuing")
            previous = None
            for attempt in reversed(attempts):
                run = attempt.get("run")
                if run and os.path.isdir(run):
                    previous = run
                    break
            if not previous:
                raise QueueError(f"item {item.get('id')} has no previous run to continue")
            report_path = os.path.join(previous, "report.json")
            if not os.path.isfile(report_path) or os.path.getsize(report_path) == 0:
                raise QueueError(f"item {item.get('id')} last run {previous} has no report to continue from")
            number = next_queue_attempt_id(record)
            task = copy_task(queue_dir, f"{item.get('id')}-continue-{number}", source)
            copied = os.path.join(queue_dir, task)
            now = time.time()
            item["task"] = task
            item["state"] = "waiting"
            item["updated_at"] = now
            if isinstance(record.get("supervisor_binding"), dict):
                item.pop("validation_result", None)
                item.pop("validation_detail", None)
                item.pop("fixed_commit", None)
                item.pop("fixed_files", None)
                for existing in attempts:
                    existing.pop("fixed_commit", None)
                    existing.pop("fixed_files", None)
            if supervisor:
                inherited_tools = attempts[-1].get("tools") if attempts else None
                if inherited_tools is None:
                    inherited_tools = meta_value(previous, "tools")
                if inherited_tools is None:
                    inherited_tools = record.get("settings", {}).get("tools", "")
                inherited_tools = check_tools_against_supervisor(info, inherited_tools or "")
                check_child_tools(record.get("settings", {}).get("driver", ""),
                                  record.get("kind"), inherited_tools, record.get("workdir", ""))
            else:
                inherited_tools = meta_value(previous, "tools")
                if inherited_tools is None:
                    inherited_tools = attempts[-1].get("tools") if attempts else record.get("settings", {}).get("tools", "")
            attempt = {"id": number, "state": None, "run": None, "result": None,
                       "launch_error": None, "correction": True,
                       "continue_from": previous, "tools": inherited_tools or "",
                       "created_at": now, "updated_at": now, "ask_pos": 0, "ask_count": 0}
            attempts.append(attempt)
            set_attempt_state(record, item, attempt, "waiting",
                              f"{item.get('id')} attempt {number} waiting (continue from {previous})",
                              correction=True, continue_from=previous)
            reopened_continue = state == "drained"
            resumed_fields = {}
            if reopened_continue:
                record["state"] = "running"
                resumed_fields = clear_supervisor_early_stop(record)
            append_event(record, "continued", f"item {item.get('id')} continues {previous}",
                         item=item.get("id"), attempt=number, continue_from=previous,
                         correction=True)
            if reopened_continue:
                append_event(record, "resumed", "queue resumed by continue", requeued=[],
                             **resumed_fields)
            save_record_locked(queue_dir, record)
            final_state = record.get("state")
    except Exception:
        if copied:
            try:
                os.unlink(copied)
            except OSError:
                pass
        raise
    if final_state == "running":
        start_dispatcher(queue_dir)
    return 0


def parse_say(args):
    """Parse say arguments: a message with optional --answers, or --noted with no message."""
    answers = None
    noted = None
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--answers", "--noted"):
            if index + 1 >= len(args):
                raise QueueError(f"{arg} needs a question id")
            value = args[index + 1]
            if arg == "--answers":
                answers = value
            else:
                noted = value
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        positional.append(arg)
        index += 1
    if noted is not None:
        if answers is not None:
            raise QueueError("--noted and --answers cannot be combined")
        if len(positional) != 2:
            raise QueueError("say --noted needs a queue, one item and a question id")
        if not str(noted).strip():
            raise QueueError("--noted needs a question id")
        return positional[0], positional[1], None, None, noted
    if len(positional) != 3:
        raise QueueError('say needs a queue, one item and a message')
    message = positional[2]
    if not message.strip():
        raise QueueError("an empty message says nothing")
    if answers is not None and not str(answers).strip():
        raise QueueError("--answers needs a question id")
    return positional[0], positional[1], message, answers, None


def check_say_caller(record, info, command="say"):
    """Allow the live exact supervisor, or the orchestrator when no supervisor handles the queue."""
    if not isinstance(record.get("supervisor_binding"), dict):
        raise QueueError(f"queue {command} applies only to a supervisor-bound queue")
    if info.get("kind") == "supervisor":
        return check_supervisor_owner(record, info, command)
    if info.get("kind") == "orchestrator":
        if supervisor_handles_queue(record):
            raise QueueError(f"only the live supervisor that owns this queue can run {command}; "
                             "a supervisor still handles it")
        return None
    raise QueueError(f"queue {command} needs the queue's live supervisor, or the orchestrator "
                     f"when no supervisor handles the queue; refused caller kind "
                     f"{info.get('kind') or 'unknown'}")


def say_target(record, item):
    """The latest attempt's run for one item, checked against the queue job, ids and kind."""
    attempts = item.get("attempts") or []
    if not attempts:
        raise QueueError(f"item {item.get('id')} has no attempt to receive a message")
    attempt = attempts[-1]
    run = attempt.get("run")
    if not run or not os.path.isdir(run):
        raise QueueError(f"item {item.get('id')} latest attempt {attempt.get('id')} has no run folder")
    run = canonical(run)
    job = canonical(record.get("job") or "")
    if not job or canonical(os.path.dirname(os.path.dirname(run))) != job:
        raise QueueError(f"target run {run} is not under the queue job")
    if not os.path.isfile(os.path.join(run, "meta")):
        raise QueueError(f"target run {run} has no meta")
    meta = haring_identity.read_meta(run)
    if str(meta.get("kind") or "") != str(record.get("kind") or ""):
        raise QueueError(f"target run kind {meta.get('kind') or 'unknown'} does not match "
                         f"queue kind {record.get('kind') or 'unknown'}")
    for key, expected, label in (("queue", record.get("id"), "queue"),
                                 ("queue_item", item.get("id"), "item"),
                                 ("queue_attempt", attempt.get("id"), "attempt")):
        if str(meta.get(key) or "") != str(expected):
            raise QueueError(f"target run meta {key}={meta.get(key) or ''!r} does not match "
                             f"{label} {expected!r}")
    return attempt, run, meta


def cmd_say(args):
    """Steer an item's latest attempt, answer a question, or note a question with no answer."""
    queue_arg, item_ref, message, answers, noted = parse_say(args)
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    identity = current_identity()
    if answers is not None:
        question_id = None
        run = None
        meta = None
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            check_say_caller(record, info)
            changed = scan_questions_locked(queue_dir, record)
            try:
                item = find_item(record, item_ref)
                attempt, run, meta = say_target(record, item)
                question = find_question(record, answers)
                if (str(question.get("item")) != str(item.get("id"))
                        or str(question.get("attempt")) != str(attempt.get("id"))):
                    raise QueueError(f"question {question.get('id')} belongs to "
                                     f"{question.get('item')} attempt {question.get('attempt')}, "
                                     f"not {item.get('id')} attempt {attempt.get('id')}")
                if question.get("state") not in ("open", "passed_on"):
                    raise QueueError(f"question {question.get('id')} is already "
                                     f"{question.get('state')}; an answer is recorded once")
            except QueueError:
                if changed:
                    save_record_locked(queue_dir, record)
                raise
            now = time.time()
            question_id = question.get("id")
            question["state"] = "answered"
            question["answer"] = message
            question["answered_at"] = now
            question["answered_by"] = identity
            question["delivery"] = "unknown"
            question["delivery_at"] = None
            question.pop("delivery_error", None)
            append_event(record, "question_answered",
                         f"{question_id} answered by {identity}; delivery pending",
                         id=question_id, item=question.get("item"),
                         attempt=question.get("attempt"),
                         run=question.get("run") or run, state="answered",
                         delivery="unknown", by=identity)
            save_record_locked(queue_dir, record)
        outcome = "delivered"
        error = ""
        try:
            haring_say.deliver(run, message, meta)
        except haring_say.SayError as exc:
            outcome = "not_delivered"
            error = str(exc)
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            question = find_question(record, question_id)
            if question.get("state") != "answered":
                raise QueueError(f"question {question_id} changed to {question.get('state')} "
                                 "during delivery")
            question["delivery"] = outcome
            question["delivery_at"] = time.time()
            if error:
                question["delivery_error"] = error
            else:
                question.pop("delivery_error", None)
            message_text = (f"{question_id} answer delivered" if outcome == "delivered"
                            else f"{question_id} answer not delivered: {error}")
            append_event(record, "question_delivery", message_text,
                         id=question_id, item=question.get("item"),
                         attempt=question.get("attempt"),
                         run=question.get("run") or run, state="answered",
                         delivery=outcome)
            save_record_locked(queue_dir, record)
        if outcome != "delivered":
            print(f"haring-agent: question {question_id} answer saved as not_delivered: {error}",
                  file=sys.stderr)
        return 0
    if noted is not None:
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            check_say_caller(record, info)
            changed = scan_questions_locked(queue_dir, record)
            try:
                item = find_item(record, item_ref)
                attempt, _, _ = say_target(record, item)
                question = find_question(record, noted)
                if (str(question.get("item")) != str(item.get("id"))
                        or str(question.get("attempt")) != str(attempt.get("id"))):
                    raise QueueError(f"question {question.get('id')} belongs to "
                                     f"{question.get('item')} attempt {question.get('attempt')}, "
                                     f"not {item.get('id')} attempt {attempt.get('id')}")
                if question.get("state") not in ("open", "passed_on"):
                    raise QueueError(f"question {question.get('id')} is already "
                                     f"{question.get('state')}; only an open or passed-on "
                                     "question can be noted")
            except QueueError:
                if changed:
                    save_record_locked(queue_dir, record)
                raise
            now = time.time()
            question["state"] = "noted"
            question["noted_at"] = now
            question["noted_by"] = identity
            append_event(record, "question_noted", f"{question.get('id')} noted by {identity}",
                         id=question.get("id"), item=question.get("item"),
                         attempt=question.get("attempt"), run=question.get("run"),
                         state="noted", by=identity)
            save_record_locked(queue_dir, record)
        return 0
    attempt_id = None
    expected_run = None
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_say_caller(record, info)
        changed = scan_questions_locked(queue_dir, record)
        try:
            item = find_item(record, item_ref)
            attempt, run, meta = say_target(record, item)
        except QueueError:
            if changed:
                save_record_locked(queue_dir, record)
            raise
        if changed:
            save_record_locked(queue_dir, record)
        attempt_id = attempt.get("id")
        item_id = item.get("id")
        expected_run = attempt.get("run")
    try:
        delivered_at = haring_say.deliver(run, message, meta)
    except haring_say.SayError as exc:
        raise QueueError(str(exc), 1)
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        item = find_item(record, item_ref)
        attempts = item.get("attempts") or []
        if (not attempts or str(attempts[-1].get("id")) != str(attempt_id)
                or attempts[-1].get("run") != expected_run):
            raise QueueError(f"item {item_id} latest attempt changed before the message was recorded")
        entry = {"at": time.time(), "item": item_id, "attempt": attempt_id,
                 "run": run, "message": message, "by": identity, "delivery": "delivered"}
        record.setdefault("steerings", []).append(entry)
        append_event(record, "steering",
                     f"{item_id} attempt {attempt_id} steered by {identity}",
                     item=item_id, attempt=attempt_id, run=run, by=identity)
        save_record_locked(queue_dir, record)
    print(f"delivered to item {item_id} attempt {attempt_id} run {os.path.basename(run)} at {delivered_at}.",
          file=sys.stderr)
    return 0


def cmd_pass_on(args):
    """Pass a queue question to the supervisor's orchestrator and pause dispatch."""
    if len(args) != 3:
        raise QueueError('pass-on needs a queue, a question id and a question')
    queue_arg, qref, question_text = args
    if not question_text.strip():
        raise QueueError("pass-on needs a non-empty question")
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    identity = current_identity()
    if info.get("kind") != "supervisor":
        raise QueueError("queue pass-on is supervisor-only; refused caller kind "
                         f"{info.get('kind') or 'orchestrator'}")
    stops_supervisor = False
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        if not isinstance(record.get("supervisor_binding"), dict):
            raise QueueError("queue pass-on applies only to a supervisor-bound queue")
        check_supervisor_owner(record, info, "pass-on")
        changed = scan_questions_locked(queue_dir, record)
        try:
            question = find_question(record, qref)
            if question.get("state") == "passed_on":
                raise QueueError(f"question {question.get('id')} is already passed_on; "
                                 "it was not written to ask.jsonl again")
            if question.get("state") != "open":
                raise QueueError(f"question {question.get('id')} is {question.get('state')}; "
                                 "only an open question can be passed on")
            item = find_item(record, question.get("item"))
            attempts = item.get("attempts") or []
            attempt = next((entry for entry in attempts
                            if str(entry.get("id")) == str(question.get("attempt"))), None)
            if attempt is None:
                raise QueueError(f"question {question.get('id')} names no attempt on "
                                 f"{item.get('id')}")
        except QueueError:
            if changed:
                save_record_locked(queue_dir, record)
            raise
        if changed:
            save_record_locked(queue_dir, record)
        before = json.loads(json.dumps(record))
        earlier_state = record.get("state")
        now = time.time()
        question["state"] = "passed_on"
        question["passed_on_at"] = now
        question["passed_on_by"] = identity
        question["passed_question"] = question_text
        question["passed_on_to"] = canonical(info.get("run") or "")
        append_event(record, "question_passed_on",
                     f"{question.get('id')} passed on to the orchestrator",
                     id=question.get("id"), item=question.get("item"),
                     attempt=question.get("attempt"), run=question.get("run"),
                     state="passed_on", passed_question=question_text, by=identity)
        supervisor_worker = haring_identity.read_meta(info.get("run") or "").get("worker") or ""
        stops_supervisor = not haring_driver.answers_while_running(HARING, supervisor_worker)
        if stops_supervisor:
            set_early_stop_locked(
                record, "not_covered",
                f"question {question.get('id')} passed on to the orchestrator: {question_text}",
                question.get("item"), question.get("attempt"))
        if record.get("state") == "running":
            record["state"] = "paused"
            append_event(record, "paused",
                         f"queue paused on passed-on question {question.get('id')}",
                         reason="question_passed_on", question=question.get("id"))
        save_record_locked(queue_dir, record)
        failed_revision = record.get("revision")
        ask_path = os.path.join(canonical(info.get("run") or ""), "ask.jsonl")
        line = {
            "content": f"{question.get('id')}: {question_text}",
            "at": iso_time(now),
            "id": question.get("id"),
            "question": question_text,
            "queue": record.get("id"),
            "item": question.get("item"),
            "attempt": question.get("attempt"),
        }
        try:
            with open(ask_path, "a") as f:
                f.write(json.dumps(line) + "\n")
        except OSError as exc:
            record = before
            record["revision"] = failed_revision
            save_record_locked(queue_dir, record)
            raise QueueError(
                f"could not write {ask_path}: {exc}; question {question.get('id')} is back "
                f"to open and the queue is back to its earlier state {earlier_state}", 1)
    if stops_supervisor:
        print("return now with stopped_early=not_covered; the orchestrator continues "
              "this supervisor with the answer.")
    return 0


PENDING_CHALLENGE_STATES = ("starting", "running")
TERMINAL_CHALLENGE_STATES = ("completed", "skipped", "unavailable",
                             "failed", "not_applicable")


def item_pending_challenges(item):
    """Labels of every attempt challenge still starting or running on one item."""
    pending = []
    for attempt in item.get("attempts") or []:
        challenge = attempt.get("challenge")
        if isinstance(challenge, dict) and challenge.get("state") in PENDING_CHALLENGE_STATES:
            pending.append(f"{item.get('id')} attempt {attempt.get('id')} "
                           f"({challenge.get('state')})")
    return pending


def record_pending_challenges(record):
    """Labels of every pending attempt challenge in a queue record."""
    pending = []
    for item in record.get("items") or []:
        pending.extend(item_pending_challenges(item))
    return pending


def challenge_required_for_record(record):
    """Whether a supervisor-bound worker queue requires a decision for each finished attempt."""
    if not isinstance(record.get("supervisor_binding"), dict):
        return False
    if record.get("kind") != "worker":
        return False
    when, choice = challenge_policy(record)
    return when in ("worker-only", "both") and choice in ("always", "orchestrator-decides")


def attempt_missing_required_challenge(record, item, attempt):
    """Label for one attempt lacking a required challenge decision, or None."""
    if not challenge_required_for_record(record):
        return None
    if attempt.get("state") != "done":
        return None
    challenge = attempt.get("challenge")
    if isinstance(challenge, dict) and challenge.get("state") in TERMINAL_CHALLENGE_STATES:
        return None
    if isinstance(challenge, dict) and challenge.get("state") in PENDING_CHALLENGE_STATES:
        return None
    state = (challenge.get("state") if isinstance(challenge, dict) else None) or "missing"
    return f"{item.get('id')} attempt {attempt.get('id')} ({state})"


def item_missing_required_challenges(record, item):
    """Labels of finished attempts lacking a terminal challenge decision."""
    if not challenge_required_for_record(record):
        return []
    missing = []
    for attempt in item.get("attempts") or []:
        label = attempt_missing_required_challenge(record, item, attempt)
        if label is not None:
            missing.append(label)
    return missing


def record_missing_required_challenges(record):
    """Labels of every finished attempt lacking a required challenge decision."""
    missing = []
    for item in record.get("items") or []:
        missing.extend(item_missing_required_challenges(record, item))
    return missing


FINISHED_ITEM_STATES = ("done", "failed", "killed", "launch_error", "abandoned")


def queue_in_order(record):
    """Whether a supervisor-bound queue runs its items in order."""
    return isinstance(record.get("supervisor_binding"), dict) and bool(record.get("in_order"))


def order_wait_reason(record):
    """Why an in-order queue is holding its first waiting item back, or None."""
    if not queue_in_order(record):
        return None
    waiting = next((item for item in record.get("items") or []
                    if item.get("state") == "waiting"), None)
    if waiting is None:
        return None
    return order_block_reason(record, waiting)


def order_block_reason(record, item):
    """Why an in-order queue cannot start one item yet, or None when earlier items are settled."""
    if not queue_in_order(record):
        return None
    for earlier in record.get("items") or []:
        if earlier is item:
            break
        if earlier.get("id") == item.get("id"):
            break
        if earlier.get("state") in ("removed", "never_started"):
            continue
        attempts = earlier.get("attempts") or []
        latest = attempts[-1] if attempts else None
        if latest is None:
            return f"earlier item {earlier.get('id')} has no attempt"
        if latest.get("state") not in TERMINAL_ATTEMPT_STATES:
            return (f"earlier item {earlier.get('id')} attempt {latest.get('id')} is "
                    f"{latest.get('state') or 'unknown'}")
        if latest.get("validation_result") != "done":
            return (f"earlier item {earlier.get('id')} attempt {latest.get('id')} has "
                    f"result {latest.get('validation_result') or 'none'}, not done")
        pending = item_pending_challenges(earlier)
        if pending:
            return "earlier challenge is pending: " + ", ".join(pending)
        missing = item_missing_required_challenges(record, earlier)
        if missing:
            return "earlier challenge is missing: " + ", ".join(missing)
    return None


def item_has_result(item):
    """Whether a finished item has a recorded validation result on its latest attempt."""
    attempts = item.get("attempts") or []
    if attempts and attempts[-1].get("validation_result"):
        return True
    return bool(item.get("validation_result"))


def failed_correction_count(item):
    """Distinct correction attempts of one item whose recorded result is failed_check."""
    seen = set()
    for index, attempt in enumerate(item.get("attempts") or []):
        if not attempt.get("correction"):
            continue
        if attempt.get("validation_result") != "failed_check":
            continue
        key = attempt.get("id")
        seen.add(("index", index) if key is None else key)
    return len(seen)


def queue_active_item_count(record):
    """The queue's own starting and running items."""
    count = 0
    for item in record.get("items") or []:
        if item.get("state") in ("starting", "running") or any(
                attempt.get("state") in ("starting", "running")
                for attempt in item.get("attempts") or []):
            count += 1
    return count


def parse_result(args):
    outcome = None
    detail = None
    fixed = None
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--detail", "--fixed"):
            if index + 1 >= len(args):
                raise QueueError(f"{arg} needs a value")
            value = args[index + 1]
            if arg == "--detail":
                detail = value
            else:
                fixed = value
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        positional.append(arg)
        index += 1
    if len(positional) != 3:
        raise QueueError("result needs a queue, one item, done or failed_check, and --detail <text>")
    if detail is None or not detail.strip():
        raise QueueError("result needs --detail <text>")
    outcome = positional[2]
    if outcome not in ("done", "failed_check"):
        raise QueueError("result must be done or failed_check")
    if fixed is not None and not fixed.strip():
        raise QueueError("--fixed needs a commit")
    return positional[0], positional[1], outcome, detail, fixed


def tools_has(tools_text, name):
    """Whether a comma tool list names one neutral tool."""
    return any(part.strip() == name for part in str(tools_text or "").split(",") if part.strip())


def attempt_start_time(attempt):
    """The best recorded start timestamp of one attempt, or None."""
    for key in ("started_at", "created_at"):
        value = attempt.get(key)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str) and value.strip():
            try:
                return float(value)
            except ValueError:
                continue
    run = attempt.get("run")
    if run:
        try:
            with open(os.path.join(run, "meta")) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep and key == "started" and value.strip():
                        return float(value.strip().strip("'"))
        except (OSError, ValueError):
            pass
    return None


def fixed_commit_info(workdir, commit, attempt):
    """Verify one --fixed commit and return its full hash and touched files."""
    commit = commit.strip()
    if commit.startswith("-"):
        raise QueueError(f"--fixed commit is malformed: {commit}")
    def git(*words):
        return subprocess.run(["git", "-C", workdir, *words],
                              capture_output=True, text=True)
    exists = git("rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}")
    if exists.returncode != 0 or not exists.stdout.strip():
        raise QueueError(f"--fixed commit does not exist in {workdir}: {commit}")
    resolved = exists.stdout.strip()
    branch = git("symbolic-ref", "--quiet", "--short", "HEAD")
    if branch.returncode != 0 or not branch.stdout.strip():
        raise QueueError(f"--fixed commit refused: workdir {workdir} is not on a branch")
    ancestor = git("merge-base", "--is-ancestor", resolved, "HEAD")
    if ancestor.returncode == 1:
        raise QueueError(f"--fixed commit {resolved} is not on the current branch "
                         f"{branch.stdout.strip()}")
    if ancestor.returncode != 0:
        raise QueueError(f"--fixed commit check failed: {(ancestor.stderr or ancestor.stdout).strip()}")
    started = attempt_start_time(attempt)
    if started is not None:
        stamp = git("show", "-s", "--format=%ct", resolved)
        try:
            committed = float(stamp.stdout.strip())
        except ValueError:
            committed = None
        if stamp.returncode != 0 or committed is None:
            raise QueueError(f"could not read the commit time of {resolved}")
        if int(committed) < int(started):
            raise QueueError(f"--fixed commit {resolved} is not newer than the attempt start")
    listing = git("diff-tree", "--root", "--no-commit-id", "--name-only", "-r", resolved)
    if listing.returncode != 0:
        raise QueueError(f"could not list files for commit {resolved}: "
                         f"{(listing.stderr or listing.stdout).strip()}")
    files = [line for line in listing.stdout.splitlines() if line]
    return resolved, files


def cmd_result(args):
    """Record a supervisor's validation outcome for an item's latest attempt."""
    queue_arg, item_ref, outcome, detail, fixed = parse_result(args)
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    if info.get("kind") != "supervisor":
        raise QueueError("queue result is supervisor-only")
    if fixed is not None and outcome != "done":
        raise QueueError("--fixed is allowed only with a done result")
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "result")
        check_owner(record, "result", identity)
        if record.get("state") == "closed":
            raise QueueError("queue is closed; cannot record a result")
        changed = reconcile_challenges_locked(queue_dir, record)
        if scan_questions_locked(queue_dir, record):
            changed = True
        item = find_item(record, item_ref)
        if isinstance(record.get("supervisor_binding"), dict) and outcome == "done":
            blocked = open_or_passed_questions(record, item.get("id"))
            if blocked:
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError(f"cannot record a done result while the item has an open "
                                 "or passed-on question: "
                                 + ", ".join(question_label(question) for question in blocked))
        attempts = item.get("attempts") or []
        if not attempts:
            raise QueueError(f"item {item.get('id')} has no attempt to record a result for")
        attempt = attempts[-1]
        if attempt.get("state") not in TERMINAL_ATTEMPT_STATES:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError(f"item {item.get('id')} latest attempt {attempt.get('id')} is "
                             f"{attempt.get('state') or 'unknown'}, not finished")
        if attempt.get("validation_result") is not None:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError(f"item {item.get('id')} attempt {attempt.get('id')} already has "
                             "a recorded result; record one result per attempt")
        pending = item_pending_challenges(item)
        if pending:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError("cannot record a result while a challenge is pending: "
                             + ", ".join(pending))
        missing = item_missing_required_challenges(record, item)
        if missing:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError("cannot record a result while a required challenge is missing: "
                             + ", ".join(missing))
        if isinstance(record.get("supervisor_binding"), dict) and outcome == "done":
            undelivered = [
                question for question in record.get("questions") or []
                if str(question.get("item")) == str(item.get("id"))
                and str(question.get("attempt")) == str(attempt.get("id"))
                and question.get("state") == "answered"
                and question.get("delivery") in ("not_delivered", "unknown")
                and not detail_names_question(detail, question.get("id"))]
            if undelivered:
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError(
                    "cannot record a done result after an undelivered or unknown answer "
                    "without --detail naming how the result already fits it: "
                    + ", ".join(str(question.get("id")) for question in undelivered))
        fixed_info = None
        if fixed is not None:
            caller_run = info.get("run") or ""
            caller_tools = haring_identity.read_meta(caller_run).get("tools") if caller_run else ""
            if not tools_has(caller_tools, "edit"):
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError("--fixed requires edit in the supervisor run's own tools")
            if not tools_has(attempt.get("tools"), "edit"):
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError(f"--fixed requires edit on item {item.get('id')} "
                                 f"attempt {attempt.get('id')}")
            if record.get("kind") != "worker":
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError("--fixed is allowed only for a worker queue")
            settings = record.get("settings") or {}
            if settings.get("untrusted_instructions") or record.get("untrusted"):
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError("--fixed is refused for an untrusted queue")
            try:
                fixed_info = fixed_commit_info(record.get("workdir") or "", fixed, attempt)
            except QueueError:
                if changed:
                    save_record_locked(queue_dir, record)
                raise
        now = time.time()
        attempt["validation_result"] = outcome
        attempt["validation_detail"] = detail
        attempt["validation_at"] = now
        attempt["validation_by"] = identity
        attempt["validation"] = {"result": outcome, "detail": detail,
                                 "at": now, "by": identity}
        item["validation_result"] = outcome
        item["validation_detail"] = detail
        item["updated_at"] = now
        if fixed_info is not None:
            attempt["fixed_commit"], attempt["fixed_files"] = fixed_info
            item["fixed_commit"], item["fixed_files"] = fixed_info
        else:
            attempt.pop("fixed_commit", None)
            attempt.pop("fixed_files", None)
            item.pop("fixed_commit", None)
            item.pop("fixed_files", None)
        append_event(record, "result",
                     f"{item.get('id')} attempt {attempt.get('id')} validation {outcome}: {detail}",
                     item=item.get("id"), attempt=attempt.get("id"),
                     result=outcome, detail=detail, validation_result=outcome,
                     **({"fixed_commit": fixed_info[0], "fixed_files": fixed_info[1]}
                        if fixed_info is not None else {}))
        if outcome == "failed_check" and attempt.get("correction") \
                and failed_correction_count(item) >= 2:
            set_early_stop_locked(
                record, "two_failed_checks",
                f"two failed corrections for item {item.get('id')}; last: {detail}",
                item.get("id"), attempt.get("id"))
        save_record_locked(queue_dir, record)
    return 0


def parse_challenge(args):
    """Parse challenge arguments: queue, item, attempt and optional options."""
    options = {"brief": None, "skip": None, "effort": None, "reason": None}
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--brief", "--skip", "--effort", "--reason"):
            if index + 1 >= len(args):
                raise QueueError(f"{arg} needs a value")
            value = args[index + 1]
            if arg == "--brief":
                options["brief"] = value
            elif arg == "--skip":
                options["skip"] = value
            elif arg == "--effort":
                options["effort"] = value
            else:
                options["reason"] = value
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        positional.append(arg)
        index += 1
    if len(positional) != 3:
        raise QueueError("challenge needs a queue, one item and one attempt")
    return positional[0], positional[1], positional[2], options


def challenge_payload(record, item, attempt, challenge):
    """The JSON object printed by queue challenge."""
    out = {"queue": record.get("id"), "item": item.get("id"),
           "attempt": attempt.get("id")}
    outcome = json.loads(json.dumps(challenge))
    out.update(outcome)
    return out


def challenge_policy(record):
    """Effective challenge target and challenger pass for one queue's bound job."""
    project = record.get("project") or ""
    when = haring_driver.settle_challenge(project, HARING)[0]
    try:
        job_passes = haring_workflow.pass_overrides(record.get("job", ""))
    except Exception:
        job_passes = {}
    choice = haring_driver.settle_pass(project, HARING, "challenger", job_passes)[0]
    return when, choice


def record_challenge_terminal(record, item, attempt, state, decision, reason,
                              policy, target=None):
    """Store and announce one terminal non-launch challenge decision."""
    now = time.time()
    challenge = {
        "state": state,
        "decision": decision,
        "reason": reason,
        "target": target,
        "launch_id": None,
        "challenger": None,
        "findings": None,
        "policy": {"challenge": policy[0], "challenger_pass": policy[1]},
        "created_at": now,
        "updated_at": now,
        "completed_at": now,
        "error": reason if state in ("unavailable", "failed") else "",
    }
    attempt["challenge"] = challenge
    challenge_event(record, item, attempt, challenge,
                    f"{item.get('id')} attempt {attempt.get('id')} challenge {state}: {reason}")
    return challenge


def cmd_challenge(args):
    """Reserve and launch one supervisor-owned challenger for a finished worker attempt."""
    queue_arg, item_ref, attempt_ref, options = parse_challenge(args)
    info = caller_info()
    if info.get("kind") != "supervisor":
        raise QueueError("queue challenge is supervisor-only; refused caller kind "
                         f"{info.get('kind') or 'orchestrator'} without an attested live "
                         "supervisor identity (use a headless supervisor or a native "
                         "Claude supervisor)")
    identity = current_identity()
    queue_dir = resolve_queue_arg(queue_arg)
    launch = None
    terminal_payload = None
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        binding = check_challenge_supervisor(record, info)
        changed = reconcile_challenges_locked(queue_dir, record)
        item = find_item(record, item_ref)
        attempt = next((entry for entry in item.get("attempts", [])
                        if str(entry.get("id")) == str(attempt_ref)), None)
        if attempt is None:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError(f"no such attempt for {item.get('id')}: {attempt_ref}")
        policy = challenge_policy(record)
        existing = attempt.get("challenge")
        if isinstance(existing, dict):
            if changed:
                save_record_locked(queue_dir, record)
            if existing.get("state") == "starting":
                launch = {"queue_dir": queue_dir, "item": item.get("id"),
                          "attempt": attempt.get("id"),
                          "launch_id": existing.get("launch_id"),
                          "record": record, "binding": binding,
                          "challenge": existing}
            else:
                terminal_payload = challenge_payload(record, item, attempt, existing)
        else:
            target, meta, problem, problem_terminal = challenge_target_problem(
                record, item, attempt)
            if policy[0] not in ("worker-only", "both"):
                challenge = record_challenge_terminal(
                    record, item, attempt, "not_applicable", "not_applicable",
                    f"challenge target {policy[0]} does not include worker runs",
                    policy, target)
            elif policy[1] == "on-demand":
                challenge = record_challenge_terminal(
                    record, item, attempt, "skipped", "skip",
                    "challenger-pass on-demand does not launch automatically",
                    policy, target)
            elif problem:
                decision = "not_applicable" if problem_terminal == "not_applicable" else "challenge"
                challenge = record_challenge_terminal(
                    record, item, attempt, problem_terminal or "unavailable",
                    decision, problem, policy, target)
            elif options["skip"] is not None:
                if policy[1] == "always":
                    if changed:
                        save_record_locked(queue_dir, record)
                    raise QueueError("challenger-pass always requires a challenge for an eligible finished worker attempt")
                reason = (options["skip"] or "").strip()
                if not reason:
                    if changed:
                        save_record_locked(queue_dir, record)
                    raise QueueError("--skip needs a non-empty reason")
                challenge = record_challenge_terminal(
                    record, item, attempt, "skipped", "skip", reason, policy, target)
            else:
                others = []
                for other_item in record.get("items") or []:
                    for other_attempt in other_item.get("attempts") or []:
                        if other_item is item and other_attempt is attempt:
                            continue
                        other_challenge = other_attempt.get("challenge")
                        if isinstance(other_challenge, dict) and other_challenge.get("state") in PENDING_CHALLENGE_STATES:
                            others.append(f"{other_item.get('id')} attempt "
                                          f"{other_attempt.get('id')} "
                                          f"({other_challenge.get('state')})")
                if others:
                    if changed:
                        save_record_locked(queue_dir, record)
                    raise QueueError("another challenge is pending; run one challenge "
                                     "at a time: " + ", ".join(others))
                settings, unavailable = challenge_settings(
                    record.get("project"), record.get("workdir"), target,
                    options["effort"])
                if unavailable:
                    challenge = record_challenge_terminal(
                        record, item, attempt, "unavailable", "challenge",
                        unavailable, policy, target)
                else:
                    now = time.time()
                    launch_id = uuid.uuid4().hex
                    challenge = {
                        "state": "starting",
                        "decision": "challenge",
                        "reason": (options["reason"] or "").strip(),
                        "target": target,
                        "launch_id": launch_id,
                        "challenger": None,
                        "findings": None,
                        "policy": {"challenge": policy[0], "challenger_pass": policy[1]},
                        "settings": settings,
                        "brief": (options["brief"] or "").strip(),
                        "reserved_by": identity,
                        "created_at": now,
                        "updated_at": now,
                        "started_at": None,
                        "completed_at": None,
                        "admission_started_at": None,
                        "error": "",
                    }
                    attempt["challenge"] = challenge
                    challenge_event(record, item, attempt, challenge,
                                    f"{item.get('id')} attempt {attempt.get('id')} challenge reserved",
                                    launch_id=launch_id)
                    launch = {"queue_dir": queue_dir, "item": item.get("id"),
                              "attempt": attempt.get("id"), "launch_id": launch_id,
                              "record": record, "binding": binding,
                              "challenge": challenge}
            if terminal_payload is None and launch is None:
                terminal_payload = challenge_payload(record, item, attempt, challenge)
            save_record_locked(queue_dir, record)
    if launch is not None:
        runs_to_clear = [info.get("run"), launch["binding"].get("supervisor_run"),
                         launch["binding"].get("supervisor_root")]
        for run in list(dict.fromkeys(run for run in runs_to_clear if run)):
            haring_identity.clear_markers(run)
        pointer = (f"{queue_dir}:{launch['item']}:{launch['attempt']}:"
                   f"{launch['launch_id']}")
        env = clean_child_env()
        proc = subprocess.Popen(
            [sys.executable, os.path.join(HARING, "lib", "haring_queue.py"),
             "challenge-admit", pointer],
            cwd=HARING, env=env, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, close_fds=True)
        deadline = time.time() + challenge_start_timeout() + 5.0
        payload = None
        while time.time() < deadline:
            with queue_lock(queue_dir):
                record = load_record(queue_dir)
                changed = reconcile_challenges_locked(queue_dir, record)
                if changed:
                    save_record_locked(queue_dir, record)
                item = find_item(record, launch["item"])
                attempt = next((entry for entry in item.get("attempts", [])
                                if str(entry.get("id")) == str(launch["attempt"])), None)
                challenge = attempt.get("challenge") if attempt else None
                if isinstance(challenge, dict):
                    payload = challenge_payload(record, item, attempt, challenge)
            if not isinstance(challenge, dict) or challenge.get("state") != "starting":
                break
            if proc.poll() is not None and not challenge_reservation_busy(
                    queue_dir, launch["launch_id"]):
                break
            time.sleep(0.05)
        if payload is None:
            with queue_lock(queue_dir):
                record = load_record(queue_dir)
                item = find_item(record, launch["item"])
                attempt = next((entry for entry in item.get("attempts", [])
                                if str(entry.get("id")) == str(launch["attempt"])), {})
                challenge = attempt.get("challenge") or launch["challenge"]
                payload = challenge_payload(record, item, attempt, challenge)
        print(json.dumps(payload, indent=2))
        return 75 if payload.get("state") == "starting" else 0
    print(json.dumps(terminal_payload, indent=2))
    return 0


def cmd_challenge_admit(args):
    """Trusted internal admission for one reserved challenge launch identifier."""
    if len(args) != 1:
        raise QueueError("challenge-admit needs one reservation pointer")
    pointer = args[0]
    queue_dir, item_id, attempt_id, launch_id = parse_challenge_pointer(pointer)
    os.makedirs(os.path.join(queue_dir, "challenges"), exist_ok=True)
    lock_fd = os.open(challenge_lock_path(queue_dir, launch_id), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return 75
            raise
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            item, attempt = find_attempt_in_record(record, item_id, attempt_id)
            if item is None or attempt is None:
                raise QueueError("challenge reservation names no queue attempt")
            challenge = attempt.get("challenge")
            if not isinstance(challenge, dict) or str(challenge.get("launch_id")) != launch_id:
                raise QueueError("challenge reservation does not match the attempt")
            if challenge.get("state") != "starting":
                return 0
            changed = reconcile_challenges_locked(queue_dir, record)
            if changed:
                save_record_locked(queue_dir, record)
            if challenge.get("state") != "starting":
                return 0
            if challenge.get("admission_started_at") is not None:
                reason = "admission interrupted before a challenger run was published"
                set_challenge_state(record, item, attempt, challenge, "failed", reason,
                                    completed_at=time.time(), error=reason)
                save_record_locked(queue_dir, record)
                return 0
            problem = admission_authority_problem(record)
            if problem:
                reason = f"admission refused: {problem}"
                set_challenge_state(record, item, attempt, challenge, "failed", reason,
                                    completed_at=time.time(), error=reason)
                save_record_locked(queue_dir, record)
                return 0
            target, meta, target_problem, terminal = challenge_target_problem(record, item, attempt)
            if target_problem:
                reason = f"admission refused: {target_problem}"
                set_challenge_state(record, item, attempt, challenge,
                                    terminal or "failed", reason,
                                    completed_at=time.time(), error=reason)
                save_record_locked(queue_dir, record)
                return 0
            settings = challenge.get("settings") or {}
            if (not settings.get("driver") or not settings.get("model")
                    or not challenge.get("target")):
                reason = "challenge reservation has incomplete pinned settings"
                set_challenge_state(record, item, attempt, challenge, "failed", reason,
                                    completed_at=time.time(), error=reason)
                save_record_locked(queue_dir, record)
                return 0
            challenge["admission_started_at"] = time.time()
            save_record_locked(queue_dir, record)
            project = record.get("project")
            workdir = record.get("workdir")
            queue_id = record.get("id") or os.path.basename(queue_dir)
            brief_text = challenge.get("brief") or ""
        cdir = challenge_dir(queue_dir, launch_id)
        os.makedirs(cdir, exist_ok=True)
        env = clean_child_env()
        env.pop("HARING_CHALLENGE_LAUNCH", None)
        briefing = subprocess.run(
            [os.path.join(HARING, "bin", "haring-meta"), "--brief", "--target", target],
            cwd=project, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
        if briefing.returncode != 0:
            text = (briefing.stderr or briefing.stdout or "").strip()
            reason = "could not build challenger briefing: " + (" ".join(text.split())[:400] or f"exit {briefing.returncode}")
            with queue_lock(queue_dir):
                record = load_record(queue_dir)
                item, attempt = find_attempt_in_record(record, item_id, attempt_id)
                challenge = attempt.get("challenge") if attempt else None
                if isinstance(challenge, dict) and challenge.get("launch_id") == launch_id:
                    set_challenge_state(record, item, attempt, challenge, "failed", reason,
                                        completed_at=time.time(), error=reason)
                    save_record_locked(queue_dir, record)
            return 0
        generated = (briefing.stdout or "").strip().splitlines()
        source_brief = generated[-1].strip() if generated else ""
        if not source_brief or not os.path.isfile(source_brief):
            reason = "challenger briefing was not written"
            with queue_lock(queue_dir):
                record = load_record(queue_dir)
                item, attempt = find_attempt_in_record(record, item_id, attempt_id)
                challenge = attempt.get("challenge") if attempt else None
                if isinstance(challenge, dict) and challenge.get("launch_id") == launch_id:
                    set_challenge_state(record, item, attempt, challenge, "failed", reason,
                                        completed_at=time.time(), error=reason)
                    save_record_locked(queue_dir, record)
            return 0
        local_brief = os.path.join(cdir, "briefing.md")
        shutil.copyfile(source_brief, local_brief)
        lines = [
            "# Supervisor-owned worker challenge",
            "",
            f"Project: {project}",
            f"Queue: {queue_id}, item: {item_id}, attempt: {attempt_id}",
            f"Launch identifier: {launch_id}",
            f"Target worker run: {target}",
            f"Briefing: {local_brief}",
            "",
            "Read the briefing first, then challenge only the target worker run through "
            f"haring-ask --to {target}. Do not question any other run.",
        ]
        if brief_text:
            lines += ["", "Supervisor brief:", brief_text]
        task_path = os.path.join(cdir, "task.md")
        with open(task_path, "w") as f:
            f.write("\n".join(lines) + "\n")
        launch_env = clean_child_env()
        launch_env["HARING_CHALLENGE_LAUNCH"] = pointer
        launch_env["HARING_CHALLENGE_EFFORT_POLICY"] = settings.get("effort_policy") or ""
        command = [os.path.join(HARING, "bin", "haring-agent"), "challenger",
                   workdir, task_path, "--driver", settings.get("driver"),
                   "--model", settings.get("model")]
        if settings.get("effort"):
            command += ["--effort", settings.get("effort")]
        command.append("--no-pulse")
        result = subprocess.run(command, cwd=project, env=launch_env,
                                stdin=subprocess.DEVNULL, capture_output=True, text=True)
        rc = result.returncode
        if rc == 75:
            with queue_lock(queue_dir):
                record = load_record(queue_dir)
                item, attempt = find_attempt_in_record(record, item_id, attempt_id)
                challenge = attempt.get("challenge") if attempt else None
                if isinstance(challenge, dict) and challenge.get("launch_id") == launch_id \
                        and challenge.get("state") == "starting":
                    challenge["admission_started_at"] = None
                    challenge["error"] = "project admission is busy; retry"
                    append_event(record, "challenge_retry",
                                 f"{item.get('id')} attempt {item_id} challenge admission busy",
                                 item=item.get("id"), attempt=attempt.get("id"),
                                 launch_id=launch_id, reason=challenge["error"])
                    save_record_locked(queue_dir, record)
            return 75
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            item, attempt = find_attempt_in_record(record, item_id, attempt_id)
            challenge = attempt.get("challenge") if attempt else None
            if not isinstance(challenge, dict) or challenge.get("launch_id") != launch_id:
                return 0
            if challenge.get("state") != "starting":
                return 0
            run = None
            if rc == 0:
                outputs = (result.stdout or "").strip().splitlines()
                candidate = outputs[-1].strip() if outputs else ""
                if candidate and os.path.isdir(candidate):
                    run = canonical(candidate)
            if run is None:
                found = find_challenge_run(record.get("job"), launch_id)
                if found and os.path.isdir(found):
                    run = canonical(found)
            if run is not None:
                challenge["challenger"] = run
                set_challenge_state(record, item, attempt, challenge, "running", "",
                                    started_at=time.time(), error="")
                save_record_locked(queue_dir, record)
            else:
                text = (result.stderr or "").strip() or (result.stdout or "").strip()
                reason = " ".join(text.split())[:500] or f"haring-agent exited {rc}"
                set_challenge_state(record, item, attempt, challenge, "failed",
                                    f"challenger launch failed: {reason}",
                                    completed_at=time.time(),
                                    error=f"challenger launch failed: {reason}")
                save_record_locked(queue_dir, record)
        return 0
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def cmd_challenge_verify(args):
    """Verify a trusted challenge launch pointer and print its bound queue metadata."""
    if len(args) != 11:
        raise QueueError("challenge-verify needs pointer, project, workdir, kind, driver, model, effort, effort_policy, tools, data and untrusted_instructions")
    (pointer, project, workdir, kind, driver, model, effort, effort_policy,
     tools, data, untrusted) = args
    queue_dir, item_id, attempt_id, launch_id = parse_challenge_pointer(pointer)
    record = load_record(queue_dir)
    real_queue = os.path.realpath(queue_dir)
    real_project = os.path.realpath(project)
    if os.path.realpath(record.get("project", "")) != real_project:
        raise QueueError("challenge launch project does not match the queue record")
    if os.path.realpath(record.get("job", "")) != os.path.realpath(
            os.path.dirname(os.path.dirname(real_queue))):
        raise QueueError("challenge launch job does not match the queue record")
    if os.path.dirname(os.path.realpath(record.get("job", ""))) != os.path.realpath(
            os.path.join(real_project, ".haring", "runs")):
        raise QueueError("challenge launch job is not under the queue project")
    if record.get("id") and str(record.get("id")) != os.path.basename(real_queue):
        raise QueueError("challenge launch queue id does not match the queue folder")
    if os.path.realpath(record.get("workdir", "")) != os.path.realpath(workdir):
        raise QueueError("challenge launch workdir does not match the queue record")
    if kind != "challenger":
        raise QueueError("challenge admission supports only the challenger kind")
    item, attempt = find_attempt_in_record(record, item_id, attempt_id)
    if item is None:
        raise QueueError(f"challenge launch item does not exist: {item_id}")
    if attempt is None:
        raise QueueError(f"challenge launch attempt does not exist: {attempt_id}")
    challenge = attempt.get("challenge")
    if not isinstance(challenge, dict) or str(challenge.get("launch_id")) != launch_id:
        raise QueueError("challenge launch reservation does not match the attempt")
    if challenge.get("state") != "starting":
        raise QueueError(f"challenge launch is {challenge.get('state')}, not starting")
    problem = admission_authority_problem(record)
    if problem:
        code = 75 if ("live" in problem or "owner" in problem) else 2
        raise QueueError(f"challenge admission authority refused: {problem}", code)
    target, meta, target_problem, terminal = challenge_target_problem(record, item, attempt)
    if target_problem:
        raise QueueError(f"challenge admission target refused: {target_problem}")
    pinned = challenge.get("settings") or {}
    comparisons = (
        ("driver", pinned.get("driver"), driver),
        ("model", pinned.get("model"), model),
        ("effort", pinned.get("effort") or "", effort or ""),
        ("effort_policy", pinned.get("effort_policy"), effort_policy),
    )
    for name, pinned_value, settled in comparisons:
        if (pinned_value or "") != (settled or ""):
            raise QueueError(f"challenge launch settings differ from pinned {name}: got {settled!r}, pinned {pinned_value!r}")
    if (tools or "").strip():
        raise QueueError("challenge launch does not accept tools")
    if arg_bool(data):
        raise QueueError("challenge launch does not accept --data")
    if arg_bool(untrusted):
        raise QueueError("challenge launch does not accept --untrusted-instructions")
    queue_id = record.get("id") or os.path.basename(queue_dir)
    print(queue_id)
    print(item_id)
    print(attempt_id)
    print(launch_id)
    print(record.get("job"))
    print(target)
    return 0


def cmd_close(args):
    """Close a drained queue owned by a run."""
    if len(args) != 1:
        raise QueueError("close needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "close")
        check_owner(record, "close", identity)
        state = record.get("state")
        if state != "drained":
            raise QueueError(f"close applies only to a drained queue; queue is {state}")
        owner = record.get("owner")
        if not owner or owner == "orchestrator":
            raise QueueError("close applies only to a run-owned drained queue; an orchestrator-owned queue closes itself when drained")
        changed = reconcile_challenges_locked(queue_dir, record)
        if scan_questions_locked(queue_dir, record):
            changed = True
        if isinstance(record.get("supervisor_binding"), dict):
            blocked = open_or_passed_questions(record)
            if blocked:
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError("cannot close queue while an item has an open or "
                                 "passed-on question: "
                                 + ", ".join(question_label(question) for question in blocked))
        pending = record_pending_challenges(record)
        if pending:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError("cannot close queue while challenges are pending: "
                             + ", ".join(pending))
        missing = record_missing_required_challenges(record)
        if missing:
            if changed:
                save_record_locked(queue_dir, record)
            raise QueueError("cannot close queue while required challenges are missing: "
                             + ", ".join(missing))
        if isinstance(record.get("supervisor_binding"), dict):
            no_result = [str(item.get("id")) for item in record.get("items") or []
                         if item.get("state") in FINISHED_ITEM_STATES
                         and not item_has_result(item)]
            if no_result:
                if changed:
                    save_record_locked(queue_dir, record)
                raise QueueError("cannot close queue while a finished item has no result: "
                                 + ", ".join(no_result))
        record["state"] = "closed"
        append_event(record, "closed", "queue closed")
        save_record_locked(queue_dir, record)
    return 0


def cmd_claim(args):
    """Claim a queue with no owner."""
    if len(args) != 1:
        raise QueueError("claim needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    info = caller_info()
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        binding = record.get("supervisor_binding")
        supervisor_bound = isinstance(binding, dict)
        orchestrator_claim = False
        guardian_takeover = False
        handover_owner = None
        if supervisor_bound:
            if info.get("kind") == "orchestrator" and identity == "orchestrator":
                owner = record.get("owner")
                if owner and owner != "orchestrator":
                    if owner_is_lost(record.get("project"), owner):
                        check_owner_loss_locked(record, queue_dir,
                                                owner_grace_from_env(), time.time())
                check_owner(record, "claim", identity)
                orchestrator_claim = True
            elif info.get("kind") == "supervisor":
                check_supervisor_binding(record, info, "claim")
                owner = record.get("owner")
                ownerless = owner is None or owner == ""
                guardian = supervisor_guardian_active(record)
                if not ownerless and not guardian:
                    run = info.get("run")
                    project = binding.get("project") or record.get("project")
                    continuation = bool(
                        run and owner
                        and canonical(run) != canonical(owner)
                        and haring_identity.chain_reaches(run, owner, project))
                    if not (continuation and report_landed(owner)):
                        raise QueueError(
                            f"queue already has an owner ({owner}); claim works only on a queue "
                            "with no owner, an orchestrator supervisor_guardian, or by a "
                            "continuation of that owner after the owner reported.")
                    handover_owner = owner
                guardian_takeover = guardian
            else:
                raise QueueError("this queue is bound to a supervisor root; only the bound root "
                                 "or an authorized continuation can claim it")
        elif info.get("kind") == "supervisor":
            check_supervisor_binding(record, info, "claim")
            check_owner(record, "claim", identity)
        else:
            check_owner(record, "claim", identity)
        if record.get("state") == "running":
            require_fresh_pulse(record["project"])
        if guardian_takeover:
            previous = record.get("owner")
        elif handover_owner is not None:
            previous = handover_owner
        else:
            previous = record.get("owner_lost_from")
        if orchestrator_claim:
            record["supervisor_guardian"] = {
                "by": "orchestrator",
                "at": time.time(),
                "previous_owner": previous,
                "supervisor_root": binding.get("supervisor_root"),
                "supervisor_run": binding.get("supervisor_run"),
            }
        elif guardian_takeover or (supervisor_bound and info.get("kind") == "supervisor"):
            record.pop("supervisor_guardian", None)
        record["owner"] = identity
        record.pop("owner_lost_from", None)
        record.pop("owner_lost_at", None)
        record.pop("owner_cleanup_at", None)
        event_fields = {"owner": identity, "previous_owner": previous}
        if orchestrator_claim:
            event_fields["guardian"] = True
        elif guardian_takeover:
            event_fields["guardian_cleared"] = True
        append_event(record, "claimed", f"claimed by {identity}", **event_fields)
        state = record.get("state")
        if supervisor_bound and state == "running":
            resumed_fields = clear_supervisor_early_stop(record)
            append_event(record, "resumed", "queue resumed by claim", requeued=[],
                         **resumed_fields)
        save_record_locked(queue_dir, record)
    if state == "running":
        start_dispatcher(queue_dir)
    return 0


def item_run_folders(item):
    """The non-empty run folders recorded by an item's attempts."""
    runs = []
    for attempt in item.get("attempts", []):
        run = attempt.get("run")
        if run and run not in runs:
            runs.append(run)
    return runs


def item_lines(record):
    """One line per item plus one per attempt; attempt numbers count across the queue."""
    lines = []
    items = record.get("items", [])
    if not items:
        return ["  (no items)"]
    for item in items:
        attempts = item.get("attempts", [])
        runs = item_run_folders(item)
        lines.append(
            f"  {item.get('id')}: {item.get('state')} task={item.get('task', '-')} "
            f"latest_attempt={attempts[-1].get('id') if attempts else '-'} "
            f"runs={','.join(runs) if runs else '-'}")
        for attempt in attempts:
            run = attempt.get("run") or "-"
            extra = ""
            if attempt.get("validation_result"):
                extra += f" validation={attempt.get('validation_result')}"
            if attempt.get("stop_requested") is not None and attempt.get("stop_confirmed") is None:
                extra += " stop=requested"
            elif attempt.get("stop_confirmed") is not None:
                extra += " stop=confirmed"
            challenge = attempt.get("challenge")
            if isinstance(challenge, dict):
                extra += f" challenge={challenge.get('state') or '-'}"
                if challenge.get("launch_id"):
                    extra += f" challenge_launch={challenge.get('launch_id')}"
                if challenge.get("challenger"):
                    extra += f" challenger={challenge.get('challenger')}"
            if attempt.get("fixed_commit"):
                extra += (f" fixed={attempt.get('fixed_commit')} "
                          f"files={','.join(attempt.get('fixed_files') or []) or '-'}")
            lines.append(
                f"    attempt {attempt.get('id')}: {attempt.get('state')} run={run} "
                f"tools={attempt.get('tools', '') or '-'} "
                f"result={attempt.get('result') or '-'} "
                f"launch_error={attempt.get('launch_error') or '-'}{extra}")
    return lines


def cmd_status(args):
    """Print the queue header and every item, or the record as JSON."""
    as_json = False
    positional = []
    for arg in args:
        if arg == "--json":
            as_json = True
        elif arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        else:
            positional.append(arg)
    if len(positional) != 1:
        raise QueueError("status needs one queue")
    queue_dir = resolve_queue_arg(positional[0])
    info = caller_info()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "status")
        changed = reconcile_challenges_locked(queue_dir, record)
        if isinstance(record.get("supervisor_binding"), dict) \
                and scan_questions_locked(queue_dir, record):
            changed = True
        if changed:
            save_record_locked(queue_dir, record)
    if info.get("kind") == "supervisor" and info.get("run") \
            and isinstance(record.get("supervisor_binding"), dict):
        open_ids = [question.get("id") for question in record.get("questions") or []
                    if question.get("state") == "open" and question.get("id") is not None]
        if open_ids:
            update_supervisor_wait_state(queue_dir, info["run"], listed_questions=open_ids)
    if as_json:
        output = json.loads(json.dumps(record))
        output["folder"] = queue_dir
        for item in output.get("items", []):
            item["run_folders"] = item_run_folders(item)
        print(json.dumps(output, indent=2))
        return 0
    settings = record.get("settings", {})
    print(f"queue: {record.get('id') or os.path.basename(queue_dir)}")
    print(f"folder: {queue_dir}")
    print(f"state: {record.get('state')}")
    print(f"revision: {record.get('revision')}")
    print(f"owner: {record.get('owner') or 'none'}")
    print(f"kind: {record.get('kind')}")
    print(f"workdir: {record.get('workdir')}")
    print("settings: " + " ".join([
        f"driver={settings.get('driver', '')}",
        f"model={settings.get('model', '')}",
        f"effort={settings.get('effort', '')}",
        f"effort_policy={settings.get('effort_policy', '')}",
        f"tools={settings.get('tools', '')}",
        f"data={int(bool(settings.get('data')))}",
        f"untrusted_instructions={int(bool(settings.get('untrusted_instructions')))}",
    ]))
    print(f"parallel: {record.get('parallel')} (project cap {record.get('project_cap')})")
    print(f"order: {'in order' if record.get('in_order') else 'parallel'}")
    wait_reason = order_wait_reason(record)
    if wait_reason:
        print(f"waiting for: {wait_reason}")
    if record.get("supervisor_binding"):
        binding = record["supervisor_binding"]
        print(f"supervisor binding: run={binding.get('supervisor_run')} root={binding.get('supervisor_root')}")
    if record.get("stopped_early") and record.get("stopped_early") != "none":
        print(f"stopped early: {record.get('stopped_early')} - {record.get('stop_detail') or ''}")
    print(f"events: {len(record.get('events', []))}")
    if isinstance(record.get("supervisor_binding"), dict):
        q_lines = question_lines(record)
        if q_lines:
            print("questions:")
            print("\n".join(q_lines))
    print("items:")
    print("\n".join(item_lines(record)))
    return 0


def progress_age(queue_dir, now):
    """Seconds since the dispatcher last touched <queue>/progress."""
    try:
        return max(0.0, now - os.path.getmtime(os.path.join(queue_dir, "progress")))
    except OSError:
        return None


def changed_item_ids(new_events):
    """Item ids touched by new events, in first-seen order."""
    ids = []
    for event in new_events:
        candidates = []
        if isinstance(event.get("item"), str):
            candidates.append(event["item"])
        if isinstance(event.get("items"), list):
            candidates.extend(str(value) for value in event["items"])
        for value in candidates:
            if value not in ids:
                ids.append(value)
    return ids


def pending_challenge_wait_lines(record, now=None):
    """One line per pending challenge naming the item, live challenger and elapsed time."""
    if now is None:
        now = time.time()
    lines = []
    for item in record.get("items", []):
        for attempt in item.get("attempts", []):
            challenge = attempt.get("challenge")
            if not isinstance(challenge, dict) or challenge.get("state") not in PENDING_CHALLENGE_STATES:
                continue
            started = challenge.get("started_at") or challenge.get("created_at") or now
            try:
                elapsed = max(0.0, now - float(started))
            except (TypeError, ValueError):
                elapsed = 0.0
            challenger = challenge.get("challenger")
            live = bool(challenger) and reconcile_run_outcome(challenger)[0] == "running"
            if live:
                state_text = f"alive for {elapsed:.1f}s"
            else:
                state_text = f"not live; the queue will settle it (elapsed {elapsed:.1f}s)"
            lines.append(
                f"pending challenge: item {item.get('id')} attempt {attempt.get('id')} "
                f"challenger {challenger or 'not published'} {state_text}")
    return lines


WAIT_STEPS_FILE = "wait-steps.json"


def wait_state_read(queue_dir):
    """The combined wait state from wait-steps.json, migrating old flat step maps."""
    state_path = os.path.join(queue_dir, WAIT_STEPS_FILE)
    try:
        with open(state_path) as f:
            loaded = json.load(f)
    except (OSError, ValueError):
        loaded = {}
    if not isinstance(loaded, dict):
        loaded = {}
    if "steps" in loaded or "supervisors" in loaded:
        steps = loaded.get("steps")
        supervisors = loaded.get("supervisors")
        return {
            "steps": steps if isinstance(steps, dict) else {},
            "supervisors": supervisors if isinstance(supervisors, dict) else {},
        }
    return {"steps": loaded, "supervisors": {}}


def write_wait_state(queue_dir, state):
    """Atomically replace wait-steps.json with the combined wait state."""
    state_path = os.path.join(queue_dir, WAIT_STEPS_FILE)
    fd, tmp = tempfile.mkstemp(prefix=".wait-steps.", suffix=".tmp", dir=queue_dir)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(state, f, indent=2)
            f.write("\n")
        os.chmod(tmp, 0o644)
        os.replace(tmp, state_path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def wait_supervisor_state(queue_dir, run):
    """What wait or status already announced for one supervisor run in this queue."""
    entry = wait_state_read(queue_dir)["supervisors"].get(canonical(run))
    if not isinstance(entry, dict):
        entry = {}
    try:
        said_size = int(entry.get("said_size") or 0)
    except (TypeError, ValueError):
        said_size = 0
    listed = entry.get("listed_questions")
    if not isinstance(listed, list):
        listed = []
    return {
        "said_size": max(0, said_size),
        "listed_questions": [str(value) for value in listed if isinstance(value, str)],
    }


def update_supervisor_wait_state(queue_dir, run, said_size=None, listed_questions=None):
    """Save one supervisor run's announced said.jsonl size or listed open questions."""
    key = canonical(run)
    with queue_lock(queue_dir):
        state = wait_state_read(queue_dir)
        entry = state["supervisors"].get(key)
        if not isinstance(entry, dict):
            entry = {}
        if said_size is not None:
            entry["said_size"] = int(said_size)
        if listed_questions:
            existing = entry.get("listed_questions")
            ids = ([str(value) for value in existing if isinstance(value, str)]
                   if isinstance(existing, list) else [])
            for qid in listed_questions:
                qid = str(qid)
                if qid not in ids:
                    ids.append(qid)
            entry["listed_questions"] = ids
        if not entry:
            return
        state["supervisors"][key] = entry
        write_wait_state(queue_dir, state)


def wait_timeout_progress(queue_dir, record, now=None):
    """Up to three new step rows per running item since the last wait timeout, or its unchanged age."""
    if not isinstance(record.get("supervisor_binding"), dict):
        return []
    if now is None:
        now = time.time()
    with queue_lock(queue_dir):
        state = wait_state_read(queue_dir)
        steps = state["steps"]
        lines = []
        touched = False
        for item in record.get("items", []):
            if item.get("state") != "running":
                continue
            attempt = next((entry for entry in reversed(item.get("attempts") or [])
                            if entry.get("state") == "running"), None)
            if attempt is None:
                continue
            touched = True
            key = f"{item.get('id')}:{attempt.get('id')}"
            run = attempt.get("run")
            events_path = os.path.join(run, "events.jsonl") if run else ""
            try:
                start = float(attempt.get("started_at") or attempt.get("created_at") or now)
            except (TypeError, ValueError):
                start = now
            entries = []
            pos = int(steps.get(key) or 0)
            if run and os.path.isfile(events_path):
                reader = haring_events.RunReader()
                reader.pos = pos
                try:
                    entries = reader.read(events_path)
                except Exception:
                    entries = []
                steps[key] = reader.pos
            rows = haring_view.step_rows(start, entries, now) if entries else []
            if rows:
                for row in rows[-3:]:
                    lines.append(f"  {item.get('id')} attempt {attempt.get('id')} step: {row}")
            else:
                try:
                    changed_at = (os.path.getmtime(events_path)
                                  if run and os.path.exists(events_path) else start)
                except OSError:
                    changed_at = start
                unchanged = max(0.0, now - changed_at)
                lines.append(f"  {item.get('id')} attempt {attempt.get('id')} unchanged for "
                             f"{haring_view.fmt_elapsed(unchanged)}")
        if touched:
            write_wait_state(queue_dir, state)
        return lines

def wait_header(queue_dir, record, cursor, new_events, compact=False):
    """The full header and item snapshot, or only new events and changed items."""
    now = time.time()
    if compact:
        lines = [f"state: {record.get('state')}", f"cursor: {cursor}"]
        wait_reason = order_wait_reason(record)
        if wait_reason:
            lines.append(f"waiting for: {wait_reason}")
        lines.extend(pending_challenge_wait_lines(record, now))
        if isinstance(record.get("supervisor_binding"), dict):
            q_lines = question_lines(record)
            if q_lines:
                lines.append("questions:")
                lines.extend(q_lines)
        if new_events:
            lines.append(f"events: {len(new_events)}")
            for event in new_events:
                line = f"  {event.get('seq')} {event.get('type', 'event')}"
                if event.get("message"):
                    line += f" - {event['message']}"
                lines.append(line)
        else:
            lines.append("events: none")
        changed = set(changed_item_ids(new_events))
        selected = [item for item in record.get("items", [])
                    if str(item.get("id")) in changed]
        if selected:
            lines.append("items:")
            lines.extend(item_lines({"items": selected}))
        else:
            lines.append("items: none")
        return "\n".join(lines)
    alive_path = os.path.join(queue_dir, "alive")
    if os.path.exists(alive_path):
        try:
            age = max(0.0, now - os.path.getmtime(alive_path))
            state = "running" if haring_live.fresh(alive_path) else "not running"
            heartbeat = f"{age:.1f}s ({state})"
        except OSError:
            heartbeat = "not running (alive unreadable)"
    else:
        heartbeat = "not running (alive missing)"
    age = progress_age(queue_dir, now)
    progress = f"{age:.1f}s" if age is not None else "unknown"
    lines = [
        f"dispatcher heartbeat age: {heartbeat}",
        f"progress age: {progress}",
        f"state: {record.get('state')}",
        f"cursor: {cursor}",
    ]
    wait_reason = order_wait_reason(record)
    if wait_reason:
        lines.append(f"waiting for: {wait_reason}")
    lines.extend(pending_challenge_wait_lines(record, now))
    if isinstance(record.get("supervisor_binding"), dict):
        q_lines = question_lines(record)
        if q_lines:
            lines.append("questions:")
            lines.extend(q_lines)
    if new_events:
        lines.append(f"events: {len(new_events)}")
        for event in new_events:
            line = f"  {event.get('seq')} {event.get('type', 'event')}"
            if event.get("message"):
                line += f" - {event['message']}"
            lines.append(line)
    else:
        lines.append("events: none")
    lines.append("items:")
    lines.extend(item_lines(record))
    return "\n".join(lines)


def queue_ended(record):
    """Whether the queue has ended: drained, closed, or stopping with nothing active."""
    state = record.get("state")
    if state in ("drained", "closed"):
        return True
    if state != "stopping":
        return False
    for item in record.get("items", []):
        if item.get("state") in ("starting", "running"):
            return False
        for attempt in item.get("attempts", []):
            if attempt.get("state") in ("starting", "running"):
                return False
    return True


def parse_wait(args):
    """Parse wait arguments: queue, optional cursor, timeout and compact flag."""
    queue_arg = None
    after = None
    timeout = 180.0
    compact = False
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--compact":
            compact = True
            index += 1
            continue
        if arg == "--after":
            if index + 1 >= len(args):
                raise QueueError("--after needs a sequence number")
            value = args[index + 1]
            if not (value.isascii() and value.isdigit()):
                raise QueueError("--after must be a whole number of 0 or more")
            after = int(value)
            index += 2
            continue
        if arg == "--timeout":
            if index + 1 >= len(args):
                raise QueueError("--timeout needs seconds")
            value = args[index + 1]
            try:
                timeout = float(value)
            except ValueError:
                raise QueueError("--timeout must be a number of seconds")
            if timeout != timeout or timeout in (float("inf"), float("-inf")) or timeout < 0:
                raise QueueError("--timeout must be a number of seconds")
            if timeout > 300:
                timeout = 300.0
            index += 2
            continue
        if arg.startswith("--"):
            raise QueueError(f"unknown argument: {arg}")
        if queue_arg is not None:
            raise QueueError("wait needs one queue")
        queue_arg = arg
        index += 1
    if queue_arg is None:
        raise QueueError("wait needs a queue")
    return queue_arg, after, timeout, compact


def emit_wait_header(queue_dir, record, cursor, new_events, compact, supervisor_run=None):
    """Print a wait header and remember the open questions it listed for a supervisor run."""
    print(wait_header(queue_dir, record, cursor, new_events, compact))
    if supervisor_run and isinstance(record.get("supervisor_binding"), dict):
        open_ids = [question.get("id") for question in record.get("questions") or []
                    if question.get("state") == "open" and question.get("id") is not None]
        if open_ids:
            update_supervisor_wait_state(queue_dir, supervisor_run, listed_questions=open_ids)


def cmd_wait(args):
    """Wait for events after the cursor, timeout, queue end or a stopped dispatcher."""
    queue_arg, after, timeout, compact = parse_wait(args)
    queue_dir = resolve_queue_arg(queue_arg)
    info = caller_info()
    supervisor_run = info.get("run") if info.get("kind") == "supervisor" else None
    without_after = after is None
    deadline = time.monotonic() + timeout
    while True:
        record = load_record(queue_dir)
        check_supervisor_binding(record, info, "wait")
        supervised = isinstance(record.get("supervisor_binding"), dict)
        if supervised and supervisor_run:
            said_path = os.path.join(supervisor_run, "said.jsonl")
            announced = wait_supervisor_state(queue_dir, supervisor_run)["said_size"]
            try:
                current_size = os.path.getsize(said_path)
            except OSError:
                current_size = announced
            if current_size > announced:
                update_supervisor_wait_state(queue_dir, supervisor_run,
                                             said_size=current_size)
                print("a message for the supervisor has arrived.")
                return 0
        if supervised:
            with queue_lock(queue_dir):
                record = load_record(queue_dir)
                if scan_questions_locked(queue_dir, record):
                    save_record_locked(queue_dir, record)
        events = record.get("events", [])
        if after is None:
            after = max([int(event.get("seq", 0)) for event in events] or [0])
        new_events = sorted(
            [event for event in events if int(event.get("seq", 0)) > after],
            key=lambda event: int(event.get("seq", 0)))
        if new_events:
            cursor = int(new_events[-1].get("seq", after))
            emit_wait_header(queue_dir, record, cursor, new_events, compact, supervisor_run)
            return 0
        if without_after and supervised and supervisor_run:
            listed = set(wait_supervisor_state(queue_dir, supervisor_run)["listed_questions"])
            unlisted = [question.get("id")
                        for question in record.get("questions") or []
                        if question.get("state") == "open"
                        and question.get("id") is not None
                        and str(question.get("id")) not in listed]
            if unlisted:
                emit_wait_header(queue_dir, record, after, [], compact, supervisor_run)
                return 0
        if queue_ended(record):
            emit_wait_header(queue_dir, record, after, [], compact, supervisor_run)
            return 5
        paused_for_answer = (
            supervised
            and record.get("state") == "paused"
            and any(question.get("state") == "passed_on" and not question.get("answer")
                    for question in record.get("questions") or []))
        if not paused_for_answer and not haring_live.fresh(os.path.join(queue_dir, "alive")):
            emit_wait_header(queue_dir, record, after, [], compact, supervisor_run)
            queue_id = record.get("id") or os.path.basename(queue_dir)
            print(f"resume: haring-agent queue resume {queue_id}")
            return 6
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            emit_wait_header(queue_dir, record, after, [], compact, supervisor_run)
            for line in wait_timeout_progress(queue_dir, record):
                print(line)
            return 4
        time.sleep(min(WAIT_POLL_INTERVAL, remaining))


def touch(path):
    """Create a file when needed and stamp its modification time now."""
    try:
        with open(path, "a"):
            pass
        os.utime(path, None)
        return True
    except OSError:
        return False


def progress_limit_from_env():
    """The progress limit in seconds, from its environment override or 300."""
    value = os.environ.get(PROGRESS_LIMIT_ENV)
    if value:
        try:
            limit = float(value)
            if limit > 0:
                return limit
        except ValueError:
            pass
    return PROGRESS_LIMIT_DEFAULT


def owner_grace_from_env():
    """The owner-loss grace period in seconds, from its environment override or 300."""
    value = os.environ.get(OWNER_GRACE_ENV)
    if value:
        try:
            grace = float(value)
            if grace >= 0:
                return grace
        except ValueError:
            pass
    return OWNER_GRACE_DEFAULT


def clean_child_env():
    """This process's environment without queue, nesting and cap override markers."""
    env = dict(os.environ)
    for key in ("HARING_NESTED", "HARING_ALLOW_NESTING", "HARING_QUEUE_ITEM",
                "HARING_QUEUE_SETTLE", "HARING_QUEUE_DRIVER",
                "HARING_QUEUE_EFFORT_POLICY", "HARING_CHALLENGE_LAUNCH",
                "HARING_CHALLENGE_EFFORT_POLICY", "MAX_PARALLEL_WORKERS",
                "HARING_SUPERVISOR_SESSION", "HARING_SUPERVISOR_AGENT"):
        env.pop(key, None)
    return env


def heartbeat_loop(queue_dir, progress_limit, started):
    """Touch alive every second, and end the dispatcher when progress is too old."""
    progress_path = os.path.join(queue_dir, "progress")
    alive_path = os.path.join(queue_dir, "alive")
    queue_record = os.path.join(queue_dir, "queue.json")
    while True:
        if not os.path.isfile(queue_record):
            return
        try:
            stamp = max(os.path.getmtime(progress_path), started)
        except OSError:
            stamp = started
        age = time.time() - stamp
        if age >= progress_limit:
            os._exit(0)
        touch(alive_path)
        time.sleep(HEARTBEAT_INTERVAL)


def live_run_count(project):
    """Count live haring-agent runs as haring-agent counts them, challengers excluded."""
    count = 0
    for meta_path in glob.glob(os.path.join(project, ".haring", "runs", "*", "agents", "*", "meta")):
        if not os.path.isfile(meta_path):
            continue
        fields = {}
        try:
            with open(meta_path) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep:
                        fields[key] = value.strip().strip("'")
        except OSError:
            continue
        pid = str(fields.get("pid") or "")
        if not pid.isdigit():
            continue
        run = os.path.dirname(meta_path)
        report = os.path.join(run, "report.json")
        try:
            if os.path.exists(report) and os.path.getsize(report) > 0:
                continue
        except OSError:
            continue
        alive = os.path.join(run, "alive")
        if not os.path.exists(alive):
            continue
        if fields.get("kind") == "challenger":
            continue
        if haring_live.fresh(alive):
            count += 1
    return count


def find_attempt_in_record(record, item_id, attempt_id):
    """Return (item, attempt) by ids, or (None, None)."""
    for item in record.get("items", []):
        if str(item.get("id")) != str(item_id):
            continue
        for attempt in item.get("attempts", []):
            if str(attempt.get("id")) == str(attempt_id):
                return item, attempt
        return item, None
    return None, None


def attempt_lock_path(queue_dir, attempt_id):
    """The per-attempt launcher lock path."""
    return os.path.join(queue_dir, "attempts", f"{attempt_id}.lock")


def try_attempt_lock(queue_dir, attempt_id):
    """Take an attempt lock without waiting, returning fd or None when busy."""
    attempts_dir = os.path.join(queue_dir, "attempts")
    os.makedirs(attempts_dir, exist_ok=True)
    fd = os.open(attempt_lock_path(queue_dir, attempt_id), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(fd)
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return None
        raise
    return fd


def release_lock_fd(fd):
    """Release an flock held through fd and close it."""
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def find_run_meta(job, queue_id, item_id, attempt_id):
    """A run folder under job whose meta carries this queue attempt id, or None."""
    matches = []
    for meta_path in glob.glob(os.path.join(job, "agents", "*", "meta")):
        fields = {}
        try:
            with open(meta_path) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep:
                        fields[key] = value.strip().strip("'")
        except OSError:
            continue
        if str(fields.get("queue_attempt", "")) != str(attempt_id):
            continue
        if "queue" in fields and fields["queue"] != str(queue_id):
            continue
        if "queue_item" in fields and fields["queue_item"] != str(item_id):
            continue
        try:
            stamp = os.path.getmtime(meta_path)
        except OSError:
            stamp = 0
        matches.append((stamp, os.path.dirname(meta_path)))
    if not matches:
        return None
    matches.sort()
    return matches[-1][1]


def scan_questions_locked(queue_dir, record):
    """Read new ask.jsonl lines into question events, and into numbered queue questions.

    A supervisor-bound queue gives each new question a stable queue id (Q1, Q2, ...),
    state open and its source offset, event sequence and state in the same record the
    caller saves under the lock. An ordinary queue keeps its question event unchanged.
    """
    changed = False
    supervised = isinstance(record.get("supervisor_binding"), dict)
    questions = record.setdefault("questions", []) if supervised else None
    for item in record.get("items", []):
        for attempt in item.get("attempts", []):
            if attempt.get("state") not in ("starting", "running"):
                continue
            run = attempt.get("run")
            if not run:
                continue
            ask_path = os.path.join(run, "ask.jsonl")
            pos = int(attempt.get("ask_pos") or 0)
            try:
                with open(ask_path, "rb") as f:
                    f.seek(pos)
                    data = f.read()
            except OSError:
                continue
            end = data.rfind(b"\n")
            if end < 0:
                continue
            complete = data[:end + 1]
            attempt["ask_pos"] = pos + len(complete)
            changed = True
            line_offset = pos
            for raw in complete.split(b"\n")[:-1]:
                start_offset = line_offset
                line_offset += len(raw) + 1
                if not raw.strip():
                    continue
                text_line = raw.decode("utf-8", "replace")
                try:
                    parsed = json.loads(text_line)
                    question = parsed.get("content", "") if isinstance(parsed, dict) else text_line
                except ValueError:
                    question = text_line
                if not isinstance(question, str):
                    question = str(question)
                count = int(attempt.get("ask_count") or 0) + 1
                attempt["ask_count"] = count
                message = question or "(empty question)"
                if not supervised:
                    append_event(record, "question", message, item=item.get("id"),
                                 attempt=attempt.get("id"), run=run, question=question, n=count)
                    continue
                qid = next_question_id(record)
                event = append_event(record, "question", message, item=item.get("id"),
                                     attempt=attempt.get("id"), run=run, question=question,
                                     n=count, id=qid, state="open",
                                     source_offset=start_offset)
                entry = {
                    "id": qid,
                    "item": item.get("id"),
                    "attempt": attempt.get("id"),
                    "run": run,
                    "question": question,
                    "asked_at": event.get("at"),
                    "source_offset": start_offset,
                    "event": event.get("seq"),
                    "state": "open",
                    "delivery": None,
                }
                questions.append(entry)
    return changed


def reconcile_run_outcome(run):
    """The next state and result of a running attempt from its run folder."""
    if not run or not os.path.isdir(run):
        return "failed", "crashed"
    if os.path.exists(os.path.join(run, "stopped")):
        return "killed", "killed"
    if os.path.exists(os.path.join(run, "stalled")):
        return "failed", "stalled"
    report_path = os.path.join(run, "report.json")
    if os.path.isfile(report_path):
        try:
            size = os.path.getsize(report_path)
        except OSError:
            size = 0
        if size > 0:
            try:
                with open(report_path) as f:
                    report = json.load(f)
            except (OSError, ValueError):
                return "failed", "bad report"
            if not isinstance(report, dict):
                return "failed", "bad report"
            if report.get("is_error") is True or report.get("structured_output") is None:
                return "failed", "bad report"
            return "done", "done"
        if not os.path.exists(os.path.join(run, "run.sh")):
            return "failed", "crashed"
    if haring_live.fresh(os.path.join(run, "alive")):
        return "running", None
    return "failed", "crashed"


def report_landed(run):
    """Whether a run has a non-empty report.json."""
    report = os.path.join(run, "report.json")
    try:
        return os.path.exists(report) and os.path.getsize(report) > 0
    except OSError:
        return False


def challenge_reservation_busy(queue_dir, launch_id):
    """Whether an admission process currently holds this challenge's reservation lock."""
    path = challenge_lock_path(queue_dir, launch_id)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return True
            return False
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


TERMINAL_ATTEMPT_STATES = ("done", "failed", "killed", "launch_error",
                           "never_started", "abandoned", "removed")


def reconcile_challenges_locked(queue_dir, record, now=None):
    """Recover lifecycle states of per-attempt challenges without relaunching any."""
    if now is None:
        now = time.time()
    changed = False
    for item in record.get("items", []):
        for attempt in item.get("attempts", []):
            challenge = attempt.get("challenge")
            if not isinstance(challenge, dict):
                state = attempt.get("state")
                if state not in TERMINAL_ATTEMPT_STATES:
                    continue
                if record.get("kind") != "worker":
                    terminal = "not_applicable"
                    reason = f"{record.get('kind') or 'queue'} attempts are not challenge targets"
                elif state != "done":
                    terminal = "not_applicable"
                    reason = f"worker attempt ended {state} without a finished run"
                else:
                    continue
                challenge = {
                    "state": terminal, "decision": "not_applicable", "reason": reason,
                    "target": attempt.get("run"), "launch_id": None, "challenger": None,
                    "findings": None, "created_at": now, "updated_at": now,
                    "completed_at": now,
                }
                attempt["challenge"] = challenge
                challenge_event(record, item, attempt, challenge,
                                f"{item.get('id')} attempt {attempt.get('id')} challenge {terminal}: {reason}")
                changed = True
                continue
            state = challenge.get("state")
            if state not in ("starting", "running"):
                continue
            launch_id = challenge.get("launch_id")
            if not launch_id:
                set_challenge_state(record, item, attempt, challenge, "failed",
                                    "challenge reservation has no launch identifier",
                                    completed_at=now, error="missing launch_id")
                changed = True
                continue
            run = find_challenge_run(record.get("job"), launch_id)

            def published(folder):
                meta = haring_identity.read_meta(folder)
                report = os.path.join(folder, "report.json")
                try:
                    report_ready = os.path.exists(report) and os.path.getsize(report) > 0
                except OSError:
                    report_ready = False
                return bool(str(meta.get("pid") or "").strip()
                            or os.path.exists(os.path.join(folder, "alive"))
                            or report_ready)

            if state == "starting":
                if run and not published(run) and challenge_reservation_busy(
                        queue_dir, launch_id):
                    continue
                if run:
                    challenge["challenger"] = run
                    set_challenge_state(record, item, attempt, challenge, "running",
                                        started_at=challenge.get("started_at") or now)
                    changed = True
                    state = "running"
                else:
                    if not challenge_reservation_busy(queue_dir, launch_id):
                        if challenge.get("admission_started_at") is not None:
                            reason = "admission interrupted before a challenger run was published"
                            set_challenge_state(record, item, attempt, challenge, "failed",
                                                reason, completed_at=now, error=reason)
                            changed = True
                        elif now - float(challenge.get("created_at") or now) > challenge_start_timeout():
                            reason = "reservation interrupted before admission started"
                            set_challenge_state(record, item, attempt, challenge, "failed",
                                                reason, completed_at=now, error=reason)
                            changed = True
                    continue
            if state == "running":
                if not run:
                    recorded = challenge.get("challenger")
                    if recorded and os.path.isdir(recorded):
                        run = recorded
                    else:
                        reason = "challenger run folder is missing"
                        set_challenge_state(record, item, attempt, challenge, "failed",
                                            reason, completed_at=now, error=reason)
                        changed = True
                        continue
                if challenge.get("challenger") != run:
                    challenge["challenger"] = run
                    changed = True
                if not published(run) and challenge_reservation_busy(
                        queue_dir, launch_id):
                    continue
                new_state, result = reconcile_run_outcome(run)
                if new_state == "running":
                    continue
                if new_state == "done":
                    findings = ""
                    try:
                        with open(os.path.join(run, "report.json")) as f:
                            report = json.load(f)
                        if isinstance(report, dict):
                            findings = transcript_findings(report.get("structured_output"))
                    except (OSError, ValueError):
                        findings = ""
                    set_challenge_state(record, item, attempt, challenge, "completed", "",
                                        completed_at=now, findings=findings,
                                        challenger_report=os.path.join(run, "report.json"),
                                        error="")
                    changed = True
                else:
                    reason = f"challenger {new_state}: {result or 'failed'}"
                    set_challenge_state(record, item, attempt, challenge, "failed",
                                        reason, completed_at=now, error=reason)
                    changed = True
    return changed


def same_run_ref(ref, owner):
    """Whether a meta resumed_from value names the owner run."""
    ref = str(ref or "").strip().strip("'\"")
    if not ref or not owner:
        return False
    try:
        if os.path.realpath(ref) == os.path.realpath(owner):
            return True
        if os.path.abspath(ref) == os.path.abspath(owner):
            return True
    except OSError:
        pass
    if os.sep not in ref:
        return ref == os.path.basename(owner.rstrip("/"))
    return False


def live_continuation(project, owner):
    """Whether an alive run under project names owner in its meta resumed_from."""
    for meta_path in glob.glob(os.path.join(haring_runs.runs_root(project), "*",
                                            "agents", "*", "meta")):
        resumed = ""
        try:
            with open(meta_path) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep and key == "resumed_from":
                        resumed = value.strip().strip("'\"")
                        break
        except OSError:
            continue
        if not same_run_ref(resumed, owner):
            continue
        run = os.path.dirname(meta_path)
        if haring_events.run_alive(run):
            return True
    return False


def owner_is_lost(project, owner):
    """An owner is held while alive, or while an alive continuation names it.

    A native Claude supervisor keeps one run and transcript across continued turns, so
    its sidecar liveness holds the queue even when report.json retains an earlier turn's
    report. Headless owners keep the earlier rule that a landed report ends the owner.
    """
    if not owner or owner == "orchestrator":
        return False
    meta = haring_identity.read_meta(owner)
    native = (meta.get("worker") == "claude" and bool(meta.get("agent_id"))
              and not str(meta.get("pid") or "").strip())
    owner_held = False
    try:
        if native:
            owner_held = haring_identity.native_sidecar_live(owner, meta)
        else:
            owner_held = haring_events.run_alive(owner) and not report_landed(owner)
    except Exception:
        owner_held = False
    if not owner_held:
        owner_held = live_continuation(project, owner)
    return not owner_held


def clear_supervisor_early_stop(record):
    """Record and clear a supervisor queue's early-stop state when dispatch resumes.

    Returns the resumed event's previous_stopped_early and previous_stop_detail fields;
    an ordinary queue keeps its fields and adds none.
    """
    if not isinstance(record.get("supervisor_binding"), dict):
        return {}
    fields = {
        "previous_stopped_early": record.get("stopped_early"),
        "previous_stop_detail": record.get("stop_detail") or "",
    }
    record.pop("stopped_early", None)
    record.pop("stop_detail", None)
    record.pop("validation_streak", None)
    return fields


def set_early_stop_locked(record, reason, detail, item_id=None, attempt_id=None):
    """Record a supervisor early return and pause dispatch, once per early-stop episode."""
    if record.get("stopped_early") not in (None, "", "none"):
        return False
    now = time.time()
    record["stopped_early"] = reason
    record["stop_detail"] = detail
    event = append_event(record, "early_return", detail, reason=reason,
                         stop_detail=detail)
    if item_id is not None:
        event["item"] = item_id
    if attempt_id is not None:
        event["attempt"] = attempt_id
    if record.get("state") == "running":
        record["state"] = "paused"
        append_event(record, "paused", f"queue paused on early return: {reason}",
                     reason=reason)
    return True


NEUTRAL_TOOL_LABELS = {
    "Read": "read", "read": "read",
    "Glob": "glob", "glob": "glob",
    "Grep": "grep", "grep": "grep",
    "Bash": "shell", "shell": "shell",
    "Edit": "edit", "Write": "edit", "Patch": "edit", "edit": "edit",
    "write": "edit", "patch": "edit",
}


def tool_outside_attempt(attempt):
    """The first tool call outside an attempt's pinned tools, or None when unreadable."""
    run = attempt.get("run")
    pinned = [name for name in str(attempt.get("tools") or "").split(",") if name]
    if not run or not pinned:
        return None
    events_path = os.path.join(run, "events.jsonl")
    if not os.path.isfile(events_path):
        return None
    labels = []
    try:
        calls = haring_events.structured_tools(events_path)
        labels.extend(str(call.get("name")) for call in calls)
    except Exception:
        pass
    if not labels:
        # Fallback for fixtures and streams whose worker module does not expose
        # structured tool entries: read the common tool-call shapes directly.
        opencode_labels = {"read": "Read", "glob": "Glob", "grep": "Grep",
                           "shell": "Bash", "edit": "Edit", "write": "Write",
                           "patch": "Patch"}
        try:
            with open(events_path) as f:
                for line in f:
                    try:
                        event = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(event, dict):
                        continue
                    part = event.get("part")
                    if isinstance(part, dict) and event.get("type") == "tool_use":
                        tool = part.get("tool")
                        if isinstance(tool, str) and tool:
                            labels.append(opencode_labels.get(tool, tool))
                    message = event.get("message")
                    if isinstance(message, dict):
                        content = message.get("content")
                        if isinstance(content, list):
                            for block in content:
                                if isinstance(block, dict) and block.get("type") == "tool_use" \
                                        and isinstance(block.get("name"), str):
                                    labels.append(block["name"])
        except OSError:
            return None
    for label in labels:
        neutral = NEUTRAL_TOOL_LABELS.get(label)
        if neutral is None or neutral not in pinned:
            return label
    return None


def challenge_start_timeout():
    """Seconds a starting reservation may wait for admission before recovery fails it."""
    value = os.environ.get(CHALLENGE_START_ENV)
    if value:
        try:
            timeout = float(value)
            if timeout > 0:
                return timeout
        except ValueError:
            pass
    return CHALLENGE_START_DEFAULT


def challenge_dir(queue_dir, launch_id):
    """The folder holding one challenge's durable task and briefing copies."""
    return os.path.join(queue_dir, "challenges", launch_id)


def challenge_lock_path(queue_dir, launch_id):
    """The reservation lock path for one challenge launch identifier."""
    return os.path.join(queue_dir, "challenges", f"{launch_id}.lock")


def parse_challenge_pointer(pointer):
    """Split a challenge pointer into queue folder, item, attempt and launch id."""
    parts = str(pointer).rsplit(":", 3)
    if len(parts) != 4 or not all(parts):
        raise QueueError("bad challenge pointer: expected <queue-folder>:<item>:<attempt>:<launch-id>")
    queue_dir, item_id, attempt_id, launch_id = parts
    queue_dir = os.path.abspath(queue_dir)
    if not os.path.isdir(queue_dir) or not os.path.isfile(os.path.join(queue_dir, "queue.json")):
        raise QueueError(f"challenge pointer names no queue folder: {queue_dir}")
    for label, value in (("item", item_id), ("attempt", attempt_id), ("launch", launch_id)):
        if "/" in value or value in (".", "..") or "\\" in value:
            raise QueueError(f"bad challenge pointer {label} id: {value}")
    return queue_dir, item_id, attempt_id, launch_id


def find_challenge_run(job, launch_id):
    """A challenger run under job whose meta names this challenge launch id, or None."""
    matches = []
    for meta_path in glob.glob(os.path.join(job, "agents", "*", "meta")):
        fields = {}
        try:
            with open(meta_path) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep:
                        fields[key] = value.strip().strip("'")
        except OSError:
            continue
        if fields.get("kind") != "challenger":
            continue
        if fields.get("challenge_launch") != str(launch_id):
            continue
        try:
            stamp = os.path.getmtime(meta_path)
        except OSError:
            stamp = 0
        matches.append((stamp, os.path.dirname(meta_path)))
    if not matches:
        return None
    matches.sort()
    return matches[-1][1]


def transcript_findings(structured):
    """The transcript path a completed challenger report names, for its attempt record."""
    if not isinstance(structured, dict):
        return ""
    transcript = structured.get("transcript")
    if not isinstance(transcript, str) or not transcript.strip():
        return ""
    return "Transcript: " + transcript.strip()


def challenge_event(record, item, attempt, challenge, message=None, **extra):
    """Append one numbered challenge lifecycle event."""
    fields = {"item": item.get("id"), "attempt": attempt.get("id"),
              "launch_id": challenge.get("launch_id"),
              "state": challenge.get("state")}
    if challenge.get("challenger"):
        fields["challenger"] = challenge.get("challenger")
    if challenge.get("target"):
        fields["target"] = challenge.get("target")
    if challenge.get("reason"):
        fields["reason"] = challenge.get("reason")
    fields.update(extra)
    if message is None:
        message = (f"{item.get('id')} attempt {attempt.get('id')} challenge "
                   f"{challenge.get('state')}")
    return append_event(record, "challenge_state", message, **fields)


def set_challenge_state(record, item, attempt, challenge, new_state, reason=None, **extra):
    """Set one attempt challenge's lifecycle state and append an event on change."""
    old_state = challenge.get("state")
    now = time.time()
    challenge["state"] = new_state
    challenge["updated_at"] = now
    if reason is not None:
        challenge["reason"] = reason
    challenge.update(extra)
    if old_state == new_state:
        return False
    message = f"{item.get('id')} attempt {attempt.get('id')} challenge {new_state}"
    if reason:
        message += f": {reason}"
    fields = {"previous": old_state} if old_state is not None else {}
    challenge_event(record, item, attempt, challenge, message, **fields)
    return True


def challenge_target_problem(record, item, attempt):
    """Return (worker_run, meta, problem, terminal) for one queue attempt.

    A problem with terminal `not_applicable` means the queue kind or attempt state
    never had a worker to challenge. `unavailable` means the worker run exists but
    cannot be questioned. A mismatched record or run metadata raises QueueError.
    """
    run = attempt.get("run")
    if record.get("kind") != "worker":
        return None, None, f"{record.get('kind') or 'queue'} attempts are not challenge targets", "not_applicable"
    if attempt.get("state") != "done":
        return None, None, (f"worker attempt is {attempt.get('state') or 'unknown'}, "
                            "not a finished attempt"), "not_applicable"
    if not run or not os.path.isdir(run):
        return None, None, "worker attempt has no run folder", "unavailable"
    run = canonical(run)
    job = canonical(record.get("job") or "")
    if canonical(os.path.dirname(os.path.dirname(run))) != job:
        raise QueueError("worker run folder is not under the queue job")
    if not os.path.isfile(os.path.join(run, "meta")):
        raise QueueError("worker run folder has no meta")
    meta = haring_identity.read_meta(run)
    if meta.get("kind") != "worker":
        raise QueueError(f"worker run kind is {meta.get('kind') or 'unknown'}, not worker")
    meta_workdir = meta.get("workdir") or ""
    if not meta_workdir or canonical(haring_runs.project_of(meta_workdir)) != canonical(record.get("project") or ""):
        raise QueueError("worker run workdir does not match the queue project")
    for key, expected in (("queue", record.get("id")), ("queue_item", item.get("id")),
                          ("queue_attempt", attempt.get("id"))):
        if key in meta and str(meta.get(key)) != str(expected):
            raise QueueError(f"worker run meta {key}={meta.get(key)!r} does not match {expected!r}")
    ok, why = haring_question.questionable(run, meta)
    if not ok:
        return run, meta, f"worker cannot be questioned: {why}", "unavailable"
    return run, meta, None, None


def challenge_settings(project, workdir, worker_run, effort_option=None):
    """Resolve and validate the configured challenger driver, model and effort.

    Returns (settings, unavailable_reason). Uses haring-agent's own settlement
    checks, so unsupported tools, missing headless start programs, effort levels
    and model settings are validated before reserving a launch.
    """
    driver, _ = haring_driver.settle_driver(project, HARING, "challenger")
    if not driver or driver == haring_driver.NOT_SET:
        return None, "no challenger driver is saved for this project"
    reason = haring_driver.headless_unusable_reason(driver, HARING)
    if reason:
        return None, f"challenger driver {driver} is {reason}"
    model, saved_effort, _ = haring_driver.settle_model(HARING, driver, "challenger")
    if not model or model == haring_driver.NOT_SET:
        return None, f"no challenger model is saved for driver {driver}"
    if effort_option is not None and not str(effort_option).strip():
        return None, "--effort needs a non-empty level"
    if effort_option is not None and effort_option == "orchestrator-decides":
        return None, "orchestrator-decides is an effort policy, not a level"
    effort = effort_option if effort_option is not None else saved_effort
    if effort == "orchestrator-decides":
        return None, (f"challenger model {model} saves effort policy orchestrator-decides; "
                      "pass a concrete --effort")
    effort = effort or ""
    env = clean_child_env()
    env.pop("HARING_CHALLENGE_LAUNCH", None)
    env.pop("HARING_CHALLENGE_EFFORT_POLICY", None)
    env["HARING_QUEUE_SETTLE"] = "1"
    probe = os.path.join(worker_run, "report.json")
    if not os.path.isfile(probe):
        probe = os.path.join(os.path.dirname(worker_run), "meta")
    command = [os.path.join(HARING, "bin", "haring-agent"), "challenger", workdir, probe,
               "--driver", driver, "--model", model, "--no-pulse"]
    if effort:
        command += ["--effort", effort]
    result = subprocess.run(command, cwd=project, env=env, capture_output=True, text=True)
    if result.returncode != 0:
        text = (result.stderr or result.stdout or "").strip()
        reason = " ".join(text.split())[:500] or f"haring-agent exited {result.returncode}"
        return None, f"challenger launch checks refused: {reason}"
    try:
        settled = json.loads(result.stdout)
    except ValueError as exc:
        return None, f"challenger launch checks printed no settings: {exc}"
    if settled.get("driver") != driver or settled.get("model") != model:
        return None, "challenger settled settings differ from the configured driver and model"
    settings = {
        "driver": settled.get("driver") or driver,
        "model": settled.get("model") or model,
        "effort": settled.get("effort") or "",
        "effort_policy": settled.get("effort_policy") or "none",
    }
    return settings, None


def supervisor_live_for_challenge(run, info=None):
    """Whether a supervisor run is verified and fresh enough to launch one challenger."""
    meta = haring_identity.read_meta(run)
    if meta.get("kind") != "supervisor":
        return False, "caller run is not a supervisor"
    if info and info.get("native"):
        if not haring_identity.native_sidecar_live(run, meta):
            return False, "native supervisor sidecar is not live"
        try:
            haring_identity.verify_native_turn(run, info.get("session"))
        except haring_identity.IdentityError as exc:
            return False, str(exc)
        return True, ""
    if not haring_live.fresh(os.path.join(run, "alive")):
        return False, "supervisor liveness heartbeat is stale or missing"
    if report_landed(run):
        return False, "supervisor has already reported"
    return True, ""


def check_supervisor_owner(record, info, command):
    """Verify the caller is the live, verified, exact-owner supervisor of this queue."""
    if info.get("kind") != "supervisor" or not info.get("run"):
        extra = (" without an attested live supervisor identity (use a headless "
                 "supervisor or a native Claude supervisor)"
                 if command == "challenge" else "")
        raise QueueError(f"queue {command} is supervisor-only; refused caller kind "
                         f"{info.get('kind') or 'orchestrator'}{extra}")
    check_supervisor_binding(record, info, command)
    run = canonical(info.get("run"))
    binding = validate_supervisor_binding(record)
    owner = record.get("owner")
    if not owner or not owner_matches(owner, run):
        raise QueueError(f"only the exact queue owner can run {command}; this queue is owned by {owner or 'nobody'}")
    if canonical(haring_runs.project_of_run(run) or "") != binding["project"]:
        raise QueueError("supervisor run is not under the queue project")
    if canonical(haring_identity.job_of_run(run) or "") != binding["job"]:
        raise QueueError("supervisor run is not under the queue job")
    meta = haring_identity.read_meta(run)
    meta_workdir = meta.get("workdir") or ""
    if not meta_workdir or canonical(haring_runs.project_of(meta_workdir)) != binding["project"]:
        raise QueueError("supervisor run workdir does not match the queue project")
    live, why = supervisor_live_for_challenge(run, info)
    if not live:
        raise QueueError(f"supervisor is not live and verified: {why}")
    if record.get("owner_lost_at") is not None:
        raise QueueError(f"queue owner loss is recorded; {command} is unavailable until the queue is claimed")
    if not supervisor_bound_owner_live(record):
        raise QueueError("queue does not have a live entitled supervisor owner")
    return binding


def check_challenge_supervisor(record, info):
    """Verify one challenge caller: exact live owner and a challenge-allowed state."""
    binding = check_supervisor_owner(record, info, "challenge")
    if record.get("state") in ("stopping", "closed"):
        raise QueueError(f"queue state {record.get('state')} does not allow challenge")
    return binding


def admission_authority_problem(record):
    """A reason admission must refuse a reserved challenge, or None when authority still holds."""
    binding = record.get("supervisor_binding")
    if not isinstance(binding, dict):
        return "queue has no supervisor binding"
    try:
        binding = validate_supervisor_binding(record)
    except QueueError as exc:
        return str(exc)
    if record.get("owner_lost_at") is not None:
        return "queue owner loss is recorded"
    if record.get("state") in ("stopping", "closed"):
        return f"queue state {record.get('state')} does not allow challenge"
    owner = record.get("owner")
    if not owner or owner == "orchestrator" or not owner_entitled(record, owner):
        return "queue has no entitled supervisor owner"
    if owner_is_lost(record.get("project"), owner):
        return "supervisor owner is no longer live"
    if not canonical(owner).startswith(binding["job"].rstrip(os.sep) + os.sep + "agents" + os.sep):
        return "supervisor owner is not under the bound job"
    meta = haring_identity.read_meta(owner)
    if meta.get("kind") != "supervisor":
        return "queue owner is not a supervisor run"
    return None


def owner_cleanup_locked(record, now, grace):
    """Request stops on running children after the owner-loss grace period."""
    lost_at = record.get("owner_lost_at")
    if lost_at is None:
        return False
    if record.get("owner_cleanup_at") is None:
        if now - float(lost_at) < grace:
            return False
        children = []
        for item in record.get("items", []):
            for attempt in item.get("attempts", []):
                if attempt.get("state") == "running" and attempt.get("run"):
                    children.append(attempt.get("run"))
                    mark_stop_requested(record, item, attempt, "owner_loss")
        record["owner_cleanup_at"] = now
        append_event(record, "owner_cleanup",
                     f"owner loss cleanup requested stops for {len(children)} running child(s)",
                     owner=record.get("owner_lost_from"), count=len(children),
                     children=children)
        return True
    changed = False
    for item in record.get("items", []):
        for attempt in item.get("attempts", []):
            if (attempt.get("state") == "running" and attempt.get("run")
                    and not attempt.get("stop_requested")):
                if mark_stop_requested(record, item, attempt, "owner_loss"):
                    changed = True
    return changed


def check_owner_loss_locked(record, queue_dir, grace, now):
    """Freeze a run-owned queue on owner loss and request cleanup after the grace period; only a claim ends the loss."""
    owner = record.get("owner")
    if owner == "orchestrator":
        return False
    project = record.get("project")
    lost_from = record.get("owner_lost_from")
    if lost_from:
        return owner_cleanup_locked(record, now, grace)
    if not owner:
        return False
    if not owner_is_lost(project, owner):
        return False
    record["owner_lost_from"] = owner
    record["owner"] = None
    record["owner_lost_at"] = now
    append_event(record, "owner_lost", f"owner lost: {owner}", owner=owner)
    changed = True
    if owner_cleanup_locked(record, now, grace):
        changed = True
    return changed


class Dispatcher:
    """One queue's loop state and active launcher threads."""

    def __init__(self, queue_dir):
        self.queue_dir = queue_dir
        self.active = {}
        self.active_lock = threading.Lock()
        self.owner_grace = owner_grace_from_env()

    def active_keys(self):
        with self.active_lock:
            return set(self.active.keys())

    def reconcile_pass(self):
        """Reconcile attempts and questions, apply state transitions and report whether to continue."""
        with queue_lock(self.queue_dir):
            record = load_record(self.queue_dir)
            changed = False
            if reconcile_challenges_locked(self.queue_dir, record):
                changed = True
            if scan_questions_locked(self.queue_dir, record):
                changed = True
            active = self.active_keys()
            attached = False
            for item in record.get("items", []):
                for attempt in item.get("attempts", []):
                    if attempt.get("state") != "starting":
                        continue
                    key = (str(item.get("id")), str(attempt.get("id")))
                    if key in active:
                        continue
                    fd = try_attempt_lock(self.queue_dir, attempt.get("id"))
                    if fd is None:
                        continue
                    try:
                        run = find_run_meta(record.get("job"), record.get("id"),
                                            str(item.get("id")), str(attempt.get("id")))
                        if run:
                            attempt["run"] = run
                            tools = meta_value(run, "tools")
                            if tools is not None:
                                attempt["tools"] = tools
                            set_attempt_state(record, item, attempt, "running")
                            item["state"] = "running"
                            item["updated_at"] = time.time()
                            changed = True
                            attached = True
                        else:
                            set_attempt_state(record, item, attempt, "abandoned",
                                              f"{item.get('id')} attempt {attempt.get('id')} abandoned")
                            if item.get("state") not in ("removed", "done", "failed", "killed",
                                                         "launch_error", "never_started"):
                                item["state"] = "waiting"
                            item["updated_at"] = time.time()
                            changed = True
                    finally:
                        release_lock_fd(fd)
            if attached and scan_questions_locked(self.queue_dir, record):
                changed = True
            for item in record.get("items", []):
                for attempt in item.get("attempts", []):
                    if attempt.get("state") != "running":
                        continue
                    if record.get("supervisor_binding"):
                        bad_tool = tool_outside_attempt(attempt)
                        if bad_tool:
                            if set_early_stop_locked(
                                    record, "tool_outside_list",
                                    f"item {item.get('id')} attempt {attempt.get('id')} used tool "
                                    f"{bad_tool} outside {attempt.get('tools') or 'no tools'}",
                                    item.get("id"), attempt.get("id")):
                                changed = True
                    new_state, result = reconcile_run_outcome(attempt.get("run"))
                    if new_state == "running":
                        continue
                    if scan_questions_locked(self.queue_dir, record):
                        changed = True
                    attempt["result"] = result
                    attempt["ended_at"] = time.time()
                    if new_state == "killed" and attempt.get("stop_requested") is not None:
                        attempt["stop_confirmed"] = attempt["ended_at"]
                        append_event(record, "stop_confirmed",
                                     f"{item.get('id')} attempt {attempt.get('id')} stop confirmed",
                                     item=item.get("id"), attempt=attempt.get("id"),
                                     run=attempt.get("run"))
                    message = f"{item.get('id')} attempt {attempt.get('id')} {new_state}"
                    if new_state == "failed" and result:
                        message += f" ({result})"
                    set_attempt_state(record, item, attempt, new_state, message, result=result)
                    item["state"] = new_state
                    item["updated_at"] = time.time()
                    changed = True
                    if record.get("supervisor_binding") and new_state == "failed" \
                            and result in ("crashed", "stalled") and attempt.get("stop_requested") is None:
                        if set_early_stop_locked(
                                record, "run_died",
                                f"item {item.get('id')} attempt {attempt.get('id')} died without a report",
                                item.get("id"), attempt.get("id")):
                            changed = True
            if record.get("state") not in ("drained", "closed"):
                if check_owner_loss_locked(record, self.queue_dir, self.owner_grace, time.time()):
                    changed = True
            if scan_questions_locked(self.queue_dir, record):
                changed = True
            state = record.get("state")
            active = self.active_keys()

            def has_active_attempts():
                for item in record.get("items", []):
                    if item.get("state") in ("starting", "running"):
                        return True
                    for attempt in item.get("attempts", []):
                        if attempt.get("state") in ("starting", "running"):
                            return True
                return bool(active)

            keep_running = True
            if state in ("drained", "closed"):
                keep_running = False
            elif state == "paused":
                keep_running = has_active_attempts()
            elif state == "stopping":
                for item in record.get("items", []):
                    if item.get("state") == "waiting":
                        item["state"] = "never_started"
                        item["updated_at"] = time.time()
                        for attempt in item.get("attempts", []):
                            if attempt.get("state") == "waiting":
                                set_attempt_state(record, item, attempt, "never_started")
                        changed = True
                keep_running = has_active_attempts()
            elif state == "running":
                waiting = any(item.get("state") == "waiting" for item in record.get("items", []))
                if waiting or has_active_attempts():
                    keep_running = True
                else:
                    owner = record.get("owner")
                    if owner == "orchestrator":
                        record["state"] = "closed"
                        append_event(record, "closed", "queue drained and closed")
                    else:
                        record["state"] = "drained"
                        append_event(record, "drained", "queue drained")
                    changed = True
                    keep_running = False
            else:
                keep_running = False
            if changed:
                save_record_locked(self.queue_dir, record)
            starting = sum(1 for item in record.get("items", [])
                           for attempt in item.get("attempts", [])
                           if attempt.get("state") == "starting")
            waiting = next((item.get("id") for item in record.get("items", [])
                            if item.get("state") == "waiting"), None)
            snapshot = {"state": record.get("state"),
                        "project": record.get("project"),
                        "parallel": int(record.get("parallel") or 0),
                        "project_cap": int(record.get("project_cap") or 0),
                        "supervisor_bound": isinstance(record.get("supervisor_binding"), dict),
                        "starting": starting, "waiting": waiting}
            return keep_running, snapshot

    def maybe_launch(self, snapshot):
        """Launch the next waiting item when live plus starting work is below the limit."""
        if snapshot.get("state") != "running" or snapshot.get("waiting") is None:
            return
        if not snapshot.get("supervisor_bound"):
            limit = min(snapshot.get("parallel") or 0, snapshot.get("project_cap") or 0)
            if limit < 1:
                return
            live = live_run_count(snapshot.get("project"))
            if live + snapshot.get("starting", 0) >= limit:
                return
        info = None
        with queue_lock(self.queue_dir):
            record = load_record(self.queue_dir)
            if record.get("state") != "running" or (
                    record.get("owner_lost_at") is not None
                    and not supervisor_guardian_active(record)):
                return
            supervisor_bound = isinstance(record.get("supervisor_binding"), dict)
            if supervisor_bound:
                limit = int(record.get("parallel") or 0)
                if limit < 1 or queue_active_item_count(record) >= limit:
                    return
                cap = int(record.get("project_cap") or 0)
                starting_own = sum(1 for item in record.get("items", [])
                                   for attempt in item.get("attempts", [])
                                   if attempt.get("state") == "starting")
                if cap >= 1 and live_run_count(record.get("project")) + starting_own >= cap:
                    return
            item = next((candidate for candidate in record.get("items", [])
                         if candidate.get("state") == "waiting"), None)
            if item is None:
                return
            if supervisor_bound and record.get("in_order"):
                if order_block_reason(record, item):
                    return
            attempts = item.setdefault("attempts", [])
            last = attempts[-1] if attempts else None
            now = time.time()
            new_attempt = False
            if last is not None and last.get("state") == "waiting":
                attempt = last
                attempt["run"] = None
                attempt["result"] = None
                attempt["launch_error"] = None
            else:
                attempt_id = next_queue_attempt_id(record)
                settings = record.get("settings", {})
                retry_from = last if last is not None and last.get("state") == "launch_error" else None
                if retry_from is not None:
                    correction = bool(last.get("correction"))
                    continue_from = last.get("continue_from")
                    tools = last.get("tools", "") or ""
                else:
                    correction = False
                    continue_from = item.get("continuation_from")
                    tools = (item.get("tools") if "tools" in item
                             else settings.get("tools", "") or "")
                attempt = {"id": attempt_id, "state": None, "run": None, "result": None,
                           "launch_error": None, "correction": correction,
                           "continue_from": continue_from,
                           "tools": tools or "",
                           "created_at": now, "updated_at": now,
                           "ask_pos": 0, "ask_count": 0}
                new_attempt = True
            problem = None
            if record.get("supervisor_binding"):
                try:
                    validate_supervisor_binding(record)
                    if not supervisor_bound_owner_live(record):
                        problem = "bound supervisor owner is not live and entitled"
                    else:
                        allowed = queue_supervisor_worker_tools(record)
                        requested = haring_identity.parse_tools(attempt.get("tools") or "")
                        outside = [name for name in requested if name not in allowed]
                        if outside:
                            problem = ("attempt tools outside supervisor worker_tools: "
                                       + ", ".join(outside))
                        else:
                            check_child_tools(record.get("settings", {}).get("driver", ""),
                                              record.get("kind"), ",".join(requested),
                                              record.get("workdir", ""))
                except QueueError as exc:
                    problem = str(exc)
            if problem:
                record["state"] = "paused"
                append_event(record, "dispatch_refused",
                             f"dispatch refused for {item.get('id')}: {problem}",
                             item=item.get("id"), reason=problem)
                append_event(record, "paused", f"queue paused before dispatch: {problem}",
                             reason=problem)
                save_record_locked(self.queue_dir, record)
                return
            if new_attempt:
                attempts.append(attempt)
            attempt["started_at"] = now
            set_attempt_state(record, item, attempt, "starting",
                              f"{item.get('id')} attempt {attempt.get('id')} starting")
            item["state"] = "starting"
            item["updated_at"] = now
            save_record_locked(self.queue_dir, record)
            info = {
                "item_id": str(item.get("id")),
                "attempt_id": str(attempt.get("id")),
                "correction": bool(attempt.get("correction")),
                "continue_from": attempt.get("continue_from"),
                "tools": attempt.get("tools") or "",
                "task": os.path.join(self.queue_dir, item.get("task", "")),
                "settings": dict(record.get("settings", {})),
                "kind": record.get("kind"),
                "workdir": record.get("workdir"),
                "supervisor_markers": [run for run in (
                    (record.get("supervisor_binding") or {}).get("supervisor_run"),
                    (record.get("supervisor_binding") or {}).get("supervisor_root"),
                    record.get("owner")) if run],
            }
        if info:
            self.start_launcher(info)

    def start_launcher(self, info):
        """Start one launcher thread for an attempt already recorded as starting."""
        for run in info.get("supervisor_markers") or []:
            haring_identity.clear_markers(run)
        key = (info["item_id"], info["attempt_id"])
        thread = threading.Thread(target=self.launch_thread, args=(key, info), daemon=True)
        with self.active_lock:
            self.active[key] = thread
        thread.start()

    def launch_thread(self, key, info):
        """Run haring-agent for one starting attempt and apply its exit result."""
        reason = ""
        result = None
        rc = 1
        try:
            settings = info["settings"]
            env = clean_child_env()
            env["HARING_QUEUE_ITEM"] = f"{self.queue_dir}:{info['item_id']}:{info['attempt_id']}"
            env["HARING_QUEUE_DRIVER"] = settings.get("driver", "") or ""
            env["HARING_QUEUE_EFFORT_POLICY"] = settings.get("effort_policy", "") or ""
            command = [os.path.join(HARING, "bin", "haring-agent")]
            if info.get("continue_from"):
                command += ["continue", info["kind"], info["continue_from"], info["task"]]
            else:
                command += [info["kind"], info["workdir"], info["task"]]
            if settings.get("model"):
                command += ["--model", settings.get("model")]
            if settings.get("effort"):
                command += ["--effort", settings.get("effort")]
            if not info.get("continue_from") and info.get("tools"):
                command += ["--tools", info.get("tools")]
            if settings.get("data"):
                command.append("--data")
            if settings.get("untrusted_instructions"):
                command.append("--untrusted-instructions")
            if info.get("kind") == "worker":
                if settings.get("pulse") == "quiet":
                    command.append("--quiet")
                else:
                    command.append("--no-quiet")
            result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
                                    capture_output=True, text=True)
            rc = result.returncode
        except Exception as exc:
            reason = str(exc)
            result = None
            rc = 1
        try:
            if rc == 75:
                with queue_lock(self.queue_dir):
                    record = load_record(self.queue_dir)
                    item, attempt = find_attempt_in_record(record, info["item_id"], info["attempt_id"])
                    if attempt is not None and attempt.get("state") == "starting":
                        set_attempt_state(record, item, attempt, "waiting",
                                          f"{item.get('id')} attempt {attempt.get('id')} waiting after busy admission")
                        if item.get("state") not in ("removed", "done", "failed", "killed",
                                                     "launch_error", "never_started"):
                            item["state"] = "waiting"
                        item["updated_at"] = time.time()
                        save_record_locked(self.queue_dir, record)
            elif rc == 76:
                with queue_lock(self.queue_dir):
                    record = load_record(self.queue_dir)
                    item, attempt = find_attempt_in_record(record, info["item_id"], info["attempt_id"])
                    if attempt is not None and attempt.get("state") == "starting":
                        now = time.time()
                        if record.get("state") == "stopping":
                            set_attempt_state(record, item, attempt, "never_started",
                                              f"{item.get('id')} attempt {attempt.get('id')} never_started after queue stopped")
                            item["state"] = "never_started"
                        else:
                            set_attempt_state(record, item, attempt, "waiting",
                                              f"{item.get('id')} attempt {attempt.get('id')} waiting after queue paused")
                            if item.get("state") not in ("removed", "done", "failed", "killed",
                                                         "launch_error", "never_started"):
                                item["state"] = "waiting"
                        item["updated_at"] = now
                        save_record_locked(self.queue_dir, record)
            elif rc == 0:
                lines = (result.stdout or "").strip().splitlines() if result is not None else []
                run = lines[-1].strip() if lines else ""
                missing_folder = False
                with queue_lock(self.queue_dir):
                    record = load_record(self.queue_dir)
                    item, attempt = find_attempt_in_record(record, info["item_id"], info["attempt_id"])
                    if attempt is not None and attempt.get("state") == "starting":
                        if run and os.path.isdir(run):
                            attempt["run"] = run
                            tools = meta_value(run, "tools")
                            if tools is not None:
                                attempt["tools"] = tools
                            set_attempt_state(record, item, attempt, "running")
                            item["state"] = "running"
                            item["updated_at"] = time.time()
                            save_record_locked(self.queue_dir, record)
                        else:
                            missing_folder = True
                if missing_folder:
                    self.mark_launch_error_locked(info, "haring-agent printed no run folder")
            else:
                if result is not None:
                    text = (result.stderr or "").strip() or (result.stdout or "").strip()
                    reason = " ".join(text.split())[:500]
                if not reason:
                    reason = f"haring-agent exited {rc}"
                attached = False
                with queue_lock(self.queue_dir):
                    record = load_record(self.queue_dir)
                    item, attempt = find_attempt_in_record(record, info["item_id"], info["attempt_id"])
                    run = None
                    if attempt is not None:
                        run = find_run_meta(record.get("job"), record.get("id"),
                                            info["item_id"], info["attempt_id"])
                    if attempt is not None and run and os.path.isdir(run):
                        attempt["run"] = run
                        tools = meta_value(run, "tools")
                        if tools is not None:
                            attempt["tools"] = tools
                        if attempt.get("state") != "running":
                            set_attempt_state(record, item, attempt, "running",
                                              f"{item.get('id')} attempt {attempt.get('id')} running after launcher exit {rc}")
                        item["state"] = "running"
                        item["updated_at"] = time.time()
                        save_record_locked(self.queue_dir, record)
                        attached = True
                if not attached:
                    self.mark_launch_error_locked(info, reason)
        finally:
            with self.active_lock:
                self.active.pop(key, None)

    def mark_launch_error_locked(self, info, reason):
        """Mark a failed launch attempt launch_error, pause the queue and append the reason."""
        with queue_lock(self.queue_dir):
            record = load_record(self.queue_dir)
            item, attempt = find_attempt_in_record(record, info["item_id"], info["attempt_id"])
            if attempt is None or attempt.get("state") in (
                    "done", "failed", "killed", "abandoned", "removed", "never_started"):
                return
            attempt["launch_error"] = reason
            set_attempt_state(record, item, attempt, "launch_error",
                              f"{item.get('id')} attempt {attempt.get('id')} launch_error: {reason}",
                              error=reason)
            item["state"] = "launch_error"
            item["updated_at"] = time.time()
            if record.get("state") in ("running", "paused"):
                record["state"] = "paused"
                append_event(record, "paused", f"queue paused after launch error: {reason}",
                             reason=reason)
            save_record_locked(self.queue_dir, record)

    def dispatcher_pass(self):
        """One loop pass: reconcile, maybe launch one item, and report whether to continue."""
        keep_running, snapshot = self.reconcile_pass()
        if not keep_running:
            return False
        self.maybe_launch(snapshot)
        return True


def dispatcher_main(queue_dir, progress_limit=None):
    """Hold dispatcher.lock for one queue and run its loop until idleness or end."""
    lock_path = os.path.join(queue_dir, "dispatcher.lock")
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN):
                return 1
            raise
        progress_path = os.path.join(queue_dir, "progress")
        touch(os.path.join(queue_dir, "alive"))
        if progress_limit is None:
            progress_limit = progress_limit_from_env()
        heartbeat = threading.Thread(target=heartbeat_loop,
                                     args=(queue_dir, progress_limit, time.time()), daemon=True)
        heartbeat.start()
        dispatcher = Dispatcher(queue_dir)
        while True:
            failed = False
            try:
                keep_running = dispatcher.dispatcher_pass()
            except Exception as exc:
                failed = True
                print(f"haring-agent: queue dispatcher pass failed: {exc}", file=sys.stderr)
                keep_running = True
            if failed and not os.path.isfile(os.path.join(queue_dir, "queue.json")):
                break
            touch(progress_path)
            if not keep_running:
                break
            time.sleep(DISPATCHER_INTERVAL)
        return 0
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def cmd_dispatcher(args):
    """Run one queue dispatcher in the foreground, as the detached child does."""
    if len(args) != 1:
        raise QueueError("dispatcher needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    return dispatcher_main(queue_dir)


def start_dispatcher(queue_dir):
    """Start one detached queue dispatcher in its own session."""
    clean_env = clean_child_env()
    pid = os.fork()
    if pid > 0:
        return None
    try:
        os.setsid()
    except OSError:
        pass
    try:
        if os.fork() > 0:
            os._exit(0)
    except OSError:
        os._exit(1)
    devnull = os.open(os.devnull, os.O_RDWR)
    for target in (0, 1, 2):
        try:
            os.dup2(devnull, target)
        except OSError:
            pass
    if devnull > 2:
        os.close(devnull)
    os.environ.clear()
    os.environ.update(clean_env)
    try:
        code = dispatcher_main(queue_dir)
    except BaseException:
        code = 1
    os._exit(code)


def parse_pointer(pointer):
    """Split HARING_QUEUE_ITEM into queue folder, item id and attempt id."""
    parts = pointer.rsplit(":", 2)
    if len(parts) != 3 or not all(parts):
        raise QueueError("bad HARING_QUEUE_ITEM: expected <queue-folder>:<item>:<attempt>")
    queue_dir, item_id, attempt_id = parts
    queue_dir = os.path.abspath(queue_dir)
    if not os.path.isdir(queue_dir) or not os.path.isfile(os.path.join(queue_dir, "queue.json")):
        raise QueueError(f"HARING_QUEUE_ITEM names no queue folder: {queue_dir}")
    for label, value in (("item", item_id), ("attempt", attempt_id)):
        if "/" in value or value in (".", ".."):
            raise QueueError(f"bad HARING_QUEUE_ITEM {label} id: {value}")
    return queue_dir, item_id, attempt_id


def cmd_queued_lock(args):
    """Print the attempt lock path for HARING_QUEUE_ITEM, creating its folder."""
    if len(args) != 1:
        raise QueueError("queued-lock needs one pointer")
    queue_dir, _, attempt_id = parse_pointer(args[0])
    attempts_dir = os.path.join(queue_dir, "attempts")
    os.makedirs(attempts_dir, exist_ok=True)
    print(attempt_lock_path(queue_dir, attempt_id))
    return 0


def arg_bool(value):
    """A shell flag value as a boolean."""
    return str(value) not in ("", "0", "false", "False")


def cmd_queued_verify(args):
    """Verify a queued launch pointer and settled settings, printing queue metadata lines."""
    if len(args) not in (11, 12):
        raise QueueError("queued-verify needs pointer, project, workdir, kind, driver, model, effort, effort_policy, tools, data, untrusted_instructions and optional pulse")
    (pointer, project, workdir, kind, driver, model, effort, effort_policy,
     tools, data, untrusted) = args[:11]
    pulse = args[11] if len(args) == 12 else ""
    queue_dir, item_id, attempt_id = parse_pointer(pointer)
    record = load_record(queue_dir)
    real_queue = os.path.realpath(queue_dir)
    real_project = os.path.realpath(project)
    if os.path.realpath(record.get("project", "")) != real_project:
        raise QueueError("queued launch project does not match the queue record")
    if os.path.realpath(record.get("job", "")) != os.path.realpath(os.path.dirname(os.path.dirname(real_queue))):
        raise QueueError("queued launch job does not match the queue record")
    if os.path.dirname(os.path.realpath(record.get("job", ""))) != os.path.realpath(
            os.path.join(real_project, ".haring", "runs")):
        raise QueueError("queued launch job is not under the queue project")
    if record.get("id") and str(record.get("id")) != os.path.basename(real_queue):
        raise QueueError("queued launch queue id does not match the queue folder")
    if os.path.realpath(record.get("workdir", "")) != os.path.realpath(workdir):
        raise QueueError("queued launch workdir does not match the queue record")
    if record.get("kind") != kind:
        raise QueueError("queued launch kind does not match the queue record")
    item, attempt = find_attempt_in_record(record, item_id, attempt_id)
    if item is None:
        raise QueueError(f"queued launch item does not exist: {item_id}")
    if attempt is None:
        raise QueueError(f"queued launch attempt does not exist: {attempt_id}")
    if attempt.get("state") != "starting":
        raise QueueError(f"queued launch attempt {attempt_id} is {attempt.get('state')}, not starting")
    if item.get("state") not in ("starting", "waiting", "running"):
        raise QueueError(f"queued launch item {item_id} is {item.get('state')}, not dispatchable")
    state = record.get("state")
    if state in ("stopping", "paused"):
        raise QueueError(f"queue state {state} does not allow dispatch", 76)
    if record.get("owner_lost_at") is not None and not supervisor_guardian_active(record):
        raise QueueError("queue owner loss has frozen dispatch", 75)
    if state != "running":
        raise QueueError(f"queue state {state} does not allow dispatch")
    if isinstance(record.get("supervisor_binding"), dict) and record.get("in_order"):
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            item, attempt = find_attempt_in_record(record, item_id, attempt_id)
            if item is None:
                raise QueueError(f"queued launch item does not exist: {item_id}")
            if attempt is None:
                raise QueueError(f"queued launch attempt does not exist: {attempt_id}")
            if attempt.get("state") != "starting":
                raise QueueError(f"queued launch attempt {attempt_id} is "
                                 f"{attempt.get('state')}, not starting")
            blocked = order_block_reason(record, item)
        if blocked:
            raise QueueError(f"queued launch refused by in-order gate: {blocked}", 75)
    if isinstance(record.get("supervisor_binding"), dict):
        binding = validate_supervisor_binding(record)
        if binding["project"] != real_project:
            raise QueueError("queued launch supervisor binding project does not match the record")
        if not supervisor_bound_owner_live(record):
            raise QueueError("queue owner is not a live entitled supervisor", 75)
        try:
            allowed = queue_supervisor_worker_tools(record)
            requested = haring_identity.parse_tools(attempt.get("tools") or "")
        except (QueueError, haring_identity.IdentityError) as exc:
            raise QueueError(f"queued launch supervisor tools refused: {exc}")
        outside = [name for name in requested if name not in allowed]
        if outside:
            raise QueueError("queued launch attempt tools are outside supervisor worker_tools: "
                             + ", ".join(outside))
        check_child_tools(record.get("settings", {}).get("driver", ""), kind,
                          ",".join(requested), record.get("workdir", ""))
    pinned = record.get("settings", {})
    attempt_tools = attempt.get("tools")
    if attempt_tools is None:
        attempt_tools = pinned.get("tools") or ""
    comparisons = (
        ("driver", pinned.get("driver"), driver),
        ("model", pinned.get("model"), model),
        ("effort", pinned.get("effort") or "", effort or ""),
        ("effort_policy", pinned.get("effort_policy"), effort_policy),
        ("tools", attempt_tools or "", tools or ""),
    )
    for name, pinned_value, settled in comparisons:
        if (pinned_value or "") != (settled or ""):
            raise QueueError(f"queued launch settings differ from pinned {name}: got {settled!r}, pinned {pinned_value!r}")
    if bool(pinned.get("data")) != arg_bool(data):
        raise QueueError("queued launch settings differ from pinned data")
    if bool(pinned.get("untrusted_instructions")) != arg_bool(untrusted):
        raise QueueError("queued launch settings differ from pinned untrusted_instructions")
    if kind == "worker":
        pinned_pulse = pinned.get("pulse") or "normal"
        settled_pulse = pulse or "normal"
        if pinned_pulse != settled_pulse:
            raise QueueError(f"queued launch settings differ from pinned pulse: got {settled_pulse!r}, pinned {pinned_pulse!r}")
    queue_id = record.get("id") or os.path.basename(queue_dir)
    print(queue_id)
    print(item_id)
    print(attempt_id)
    print(record.get("job"))
    return 0


def cmd_queued_started(args):
    """Record a queued run folder on its starting attempt and mark the attempt running."""
    if len(args) != 3:
        raise QueueError("queued-started needs pointer, run folder and tools")
    pointer, run_folder, tools = args
    queue_dir, item_id, attempt_id = parse_pointer(pointer)
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        item, attempt = find_attempt_in_record(record, item_id, attempt_id)
        if item is None or attempt is None:
            raise QueueError(f"queued launch attempt does not exist: {attempt_id}", 1)
        if attempt.get("state") == "running" and attempt.get("run") == run_folder:
            return 0
        if attempt.get("state") != "starting":
            raise QueueError(f"queued launch attempt {attempt_id} is {attempt.get('state')}, not starting", 1)
        attempt["run"] = run_folder
        attempt["tools"] = tools or ""
        if attempt.get("stop_requested"):
            haring_live.request_stop(run_folder)
        set_attempt_state(record, item, attempt, "running",
                          f"{item.get('id')} attempt {attempt.get('id')} running")
        item["state"] = "running"
        item["updated_at"] = time.time()
        save_record_locked(queue_dir, record)
    return 0


def main(argv):
    args = list(argv[1:])
    if not args:
        print(USAGE, file=sys.stderr)
        return 2
    command = args[0]
    handlers = {
        "start": cmd_start,
        "add": cmd_add,
        "remove": cmd_remove,
        "move": cmd_move,
        "pause": cmd_pause,
        "resume": cmd_resume,
        "stop": cmd_stop,
        "stop-item": cmd_stop_item,
        "continue": cmd_continue,
        "result": cmd_result,
        "challenge": cmd_challenge,
        "say": cmd_say,
        "pass-on": cmd_pass_on,
        "close": cmd_close,
        "claim": cmd_claim,
        "status": cmd_status,
        "wait": cmd_wait,
        "dispatcher": cmd_dispatcher,
        "queued-lock": cmd_queued_lock,
        "queued-verify": cmd_queued_verify,
        "queued-started": cmd_queued_started,
        "challenge-admit": cmd_challenge_admit,
        "challenge-verify": cmd_challenge_verify,
    }
    handler = handlers.get(command)
    if handler is None:
        print(f"unknown queue command: {command}", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    try:
        check_supervisor_command(command, caller_info())
        return handler(args[1:])
    except QueueError as exc:
        print(f"haring-agent: {exc}", file=sys.stderr)
        return exc.code
    except Exception as exc:
        print(f"haring-agent: queue {command} failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
