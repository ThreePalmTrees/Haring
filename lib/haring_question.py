"""The interrogator's conversations: where they live and how a question meets its answer.

An interrogator reaches the one it questions only through the conversation forms of
bin/haring-ask (--to, --in, --wait, --end), whose code is cli() below. Each
conversation is a folder, <project>/.haring/questions/<name>/, holding:

    meta              target=, project=, asker=, limit=, and respondent_session= once a
                      finished run's session has been forked to answer, or respondent=replay
                      for a copilot-cli run answered from its recorded events
    transcript.jsonl  one line per question: n, question, asked, answer, answered
    transcript.md     the same, for reading
    pending           the question the manager has not answered yet, as JSON {n, question}
    shown             the n of the last pending question the pulse printed
    answer            the manager's answer to the pending question, as JSON {n, answer}
    ended             why the interrogator ended the conversation

A question to the manager is the only one that waits on a person: haring-ask writes
`pending` and waits for `answer`; haring-pulse prints the pending question as an ask line;
haring-say <conversation> "<answer>" writes `answer`. Everything is a file, as the file
boundary in workers/README.md requires.
"""
import glob, json, os, shutil, subprocess, sys, time
from haring_ignore import ignore_folder

PENDING, SHOWN, ANSWER, ENDED = "pending", "shown", "answer", "ended"


def questions_dir(project):
    return os.path.join(project, ".haring", "questions")


def project_of(path):
    """The project a working directory belongs to: its git top level, else itself."""
    top = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True).stdout.strip()
    return top or os.path.abspath(path)


def is_conversation(path):
    return os.path.isdir(path) and os.path.isfile(os.path.join(path, "meta")) \
        and os.path.isfile(os.path.join(path, "transcript.jsonl"))


def resolve(name, cwd=None):
    """A conversation folder from a path or a bare name under the project, or None."""
    name = name.rstrip("/")
    if is_conversation(name):
        return os.path.abspath(name)
    if "/" in name:
        return None
    found = os.path.join(questions_dir(project_of(cwd or os.getcwd())), name)
    return found if is_conversation(found) else None


def read_meta(conversation):
    with open(os.path.join(conversation, "meta")) as f:
        return dict(l.rstrip("\n").split("=", 1) for l in f if "=" in l)


def write_json(path, value):
    """Write a small JSON file whole, so a reader never sees half of it."""
    tmp = f"{path}.tmp{os.getpid()}"
    with open(tmp, "w") as f:
        json.dump(value, f)
    os.replace(tmp, path)


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def pending(conversation):
    """The question waiting for the manager, as {n, question}, or None."""
    return read_json(os.path.join(conversation, PENDING))


def post_answer(conversation, text):
    """Answer the pending question. Returns its number, or None when none is waiting."""
    waiting = pending(conversation)
    if not waiting:
        return None
    write_json(os.path.join(conversation, ANSWER),
               {"n": waiting["n"], "answer": text,
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
    return waiting["n"]


def unshown(project):
    """Each pending manager question the pulse has not printed yet, oldest first, as
    (conversation folder, n, question). Marks nothing: the caller calls mark_shown."""
    root = questions_dir(project)
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return []
    out = []
    for name in names:
        conv = os.path.join(root, name)
        waiting = pending(conv)
        if not waiting:
            continue
        shown = read_json(os.path.join(conv, SHOWN))
        if shown == waiting["n"]:
            continue
        out.append((conv, waiting["n"], waiting["question"]))
    return out


def mark_shown(conversation, n):
    write_json(os.path.join(conversation, SHOWN), n)


# ------------------------------------------------------------------ haring-ask's conversation forms
USAGE = ('usage: haring-ask --to <run-folder|manager> "<question>" [--max N] [--timeout S]\n'
         '       haring-ask --in <conversation> "<question>" [--timeout S]\n'
         '       haring-ask --wait <conversation> [--timeout S]\n'
         '       haring-ask --end <conversation> "<why>"')
FORKABLE = ("opencode", "codex-cli")
REPLAYABLE = ("copilot-cli",)   # no session of its own: answered from its recorded events
DEFAULT_LIMIT = 15
QUESTION_LIMIT = 600      # characters: a question longer than this is a speech
TURN_LIMIT = 600          # seconds one respondent turn may take
HARING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESPONDENT_BRIEF = os.path.join(HARING, "kinds", "interrogator", "respondent.md")

# The replay a copilot-cli respondent gets: its own session lives inside the manager's
# Copilot session, so a fresh one is told what the record holds and what it cannot answer.
REPLAY_NOTE = (
    "Your session could not be reopened. This is the record of what you did: the task "
    "you were given, every message you wrote, every tool call with its arguments, and "
    "what each tool returned. Answer as the worker who did this work. When the record "
    "does not show why you did something, say it is not in the record."
)
# The first prompt is one argument, and Linux caps one argument at 128 KiB.
REPLAY_LIMIT = 100_000        # bytes of record one first prompt may hold
REPLAY_RESULT_LIMIT = 4_000   # characters of one tool result before its middle is cut


def die(message, code):
    print(f"haring-ask: {message}", file=sys.stderr)
    if code == 2:
        print(USAGE, file=sys.stderr)
    sys.exit(code)


def stamp():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def parse(argv):
    args = {"mode": "start", "conversation": None, "target": None, "text": None,
            "max": DEFAULT_LIMIT, "timeout": 300}
    rest, i = [], 0
    while i < len(argv):
        a = argv[i]
        if a == "--to":
            if i + 1 >= len(argv):
                die("--to needs a run folder or manager", 2)
            args["target"] = argv[i + 1]
            i += 2
        elif a in ("--in", "--wait", "--end"):
            if i + 1 >= len(argv):
                die(f"{a} needs a conversation", 2)
            args["mode"], args["conversation"] = a[2:], argv[i + 1]
            i += 2
        elif a in ("--max", "--timeout"):
            try:
                args[a[2:]] = int(argv[i + 1])
            except (IndexError, ValueError):
                die(f"{a} needs a whole number", 2)
            if args[a[2:]] < 1:
                die(f"{a} must be at least 1", 2)
            i += 2
        elif a.startswith("--"):
            die(f"unknown option: {a}", 2)
        else:
            rest.append(a)
            i += 1
    if args["mode"] == "start":
        if not args["target"] or len(rest) != 1:
            die("--to and one question are both needed", 2)
        args["text"] = rest[0]
    elif args["target"]:
        die("--to starts a conversation; a later question goes --in it", 2)
    elif args["mode"] in ("in", "end"):
        if len(rest) != 1:
            die(f"--{args['mode']} takes the conversation and one text", 2)
        args["text"] = rest[0]
    elif rest:
        die("--wait takes the conversation and nothing else", 2)
    if args["text"] is not None:
        args["text"] = " ".join(args["text"].split())
        if not args["text"]:
            die("an empty text says nothing", 2)
        if args["mode"] != "end" and len(args["text"]) > QUESTION_LIMIT:
            die(f"a question is limited to {QUESTION_LIMIT} characters; ask one short "
                f"question", 2)
    return args


def read_run_meta(run):
    with open(os.path.join(run, "meta")) as f:
        return {k: v.strip("'") for k, v in
                (l.rstrip("\n").split("=", 1) for l in f if "=" in l)}


def find_run(name):
    """A run folder from a path or a bare name under the current project."""
    run = name.rstrip("/")
    if os.path.isfile(os.path.join(run, "meta")):
        return os.path.abspath(run)
    if "/" not in run:
        found = os.path.join(project_of(os.getcwd()), ".haring", "runs", run)
        if os.path.isfile(os.path.join(found, "meta")):
            return found
    die(f"not a haring run folder, and not `manager`: {name}", 1)


def run_report(run):
    """A run's report.json as a dict, or None when it has not reported."""
    try:
        with open(os.path.join(run, "report.json")) as f:
            report = json.load(f)
    except (OSError, ValueError):
        return None
    return report if isinstance(report, dict) else None


def questionable(run, meta):
    """Whether a finished worker run can be questioned, and why not when it cannot.

    A run made by haring-agent is questioned through a fork of its session, so its report
    must name one. A copilot-cli run is questioned from a replay of its events.jsonl: a
    Copilot subagent has no session of its own to fork, since it lives inside the
    manager's Copilot session.
    """
    worker = (meta or {}).get("worker") or "opencode"
    if worker not in FORKABLE and worker not in REPLAYABLE:
        return False, (f"the target is a {worker} subagent, and only a run made by "
                       f"haring-agent ({', '.join(FORKABLE)}) or a copilot-cli run can be "
                       f"questioned")
    report = run_report(run)
    if report is None:
        return False, "the target run has not reported yet"
    if worker in REPLAYABLE:
        if not os.path.isfile(os.path.join(run, "events.jsonl")):
            return False, "the target run has no events.jsonl to replay"
        return True, ""
    if not report.get("session_id"):
        return False, "the target run's report names no session to fork"
    return True, ""


# ------------------------------------------------------------------ starting one
def start(args):
    nested = os.environ.get("HARING_NESTED") or ""
    if args["target"] == "manager":
        project = project_of(os.path.dirname(os.path.dirname(os.path.dirname(nested)))
                                if nested else os.getcwd())
        meta = {"target": "manager"}
        tag = "manager"
    else:
        run = find_run(args["target"])
        rmeta = read_run_meta(run)
        worker = rmeta.get("worker", "opencode")
        ok, why = questionable(run, rmeta)
        if not ok:
            die(why, 1)
        project = os.path.dirname(os.path.dirname(os.path.dirname(run)))
        meta = {"target": run, "target_worker": worker,
                "target_model": rmeta.get("model", ""),
                "workdir": rmeta.get("workdir") or project}
        if worker in REPLAYABLE:
            meta["respondent"] = "replay"
        else:
            meta["target_session"] = run_report(run)["session_id"]
        tag = os.path.basename(run).split("-", 4)[-1] if os.path.basename(run).count("-") >= 4 \
            else os.path.basename(run)
    if nested:
        # One interrogator run questions one target, so two threads never mix. Known for a
        # run haring-agent started; a subagent carries no marker, and keeps it by its rules.
        for other in owned(project, nested):
            if read_meta(other).get("target") != meta["target"]:
                die(f"this interrogator run already questions {read_meta(other).get('target')} "
                    f"in {os.path.basename(other)}. One run questions one target; the manager "
                    f"starts another interrogator for a second.", 1)
    ignore_folder(project)
    name = time.strftime("%Y-%m-%d-%H%M%S") + f"-{tag}-{os.getpid()}"
    conv = os.path.join(questions_dir(project), name)
    os.makedirs(conv)
    meta.update({"project": project, "asker": nested or "subagent",
                 "limit": str(args["max"]), "started": stamp()})
    with open(os.path.join(conv, "meta"), "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in meta.items()))
    open(os.path.join(conv, "transcript.jsonl"), "w").close()
    with open(os.path.join(conv, "transcript.md"), "w") as f:
        who = "the manager" if meta["target"] == "manager" else f"the worker run {meta['target']}"
        f.write(f"# Interrogation {name}\n\nQuestioning {who}.\n\n")
        if meta.get("respondent") == "replay":
            f.write("The answers come from a replay of the run's recorded events, not "
                    "the worker's own session.\n\n")
    return conv


# ------------------------------------------------------------------ the transcript
def history(conv):
    with open(os.path.join(conv, "transcript.jsonl")) as f:
        return [json.loads(l) for l in f if l.strip()]


def record(conv, entry):
    with open(os.path.join(conv, "transcript.jsonl"), "a") as f:
        f.write(json.dumps(entry) + "\n")
    with open(os.path.join(conv, "transcript.md"), "a") as f:
        f.write(f"**Q{entry['n']}.** {entry['question']}\n\n**A{entry['n']}.** {entry['answer']}\n\n")


def set_meta(conv, key, value):
    meta = read_meta(conv)
    meta[key] = value
    with open(os.path.join(conv, "meta"), "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in meta.items()))


# ------------------------------------------------------------------ the respondents
def run_turn(cmd, cwd, stdin_text, raw, env=None, keep=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, input=stdin_text,
                           stdin=None if stdin_text is not None else subprocess.DEVNULL,
                           env=env, timeout=TURN_LIMIT)
    except subprocess.TimeoutExpired:
        die(f"the respondent took longer than {TURN_LIMIT}s to answer", 1)
    except OSError as e:
        die(f"could not start the respondent: {e}", 1)
    kept = p.stdout
    if keep is not None:
        kept = "".join(line + "\n" for line in p.stdout.splitlines() if keep(line))
    with open(raw, "a") as f:
        f.write(kept)
    if p.stderr.strip():
        with open(raw + ".stderr", "a") as f:
            f.write(p.stderr)
    return p


def ask_opencode(conv, meta, text):
    session = meta.get("respondent_session")
    cmd = ["opencode", "run", "--format", "json", "--agent", "haring-respondent"]
    if meta.get("target_model"):
        cmd += ["-m", meta["target_model"]]
    cmd += ["-s", session] if session else ["-s", meta["target_session"], "--fork"]
    p = run_turn(cmd + [text], meta["workdir"], None, os.path.join(conv, "respondent.jsonl"))
    texts, error, new_session = [], None, None
    for line in p.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        new_session = new_session or e.get("sessionID")
        part = e.get("part") or {}
        if e.get("type") == "text" and part.get("text"):
            texts.append(part["text"])
        elif e.get("type") == "error":
            error = json.dumps(e.get("error") or e)[:500]
    if not session and new_session:
        set_meta(conv, "respondent_session", new_session)
    if not texts:
        die(f"the respondent gave no answer: {error or p.stderr.strip()[:500] or p.returncode}", 1)
    return "\n".join(texts).strip()


def ask_codex(conv, meta, text):
    session = meta.get("respondent_session")
    cmd = ["codex", "exec", "resume" if session else "fork", "--json", "--disable", "apps"]
    if meta.get("target_model"):
        cmd += ["-m", meta["target_model"]]
    cmd += ["-c", 'sandbox_mode="read-only"', session or meta["target_session"], "-"]
    p = run_turn(cmd, meta["workdir"], text, os.path.join(conv, "respondent.jsonl"))
    texts, error, new_session = [], None, None
    for line in p.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "thread.started":
            new_session = e.get("thread_id")
        item = e.get("item") or {}
        if e.get("type") == "item.completed" and item.get("type") == "agent_message":
            texts.append(item.get("text") or "")
        elif e.get("type") in ("turn.failed", "error"):
            error = json.dumps(e)[:500]
    if not session and new_session:
        set_meta(conv, "respondent_session", new_session)
    if not texts:
        die(f"the respondent gave no answer: {error or p.stderr.strip()[:500] or p.returncode}", 1)
    return texts[-1].strip()


def content_text(content):
    """The text of a message or a tool result: a string as it stands, or the text blocks
    of a list joined, or a dict's text field."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text") or "" for block in content
                         if isinstance(block, dict) and block.get("text"))
    if isinstance(content, dict):
        return content.get("text") or json.dumps(content, ensure_ascii=False)
    return ""


def arguments_text(arguments):
    """A tool call's arguments as text, as they stand or as JSON."""
    if arguments is None or arguments == "":
        return ""
    if isinstance(arguments, str):
        return arguments
    try:
        return json.dumps(arguments, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(arguments)


def cut_middle(text, limit):
    """text cut to about limit characters, its middle replaced by a marker saying how many
    characters went."""
    if len(text) <= limit:
        return text
    head = limit // 2
    tail = limit - head
    cut = len(text) - head - tail
    marker = f"\n[... {cut} characters cut from this tool result ...]\n"
    return text[:head] + marker + (text[-tail:] if tail else "")


def replay_events(run):
    """A run's events.jsonl as event dicts, in order; a bad line is skipped."""
    events = []
    try:
        with open(os.path.join(run, "events.jsonl"), errors="replace") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    events.append(event)
    except OSError:
        pass
    return events


def replay_record(events, result_limit):
    """The run's record as plain text: the task, each message, each tool call with its
    arguments and each tool result, with long results cut to result_limit."""
    parts, planned, task_shown = [], [], False

    for event in events:
        kind = event.get("type")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if kind == "user.message":
            text = content_text(data.get("content")).strip()
            if text:
                parts.append(("THE TASK:" if not task_shown else "USER:") + "\n" + text)
                task_shown = True
        elif kind == "assistant.message":
            planned.clear()
            for request in data.get("toolRequests") or []:
                if not isinstance(request, dict):
                    continue
                name = request.get("name") or "?"
                args = arguments_text(request.get("arguments"))
                planned.append((name, args))
                parts.append(f"TOOL CALL {name}:\n{args or '(no arguments)'}")
            text = content_text(data.get("content")).strip()
            if text:
                parts.append("THE WORKER SAID:\n" + text)
        elif kind == "tool.execution_start":
            name = data.get("toolName") or "?"
            args = arguments_text(data.get("arguments"))
            if (name, args) in planned:
                planned.remove((name, args))   # shown with the message that asked for it
            else:
                parts.append(f"TOOL CALL {name}:\n{args or '(no arguments)'}")
        elif kind == "tool.execution_complete":
            result = data.get("result") if isinstance(data.get("result"), dict) else {}
            text = content_text(result.get("content"))
            label = "TOOL RESULT (failed):" if data.get("success") is False else "TOOL RESULT:"
            parts.append(label + "\n" + (cut_middle(text, result_limit) if text else "(no text)"))
    return "\n\n".join(parts)


def replay_text(run):
    """The run's record trimmed to fit one prompt. Tool results are cut to
    REPLAY_RESULT_LIMIT; when the whole is still over REPLAY_LIMIT, each result is cut
    smaller until it fits."""
    events = replay_events(run)
    limit = REPLAY_RESULT_LIMIT
    record = replay_record(events, limit)
    while len(record.encode()) > REPLAY_LIMIT and limit > 100:
        limit //= 2
        record = replay_record(events, limit)
    return record


def replay_prompt(run, question):
    """The first question a copilot-cli respondent gets: the brief, the replay note, the
    run's record, then the question."""
    return "\n\n".join([open(RESPONDENT_BRIEF).read().strip(), REPLAY_NOTE,
                        "RECORD OF THE RUN:\n\n" + replay_text(run),
                        f"QUESTION 1: {question}"])


def remove_copilot_session(session):
    """Delete one Copilot session folder under the Copilot state folder. True when that
    exact folder existed; nothing else there is touched."""
    import haring_homes
    if not session or os.path.basename(session) != session:
        return False
    path = os.path.join(haring_homes.copilot(), "session-state", session)
    if not os.path.isdir(path):
        return False
    shutil.rmtree(path)
    return True


def copilot_command(text, model, session):
    """The command for one Copilot respondent turn: no tools, JSON output, and the model
    and session only when they are named."""
    cmd = ["copilot", "-p", text, "--available-tools=none", "--disable-builtin-mcps",
           "--no-custom-instructions", "--output-format", "json"]
    if model:
        cmd += ["--model", model]
    if session:
        cmd += ["--resume", session]
    return cmd


def copilot_answer(p):
    """One Copilot turn's JSON lines: its answers, its error and its session id."""
    texts, error, session = [], None, None
    for line in p.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        data = e.get("data") if isinstance(e.get("data"), dict) else {}
        if e.get("type") == "session.start":
            session = session or data.get("sessionId")
        elif e.get("type") == "assistant.message":
            content = content_text(data.get("content")).strip()
            if content:
                texts.append(content)
        elif e.get("type") == "session.error":
            message = data.get("message")
            error = message if isinstance(message, str) else json.dumps(message or data)
            error = error[:500]
    return texts, error, session


def ask_copilot(conv, meta, text):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    # A Copilot session started from inside the manager's would carry its marker.
    env = dict(os.environ)
    env.pop("COPILOT_AGENT_SESSION_ID", None)

    def keep(line):
        # user.message echoes the whole prompt, replay included: it is never kept.
        try:
            return json.loads(line).get("type") != "user.message"
        except (ValueError, AttributeError):
            return True

    raw = os.path.join(conv, "respondent.jsonl")
    p = run_turn(copilot_command(text, model, session), meta["workdir"], None, raw,
                 env=env, keep=keep)
    texts, error, new_session = copilot_answer(p)
    if not texts and model and error and "is not available" in error:
        # The run's model names one Copilot will not run. The refused turn made an empty
        # session, so it goes with the model, and the turn runs again without either.
        if new_session and new_session != session:
            remove_copilot_session(new_session)
        set_meta(conv, "target_model", "")
        p = run_turn(copilot_command(text, "", session), meta["workdir"], None, raw,
                     env=env, keep=keep)
        texts, error, new_session = copilot_answer(p)
    if texts and not session and new_session:
        set_meta(conv, "respondent_session", new_session)
    if not texts:
        # A turn that answered nothing leaves no session for a later turn to resume.
        if new_session and new_session != session:
            remove_copilot_session(new_session)
        die(f"the respondent gave no answer: {error or p.stderr.strip()[:500] or p.returncode}", 1)
    return texts[-1].strip()


def ask_manager(conv, n, question, timeout, fresh=True):
    """Post the question for the manager and wait for the answer. None when it is late."""
    answer_path = os.path.join(conv, ANSWER)
    if fresh:
        if os.path.exists(answer_path):
            os.remove(answer_path)
        write_json(os.path.join(conv, PENDING),
                      {"n": n, "question": question, "at": stamp()})
    deadline = time.time() + timeout
    while time.time() < deadline:
        got = read_json(answer_path)
        if got and got.get("n") == n:
            os.remove(answer_path)
            os.remove(os.path.join(conv, PENDING))
            return got["answer"]
        time.sleep(1)
    return None


# ------------------------------------------------------------------ one question
def footer(conv, meta, n):
    limit = int(meta.get("limit", DEFAULT_LIMIT))
    left = limit - n
    lines = []
    if n % 4 == 0 and left > 0:
        lines.append("Step back before the next question: which large area of the work "
                     "have you not asked about yet? Unless this thread is clearly the most "
                     "valuable one, go there next.")
    if left > 0:
        lines.append(f"[conversation {os.path.basename(conv)}: question {n} of at most "
                     f"{limit}. Next: haring-ask --in {os.path.basename(conv)} "
                     f"\"<question>\", or --end it.]")
    else:
        lines.append(f"[conversation {os.path.basename(conv)}: that was the last of "
                     f"{limit} questions. End it with haring-ask --end "
                     f"{os.path.basename(conv)} \"<why>\", then write your report.]")
    return "\n".join(lines)


def ask(conv, question, timeout):
    meta = read_meta(conv)
    if os.path.exists(os.path.join(conv, ENDED)):
        die(f"conversation {os.path.basename(conv)} has ended", 1)
    if pending(conv):
        die(f"question {pending(conv)['n']} is still waiting for the manager; "
            f"run haring-ask --wait {os.path.basename(conv)}", 1)
    done = history(conv)
    n = len(done) + 1
    if n > int(meta.get("limit", DEFAULT_LIMIT)):
        die(f"conversation {os.path.basename(conv)} has reached its limit of "
            f"{meta.get('limit')} questions; write your report", 1)
    asked = stamp()
    if meta["target"] == "manager":
        answer = ask_manager(conv, n, question, timeout)
        if answer is None:
            return late(conv, n)
    else:
        if done:
            text = f"QUESTION {n}: {question}"
        elif meta["target_worker"] in REPLAYABLE:
            text = replay_prompt(meta["target"], question)
        else:
            text = open(RESPONDENT_BRIEF).read().strip() + f"\n\nQUESTION 1: {question}"
        if meta["target_worker"] in REPLAYABLE:
            respond = ask_copilot
        elif meta["target_worker"] == "opencode":
            respond = ask_opencode
        else:
            respond = ask_codex
        answer = respond(conv, meta, text)
    finish(conv, meta, {"n": n, "question": question, "asked": asked,
                        "answer": answer, "answered": stamp()})


def late(conv, n):
    print(f"No answer yet to question {n}: the manager has not replied. Run "
          f"haring-ask --wait {os.path.basename(conv)} to keep waiting.")
    sys.exit(3)


def finish(conv, meta, entry):
    record(conv, entry)
    print(entry["answer"])
    print()
    print(footer(conv, meta, entry["n"]))
    sys.exit(0)


def wait(conv, timeout):
    waiting = pending(conv)
    if not waiting:
        die(f"no question is waiting in {os.path.basename(conv)}", 1)
    answer = ask_manager(conv, waiting["n"], waiting["question"], timeout, fresh=False)
    if answer is None:
        return late(conv, waiting["n"])
    finish(conv, read_meta(conv), {"n": waiting["n"], "question": waiting["question"],
                                      "asked": waiting.get("at"), "answer": answer,
                                      "answered": stamp()})


def remove_fork(conv, meta):
    """Delete the session a finished worker answered in, so a conversation leaves nothing
    behind in the harness. For a copilot-cli run that is the fresh replay session under
    the Copilot state folder, and nothing else there. The answers are kept in the
    transcript; the worker's own session was never touched. A session that cannot be
    removed is named in meta."""
    session = meta.get("respondent_session")
    if not session:
        return
    removed = False
    if meta.get("target_worker") == "opencode":
        p = subprocess.run(["opencode", "session", "delete", session], capture_output=True,
                           stdin=subprocess.DEVNULL, cwd=meta.get("workdir") or None)
        removed = p.returncode == 0
    elif meta.get("target_worker") in REPLAYABLE:
        removed = remove_copilot_session(session)
    else:
        import haring_homes
        for path in glob.glob(os.path.join(haring_homes.codex(), "sessions", "**",
                                           f"*{session}*.jsonl"), recursive=True):
            os.remove(path)
            removed = True
    set_meta(conv, "respondent_removed", "yes" if removed else "no")


def owned(project, run):
    """The conversations a run haring-agent started has asked, by the asker in their meta."""
    found, run = [], os.path.realpath(run)
    for conv in sorted(glob.glob(os.path.join(questions_dir(project), "*"))):
        asker = read_meta(conv).get("asker", "")
        if asker.startswith("/") and os.path.realpath(asker) == run:
            found.append(conv)
    return found



def end(conv, why):
    meta = read_meta(conv)
    n = len(history(conv))
    if n < int(meta.get("limit", DEFAULT_LIMIT)) and meta.get("end_checked") != "yes":
        # One look back before an early end: a narrow interrogation reads as finished to
        # the one running it. Asked once, so a real end is never argued with.
        set_meta(conv, "end_checked", "yes")
        print("Before you end: look at the whole work and the request once more. Is there a "
              "large area you have asked nothing about: whether this was the right thing to "
              "do, whether it matches what was asked, whether it fits the system it lives "
              "in, what was left out? If so, ask about it. If not, run the same --end again.")
        sys.exit(0)
    with open(os.path.join(conv, ENDED), "w") as f:
        f.write(json.dumps({"at": stamp(), "after": n, "why": why}) + "\n")
    remove_fork(conv, meta)
    with open(os.path.join(conv, "transcript.md"), "a") as f:
        f.write(f"_Ended after {n} question{'s' if n != 1 else ''}: {why}_\n")
    print(f"conversation {os.path.basename(conv)} ended after {n} questions. Its transcript "
          f"is {os.path.join(conv, 'transcript.md')}. Write your report.")
    sys.exit(0)


def cli(argv):
    """haring-ask's conversation forms: --to, --in, --wait and --end."""
    args = parse(argv)
    if args["mode"] == "start":
        conv = start(args)
        print(f"[conversation {os.path.basename(conv)} started]", file=sys.stderr)
        ask(conv, args["text"], args["timeout"])
    conv = resolve(args["conversation"])
    if not conv:
        die(f"no conversation named {args['conversation']}", 1)
    if args["mode"] == "in":
        ask(conv, args["text"], args["timeout"])
    elif args["mode"] == "wait":
        wait(conv, args["timeout"])
    else:
        end(conv, args["text"])


