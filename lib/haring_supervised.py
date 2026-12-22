"""Supervisor-bound worker continuations.

    python3 lib/haring_supervised.py continue <worker-run> <task-file> [--no-pulse]

When an orchestrator continues a worker whose run came from a queue with a
supervisor_binding, this continues the newest run in that supervisor's resumed_from
chain instead of the worker directly. It refuses when that supervisor is live, never
reported, or when the queue belongs to another job than the current one. On success it
writes a generated task file and continuations map in the job folder and runs the
ordinary `haring-agent continue supervisor` path under a per-run lock.

Exit status 64 means this is not a supervised continuation; the caller should continue
with the ordinary worker path.
"""
import fcntl, glob, json, os, shlex, subprocess, sys, time, uuid

HERE = os.path.dirname(os.path.realpath(__file__))
HARING = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import haring_driver
import haring_events
import haring_identity
import haring_runs

NOT_APPLICABLE = 64


class Refused(Exception):
    pass


def canonical(path):
    return os.path.realpath(os.path.abspath(path))


def queue_record_for(worker_run, meta, project):
    """The queue folder and record named by a worker run's meta, or (None, None)."""
    queue_ref = (meta.get("queue") or "").strip()
    if not queue_ref:
        return None, None
    candidates = []
    if queue_ref.endswith(".json"):
        candidates.append(os.path.dirname(canonical(queue_ref)))
    elif os.path.isdir(queue_ref) or os.sep in queue_ref:
        candidates.append(canonical(queue_ref))
    job = haring_identity.job_of_run(worker_run)
    if job:
        candidates.append(os.path.join(job, "queues", queue_ref))
    for folder in candidates:
        path = os.path.join(folder, "queue.json")
        if not os.path.isfile(path):
            continue
        try:
            with open(path) as f:
                record = json.load(f)
        except (OSError, ValueError):
            return None, None
        if isinstance(record, dict):
            return folder, record
        return None, None
    # The queue may sit under another job in the same project.
    for path in sorted(glob.glob(os.path.join(
            haring_runs.runs_root(project), "*", "queues", queue_ref, "queue.json"))):
        try:
            with open(path) as f:
                record = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict):
            return os.path.dirname(path), record
    return None, None


def chain_depth(run, anchor, project):
    """Steps from run back to anchor along resumed_from, or None when not connected."""
    current = canonical(run)
    target = canonical(anchor)
    seen = set()
    depth = 0
    while current and current not in seen:
        if current == target:
            return depth
        seen.add(current)
        meta = haring_identity.read_meta(current)
        previous = haring_identity.resolve_run_ref(meta.get("resumed_from"), project)
        if not previous:
            return None
        current = canonical(previous)
        depth += 1
    return None


def newest_supervisor(project, binding):
    """The newest supervisor run in the chain of the bound run."""
    anchor = (binding or {}).get("supervisor_run") or (binding or {}).get("supervisor_root")
    if not anchor:
        return None
    anchor = canonical(anchor)
    candidates = []
    seen = set()
    paths = list(haring_runs.agent_runs(project))
    if os.path.isdir(anchor):
        paths.append(anchor)
    for run in paths:
        if run in seen:
            continue
        seen.add(run)
        meta = haring_identity.read_meta(run)
        if meta.get("kind") != "supervisor":
            continue
        depth = chain_depth(run, anchor, project)
        if depth is None:
            continue
        try:
            stamp = os.path.getmtime(os.path.join(run, "meta"))
        except OSError:
            stamp = 0.0
        candidates.append((depth, stamp, os.path.basename(run), run))
    if not candidates:
        return None
    return max(candidates)[3]


def reported(run):
    path = os.path.join(run, "report.json")
    try:
        return os.path.isfile(path) and os.path.getsize(path) > 0
    except OSError:
        return False


def original_settings(worker_run, record):
    meta = haring_identity.read_meta(worker_run)
    settings = record.get("settings") if isinstance(record.get("settings"), dict) else {}
    driver = meta.get("worker") or settings.get("driver") or ""
    model = meta.get("model") or settings.get("model") or ""
    effort = meta.get("effort") or settings.get("effort") or ""
    tools = meta.get("tools")
    if tools is None:
        tools = settings.get("tools") or ""
    return driver, model, effort, tools


def write_generated(job, worker_run, task_file, record, data=False, untrusted=False):
    worker_run = canonical(worker_run)
    task_file = canonical(task_file)
    kind = record.get("kind") or "worker"
    workdir = record.get("workdir") or haring_identity.read_meta(worker_run).get("workdir") or ""
    if workdir:
        workdir = canonical(workdir)
    driver, model, effort, tools = original_settings(worker_run, record)
    stamp = time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    task_path = os.path.join(job, f"supervised-continue-{stamp}.md")
    map_path = os.path.join(job, f"supervised-continue-{stamp}.json")
    mapping = {task_file: worker_run}
    with open(map_path, "w") as f:
        json.dump(mapping, f, indent=2)
        f.write("\n")
    words = ["haring-agent", "queue", "start", str(kind), workdir, task_file]
    if driver:
        words += ["--driver", driver]
    if model:
        words += ["--model", model]
    if effort:
        words += ["--effort", effort]
    if tools:
        words += ["--tools", tools]
    if data:
        words += ["--data"]
    if untrusted:
        words += ["--untrusted-instructions"]
    words += ["--continuations", map_path]
    command = " ".join(shlex.quote(str(word)) for word in words)
    lines = [
        "Continue the worker run after its supervisor review.",
        "",
        f"Orchestrator task file: {task_file}",
        f"Run to continue: {worker_run}",
        f"Continuation map: {map_path}",
        f"Continuation map contents: {json.dumps(mapping)}",
        "",
        "Run this exact queue start command:",
        command,
        "",
        "Review the result, handle its challenge as your rules say, and return the bulk report.",
    ]
    with open(task_path, "w") as f:
        f.write("\n".join(lines) + "\n")
    return task_path


def plan(worker_run):
    """Resolve the supervised continuation, or raise NotApplicable/Refused."""
    worker_run = canonical(worker_run)
    meta = haring_identity.read_meta(worker_run)
    project = haring_runs.project_of_run(worker_run) or haring_runs.project_of(worker_run)
    project = canonical(project) if project else project
    _, record = queue_record_for(worker_run, meta, project)
    if record is None or not isinstance(record.get("supervisor_binding"), dict):
        raise NotApplicable()
    binding = record["supervisor_binding"]
    job = binding.get("job") or record.get("job")
    if not job:
        raise NotApplicable()
    job = canonical(job)
    current = haring_runs.current_orchestrator(project)
    if current is not None and canonical(current) != job:
        folder_name = os.path.basename(job)
        raise Refused(
            f"the queue belongs to job {folder_name}, not the current "
            f"job {os.path.basename(canonical(current))}; select it with: haring-agent --job "
            f"{folder_name}")
    newest = newest_supervisor(project, binding)
    if newest is None:
        raise Refused("the queue's supervisor chain has no supervisor run to continue; "
                      "use --no-supervisor to continue the worker directly")
    sup_meta = haring_identity.read_meta(newest)
    if haring_events.run_alive(newest, sup_meta):
        raise Refused(f"supervisor {newest} is still live; wait for its report before "
                      "continuing this worker")
    if not reported(newest):
        raise Refused(f"supervisor {newest} never reported: its report.json is missing or "
                      "empty; use --no-supervisor to continue the worker directly")
    driver = sup_meta.get("worker") or ""
    if driver and sup_meta.get("launch") != "headless" \
            and haring_driver.launch_mode(driver, HARING) == "both":
        raise Refused(
            f"supervisor {newest} is a native {driver} Agent and cannot be resumed with "
            "haring-agent continue supervisor; give the haring-supervisor Agent another "
            "turn, or use --no-supervisor to continue the worker directly")
    return job, newest, record


class NotApplicable(Exception):
    pass


def continue_supervised(worker_run, task_file, data=False, untrusted=False, no_pulse=False):
    if os.environ.get("HARING_QUEUE_ITEM"):
        return NOT_APPLICABLE
    try:
        _, planned_supervisor, planned_record = plan(worker_run)
    except NotApplicable:
        return NOT_APPLICABLE
    except Refused as exc:
        print(f"haring-agent: refused — {exc}", file=sys.stderr)
        return 2
    # Lock per supervisor chain root across the decision and the supervisor launch.
    worker_run = canonical(worker_run)
    meta = haring_identity.read_meta(worker_run)
    project = canonical(haring_runs.project_of_run(worker_run)
                        or haring_runs.project_of(worker_run))
    binding = planned_record.get("supervisor_binding") \
        if isinstance(planned_record, dict) else {}
    root = canonical((binding or {}).get("supervisor_root")
                     or (binding or {}).get("supervisor_run") or planned_supervisor)
    lock_path = os.path.join(
        project, ".haring",
        "supervised-continue-" + uuid.uuid5(uuid.NAMESPACE_URL, root).hex[:16] + ".lock")
    os.makedirs(os.path.dirname(lock_path), exist_ok=True)
    with open(lock_path, "a+") as lock_file:
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            try:
                job, supervisor, record = plan(worker_run)
            except NotApplicable:
                return NOT_APPLICABLE
            except Refused as exc:
                print(f"haring-agent: refused — {exc}", file=sys.stderr)
                return 2
            meta = haring_identity.read_meta(worker_run)
            settings = record.get("settings") if isinstance(record.get("settings"), dict) else {}
            carry_data = bool(data or settings.get("data") or meta.get("data") == "1")
            carry_untrusted = bool(untrusted
                                   or settings.get("untrusted_instructions")
                                   or meta.get("untrusted_instructions") == "1")
            generated = write_generated(job, worker_run, task_file, record,
                                        data=carry_data, untrusted=carry_untrusted)
            cmd = [os.path.join(HARING, "bin", "haring-agent"), "continue", "supervisor",
                   supervisor, generated]
            if no_pulse:
                cmd.append("--no-pulse")
            env = dict(os.environ)
            env.pop("HARING_QUEUE_ITEM", None)
            child = subprocess.run(cmd, cwd=os.getcwd(), env=env,
                                   stdin=subprocess.DEVNULL, capture_output=True, text=True)
            if child.stdout:
                sys.stdout.write(child.stdout)
                sys.stdout.flush()
            if child.stderr:
                sys.stderr.write(child.stderr)
                sys.stderr.flush()
            if child.returncode != 0:
                return child.returncode
            new_run = child.stdout.strip().splitlines()[-1] if child.stdout.strip() else supervisor
            print(f"haring-agent: the supervisor {new_run} manages this continuation.",
                  file=sys.stderr)
            return 0
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def parse_continue(argv):
    """Parse a supervised continue invocation and refuse any option it cannot carry."""
    if len(argv) < 3 or argv[0] != "continue":
        raise Refused("usage: haring_supervised.py continue <worker-run> <task-file> "
                      "[--data] [--untrusted-instructions] [--no-pulse]")
    options = {"data": False, "untrusted": False, "no_pulse": False}
    for arg in argv[3:]:
        if arg == "--data":
            options["data"] = True
        elif arg == "--untrusted-instructions":
            options["untrusted"] = True
        elif arg == "--no-pulse":
            options["no_pulse"] = True
        else:
            raise Refused(f"a supervised continuation cannot carry option {arg}")
    return argv[1], argv[2], options


def main(argv):
    try:
        worker_run, task_file, options = parse_continue(argv)
    except Refused as exc:
        print(f"haring-agent: refused — {exc}", file=sys.stderr)
        return 2
    return continue_supervised(worker_run, task_file, data=options["data"],
                               untrusted=options["untrusted"],
                               no_pulse=options["no_pulse"])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
