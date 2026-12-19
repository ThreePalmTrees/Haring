"""Queued Haring tasks: the authoritative record and its control commands.

    python3 lib/haring_queue.py start <kind> <workdir> <task-file>... [options]
    python3 lib/haring_queue.py add <queue> <task-file>... [--at <pos>]
    python3 lib/haring_queue.py remove <queue> <item>
    python3 lib/haring_queue.py move <queue> <item> --to <pos>
    python3 lib/haring_queue.py pause <queue>
    python3 lib/haring_queue.py resume <queue>
    python3 lib/haring_queue.py stop <queue>
    python3 lib/haring_queue.py close <queue>
    python3 lib/haring_queue.py claim <queue>
    python3 lib/haring_queue.py status <queue> [--json]
    python3 lib/haring_queue.py wait <queue> [--after <seq>] [--timeout S]

bin/haring-agent queue forwards here after its nesting guard. Each queue lives at
<job>/queues/<id>/ and owns one queue.json, written under the queue's flock and replaced
by an atomic rename. The dispatcher is built by the next task; start_dispatcher is the
single placeholder where it will be started.
"""
import contextlib, datetime, fcntl, json, os, shutil, subprocess, sys, tempfile, time

import haring_ignore
import haring_live
import haring_runs

HARING = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
USAGE = """usage: haring-agent queue start <kind> <workdir> <task-file>... [--model M] [--effort L] [--tools T] [--data] [--untrusted-instructions] [--parallel N]
       haring-agent queue add <queue> <task-file>... [--at <pos>]
       haring-agent queue remove <queue> <item>
       haring-agent queue move <queue> <item> --to <pos>
       haring-agent queue pause <queue>
       haring-agent queue resume <queue>
       haring-agent queue stop <queue>
       haring-agent queue close <queue>
       haring-agent queue claim <queue>
       haring-agent queue status <queue> [--json]
       haring-agent queue wait <queue> [--after <seq>] [--timeout S]"""


class QueueError(Exception):
    """A refusal printed to standard error with the command's exit code."""

    def __init__(self, message, code=2):
        super().__init__(message)
        self.code = code


def current_identity():
    """The owner token for this caller: the marked run, else manager."""
    return os.environ.get("HARING_NESTED") or "manager"


def owner_matches(owner, identity):
    """Whether an owner token names this caller."""
    if not owner:
        return False
    if owner == identity:
        return True
    if owner == "manager" or identity == "manager":
        return False
    return os.path.abspath(owner) == os.path.abspath(identity)


def check_owner(record, command, identity):
    """Refuse a control the caller does not own; pause, resume, stop and claim keep manager power."""
    owner = record.get("owner")
    ownerless = owner is None or owner == ""
    if command == "claim":
        if not ownerless:
            raise QueueError(f"queue already has an owner ({owner}); claim works only on a queue with no owner.")
        return
    if identity == "manager":
        if command in ("pause", "resume", "stop"):
            return
        if owner != "manager":
            raise QueueError(f"only the queue owner can run {command}; this queue is owned by {owner or 'nobody'}.")
        return
    if ownerless or not owner_matches(owner, identity):
        raise QueueError(f"only the queue owner can run {command}; this queue is owned by {owner or 'nobody'}.")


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


def save_record_locked(queue_dir, record):
    """Bump the revision, stamp progress and atomically replace queue.json under the flock."""
    now = time.time()
    record["revision"] = int(record.get("revision") or 0) + 1
    record["updated_at"] = now
    record["progress_at"] = now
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


def ensure_not_closed(record):
    """Refuse edits to a closed queue."""
    if record.get("state") == "closed":
        raise QueueError("queue is closed and cannot be edited")


def queue_job(project):
    """The manager-run folder this caller's queue belongs to."""
    nested = os.environ.get("HARING_NESTED") or ""
    if nested and "/.haring/runs/" in nested and "/agents/" in nested:
        parent = nested.split("/agents/", 1)[0]
        if os.path.isdir(parent):
            return os.path.abspath(parent)
    return haring_runs.parent_for(project)


def settle_launch(kind, workdir, task_file, model, effort, tools, data,
                  untrusted_instructions, cwd):
    """Run haring-agent's launch checks once and return its settled settings."""
    command = [os.path.join(HARING, "bin", "haring-agent"), kind, workdir, task_file]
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
    env = dict(os.environ)
    for key in ("HARING_NESTED", "HARING_ALLOW_NESTING", "MAX_PARALLEL_WORKERS",
                "HARING_QUEUE_ITEM", "HARING_QUEUE_SETTLE"):
        env.pop(key, None)
    env["HARING_QUEUE_SETTLE"] = "1"
    return subprocess.run(command, cwd=cwd, env=env, capture_output=True, text=True)


def parse_start(args):
    """Parse start arguments and its launch options."""
    options = {"model": None, "effort": None, "tools": None, "data": False,
               "untrusted_instructions": False, "parallel": None}
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg in ("--model", "--effort", "--tools", "--parallel"):
            if index + 1 >= len(args):
                raise QueueError(f"{arg} needs a value")
            value = args[index + 1]
            if arg == "--parallel":
                if not (value.isascii() and value.isdigit() and 1 <= int(value) < 2**63):
                    raise QueueError("--parallel must be a whole number of 1 or more")
                options["parallel"] = int(value)
            elif arg == "--model":
                options["model"] = value
            elif arg == "--effort":
                options["effort"] = value
            else:
                options["tools"] = value
            index += 2
            continue
        if arg == "--data":
            options["data"] = True
        elif arg == "--untrusted-instructions":
            options["untrusted_instructions"] = True
        elif arg.startswith("-"):
            raise QueueError(f"unknown argument: {arg}")
        else:
            positional.append(arg)
        index += 1
    if len(positional) < 3:
        raise QueueError("start needs a kind, a workdir and at least one task file")
    return positional[0], positional[1], positional[2:], options


def cmd_start(args):
    """Create a queue record and print its folder."""
    kind, workdir, task_files, options = parse_start(args)
    if kind not in ("worker", "qa"):
        raise QueueError(f"queue start supports worker and qa only, not {kind}")
    cwd = os.getcwd()
    sources = [os.path.abspath(task_file) for task_file in task_files]
    for source in sources:
        if not os.path.isfile(source):
            raise QueueError(f"no such task file: {source}")
    result = settle_launch(kind, workdir, task_files[0], options["model"],
                           options["effort"], options["tools"], options["data"],
                           options["untrusted_instructions"], cwd)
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
        for number, source in enumerate(sources, 1):
            item_id = f"item-{number}"
            task = copy_task(queue_dir, item_id, source)
            items.append({"id": item_id, "state": "waiting", "task": task,
                          "created_at": now, "updated_at": now, "attempts": []})
        record = {
            "id": queue_id,
            "revision": 0,
            "owner": current_identity(),
            "state": "running",
            "kind": kind,
            "workdir": workdir,
            "project": project,
            "job": job,
            "settings": {
                "driver": settled["driver"],
                "model": settled["model"],
                "effort": settled["effort"],
                "effort_policy": settled["effort_policy"],
                "tools": settled["tools"],
                "data": bool(settled["data"]),
                "untrusted_instructions": bool(settled["untrusted_instructions"]),
            },
            "parallel": parallel,
            "project_cap": cap,
            "created_at": now,
            "updated_at": now,
            "progress_at": now,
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
    """Parse add arguments and the optional --at position."""
    options = {"at": None}
    positional = []
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--at":
            if index + 1 >= len(args):
                raise QueueError("--at needs a position")
            value = args[index + 1]
            if not (value.isascii() and value.isdigit()):
                raise QueueError("--at must be a whole number of 1 or more")
            options["at"] = int(value)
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
    identity = current_identity()
    copied = []
    try:
        with queue_lock(queue_dir):
            record = load_record(queue_dir)
            check_owner(record, "add", identity)
            ensure_not_closed(record)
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
                new_items.append(item)
            index = position - 1
            record["items"] = items[:index] + new_items + items[index:]
            for offset, item in enumerate(new_items):
                append_event(record, "item_added", f"added {item['id']} at position {position + offset}",
                             item=item["id"], position=position + offset, task=item["task"])
            save_record_locked(queue_dir, record)
    except Exception:
        for path in copied:
            try:
                os.unlink(path)
            except OSError:
                pass
        raise
    return 0


def cmd_remove(args):
    """Mark one waiting item removed."""
    if len(args) != 2:
        raise QueueError("remove needs a queue and one item")
    queue_dir = resolve_queue_arg(args[0])
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "remove", identity)
        ensure_not_closed(record)
        item = find_item(record, args[1])
        if item.get("state") != "waiting":
            raise QueueError(f"only waiting items can be removed; {item.get('id')} is {item.get('state')}")
        item["state"] = "removed"
        item["updated_at"] = time.time()
        for attempt in item.get("attempts", []):
            if attempt.get("state") == "waiting":
                attempt["state"] = "removed"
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


def cmd_pause(args):
    """Pause dispatch on the queue."""
    if len(args) != 1:
        raise QueueError("pause needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "pause", identity)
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
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "resume", identity)
        state = record.get("state")
        if state not in ("paused", "running"):
            raise QueueError(f"cannot resume a queue in state {state}")
        project = record.get("project")
        if not project:
            workdir = record.get("workdir")
            if workdir and os.path.isdir(workdir):
                project = haring_runs.project_of(workdir)
            else:
                project = haring_runs.project_of_run(queue_dir) or queue_dir
        pulse_file = os.path.join(project, ".haring", "pulse")
        if not haring_live.fresh(pulse_file):
            raise QueueError("refused: nobody is watching this queue's project; a fresh "
                             f"haring-pulse is needed ({pulse_file} is missing or stale). "
                             f"Start it again: haring-pulse {project}")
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


def cmd_stop(args):
    """Stop launching new items and mark waiting items never_started."""
    if len(args) != 1:
        raise QueueError("stop needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "stop", identity)
        state = record.get("state")
        if state in ("drained", "closed"):
            raise QueueError(f"cannot stop a queue in state {state}")
        if state == "stopping":
            return 0
        record["state"] = "stopping"
        now = time.time()
        for item in record.get("items", []):
            if item.get("state") == "waiting":
                item["state"] = "never_started"
                item["updated_at"] = now
            for attempt in item.get("attempts", []):
                if attempt.get("state") == "waiting":
                    attempt["state"] = "never_started"
        append_event(record, "stopping", "queue stopping; no new items will start")
        save_record_locked(queue_dir, record)
    return 0


def cmd_close(args):
    """Close a drained queue owned by a run."""
    if len(args) != 1:
        raise QueueError("close needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "close", identity)
        state = record.get("state")
        if state != "drained":
            raise QueueError(f"close applies only to a drained queue; queue is {state}")
        owner = record.get("owner")
        if not owner or owner == "manager":
            raise QueueError("close applies only to a run-owned drained queue; a manager-owned queue closes itself when drained")
        record["state"] = "closed"
        append_event(record, "closed", "queue closed")
        save_record_locked(queue_dir, record)
    return 0


def cmd_claim(args):
    """Claim a queue with no owner."""
    if len(args) != 1:
        raise QueueError("claim needs a queue")
    queue_dir = resolve_queue_arg(args[0])
    identity = current_identity()
    with queue_lock(queue_dir):
        record = load_record(queue_dir)
        check_owner(record, "claim", identity)
        record["owner"] = identity
        append_event(record, "claimed", f"claimed by {identity}", owner=identity)
        save_record_locked(queue_dir, record)
    return 0


def item_run_folders(item):
    """The non-empty run folders recorded by an item's attempts."""
    runs = []
    for attempt in item.get("attempts", []):
        run = attempt.get("run") or attempt.get("run_folder")
        if run and run not in runs:
            runs.append(run)
    return runs


def item_lines(record):
    """One line per item plus one line per attempt, naming state, attempts and runs."""
    lines = []
    items = record.get("items", [])
    if not items:
        return ["  (no items)"]
    for item in items:
        attempts = item.get("attempts", [])
        runs = item_run_folders(item)
        lines.append(
            f"  {item.get('id')}: {item.get('state')} task={item.get('task', '-')} "
            f"attempts={len(attempts)} runs={','.join(runs) if runs else '-'}")
        for attempt in attempts:
            run = attempt.get("run") or attempt.get("run_folder") or "-"
            lines.append(
                f"    attempt {attempt.get('id')}: {attempt.get('state')} run={run} "
                f"result={attempt.get('result') or '-'} "
                f"launch_error={attempt.get('launch_error') or '-'}")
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
    print(f"events: {len(record.get('events', []))}")
    print("items:")
    print("\n".join(item_lines(record)))
    return 0


def progress_age(queue_dir, record, now):
    """Seconds since the queue record last recorded progress."""
    stamp = None
    progress_file = os.path.join(queue_dir, "progress_at")
    if os.path.isfile(progress_file):
        try:
            stamp = os.path.getmtime(progress_file)
        except OSError:
            stamp = None
    if stamp is None:
        value = record.get("progress_at")
        if isinstance(value, (int, float)):
            stamp = float(value)
        elif isinstance(value, str):
            try:
                stamp = float(value)
            except ValueError:
                try:
                    stamp = datetime.datetime.fromisoformat(value).timestamp()
                except ValueError:
                    stamp = None
    if stamp is None:
        try:
            stamp = os.path.getmtime(os.path.join(queue_dir, "queue.json"))
        except OSError:
            return None
    return max(0.0, now - stamp)


def wait_header(queue_dir, record, cursor, new_events):
    """The full header and item snapshot printed by every wait return."""
    now = time.time()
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
    age = progress_age(queue_dir, record, now)
    progress = f"{age:.1f}s" if age is not None else "unknown"
    lines = [
        f"dispatcher heartbeat age: {heartbeat}",
        f"progress age: {progress}",
        f"state: {record.get('state')}",
        f"cursor: {cursor}",
    ]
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
    """Parse wait arguments: queue, optional cursor and timeout."""
    queue_arg = None
    after = None
    timeout = 180.0
    index = 0
    while index < len(args):
        arg = args[index]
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
    return queue_arg, after, timeout


def cmd_wait(args):
    """Wait for events after the cursor, timeout, queue end or a stopped dispatcher."""
    queue_arg, after, timeout = parse_wait(args)
    queue_dir = resolve_queue_arg(queue_arg)
    deadline = time.monotonic() + timeout
    while True:
        record = load_record(queue_dir)
        events = record.get("events", [])
        if after is None:
            after = max([int(event.get("seq", 0)) for event in events] or [0])
        new_events = sorted(
            [event for event in events if int(event.get("seq", 0)) > after],
            key=lambda event: int(event.get("seq", 0)))
        if new_events:
            cursor = int(new_events[-1].get("seq", after))
            print(wait_header(queue_dir, record, cursor, new_events))
            return 0
        if queue_ended(record):
            print(wait_header(queue_dir, record, after, []))
            return 5
        if not haring_live.fresh(os.path.join(queue_dir, "alive")):
            header = wait_header(queue_dir, record, after, [])
            queue_id = record.get("id") or os.path.basename(queue_dir)
            print(header)
            print(f"resume: haring-agent queue resume {queue_id}")
            return 6
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            print(wait_header(queue_dir, record, after, []))
            return 4
        time.sleep(min(0.1, remaining))


def start_dispatcher(queue_dir):
    """Start the detached dispatcher for queue_dir; the next task builds it here."""
    return None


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
        "close": cmd_close,
        "claim": cmd_claim,
        "status": cmd_status,
        "wait": cmd_wait,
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
