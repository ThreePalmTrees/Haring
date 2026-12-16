"""How a finished worker answers a challenger: one respondent turn and its session.

A challenger questions a finished run through a fork of its session (opencode and
codex-cli) or a replay of its recorded events (copilot-cli). This module builds the prompt
that starts the turn, runs the harness command, parses the answer, and removes the session
a conversation leaves in its harness. It never writes a conversation's meta or transcript
and never exits: each answer function returns an Answer carrying the answer text or None,
the error to show when there is no answer, the session to save, and the model the
conversation should hold from now on.
"""
import glob, json, os, shutil, subprocess
from collections import namedtuple

Answer = namedtuple("Answer", "answer error session model")

FORKABLE = ("opencode", "codex-cli")
REPLAYABLE = ("copilot-cli",)   # no session of its own: answered from its recorded events
TURN_LIMIT = 600          # seconds one respondent turn may take
HARING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESPONDENT_BRIEF = os.path.join(HARING, "kinds", "challenger", "respondent.md")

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


def run_turn(cmd, cwd, stdin_text, raw, env=None, keep=None):
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, input=stdin_text,
                           stdin=None if stdin_text is not None else subprocess.DEVNULL,
                           env=env, timeout=TURN_LIMIT)
    except subprocess.TimeoutExpired:
        return None, f"the respondent took longer than {TURN_LIMIT}s to answer"
    except OSError as e:
        return None, f"could not start the respondent: {e}"
    kept = p.stdout
    if keep is not None:
        kept = "".join(line + "\n" for line in p.stdout.splitlines() if keep(line))
    with open(raw, "a") as f:
        f.write(kept)
    if p.stderr.strip():
        with open(raw + ".stderr", "a") as f:
            f.write(p.stderr)
    return p, None


def ask_opencode(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    cmd = ["opencode", "run", "--format", "json", "--agent", "haring-respondent"]
    if model:
        cmd += ["-m", model]
    cmd += ["-s", session] if session else ["-s", meta["target_session"], "--fork"]
    p, failure = run_turn(cmd + [text], meta["workdir"], None, raw_path)
    if failure:
        return Answer(None, failure, None, model)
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
    save = new_session if not session and new_session else None
    if not texts:
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      save, model)
    return Answer("\n".join(texts).strip(), None, save, model)


def ask_codex(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    cmd = ["codex", "exec", "resume" if session else "fork", "--json", "--disable", "apps"]
    if model:
        cmd += ["-m", model]
    cmd += ["-c", 'sandbox_mode="read-only"', session or meta["target_session"], "-"]
    p, failure = run_turn(cmd, meta["workdir"], text, raw_path)
    if failure:
        return Answer(None, failure, None, model)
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
    save = new_session if not session and new_session else None
    if not texts:
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      save, model)
    return Answer(texts[-1].strip(), None, save, model)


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


def ask_copilot(meta, text, raw_path):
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

    p, failure = run_turn(copilot_command(text, model, session), meta["workdir"], None,
                          raw_path, env=env, keep=keep)
    if failure:
        return Answer(None, failure, None, model)
    texts, error, new_session = copilot_answer(p)
    if not texts and model and error and "is not available" in error:
        # The run's model names one Copilot will not run. The refused turn made an empty
        # session, so it goes with the model, and the turn runs again without either.
        if new_session and new_session != session:
            remove_copilot_session(new_session)
        model = ""
        p, failure = run_turn(copilot_command(text, "", session), meta["workdir"], None,
                              raw_path, env=env, keep=keep)
        if failure:
            return Answer(None, failure, None, model)
        texts, error, new_session = copilot_answer(p)
    if not texts:
        # A turn that answered nothing leaves no session for a later turn to resume.
        if new_session and new_session != session:
            remove_copilot_session(new_session)
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      None, model)
    save = new_session if not session and new_session else None
    return Answer(texts[-1].strip(), None, save, model)


def remove_session(meta):
    """Delete the session a finished worker answered in, so a conversation leaves nothing
    behind in the harness. For a copilot-cli run that is the fresh replay session under
    the Copilot state folder, and nothing else there. True when one was removed."""
    session = meta.get("respondent_session")
    if not session:
        return False
    if meta.get("target_worker") == "opencode":
        p = subprocess.run(["opencode", "session", "delete", session], capture_output=True,
                           stdin=subprocess.DEVNULL, cwd=meta.get("workdir") or None)
        return p.returncode == 0
    if meta.get("target_worker") in REPLAYABLE:
        return remove_copilot_session(session)
    import haring_homes
    removed = False
    for path in glob.glob(os.path.join(haring_homes.codex(), "sessions", "**",
                                       f"*{session}*.jsonl"), recursive=True):
        os.remove(path)
        removed = True
    return removed
