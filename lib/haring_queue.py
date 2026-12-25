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
    python3 lib/haring_queue.py status <queue> [--json]
    python3 lib/haring_queue.py dispatcher <queue>

bin/haring-agent queue forwards here after its nesting guard. Each queue lives at
<job>/queues/<id>/ and owns one queue.json, written under the queue's flock and replaced
by an atomic rename. A detached dispatcher holds <queue>/dispatcher.lock, touches
<queue>/progress once per pass and <queue>/alive every second. The heartbeat thread ends
the dispatcher when <queue>/progress is older than 300 seconds; the environment variable
HARING_QUEUE_PROGRESS_SECONDS overrides that limit. When a running queue has no item
waiting or active, its dispatcher records the queue closed and stops. New ask.jsonl
lines from a starting or running attempt become question events. A worker queue records
its settled pulse choice from --quiet or --no-quiet, else the profile default, and
passes it to every attempt.
"""
import contextlib, errno, fcntl, glob, json, os, shutil, subprocess, sys, tempfile, threading, time

import haring_ignore
import haring_live
import haring_runs

HARING = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PROGRESS_LIMIT_ENV = "HARING_QUEUE_PROGRESS_SECONDS"
PROGRESS_LIMIT_DEFAULT = 300.0
DISPATCHER_INTERVAL = 0.25
HEARTBEAT_INTERVAL = 1.0
KNOWN_TOOLS = ("read", "glob", "grep", "shell", "edit")
USAGE = """usage: haring-agent queue start <kind> <workdir> <task-file>... [--driver <name>] [--model M] [--effort L] [--tools T] [--data] [--untrusted-instructions] [--quiet|--no-quiet] [--parallel N] [--continuations FILE]
       haring-agent queue add <queue> <task-file>... [--at <pos>] [--tools T]
       haring-agent queue remove <queue> <item>
       haring-agent queue move <queue> <item> --to <pos>
       haring-agent queue pause <queue>
       haring-agent queue resume <queue>
       haring-agent queue stop <queue> [--kill]
       haring-agent queue stop-item <queue> <item>
       haring-agent queue continue <queue> <item> <task-file>
       haring-agent queue status <queue> [--json]
       haring-agent queue dispatcher <queue>"""


class QueueError(Exception):
    """A refusal printed to standard error with the command's exit code."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def canonical(path):
    """Canonical absolute path used for continuation comparisons."""
    return os.path.realpath(os.path.abspath(path))


def parse_queue_tools(value, label="--tools"):
    """Canonical comma list of neutral tools, refusing empty or unknown names."""
    if value is None or value == "":
        raise QueueError(f"{label} needs a non-empty comma list of tools: "
                         f"{', '.join(KNOWN_TOOLS)}")
    kept = []
    for name in str(value).split(","):
        if not name:
            raise QueueError(f"{label} has an empty tool name in the list")
        if name not in KNOWN_TOOLS:
            raise QueueError(f"{label} has an unknown tool: {name} "
                             f"(known tools: {', '.join(KNOWN_TOOLS)})")
        if name not in kept:
            kept.append(name)
    return kept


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
    return record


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


def queue_job(project):
    """The orchestrator-run folder this caller's queue belongs to."""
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
                "HARING_QUEUE_ITEM", "HARING_QUEUE_SETTLE"):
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


def valid_continuation_source(source, kind, project, job, driver):
    """Validate one post-review continuation source run and return its pinned tools."""
    source_kind = meta_value(source, "kind")
    if source_kind != kind:
        raise QueueError(f"continuation source {source} is {source_kind or 'unknown'}, not {kind}")
    if haring_runs.project_of_run(source) != canonical(project):
        raise QueueError(f"continuation source {source} is not in the queue project")
    source_job = os.path.dirname(os.path.dirname(canonical(source)))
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
    source_driver = meta_value(source, "worker") or "opencode"
    if source_driver != driver:
        raise QueueError(f"continuation source {source} uses driver {source_driver}, "
                         f"but the queue uses driver {driver}")
    return meta_value(source, "tools") or ""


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
    if options["tools"] is not None:
        options["tools"] = ",".join(parse_queue_tools(options["tools"]))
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
    if parallel is not None and parallel > cap:
        raise QueueError(f"--parallel {parallel} cannot exceed the project cap of {cap}")
    if parallel is None:
        parallel = cap
    project = settled["project"]
    workdir = settled["workdir"]
    job = queue_job(project)
    continuation_sources = []
    if options["continuations"] is not None:
        for source in sources:
            value = continuation_map[canonical(source)]
            try:
                source_run = haring_runs.resolve_run(value, cwd)
            except haring_runs.RunError as exc:
                raise QueueError(f"bad continuation source for {source}: {exc}")
            inherited = valid_continuation_source(source_run, kind, project, job,
                                                  settled["driver"])
            if inherited:
                inherited = ",".join(parse_queue_tools(inherited))
            check_child_tools(settled["driver"], kind, inherited,
                              settled.get("workdir") or workdir)
            continuation_sources.append((canonical(source_run), inherited))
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
            if continuation_sources:
                source_run, inherited = continuation_sources[number - 1]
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
            "state": "running",
            "kind": kind,
            "workdir": workdir,
            "project": project,
            "job": job,
            "settings": settings,
            "parallel": parallel,
            "project_cap": cap,
            "created_at": now,
            "updated_at": now,
            "items": items,
            "events": [],
        }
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
    copied = []
    reopen = False
    try:
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            ensure_not_closed(record)
            state = record.get("state")
            if state in ("stopping", "closed"):
                raise QueueError(f"cannot add items to a queue in state {state}")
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
                if options["tools"] is not None:
                    item["tools"] = tools_value
                new_items.append(item)
            index = position - 1
            record["items"] = items[:index] + new_items + items[index:]
            for offset, item in enumerate(new_items):
                append_event(record, "item_added", f"added {item['id']} at position {position + offset}",
                             item=item["id"], position=position + offset, task=item["task"])
            if reopen:
                record["state"] = "running"
                append_event(record, "resumed", "queue resumed by add", requeued=[])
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
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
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
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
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


def cmd_pause(args):
    """Pause dispatch on the queue."""
    if len(args) != 1:
        raise QueueError("pause needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        state = record.get("state")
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
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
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
        append_event(record, "resumed", "queue resumed", requeued=requeued)
        save_record_locked(queue_dir, record)
    start_dispatcher(queue_dir)
    return 0


def mark_stop_requested(record, item, attempt):
    """Record and write a stop request for one running attempt."""
    run = attempt.get("run")
    if not run or attempt.get("state") != "running":
        return False
    changed = False
    if not attempt.get("stop_requested"):
        attempt["stop_requested"] = time.time()
        append_event(record, "stop_requested", f"stop requested for {item.get('id')} attempt {attempt.get('id')}",
                     item=item.get("id"), attempt=attempt.get("id"), run=run)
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
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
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
                                         item=item.get("id"), attempt=attempt.get("id"))
                            changed = True
                    elif mark_stop_requested(record, item, attempt):
                        changed = True
        if changed:
            save_record_locked(queue_dir, record)
    return 0


def cmd_stop_item(args):
    """Stop one item's running run by writing its stopped file."""
    if len(args) != 2:
        raise QueueError("stop-item needs a queue and one item")
    queue_dir = resolve_queue_arg(args[0])
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        item = find_item(record, args[1])
        stopped = []
        changed = False
        for attempt in item.get("attempts", []):
            if attempt.get("state") == "running" and attempt.get("run"):
                stopped.append(attempt)
                if mark_stop_requested(record, item, attempt):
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
    copied = None
    try:
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            state = record.get("state")
            if state == "closed":
                raise QueueError("queue is closed and cannot be continued")
            if state == "stopping":
                raise QueueError("cannot continue an item while the queue is stopping")
            if state in ("running", "drained"):
                require_fresh_pulse(record["project"])
            item = find_item(record, args[1])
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
            if reopened_continue:
                record["state"] = "running"
            append_event(record, "continued", f"item {item.get('id')} continues {previous}",
                         item=item.get("id"), attempt=number, continue_from=previous,
                         correction=True)
            if reopened_continue:
                append_event(record, "resumed", "queue resumed by continue", requeued=[])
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
            if attempt.get("stop_requested") is not None and attempt.get("stop_confirmed") is None:
                extra += " stop=requested"
            elif attempt.get("stop_confirmed") is not None:
                extra += " stop=confirmed"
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
    record = load_record(queue_dir)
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
    print(f"events: {len(record.get('events', []))}")
    print("items:")
    print("\n".join(item_lines(record)))
    return 0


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


def clean_child_env():
    """This process's environment without queue, nesting and cap override markers."""
    env = dict(os.environ)
    for key in ("HARING_NESTED", "HARING_ALLOW_NESTING", "HARING_QUEUE_ITEM",
                "HARING_QUEUE_SETTLE", "HARING_QUEUE_DRIVER",
                "HARING_QUEUE_EFFORT_POLICY", "MAX_PARALLEL_WORKERS"):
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
    """Append a question event for each new ask.jsonl line of a starting or running attempt."""
    changed = False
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
            for raw in complete.split(b"\n")[:-1]:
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
                append_event(record, "question", message, item=item.get("id"),
                             attempt=attempt.get("id"), run=run, question=question, n=count)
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


class Dispatcher:
    """One queue's loop state and active launcher threads."""

    def __init__(self, queue_dir):
        self.queue_dir = queue_dir
        self.active = {}
        self.active_lock = threading.Lock()

    def active_keys(self):
        with self.active_lock:
            return set(self.active.keys())

    def reconcile_pass(self):
        """Reconcile attempts and questions, apply state transitions and report whether to continue."""
        with queue_lock(self.queue_dir):
            record = load_record(self.queue_dir)
            changed = False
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
                    record["state"] = "closed"
                    append_event(record, "closed", "queue drained and closed")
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
                        "starting": starting, "waiting": waiting}
            return keep_running, snapshot

    def maybe_launch(self, snapshot):
        """Launch the next waiting item when live plus starting work is below the limit."""
        if snapshot.get("state") != "running" or snapshot.get("waiting") is None:
            return
        limit = min(snapshot.get("parallel") or 0, snapshot.get("project_cap") or 0)
        if limit < 1:
            return
        live = live_run_count(snapshot.get("project"))
        if live + snapshot.get("starting", 0) >= limit:
            return
        info = None
        with queue_lock(self.queue_dir):
            record = load_record(self.queue_dir)
            if record.get("state") != "running":
                return
            item = next((candidate for candidate in record.get("items", [])
                         if candidate.get("state") == "waiting"), None)
            if item is None:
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
            if new_attempt:
                attempts.append(attempt)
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
            }
        if info:
            self.start_launcher(info)

    def start_launcher(self, info):
        """Start one launcher thread for an attempt already recorded as starting."""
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
    if state != "running":
        raise QueueError(f"queue state {state} does not allow dispatch")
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
        "status": cmd_status,
        "dispatcher": cmd_dispatcher,
        "queued-lock": cmd_queued_lock,
        "queued-verify": cmd_queued_verify,
        "queued-started": cmd_queued_started,
    }
    handler = handlers.get(command)
    if handler is None:
        print(f"unknown queue command: {command}", file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    try:
        return handler(args[1:])
    except QueueError as exc:
        print(f"haring-agent: {exc}", file=sys.stderr)
        return exc.code
    except Exception as exc:
        print(f"haring-agent: queue {command} failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
