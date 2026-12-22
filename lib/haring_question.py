"""The challenger's conversations: where they live and how a question meets its answer.

A challenger reaches the one it questions only through the conversation forms of
bin/haring-ask (--to, --in, --wait, --end), whose code is cli() below. Each
conversation is a folder, <project>/.haring/questions/<name>/, holding:

    meta              target=, project=, asker=, limit=, and respondent_session= once a
                      finished run's session has been forked to answer, or respondent=replay
                      for a replayable run answered from its recorded events
    transcript.jsonl  one line per question: n, question, asked, answer, answered
    transcript.md     the same, for reading
    pending           the question the orchestrator has not answered yet, as JSON {n, question}
    shown             the n of the last pending question the pulse printed
    answer            the orchestrator's answer to the pending question, as JSON {n, answer}
    ended             why the challenger ended the conversation

A question to the orchestrator is the only one that waits on a person: haring-ask writes
`pending` and waits for `answer`; haring-pulse prints the pending question as an ask line;
haring-say <conversation> "<answer>" writes `answer`. Everything is a file, as the file
boundary in workers/README.md requires.
"""
import glob, json, os, subprocess, sys, tempfile, time
from haring_ignore import ignore_folder
import haring_identity
import haring_respondent
import haring_runs

PENDING, SHOWN, ANSWER, ENDED = "pending", "shown", "answer", "ended"
REPLAY_LINE = ("The answers come from a replay of the run's recorded events, not "
               "the worker's own session.")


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
    """The question waiting for the orchestrator, as {n, question}, or None."""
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
    """Each pending orchestrator question the pulse has not printed yet, oldest first, as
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
USAGE = ('usage: haring-ask --to <run-folder|orchestrator> "<question>" [--max N] [--timeout S]\n'
         '       haring-ask --in <conversation> "<question>" [--timeout S]\n'
         '       haring-ask --wait <conversation> [--timeout S]\n'
         '       haring-ask --end <conversation> "<why>"')
DEFAULT_LIMIT = 15
QUESTION_LIMIT = 600      # characters: a question longer than this is a speech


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
                die("--to needs a run folder or orchestrator", 2)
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


def canonical_path(path):
    """A canonical absolute path for run and conversation comparisons."""
    return os.path.realpath(os.path.abspath(path))


def read_meta_optional(run):
    try:
        return read_run_meta(run)
    except (OSError, ValueError, TypeError):
        return {}


def supervisor_target_reason(run, meta=None):
    """Why a run is a supervisor or continuation of one that may not be challenged, or None."""
    if not run or not os.path.isdir(run):
        return None
    current = canonical_path(run)
    project = haring_runs.project_of_run(current)
    seen = set()
    first = True
    while current and current not in seen:
        seen.add(current)
        fields = meta if first and meta is not None else read_meta_optional(current)
        first = False
        if (fields.get("kind") or "worker") == "supervisor":
            if canonical_path(run) == current:
                return "the target is a supervisor run and is never challenged"
            return "the target is a continuation of a supervisor run and is never challenged"
        previous = haring_identity.resolve_run_ref(fields.get("resumed_from"), project)
        if not previous:
            break
        current = canonical_path(previous)
    return None


def supervised_binding(run):
    """The queue challenge binding recorded on a supervised challenger run, or None."""
    if not run:
        return None
    meta = read_meta_optional(run)
    if not meta.get("challenge_launch") or not meta.get("challenge_target"):
        return None
    return {
        "run": canonical_path(run),
        "launch_id": meta.get("challenge_launch"),
        "queue": meta.get("challenge_queue", ""),
        "item": meta.get("challenge_item", ""),
        "attempt": meta.get("challenge_attempt", ""),
        "target": canonical_path(meta["challenge_target"]),
    }


def check_conversation_access(conv, nested, binding):
    """Refuse foreign conversations, target mismatches and supervisor target conversations."""
    meta = read_meta(conv)
    target = meta.get("target", "")
    if target and target != "orchestrator":
        reason = supervisor_target_reason(target)
        if reason:
            die(f"refused conversation {os.path.basename(conv)}: {reason}", 1)
    if binding:
        asker = meta.get("asker", "")
        if not asker or asker == "subagent" or canonical_path(asker) != canonical_path(nested):
            die(f"foreign conversation {os.path.basename(conv)}: asker is "
                f"{asker or 'unknown'}, not this supervised challenger {nested}", 1)
        if not target or canonical_path(target) != binding["target"]:
            die(f"foreign conversation {os.path.basename(conv)}: target is "
                f"{target or 'unknown'}, not the bound worker run {binding['target']}", 1)
        for key, expected in (
                ("challenge_launch", binding["launch_id"]),
                ("challenge_queue", binding["queue"]),
                ("challenge_item", binding["item"]),
                ("challenge_attempt", binding["attempt"])):
            value = meta.get(key)
            if value and str(value) != str(expected):
                die(f"foreign conversation {os.path.basename(conv)}: {key} is {value}, "
                    f"not the bound {expected}", 1)
    elif nested:
        asker = meta.get("asker", "")
        if not asker or not os.path.isabs(asker) or canonical_path(asker) != canonical_path(nested):
            die(f"foreign conversation {os.path.basename(conv)}: asker is "
                f"{asker or 'unknown'}, not this challenger {nested}", 1)


def find_run(name):
    """A run folder from a path or a bare name under the current project."""
    try:
        return haring_runs.resolve_run(name)
    except haring_runs.RunError as exc:
        if "ambiguous" in str(exc):
            die(str(exc), 1)
        die(f"not a haring run folder, and not `orchestrator`: {name}", 1)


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

    A run made by haring-agent (opencode, codex-cli, antigravity-cli) is questioned through
    a fork of its session, so its report must name one. A replayable run (claude, codex,
    copilot-cli) is questioned from a replay of its events.jsonl, so it needs no session of
    its own.
    """
    supervisor_reason = supervisor_target_reason(run, meta)
    if supervisor_reason:
        return False, supervisor_reason
    worker = (meta or {}).get("worker") or "opencode"
    if worker not in haring_respondent.FORKABLE and worker not in haring_respondent.REPLAYABLE:
        return False, (f"the target is a {worker} subagent, and only a run made by "
                       f"haring-agent ({', '.join(haring_respondent.FORKABLE)}) or a "
                       f"replayable run ({', '.join(haring_respondent.REPLAYABLE)}) can be "
                       f"questioned")
    report = run_report(run)
    if report is None:
        return False, "the target run has not reported yet"
    if worker in haring_respondent.REPLAYABLE:
        if not os.path.isfile(os.path.join(run, "events.jsonl")):
            return False, "the target run has no events.jsonl to replay"
        return True, ""
    if not report.get("session_id"):
        return False, "the target run's report names no session to fork"
    return True, ""


# ------------------------------------------------------------------ starting one
def start(args):
    nested = os.environ.get("HARING_NESTED") or ""
    binding = supervised_binding(nested) if nested else None
    if args["target"] == "orchestrator":
        if binding:
            die(f"this supervised challenger is bound to worker run {binding['target']} "
                f"and may not question the orchestrator", 1)
        project = haring_runs.project_of_run(nested) if nested else project_of(os.getcwd())
        meta = {"target": "orchestrator"}
        tag = "orchestrator"
    else:
        run = find_run(args["target"])
        if binding and canonical_path(run) != binding["target"]:
            die(f"this supervised challenger is bound to worker run {binding['target']} "
                f"({binding['queue']} {binding['item']} attempt {binding['attempt']}); "
                f"refused target {run}", 1)
        rmeta = read_run_meta(run)
        if binding:
            for key, expected in (("queue", binding["queue"]),
                                  ("queue_item", binding["item"]),
                                  ("queue_attempt", binding["attempt"])):
                if rmeta.get(key) is not None and str(rmeta.get(key)) != str(expected):
                    die(f"assigned worker run {run} meta {key}={rmeta.get(key)!r} does not "
                        f"match the bound {expected!r}", 1)
        reason = supervisor_target_reason(run, rmeta)
        if reason:
            die(reason, 1)
        worker = rmeta.get("worker", "opencode")
        ok, why = questionable(run, rmeta)
        if not ok:
            die(why, 1)
        project = haring_runs.project_of_run(run)
        meta = {"target": run, "target_worker": worker,
                "target_model": rmeta.get("model", ""),
                "target_effort": rmeta.get("effort", ""),
                "workdir": rmeta.get("workdir") or project}
        if binding:
            meta.update({"challenge_launch": binding["launch_id"],
                         "challenge_queue": binding["queue"],
                         "challenge_item": binding["item"],
                         "challenge_attempt": binding["attempt"],
                         "challenge_target": binding["target"]})
        if worker in haring_respondent.REPLAYABLE:
            meta["respondent"] = "replay"
            if rmeta.get("launch") == "headless" or rmeta.get("headless") == "1":
                meta["target_headless"] = "1"
        else:
            meta["target_session"] = run_report(run)["session_id"]
        tag = os.path.basename(run).split("-", 4)[-1] if os.path.basename(run).count("-") >= 4 \
            else os.path.basename(run)
    if nested:
        # One challenger run questions one target, so two threads never mix. Known for a
        # run haring-agent started; a subagent carries no marker, and keeps it by its rules.
        for other in owned(project, nested):
            other_meta = read_meta(other)
            if other_meta.get("target") != meta["target"]:
                die(f"this challenger run already questions {other_meta.get('target')} "
                    f"in {os.path.basename(other)}. One run questions one target; the orchestrator "
                    f"starts another challenger for a second.", 1)
            if binding and other_meta.get("challenge_launch") not in (None, binding["launch_id"]):
                die(f"this supervised challenger already has a conversation for launch "
                    f"{other_meta.get('challenge_launch')} in {os.path.basename(other)}", 1)
    ignore_folder(project)
    name = time.strftime("%Y-%m-%d-%H%M%S") + f"-{tag}-{os.getpid()}"
    conv = os.path.join(questions_dir(project), name)
    os.makedirs(conv)
    if meta.get("target_worker") in ("claude", "codex"):
        meta["respondent_dir"] = os.path.realpath(
            tempfile.mkdtemp(prefix="haring-respondent-"))
    meta.update({"project": project, "asker": nested or "subagent",
                 "limit": str(args["max"]), "started": stamp()})
    with open(os.path.join(conv, "meta"), "w") as f:
        f.write("".join(f"{k}={v}\n" for k, v in meta.items()))
    open(os.path.join(conv, "transcript.jsonl"), "w").close()
    with open(os.path.join(conv, "transcript.md"), "w") as f:
        who = "the orchestrator" if meta["target"] == "orchestrator" else f"the worker run {meta['target']}"
        f.write(f"# Challenge {name}\n\nQuestioning {who}.\n\n")
        if meta.get("respondent") == "replay":
            f.write(REPLAY_LINE + "\n\n")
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


def ask_orchestrator(conv, n, question, timeout, fresh=True):
    """Post the question for the orchestrator and wait for the answer. None when it is late."""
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
    name = os.path.basename(conv)
    if left > 0:
        lines.append(f"[conversation {name}: question {n} of at most "
                     f"{limit}. Next: haring-ask --in {name} "
                     f"\"<question>\", or --end it.]")
    else:
        lines.append(f"[conversation {name}: that was the last of "
                     f"{limit} questions. End it with haring-ask --end "
                     f"{name} \"<why>\", then send {{\"conversation\": \"{name}\"}}.]")
    return "\n".join(lines)


def ask(conv, question, timeout):
    meta = read_meta(conv)
    if meta.get("target") and meta.get("target") != "orchestrator":
        reason = supervisor_target_reason(meta["target"])
        if reason:
            die(f"refused conversation {os.path.basename(conv)}: {reason}", 1)
    if os.path.exists(os.path.join(conv, ENDED)):
        die(f"conversation {os.path.basename(conv)} has ended", 1)
    if pending(conv):
        die(f"question {pending(conv)['n']} is still waiting for the orchestrator; "
            f"run haring-ask --wait {os.path.basename(conv)}", 1)
    done = history(conv)
    n = len(done) + 1
    if n > int(meta.get("limit", DEFAULT_LIMIT)):
        die(f"conversation {os.path.basename(conv)} has reached its limit of "
            f"{meta.get('limit')} questions; end it with haring-ask --end "
            f"{os.path.basename(conv)} \"<why>\" then send only "
            f"{{\"conversation\": \"{os.path.basename(conv)}\"}}", 1)
    asked = stamp()
    if meta["target"] == "orchestrator":
        answer = ask_orchestrator(conv, n, question, timeout)
        if answer is None:
            return late(conv, n)
    else:
        worker = meta["target_worker"]
        if done:
            text = f"QUESTION {n}: {question}"
        elif worker in haring_respondent.REPLAYABLE:
            text = haring_respondent.replay_prompt(meta["target"], question, worker)
        else:
            text = (open(haring_respondent.RESPONDENT_BRIEF).read().strip()
                    + f"\n\nQUESTION 1: {question}")
        respond = haring_respondent.respondent_for(worker)
        result = respond(meta, text, os.path.join(conv, "respondent.jsonl"))
        if result.model != meta.get("target_model"):
            set_meta(conv, "target_model", result.model)
        if not meta.get("respondent_session") and result.session:
            set_meta(conv, "respondent_session", result.session)
        if result.answer is None:
            die(result.error, 1)
        answer = result.answer
    finish(conv, meta, {"n": n, "question": question, "asked": asked,
                        "answer": answer, "answered": stamp()})


def late(conv, n):
    print(f"No answer yet to question {n}: the orchestrator has not replied. Run "
          f"haring-ask --wait {os.path.basename(conv)} to keep waiting.")
    sys.exit(3)


def finish(conv, meta, entry):
    record(conv, entry)
    print(entry["answer"])
    if entry["n"] == 1 and meta.get("respondent") == "replay":
        print()
        print(REPLAY_LINE)
    print()
    print(footer(conv, meta, entry["n"]))
    sys.exit(0)


def wait(conv, timeout):
    waiting = pending(conv)
    if not waiting:
        die(f"no question is waiting in {os.path.basename(conv)}", 1)
    answer = ask_orchestrator(conv, waiting["n"], waiting["question"], timeout, fresh=False)
    if answer is None:
        return late(conv, waiting["n"])
    finish(conv, read_meta(conv), {"n": waiting["n"], "question": waiting["question"],
                                      "asked": waiting.get("at"), "answer": answer,
                                      "answered": stamp()})


def remove_fork(conv, meta):
    """Remove the session a finished worker answered in, and name in meta whether it was
    removed. The answers are kept in the transcript; the worker's own session was never
    touched."""
    if not meta.get("respondent_session") and not meta.get("respondent_dir"):
        return
    removed = haring_respondent.remove_session(meta)
    set_meta(conv, "respondent_removed", "yes" if removed else "no")


def owned(project, run):
    """The conversations a run haring-agent started has asked, by the asker in their meta."""
    found, run = [], os.path.realpath(run)
    for conv in sorted(glob.glob(os.path.join(questions_dir(project), "*"))):
        asker = read_meta(conv).get("asker", "")
        if asker.startswith("/") and os.path.realpath(asker) == run:
            found.append(conv)
    return found


def conversation_problems(run, name):
    """Why a challenger's final conversation cannot be accepted, as sentences telling it what to do next."""
    run = os.path.abspath(run)
    project = haring_runs.project_of_run(run)
    if not project:
        return [f"the run folder {run} is not under a project; ask and end a conversation "
                f"with haring-ask, then send {{\"conversation\": \"<name>\"}} with the name "
                f"haring-ask printed"]
    root = questions_dir(project)
    if not isinstance(name, str) or not name or name in (".", "..") \
            or "/" in name or (os.altsep and os.altsep in name) \
            or name != os.path.basename(name):
        return [f"conversation name {name!r} is not a bare folder name under {root}; "
                f"run haring-ask --end <name> \"<why>\" for the conversation, then send "
                f"{{\"conversation\": \"<name>\"}} with the bare name haring-ask printed"]
    conv = os.path.join(root, name)
    if not is_conversation(conv):
        return [f"no conversation named {name} exists under {root}; start one with "
                f"haring-ask --to <target> \"<question>\", end it with haring-ask --end "
                f"<printed name> \"<why>\", and send the name haring-ask printed"]
    problems = []
    meta = read_meta(conv)
    asker = meta.get("asker", "").strip()
    belongs = bool(asker) and os.path.isabs(asker) \
        and os.path.realpath(asker) == os.path.realpath(run)
    if not belongs and asker == "subagent" \
            and (read_meta_optional(run).get("agent_id") or "").strip():
        belongs = True
    if not belongs:
        problems.append(
            f"conversation {name} belongs to asker {asker or 'unknown'}, not this run; "
            f"start and end a conversation for this run with haring-ask --to <target> "
            f"\"<question>\" and haring-ask --end <printed name> \"<why>\", then send "
            f"{{\"conversation\": \"<printed name>\"}}")
    waiting = pending(conv)
    if waiting:
        problems.append(
            f"question {waiting['n']} is still waiting in conversation {name}; run "
            f"haring-ask --wait {name} for its answer, then haring-ask --end {name} "
            f"\"<why>\" and send {{\"conversation\": \"{name}\"}} again")
    if not os.path.exists(os.path.join(conv, ENDED)):
        problems.append(
            f"conversation {name} has not ended; run haring-ask --end {name} \"<why>\" "
            f"and send {{\"conversation\": \"{name}\"}} again")
    if not history(conv):
        problems.append(
            f"conversation {name} has no answered question; start one with haring-ask --to "
            f"<target> \"<question>\", end it with haring-ask --end <printed name> \"<why>\", "
            f"and send the name haring-ask printed")
    return problems


def end(conv, why):
    meta = read_meta(conv)
    name = os.path.basename(conv)
    transcript = os.path.join(conv, "transcript.md")
    if os.path.exists(os.path.join(conv, ENDED)):
        print(f"conversation {name} has ended. Its transcript is {transcript}.")
        sys.exit(0)
    waiting = pending(conv)
    if waiting:
        die(f"question {waiting['n']} is still waiting for the orchestrator; "
            f"run haring-ask --wait {name}", 1)
    n = len(history(conv))
    if n < int(meta.get("limit", DEFAULT_LIMIT)) and meta.get("end_checked") != "yes":
        # One look back before an early end: a narrow challenge reads as finished to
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
    with open(transcript, "a") as f:
        f.write(f"_Ended after {n} question{'s' if n != 1 else ''}: {why}_\n")
    print(f"conversation {name} ended after {n} questions. Its transcript is {transcript}. "
          f"Send only {{\"conversation\": \"{name}\"}}.")
    sys.exit(0)


def cli(argv):
    """haring-ask's conversation forms: --to, --in, --wait and --end."""
    args = parse(argv)
    nested = os.environ.get("HARING_NESTED") or ""
    binding = supervised_binding(nested) if nested else None
    if args["mode"] == "start":
        conv = start(args)
        check_conversation_access(conv, nested, binding)
        print(f"[conversation {os.path.basename(conv)} started]", file=sys.stderr)
        ask(conv, args["text"], args["timeout"])
    conv = resolve(args["conversation"])
    if not conv:
        die(f"no conversation named {args['conversation']}", 1)
    check_conversation_access(conv, nested, binding)
    if args["mode"] == "in":
        ask(conv, args["text"], args["timeout"])
    elif args["mode"] == "wait":
        wait(conv, args["timeout"])
    else:
        end(conv, args["text"])


