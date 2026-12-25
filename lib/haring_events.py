"""Turn a run's events.jsonl into the entries haring's readers show.

A run's event stream is the one record haring owns, and more than one command reads
it: haring-watch sends its newest steps to the orchestrator and shows the stream live on
stderr, and anything that wants a single detail
out of a run reads the same file. This module holds what they share — how one tool
call's arguments become a line of text, the clock a step is timed by, and how the
stream becomes labelled entries: one per tool call, one per thinking or speech block
carrying the whole block, one per message the orchestrator sent into a running worker, and the
reasoning tokens a step spent.

An event's shape belongs to the worker that wrote it, not here: the run's meta
worker= line names a module under workers/<name>/ that says which event names the
session, what one event adds, and what the stream sums to. No line means opencode,
the worker haring runs. The same directory holds that worker's programs — start,
steer, stop — so nothing in bin/ or here runs a harness command itself. That split
keeps these files the same whatever harness wrote the stream.

The throwing-away stays out of here: folding a run of one tool drops the calls it
counts, and keeping the tail of a thought drops the rest of the thought. Both lose
evidence, so every reader gets the stream whole and a caller that wants to trim it does
that after read() returns.

More than one command also asks whether a run's worker is still going, and the answer
is the age of the run's alive file, so that test lives here too.
"""
import importlib.util, json, os, time
from datetime import datetime

import haring_live

HARING_ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
WORKERS = {}   # events module path -> the loaded module


def worker_dir(run):
    """The directory a run's worker lives in: workers/<name> under the haring root,
    where <name> is what the run's meta worker= line says or opencode when it says
    nothing. Its events.py says what an event means; start, steer and stop are the
    programs that run the harness and talk to it."""
    name = "opencode"
    try:
        with open(os.path.join(run, "meta")) as f:
            for line in f:
                if line.startswith("worker="):
                    name = line.strip().split("=", 1)[1].strip("'") or name
                    break
    except OSError:
        pass
    return os.path.join(HARING_ROOT, "workers", name)


def worker_events(run):
    """The events module of a run's worker, from its worker_dir. A file is imported once
    and kept, so a reader looking again at a run or another run of the same worker gets
    the module it already has. A missing file is named as it is, in place of a traceback
    that would not say which worker was asked for."""
    path = os.path.join(worker_dir(run), "events.py")
    name = os.path.basename(os.path.dirname(path))
    if path not in WORKERS:
        if not os.path.isfile(path):
            raise SystemExit(f"haring: no events module for worker '{name}': {path} is missing")
        spec = importlib.util.spec_from_file_location(f"haring_worker_{name}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        WORKERS[path] = module
    return WORKERS[path]


def run_pid_alive(run, pid):
    """Whether a run's worker is still going: whether the run's alive file is fresh.

    The runner touches <run>/alive every second while it lives, and nothing writes that
    file once it has stopped, so the file's age answers the question from any sandbox.
    The pid in meta stays as information about the process; it is not a test, because a
    signal to a process another shell call started is refused under an orchestrator's sandbox.
    A run that never wrote an alive file reads as not alive.
    """
    return haring_live.fresh(os.path.join(run, "alive"))


def run_started(run, meta=None):
    """The moment a run began, as epoch seconds: the meta started= value when it names
    one, and the meta file's own time otherwise.

    haring-agent writes meta as it launches, so its file time is the worker's start.
    A run adopted from a transcript that was already writing has a start earlier than
    its meta file, so the watcher records it in started= and every reader that measures
    elapsed time uses that number instead.
    """
    if meta is None:
        try:
            with open(os.path.join(run, "meta")) as f:
                meta = dict(l.strip().split("=", 1) for l in f if "=" in l)
        except OSError:
            return os.path.getmtime(os.path.join(run, "meta"))
    try:
        return float(meta.get("started"))
    except (TypeError, ValueError):
        return os.path.getmtime(os.path.join(run, "meta"))


def run_alive(run, meta=None):
    """Whether a run's worker is still going.

    A run whose meta carries a pid is tested by run_pid_alive, as every run haring starts
    as a process of its own is. A run with no pid — a Claude Code subagent the orchestrator
    started with the Agent tool — has no process haring launched, so its worker module
    answers instead: alive(run, meta) when it defines one. A module with no such function
    cannot say a pid-less run is alive, and the run reads as ended.
    """
    if meta is None:
        try:
            with open(os.path.join(run, "meta")) as f:
                meta = dict(l.strip().split("=", 1) for l in f if "=" in l)
        except OSError:
            return False
    pid = str(meta.get("pid") or "").strip()
    if pid:
        return run_pid_alive(run, pid)
    test = getattr(worker_events(run), "alive", None)
    return bool(test and test(run, meta))


def live_session(run):
    """The session a run is working in: the first session id its events.jsonl names,
    else the id its start chose and wrote to the run's session file, else the one its
    meta names (old runs). A fresh run's session file is written before the worker does
    anything; a continued run's fork, when its worker forks, picks an id only the stream
    knows."""
    worker = worker_events(run)
    try:
        with open(os.path.join(run, "events.jsonl")) as f:
            for line in f:
                try:
                    sid = worker.session(json.loads(line))
                except ValueError:
                    continue
                if sid:
                    return sid
    except OSError:
        pass
    try:
        with open(os.path.join(run, "session")) as f:
            sid = f.read().strip()
            if sid:
                return sid
    except OSError:
        pass
    try:
        with open(os.path.join(run, "meta")) as f:
            for line in f:
                if line.startswith("session_id="):
                    return line.strip().split("=", 1)[1].strip("'")
    except OSError:
        pass
    return ""


VALUE_LIMIT = 500  # most of one argument's value that is printed
ARGS_LIMIT = 1000  # most of one call's whole argument text that is printed
# Argument names never printed at all: each one holds a payload rather than context —
# the body of a file being written, the two halves of an edit, and a patch's text.
SKIP_ARGS = ("content", "oldString", "newString", "patchText")
# The argument printed first and bare: the first of these the call carries. It is the
# one that says what the call was, and the rest follow it as name=value. OpenCode names
# the file `path` or `filePath`.
MAIN_ARGS = ("command", "filePath", "path", "pattern")

def render_args(args):
    """One tool call's arguments as a single line of text.

    The main argument comes first and bare, because it is what the call was — the
    command run, the file touched, the pattern sought. A Read that names only its
    file reads the same as one naming a line range, and a Grep that names only its
    pattern reads the same as one naming the file it searched, so every remaining
    argument follows as name=value, sorted by name. Names in SKIP_ARGS never print:
    they hold payloads, not context. One call's whole text is cut at ARGS_LIMIT so
    no argument, however large, spends more than its share of the display.
    """
    main = next((name for name in MAIN_ARGS if name in args), None)
    pieces = []
    if main is not None:
        value = args[main]
        pieces.append(" ".join(str(value).split())[:VALUE_LIMIT])
    for name in sorted(args):
        if name == main or name in SKIP_ARGS:
            continue
        value = args[name]
        pieces.append(f"{name}=" + " ".join(str(value).split())[:VALUE_LIMIT])
    return " ".join(pieces)[:ARGS_LIMIT]


def ts_value(ts):
    """The moment an event happened, as a number this reader can subtract from another.

    A stream's moment arrives as epoch milliseconds, or as an ISO 8601 string that
    already holds UTC; either becomes epoch seconds. A missing or unreadable moment
    takes the moment this reader saw it, which for a live tail is the same second.
    Stamping from the event rather than from the clock is what lets a reader that
    joined late replay a run with the real time each call was made.
    """
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return ts / 1000
    if ts:
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return time.time()


class RunReader:
    """Reads one run's events.jsonl and returns the entries added since the last read.

    Each entry is a triple: the label that goes in the tool-name column — the tool's
    own name for a call, "thinking", "says" or "orchestrator" for the worker's blocks — the
    text that follows it, and the event's timestamp. A tool call is one entry with its
    arguments rendered. A thinking or speech block is one entry whose text is the whole
    block, its lines joined with newlines, so a caller that prints line by line splits
    it and one that wants the block whole has it. A reader keeps reading the same path
    and gets only what it has not seen; it is the caller that prints, formats, clips
    and trims.

    What one event means is its worker module's to say; this class owns the file
    position, the seen set, the clock and the retry count.

    Three attributes a caller reads to know how the worker is doing:
      when     the last time a step was seen, on the caller's own clock, which is what
               "the worker has done nothing" is measured from
      thinking_tokens  the reasoning tokens the stream has accumulated, summed from the
                       counts its worker's finished steps hand back, which carry the
                       count without producing an entry — the cost of a long thought
                       that no entry shows
      has_thought  whether the stream has carried a thought at all: a thinking entry,
                   or a thinking_tokens count above 0
    """

    def __init__(self):
        self.pos = 0        # where this reader stopped in the file last time
        self.seen = set()   # tool-call ids already reported
        self.worker = None  # the run's worker module, loaded on the first read
        self.retries = 0    # the api_retry line reads these two
        self.retry_next = 1
        self.thinking_tokens = 0
        self.has_thought = False
        self.when = time.time()

    def read(self, path):
        """Every entry the stream has added since the last read, oldest first.

        Only whole lines are consumed: a line whose newline has not been written yet
        stays in the file, and the next read takes it from its start, so a read made
        while a worker is writing loses nothing.
        """
        if self.worker is None:
            self.worker = worker_events(os.path.dirname(path))
        out = []
        with open(path, "rb") as f:
            f.seek(self.pos)
            data = f.read()
        end = data.rfind(b"\n")
        if end < 0:
            return out
        self.pos += end + 1
        for line in data[:end].split(b"\n"):
            try:
                d = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            for e in self.worker.entries(d, self.seen):
                entry = self.entry(e)
                if entry is not None:
                    out.append(entry)
        return out

    def entry(self, e):
        """One entry the worker module named, as the label, text and timestamp a reader
        prints; None when it carries no line and only feeds a counter."""
        kind = e.get("kind")
        ts = e.get("ts")
        if kind == "thinking_tokens":
            count = e.get("count") or 0
            self.thinking_tokens += count
            if count > 0:
                self.has_thought = True
            return None
        if kind == "tool":
            arg = render_args(e.get("args") or {})
            if "error" in e:
                arg = (arg + " — failed: "
                       + " ".join(str(e.get("error") or "").split()))[:ARGS_LIMIT]
            self.when = time.time()
            return (e.get("name", "?"), arg, ts)
        if kind in ("thinking", "says", "orchestrator"):
            if kind == "thinking":
                self.has_thought = True
            rows = [l for l in (" ".join(x.split())
                                for x in (e.get("text") or "").splitlines()) if l]
            return (kind, "\n".join(rows), ts) if rows else None
        if kind == "retry":
            self.retries += 1
            self.when = time.time()
            if self.retries >= self.retry_next:
                self.retry_next = self.retries * 2
                return ("api_retry", f"x{self.retries} waiting on the endpoint", ts)
        return None


class StreamError(Exception):
    """An event stream that cannot be read whole as structured tool entries."""


# Workers whose structured tool entries carry the path arguments a call used.
# Codex and codex-cli report reads inside shell commands, not as path arguments, so their
# streams cannot prove which files were read.
PATH_WORKERS = ("opencode", "claude", "copilot-cli", "antigravity-cli")


def structured_tools(path):
    """Every tool entry one run's events.jsonl records, with its structured arguments.

    Each item is a dict with name, args, failed and error keys. The worker module for the
    stream is asked for the entries, so the arguments are the worker's own rather than the
    shortened display text. An unreadable line, an unterminated final line or an empty
    stream raises StreamError.
    """
    worker = worker_events(os.path.dirname(path))
    with open(path, "rb") as f:
        data = f.read()
    if not data:
        raise StreamError("events.jsonl is empty")
    if not data.endswith(b"\n"):
        raise StreamError("events.jsonl has an unterminated line")
    seen = set()
    calls = []
    for number, raw in enumerate(data.split(b"\n")[:-1], 1):
        if not raw.strip():
            continue
        try:
            event = json.loads(raw.decode("utf-8", "replace"))
        except ValueError as exc:
            raise StreamError(f"events.jsonl line {number} is not JSON: {exc}")
        if not isinstance(event, dict):
            raise StreamError(f"events.jsonl line {number} is not a JSON object")
        try:
            entries = worker.entries(event, seen)
        except Exception as exc:
            raise StreamError(f"events module failed on line {number}: {exc}")
        if not isinstance(entries, list):
            raise StreamError(f"events module returned no list on line {number}")
        for entry in entries:
            if not isinstance(entry, dict):
                raise StreamError(f"events module returned a malformed entry on line {number}")
            if entry.get("kind") != "tool":
                continue
            args = entry.get("args")
            calls.append({"name": str(entry.get("name") or "?"),
                          "args": args if isinstance(args, dict) else {},
                          "failed": "error" in entry,
                          "error": str(entry.get("error") or "")})
    return calls
