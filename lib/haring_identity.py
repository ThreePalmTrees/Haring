"""Supervisor identity, native Claude turns and supervisor tool permissions.

A worker or headless supervisor carries its run folder in HARING_NESTED. A Claude Code
supervisor subagent has no such marker. Its PreToolUse Bash hook sends the session id,
agent id and transcript path here; this module verifies the session, sidecar agentType,
transcript, start-time job and project, creates or finds the adopted run under a lock
shared with the pulse, and records a native turn marker with its time and transcript
position.

Native supervisor shell calls are recognised by a fresh turn marker in one of the
project's supervisor runs that matches the Claude session and verifies against the
sidecar and transcript. Queue children clear supervisor markers and environment before
launch, so a child can never inherit the supervisor's identity.
"""
import contextlib, fcntl, glob, json, os, shutil, sys, tempfile, time  # glob used by resolve_run_ref
from datetime import datetime

import haring_adopt
import haring_driver
import haring_live
import haring_runs

HARING = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
SUPERVISOR_AGENT_TYPE = "haring-supervisor"
KNOWN_TOOLS = ("read", "glob", "grep", "shell", "edit")
NATIVE_TURN = "native-turn.json"
NATIVE_TURNS = "native-turns.jsonl"
NATIVE_TURN_LIMIT = 120.0
TOOLS_HISTORY = "worker-tools.jsonl"


class IdentityError(Exception):
    """A refusal to accept a supervisor identity or permission change."""


def canonical(path):
    """An absolute canonical path for a binding or run folder."""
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


def write_meta_atomic(run, fields):
    """Replace a run's meta with ordered (key, value) pairs in one atomic move."""
    path = os.path.join(run, "meta")
    fd, tmp = tempfile.mkstemp(prefix=".meta.", suffix=".tmp", dir=run)
    try:
        with os.fdopen(fd, "w") as f:
            for key, value in fields:
                f.write(f"{key}={value}\n")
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


def job_of_run(run):
    """The orchestrator-run folder holding an agent run."""
    path = os.path.abspath(run)
    agents, name = os.path.split(path)
    if os.path.basename(agents) != "agents":
        return None
    return os.path.dirname(agents)


def project_of_run(run):
    """The project whose .haring/runs holds a run folder."""
    return haring_runs.project_of_run(run) or os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(run)))))


def resolve_run_ref(ref, project=None):
    """Resolve a meta resumed_from value to an existing run folder, or None."""
    ref = str(ref or "").strip().strip("'\"")
    if not ref:
        return None
    if os.path.isdir(ref) and os.path.isfile(os.path.join(ref, "meta")):
        return canonical(ref)
    if project and os.sep not in ref:
        found = sorted(glob.glob(os.path.join(
            haring_runs.runs_root(project), "*", "agents", ref, "meta")))
        if len(found) == 1:
            return canonical(os.path.dirname(found[0]))
    return None


def chain_root(run, project=None):
    """The first run in a run's resumed_from chain, or the run itself."""
    current = canonical(run)
    if project is None:
        project = project_of_run(current)
    seen = set()
    while current and current not in seen:
        seen.add(current)
        meta = read_meta(current)
        previous = resolve_run_ref(meta.get("resumed_from"), project)
        if not previous:
            break
        current = previous
    return current


def chain_reaches(run, root, project=None):
    """Whether run is root or a continuation whose resumed_from chain reaches root."""
    if not run or not root:
        return False
    target = canonical(root)
    current = canonical(run)
    if project is None:
        project = project_of_run(current)
    seen = set()
    while current and current not in seen:
        if current == target:
            return True
        seen.add(current)
        meta = read_meta(current)
        current = resolve_run_ref(meta.get("resumed_from"), project)
    return False


def lock_path(project):
    return os.path.join(os.path.abspath(project), ".haring", "supervisor-adopt.lock")


@contextlib.contextmanager
def adoption_lock(project):
    """The lock shared by pulse adoption and the native supervisor identity hook."""
    path = lock_path(project)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def transcript_facts(path):
    """First timestamp, cwd, model and user prompt from a Claude transcript."""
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


def sidecar_path(transcript):
    if transcript.endswith(".jsonl"):
        return transcript[:-len(".jsonl")] + ".meta.json"
    return os.path.splitext(transcript)[0] + ".meta.json"


def read_sidecar(transcript):
    try:
        with open(sidecar_path(transcript)) as f:
            value = json.load(f)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def transcript_session(transcript):
    """The Claude session id encoded by a subagent transcript path, or None."""
    parent = os.path.dirname(os.path.abspath(transcript))
    if os.path.basename(parent) != "subagents":
        return None
    return os.path.basename(os.path.dirname(parent))


def transcript_agent_id(transcript):
    name = os.path.basename(transcript)
    if not (name.startswith("agent-") and name.endswith(".jsonl")):
        return None
    return name[len("agent-"):-len(".jsonl")]


def verify_event_facts(event):
    """Verify a Claude hook event as a haring-supervisor subagent and return its facts."""
    if not isinstance(event, dict):
        raise IdentityError("hook event is not an object")
    transcript = event.get("transcript_path")
    if not isinstance(transcript, str) or not transcript:
        raise IdentityError("hook event names no transcript")
    transcript = os.path.abspath(transcript)
    if not os.path.isfile(transcript):
        raise IdentityError(f"transcript does not exist: {transcript}")
    session = event.get("session_id")
    if not isinstance(session, str) or not session:
        raise IdentityError("hook event names no session id")
    if transcript_session(transcript) != session:
        raise IdentityError("transcript does not belong to the hook session")
    agent_id = transcript_agent_id(transcript)
    if not agent_id:
        raise IdentityError("transcript is not a Claude subagent transcript")
    event_agent = event.get("agent_id") or event.get("agentId")
    if event_agent and str(event_agent) != agent_id:
        raise IdentityError("hook agent id does not match the transcript")
    sidecar = read_sidecar(transcript)
    if not sidecar or sidecar.get("agentType") != SUPERVISOR_AGENT_TYPE:
        raise IdentityError("sidecar agentType is not haring-supervisor")
    event_type = event.get("agent_type") or event.get("agentType")
    if event_type is not None and event_type != SUPERVISOR_AGENT_TYPE:
        raise IdentityError("hook agent type is not haring-supervisor")
    facts = transcript_facts(transcript)
    if facts is None:
        raise IdentityError("transcript facts are not readable yet")
    project = haring_runs.project_of(facts["cwd"])
    event_cwd = event.get("cwd")
    if isinstance(event_cwd, str) and event_cwd:
        if haring_runs.project_of(event_cwd) != project:
            raise IdentityError("hook cwd is not in the transcript project")
    facts = dict(facts)
    facts.update({"transcript": transcript, "session": session, "agent_id": agent_id,
                  "project": canonical(project), "sidecar": sidecar})
    return facts


def start_parent(project, started):
    """The orchestrator job a run started at time started belongs under."""
    return canonical(haring_runs.parent_for(project, when=started))


def find_supervisor_run(project, agent_id, transcript):
    """An adopted supervisor run for one agent id and transcript, or None."""
    matches = []
    for run in haring_runs.agent_runs(project):
        meta = read_meta(run)
        if meta.get("kind") != "supervisor" or meta.get("worker") != "claude":
            continue
        if meta.get("agent_id") != agent_id:
            continue
        saved = meta.get("transcript")
        if not saved or canonical(saved) != canonical(transcript):
            continue
        matches.append(canonical(run))
    if len(matches) > 1:
        raise IdentityError("more than one adopted run matches the supervisor transcript")
    return matches[0] if matches else None


def verify_native_run(run, session=None):
    """Verify an adopted native supervisor run against its sidecar and transcript."""
    run = canonical(run)
    meta = read_meta(run)
    if meta.get("kind") != "supervisor" or meta.get("worker") != "claude":
        raise IdentityError("run is not a claude supervisor")
    agent_id = meta.get("agent_id")
    transcript = meta.get("transcript")
    if not agent_id or not transcript:
        raise IdentityError("native supervisor run has no adopter transcript fields")
    transcript = os.path.abspath(transcript)
    if transcript_agent_id(transcript) != agent_id:
        raise IdentityError("run agent id does not match its transcript")
    encoded_session = transcript_session(transcript)
    if not encoded_session:
        raise IdentityError("transcript is not under a Claude subagent session")
    if session is not None and encoded_session != session:
        raise IdentityError("run transcript session does not match the caller session")
    sidecar = read_sidecar(transcript)
    if not sidecar or sidecar.get("agentType") != SUPERVISOR_AGENT_TYPE:
        raise IdentityError("run sidecar agentType is not haring-supervisor")
    if meta.get("agent_type") != SUPERVISOR_AGENT_TYPE:
        raise IdentityError("run meta agent_type is not haring-supervisor")
    facts = transcript_facts(transcript)
    if facts is None:
        raise IdentityError("run transcript facts are not readable")
    project = haring_runs.project_of(facts["cwd"])
    if canonical(project) != project_of_run(run):
        raise IdentityError("run is not under the transcript project")
    workdir = meta.get("workdir")
    if not workdir or canonical(workdir) != canonical(facts["cwd"]):
        raise IdentityError("run workdir does not match the transcript cwd")
    expected_job = haring_runs.current_orchestrator(project, when=facts["started"])
    if not expected_job or canonical(expected_job) != canonical(job_of_run(run) or ""):
        raise IdentityError("run is not under the start-time job")
    facts = dict(facts)
    facts.update({"session": encoded_session, "agent_id": agent_id,
                  "transcript": transcript})
    return facts


def ensure_native_run(event, create=True):
    """Find or create the adopted native supervisor run for an event, under the lock."""
    facts = verify_event_facts(event)
    project = facts["project"]
    with adoption_lock(project):
        try:
            existing = find_supervisor_run(project, facts["agent_id"], facts["transcript"])
            if existing:
                verify_native_run(existing, facts["session"])
                return existing, facts
            if not create:
                raise IdentityError("native supervisor run is not adopted")
            parent = start_parent(project, facts["started"])
            stamp = time.strftime("%Y-%m-%d-%H%M%S", time.localtime(facts["started"]))
            run = os.path.join(parent, "agents",
                               f"{stamp}-supervisor-{facts['agent_id']}")
            if os.path.exists(run):
                raise IdentityError("unfinished supervisor folder already exists; not removing another creator's folder")
            effort = facts["sidecar"].get("effort")
            saved_effort = haring_driver.saved_model(HARING, "claude", "supervisor")[1] or "none"
            fields = [
                ("kind", "supervisor"),
                ("workdir", f"'{facts['cwd']}'"),
                ("model", facts["model"]),
                ("worker", "claude"),
                ("parent_run_id", os.path.basename(parent)),
                ("agent_id", facts["agent_id"]),
                ("agent_type", SUPERVISOR_AGENT_TYPE),
                ("transcript", facts["transcript"]),
                ("started", f"{facts['started']:.3f}"),
            ]
            if isinstance(effort, str) and effort:
                fields.append(("effort", effort))
            fields.append(("effort_policy", saved_effort))
            created = not os.path.exists(run)
            try:
                haring_adopt.make_run(run, fields, facts["prompt"], facts["transcript"])
            except FileExistsError:
                raise IdentityError("another creator made the supervisor folder; leaving it alone")
            except OSError:
                if created:
                    shutil.rmtree(run, ignore_errors=True)
                raise
            verify_native_run(run, facts["session"])
            return run, facts
        except IdentityError:
            raise
        except Exception as exc:
            raise IdentityError(f"could not adopt native supervisor: {exc}")


def mark_turn(run, facts):
    """Record a native supervisor turn marker with time and transcript position."""
    transcript = facts["transcript"]
    try:
        position = os.path.getsize(transcript)
    except OSError:
        position = 0
    now = time.time()
    marker = {
        "time": now,
        "at": datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds"),
        "transcript_pos": position,
        "transcript": transcript,
        "session": facts["session"],
        "agent_id": facts["agent_id"],
    }
    path = os.path.join(run, NATIVE_TURN)
    fd, tmp = tempfile.mkstemp(prefix=".native-turn.", suffix=".tmp", dir=run)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(marker, f)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    with open(os.path.join(run, NATIVE_TURNS), "a") as f:
        f.write(json.dumps(marker) + "\n")
    return marker


def clear_markers(run):
    """Remove the latest native turn marker before queue children launch."""
    if not run:
        return
    try:
        os.unlink(os.path.join(run, NATIVE_TURN))
    except OSError:
        pass


def verify_native_turn(run, session=None):
    """Verify the current native Claude supervisor turn marker before clearing it."""
    run = canonical(run)
    meta = read_meta(run)
    if meta.get("kind") != "supervisor":
        raise IdentityError(f"{run} is not a supervisor run")
    if meta.get("worker") != "claude" or not meta.get("agent_id"):
        raise IdentityError("run is not a native Claude supervisor")
    try:
        with open(os.path.join(run, NATIVE_TURN)) as f:
            marker = json.load(f)
    except (OSError, ValueError):
        raise IdentityError("native supervisor turn marker is missing or unreadable")
    if not isinstance(marker, dict):
        raise IdentityError("native supervisor turn marker is not an object")
    transcript = meta.get("transcript")
    if not transcript or marker.get("transcript") != transcript:
        raise IdentityError("native supervisor turn marker does not match the run transcript")
    if marker.get("agent_id") != meta.get("agent_id"):
        raise IdentityError("native supervisor turn marker does not match the run agent id")
    if session is not None and marker.get("session") != session:
        raise IdentityError("native supervisor turn marker does not match the caller session")
    try:
        when = float(marker.get("time"))
    except (TypeError, ValueError):
        raise IdentityError("native supervisor turn marker has no time")
    age = time.time() - when
    if age < 0 or age > NATIVE_TURN_LIMIT:
        raise IdentityError("native supervisor turn marker is stale")
    try:
        size = os.path.getsize(transcript)
    except OSError:
        raise IdentityError("native supervisor transcript is missing")
    try:
        position = int(marker.get("transcript_pos"))
    except (TypeError, ValueError):
        raise IdentityError("native supervisor turn marker has no transcript position")
    if position < 0 or position > size:
        raise IdentityError("native supervisor turn marker is beyond the transcript")
    return marker


def native_sidecar_live(run, meta=None):
    """Whether a native Claude supervisor's sidecar says it is still working."""
    meta = meta or read_meta(run)
    if meta.get("worker") != "claude" or not meta.get("agent_id"):
        return False
    try:
        import haring_events
        return bool(haring_events.run_alive(run, meta))
    except Exception:
        return False


def verify_supervisor_marker(project):
    """Verify HARING_SUPERVISOR_SESSION and HARING_SUPERVISOR_AGENT against one run."""
    session = os.environ.get("HARING_SUPERVISOR_SESSION")
    agent_id = os.environ.get("HARING_SUPERVISOR_AGENT")
    if not session and not agent_id:
        return None
    if not session or not agent_id:
        raise IdentityError("supervisor marker needs both session and agent id")
    project = canonical(project or haring_runs.project_of(os.getcwd()))
    matches = []
    for run in haring_runs.agent_runs(project):
        meta = read_meta(run)
        if meta.get("kind") != "supervisor" or meta.get("worker") != "claude":
            continue
        if meta.get("agent_id") != agent_id:
            continue
        transcript = meta.get("transcript")
        if not transcript or transcript_session(os.path.abspath(transcript)) != session:
            continue
        try:
            facts = verify_native_run(run, session)
        except IdentityError:
            continue
        if canonical(facts["cwd"]) != canonical(project) and \
                haring_runs.project_of(facts["cwd"]) != canonical(project):
            continue
        matches.append((canonical(run), facts))
    if not matches:
        raise IdentityError("supervisor marker does not verify against an adopted run")
    if len(matches) > 1:
        raise IdentityError("supervisor marker matches more than one adopted run")
    return matches[0]


def caller(project=None):
    """The current caller: orchestrator, worker/other run, or marked/native supervisor."""
    nested = os.environ.get("HARING_NESTED")
    if nested:
        run = canonical(nested)
        meta = read_meta(run)
        kind = meta.get("kind") or "worker"
        project_path = meta.get("workdir") and haring_runs.project_of(meta["workdir"])
        result = {
            "kind": kind,
            "run": run,
            "project": canonical(project_path) if project_path else None,
            "job": canonical(job_of_run(run)) if job_of_run(run) else None,
            "native": False,
            "headless": bool(meta.get("pid")),
            "worker_tools": meta.get("worker_tools"),
            "marked": True,
        }
        if kind == "supervisor":
            result["root"] = chain_root(run, project_path)
        return result
    project = canonical(project or haring_runs.project_of(os.getcwd()))
    if os.environ.get("HARING_SUPERVISOR_SESSION") or os.environ.get("HARING_SUPERVISOR_AGENT"):
        try:
            found = verify_supervisor_marker(project)
            if not found:
                raise IdentityError("supervisor marker is incomplete")
            run, facts = found
            meta = read_meta(run)
            return {
                "kind": "supervisor",
                "run": run,
                "root": chain_root(run, project),
                "project": canonical(project),
                "job": canonical(job_of_run(run) or ""),
                "native": True,
                "headless": bool(meta.get("pid")),
                "worker_tools": meta.get("worker_tools"),
                "marked": False,
                "session": facts["session"],
            }
        except IdentityError as exc:
            return {
                "kind": "invalid_supervisor",
                "run": None,
                "root": None,
                "project": canonical(project),
                "job": None,
                "native": True,
                "headless": False,
                "worker_tools": None,
                "marked": False,
                "error": str(exc),
            }
    return {
        "kind": "orchestrator",
        "run": None,
        "root": None,
        "project": project,
        "job": None,
        "native": False,
        "headless": False,
        "worker_tools": None,
        "marked": False,
    }


def parse_tools(value):
    """Validate and canonicalize a comma list of neutral tool names."""
    if value is None or value == "":
        raise IdentityError("need a non-empty comma list of tools: read, glob, grep, shell, edit")
    kept = []
    for name in value.split(","):
        if not name:
            raise IdentityError("empty tool name in the list")
        if name not in KNOWN_TOOLS:
            raise IdentityError(f"unknown tool: {name} (known tools: {', '.join(KNOWN_TOOLS)})")
        if name not in kept:
            kept.append(name)
    return kept


def set_worker_tools(run, tools_text, caller_info=None):
    """Set or widen a supervisor's worker_tools in meta atomically, with history."""
    run = canonical(run)
    meta = read_meta(run)
    if meta.get("kind") != "supervisor":
        raise IdentityError(f"{run} is not a supervisor run")
    if meta.get("worker") == "claude" and meta.get("agent_id"):
        verify_native_run(run)
    new_tools = parse_tools(tools_text)
    old_tools = parse_tools(meta.get("worker_tools")) if meta.get("worker_tools") else []
    if any(name not in new_tools for name in old_tools):
        raise IdentityError("worker_tools can only be set initially or widened; narrowing is refused")
    lines = []
    replaced = False
    try:
        with open(os.path.join(run, "meta")) as f:
            for raw in f:
                line = raw.rstrip("\n")
                key, sep, _ = line.partition("=")
                if sep and key == "worker_tools":
                    if not replaced:
                        lines.append(("worker_tools", ",".join(new_tools)))
                        replaced = True
                    continue
                if sep:
                    lines.append((key, line.split("=", 1)[1]))
    except OSError as exc:
        raise IdentityError(f"cannot read {run}/meta: {exc}")
    if not replaced:
        lines.append(("worker_tools", ",".join(new_tools)))
    write_meta_atomic(run, lines)
    current = caller_info or {}
    record = {
        "at": time.time(),
        "run": run,
        "by": "orchestrator" if current.get("kind") == "orchestrator" else current.get("run") or "orchestrator",
        "previous": ",".join(old_tools),
        "tools": ",".join(new_tools),
    }
    with open(os.path.join(run, TOOLS_HISTORY), "a") as f:
        f.write(json.dumps(record) + "\n")
    return new_tools


def supervisor_check_main(argv):
    if len(argv) == 2 and argv[1] == "kind":
        try:
            print(caller().get("kind") or "orchestrator")
        except Exception:
            if os.environ.get("HARING_SUPERVISOR_SESSION") or os.environ.get("HARING_SUPERVISOR_AGENT"):
                print("invalid_supervisor")
            else:
                print("orchestrator")
        return 0
    if len(argv) == 2 and argv[1] == "caller-json":
        print(json.dumps(caller()))
        return 0
    if len(argv) == 2 and argv[1] == "supervisor-run":
        info = caller()
        if info.get("kind") != "supervisor" or not info.get("run"):
            return 1
        print(info["run"])
        return 0
    if len(argv) == 4 and argv[1] == "supervisor-tools":
        info = caller()
        if info.get("kind") != "orchestrator" or info.get("run"):
            print("haring-agent: supervisor-tools is orchestrator-only.", file=sys.stderr)
            return 2
        try:
            run = haring_runs.resolve_run(argv[2], os.getcwd())
        except haring_runs.RunError as exc:
            print(f"haring-agent: {exc}", file=sys.stderr)
            return 2
        try:
            tools = set_worker_tools(run, argv[3], info)
        except IdentityError as exc:
            print(f"haring-agent: {exc}", file=sys.stderr)
            return 2
        print(f"worker_tools={','.join(tools)}")
        return 0
    print("usage: haring_identity.py kind | caller-json | supervisor-run | supervisor-tools <run> <tools>",
          file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(supervisor_check_main(sys.argv))
