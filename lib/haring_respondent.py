"""How a finished worker answers an interrogator: one respondent turn and its session.

An interrogator questions a finished run through a fork of its session (opencode, codex-cli
and antigravity-cli) or a replay of its recorded events (copilot-cli, claude and codex).
This module builds the prompt that starts the turn, runs the harness command, parses the
answer, and removes the session a conversation leaves in its harness. It never writes a
conversation's meta or transcript and never exits: each answer function returns an Answer
carrying the answer text or None, the error to show when there is no answer, the session
to save, and the model the conversation should hold from now on.
"""
import glob, importlib.util, json, os, re, shutil, subprocess, tempfile, uuid
from collections import namedtuple

Answer = namedtuple("Answer", "answer error session model")

FORKABLE = ("opencode", "codex-cli", "antigravity-cli")
REPLAYABLE = ("claude", "codex", "copilot-cli")   # no session of their own: answered from recorded events
TURN_LIMIT = 600          # seconds one respondent turn may take
HARING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RESPONDENT_BRIEF = os.path.join(HARING, "kinds", "interrogator", "respondent.md")

# The replay a copilot-cli or claude respondent gets: its own session cannot be reopened,
# so a fresh one is told what the record holds and what it cannot answer.
REPLAY_NOTE = (
    "Your session could not be reopened. This is the record of what you did: the task "
    "you were given, every message you wrote, every tool call with its arguments, and "
    "what each tool returned. Answer as the worker who did this work. When the record "
    "does not show why you did something, say it is not in the record."
)
CODEX_REPLAY_NOTE = (
    "Your session could not be reopened. This is the record of what you did: Codex keeps "
    "the original task encrypted, so the original task is not in the record; the report's "
    "reading of the task is shown below. Every message you wrote, every command with its "
    "output, every file change, and every collab or subagent line is there. Answer as the "
    "worker who did this work. When the record does not show why you did something, say "
    "it is not in the record."
)
# The first prompt is one argument, and Linux caps one argument at 128 KiB.
REPLAY_LIMIT = 100_000        # bytes of record one first prompt may hold
REPLAY_RESULT_LIMIT = 4_000   # characters of one tool result before its middle is cut
SESSION_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*\Z")
UUID_NAME = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                       r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\Z")
CODEX_EVENTS = None
ANTIGRAVITY_COMMON = None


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


def codex_answer(p):
    """One Codex JSON-lines turn: its answers, its error and its session id."""
    texts, error, session = [], None, None
    for line in p.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "thread.started":
            session = e.get("thread_id")
        item = e.get("item") or {}
        if e.get("type") == "item.completed" and item.get("type") == "agent_message":
            texts.append(item.get("text") or "")
        elif e.get("type") in ("turn.failed", "error"):
            error = json.dumps(e)[:500]
    return texts, error, session


def archive_codex_session(action, session):
    """Archive or unarchive a Codex thread. False when Codex did not, as for a thread
    that is already in that state."""
    try:
        return subprocess.run(["codex", action, session], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def ask_codex(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    cmd = ["codex", "exec", "resume" if session else "fork", "--json", "--disable", "apps"]
    if model:
        cmd += ["-m", model]
    cmd += ["-c", 'sandbox_mode="read-only"', session or meta["target_session"], "-"]
    # start archives a run's thread when its turn ends, and Codex forks no archived thread.
    opened = not session and archive_codex_session("unarchive", meta["target_session"])
    try:
        p, failure = run_turn(cmd, meta["workdir"], text, raw_path)
    finally:
        if opened:
            archive_codex_session("archive", meta["target_session"])
    if failure:
        return Answer(None, failure, None, model)
    texts, error, new_session = codex_answer(p)
    save = new_session if not session and new_session else None
    if not texts:
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      save, model)
    return Answer(texts[-1].strip(), None, save, model)


def antigravity_common():
    """workers/antigravity-cli/common.py, loaded once for its data folder definition."""
    global ANTIGRAVITY_COMMON
    if ANTIGRAVITY_COMMON is None:
        path = os.path.join(HARING, "workers", "antigravity-cli", "common.py")
        spec = importlib.util.spec_from_file_location("haring_antigravity_common", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        ANTIGRAVITY_COMMON = module
    return ANTIGRAVITY_COMMON


def antigravity_answer(p):
    """One antigravity-cli start stream: its text answers, its error and its session id."""
    texts, error, session = [], None, None
    for line in p.stdout.splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not isinstance(e, dict):
            continue
        if e.get("type") == "session":
            session = session or e.get("session")
        elif e.get("type") == "text" and isinstance(e.get("text"), str) and e.get("text"):
            texts.append(e["text"])
        elif e.get("type") == "error":
            error = str(e.get("message") or json.dumps(e))[:500]
    return texts, error, session


def ask_antigravity(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    effort = meta.get("target_effort")
    if not model:
        return Answer(None, "the target run names no model for the respondent", None, model)
    start = os.path.join(HARING, "workers", "antigravity-cli", "start")
    cmd = [start, "--kind", "respondent", "--model", model]
    if effort:
        cmd += ["--effort", effort]
    if session:
        cmd += ["--resume", session]
    else:
        cmd += ["--resume", meta["target_session"], "--fork"]
    fd, message_path = tempfile.mkstemp(prefix="haring-respondent-", suffix=".txt")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        p, failure = run_turn(cmd + [message_path], meta["workdir"], None, raw_path)
    finally:
        try:
            os.unlink(message_path)
        except OSError:
            pass
    if failure:
        return Answer(None, failure, None, model)
    texts, error, new_session = antigravity_answer(p)
    save = new_session if not session and new_session else None
    if not texts:
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      save, model)
    return Answer("\n".join(texts).strip(), None, save, model)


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


def strip_reminders(text):
    """text with every <system-reminder> span removed, including spans inside tool results."""
    return re.sub(r"<system-reminder>.*?(?:</system-reminder>|$)", "", text, flags=re.S)


def claude_replay_record(events, result_limit):
    """A Claude subagent transcript as plain text: the task, each message, each tool call
    with its arguments and each tool result, with long results cut to result_limit.
    Thinking, meta lines, request blobs and system-reminder spans are left out."""
    parts, task_shown = [], False
    for event in events:
        if not isinstance(event, dict) or event.get("isMeta"):
            continue
        kind = event.get("type")
        if kind not in ("user", "assistant"):
            continue
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        content = message.get("content")
        if kind == "user":
            blocks = content if isinstance(content, list) else (
                [{"type": "text", "text": content}] if isinstance(content, str) else [])
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    text = strip_reminders(block.get("text") or "").strip()
                    if text:
                        parts.append(("THE TASK:" if not task_shown else "USER:") + "\n" + text)
                        task_shown = True
                elif btype == "tool_result":
                    text = strip_reminders(content_text(block.get("content")))
                    label = ("TOOL RESULT (failed):" if block.get("is_error") is True
                             else "TOOL RESULT:")
                    parts.append(label + "\n" + (cut_middle(text, result_limit) if text
                                                 else "(no text)"))
        else:
            blocks = content if isinstance(content, list) else (
                [{"type": "text", "text": content}] if isinstance(content, str) else [])
            for block in blocks:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "thinking":
                    continue
                if btype == "text":
                    text = strip_reminders(block.get("text") or "").strip()
                    if text:
                        parts.append("THE WORKER SAID:\n" + text)
                elif btype == "tool_use":
                    name = block.get("name") or "?"
                    args = strip_reminders(arguments_text(block.get("input")))
                    parts.append(f"TOOL CALL {name}:\n{args or '(no arguments)'}")
    return "\n\n".join(parts)


def codex_events_module():
    """workers/codex/events.py, loaded once so a replay follows its own_thread rule."""
    global CODEX_EVENTS
    if CODEX_EVENTS is None:
        path = os.path.join(HARING, "workers", "codex", "events.py")
        spec = importlib.util.spec_from_file_location("haring_codex_events", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        CODEX_EVENTS = module
    return CODEX_EVENTS


def replay_task_reading(run):
    """The run report's task_as_i_read_it, or empty text when the report names none."""
    try:
        with open(os.path.join(run, "report.json")) as f:
            report = json.load(f)
    except (OSError, ValueError):
        return ""
    value = report.get("task_as_i_read_it") if isinstance(report, dict) else None
    return value.strip() if isinstance(value, str) else ""


def codex_replay_record(events, result_limit, reading):
    """A Codex subagent rollout as plain text: only the child's own completed items, never
    a replayed parent line, with agent messages, commands and trimmed output, file-change
    paths and collab/subagent lines, and no Reasoning. The report's task_as_i_read_it
    stands in for the encrypted task."""
    codex = codex_events_module()
    parts = ["THE WORKER'S OWN READING OF THE TASK:\n"
             + (reading or "(no task_as_i_read_it in the report)")]
    for event in events:
        if not isinstance(event, dict) or event.get("type") != "event_msg":
            continue
        p = event.get("payload") if isinstance(event.get("payload"), dict) else {}
        if p.get("type") != "item_completed" or not codex.own_thread(p):
            continue
        item = p.get("item") if isinstance(p.get("item"), dict) else {}
        itype = item.get("type")
        if itype == "Reasoning":
            continue
        if itype == "AgentMessage":
            content = item.get("content")
            text = "\n".join(block.get("text") or ""
                             for block in (content if isinstance(content, list) else [])
                             if isinstance(block, dict) and block.get("type") == "Text").strip()
            if text:
                parts.append("THE WORKER SAID:\n" + text)
        elif itype == "CommandExecution":
            args = codex.command_text(item)
            parts.append("TOOL CALL Bash:\n" + (args or "(no arguments)"))
            output = item.get("aggregated_output")
            output = output if isinstance(output, str) else ""
            failed = item.get("status") == "failed" or item.get("exit_code") not in (None, 0)
            label = "TOOL RESULT (failed):" if failed else "TOOL RESULT:"
            parts.append(label + "\n" + (cut_middle(output, result_limit) if output
                                         else "(no text)"))
        elif itype == "FileChange":
            changes = item.get("changes") if isinstance(item.get("changes"), dict) else {}
            for path, change in changes.items():
                args = {"path": path}
                if isinstance(change, dict) and change.get("type"):
                    args["change"] = change["type"]
                parts.append("TOOL CALL Edit:\n" + arguments_text(args))
        elif itype == "CollabAgentToolCall":
            args = {"tool": item.get("tool") or "?"}
            receivers = item.get("receiver_thread_ids")
            if isinstance(receivers, list) and receivers:
                args["receiver"] = ", ".join(str(r) for r in receivers)
            parts.append("TOOL CALL Collab:\n" + arguments_text(args))
        elif itype == "SubAgentActivity":
            agent = item.get("agent_path") or "?"
            if item.get("kind") == "interacted":
                name, args = "Message", {"to": agent, "text": "encrypted by Codex"}
            else:
                name = "Subagent"
                args = {"kind": item.get("kind") or "?", "agent": agent}
            parts.append(f"TOOL CALL {name}:\n" + arguments_text(args))
    return "\n\n".join(parts)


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


def replay_text(run, worker="copilot-cli"):
    """The run's record for its worker, trimmed to fit one prompt. Tool results are cut
    to REPLAY_RESULT_LIMIT; when the whole is still over REPLAY_LIMIT, each result is cut
    smaller until it fits."""
    events = replay_events(run)

    def build(limit):
        if worker == "claude":
            return claude_replay_record(events, limit)
        if worker == "codex":
            return codex_replay_record(events, limit, replay_task_reading(run))
        return replay_record(events, limit)

    limit = REPLAY_RESULT_LIMIT
    record = build(limit)
    while len(record.encode()) > REPLAY_LIMIT and limit > 100:
        limit //= 2
        record = build(limit)
    return record


def replay_prompt(run, question, worker="copilot-cli"):
    """The first question a replay respondent gets: the brief, the replay note for its
    driver, the run's record, then the question."""
    note = CODEX_REPLAY_NOTE if worker == "codex" else REPLAY_NOTE
    return "\n\n".join([open(RESPONDENT_BRIEF).read().strip(), note,
                        "RECORD OF THE RUN:\n\n" + replay_text(run, worker),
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
        elif e.get("type") == "result":
            session = session or e.get("sessionId") or data.get("sessionId")
            message = e.get("error") or data.get("error")
            exit_code = e.get("exitCode", data.get("exitCode"))
            if message:
                error = message if isinstance(message, str) else json.dumps(message)
                error = error[:500]
            elif isinstance(exit_code, int) and not isinstance(exit_code, bool) and exit_code != 0:
                error = f"copilot exited with code {exit_code}"
    return texts, error, session


def ask_copilot(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    # A Copilot session started from inside the orchestrator's would carry its marker.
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
    if (not texts and model and not target_is_headless(meta)
            and error and "is not available" in error):
        # The run's model names one Copilot will not run. The refused turn made an empty
        # session, so it goes with the model, and the turn runs again without either.
        # A headless run keeps its pinned model and never retries on another.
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


def model_refused(error):
    """Whether a respondent error names a refused model, so the turn is retried without it."""
    text = (error or "").lower()
    return "model" in text or "is not available" in text


def claude_projects():
    """The Claude Code projects root, as workers/claude/adopt.py reads it."""
    return os.path.expanduser(os.environ.get("HARING_CLAUDE_PROJECTS")
                              or "~/.claude/projects")


def remove_claude_session(session, folder):
    """Delete exactly one Claude session file <projects root>/<entry>/<session>.jsonl for
    a bare UUID-like session id, where the entry names the respondent folder's cwd. True
    when that exact file existed; nothing else under the projects root is touched."""
    if not session or not folder or not SESSION_NAME.fullmatch(session):
        return False
    import haring_homes
    entry = haring_homes.claude_project_entry(folder)
    path = os.path.join(claude_projects(), entry, session + ".jsonl")
    if not os.path.isfile(path):
        return False
    os.remove(path)
    # The entry only this respondent's folder made, and the empty memory folder Claude
    # makes in it; a folder that holds anything stays.
    entry_path = os.path.dirname(path)
    for empty in (os.path.join(entry_path, "memory"), entry_path):
        try:
            os.rmdir(empty)
        except OSError:
            pass
    return True


def remove_respondent_dir(meta):
    """Delete the fresh folder a Claude or Codex replay respondent ran in, if present."""
    folder = meta.get("respondent_dir")
    if not folder or not os.path.isdir(folder):
        return False
    shutil.rmtree(folder)
    return True


def remove_antigravity_session(session, worker_session):
    """Delete one Antigravity fork's files in Haring's data folder: its conversation
    database with its -wal and -shm files, brain folder, annotations file and tool-record
    files, under <data>/antigravity-cli/ for the conversation files. Only a plain UUID
    that differs from the worker's own session is accepted; any other id or a file already
    absent leaves everything alone. True when something went."""
    if not session or not worker_session:
        return False
    if os.path.basename(session) != session or not UUID_NAME.fullmatch(session):
        return False
    try:
        uuid.UUID(session)
    except ValueError:
        return False
    if session.lower() == str(worker_session).lower():
        return False
    common = antigravity_common()
    data = common.data_dir()
    root = os.path.join(data, "antigravity-cli")
    removed = False

    def remove_file(path):
        nonlocal removed
        if os.path.islink(path) or os.path.isfile(path):
            try:
                os.remove(path)
                removed = True
            except OSError:
                pass

    for suffix in (".db", ".db-wal", ".db-shm"):
        remove_file(os.path.join(root, "conversations", session + suffix))
    brain = os.path.join(root, "brain", session)
    if os.path.islink(brain) or os.path.isfile(brain):
        remove_file(brain)
    elif os.path.isdir(brain):
        try:
            shutil.rmtree(brain)
            removed = True
        except OSError:
            pass
    remove_file(os.path.join(root, "annotations", session + ".pbtxt"))
    remove_file(common.record_path(session))
    remove_file(common.marker_path(session))
    return removed


def remove_codex_session(session):
    """Delete every Codex rollout whose name holds this session id. True when one went."""
    if not session:
        return False
    import haring_homes
    removed = False
    for path in glob.glob(os.path.join(haring_homes.codex(), "sessions", "**",
                                       f"*{session}*.jsonl"), recursive=True):
        os.remove(path)
        removed = True
    return removed


def claude_command(model, session):
    """The command for one Claude replay respondent turn: no tools, no settings or MCP,
    JSON output, and the model and session only when they are named."""
    cmd = ["claude", "-p", "--tools", "", "--strict-mcp-config",
           "--setting-sources", "", "--output-format", "json"]
    if model:
        cmd += ["--model", model]
    if session:
        cmd += ["--resume", session]
    return cmd


def claude_answer(p):
    """One Claude turn's JSON object: its answer, its error and its session id."""
    texts, error, session = [], None, None
    data = None
    try:
        parsed = json.loads(p.stdout.strip())
        data = parsed if isinstance(parsed, dict) else None
    except ValueError:
        for line in reversed(p.stdout.splitlines()):
            try:
                parsed = json.loads(line)
            except ValueError:
                continue
            if isinstance(parsed, dict):
                data = parsed
                break
    if data is None:
        return texts, error, session
    if isinstance(data.get("session_id"), str):
        session = data["session_id"] or None
    result = data.get("result")
    if data.get("is_error"):
        message = result if isinstance(result, str) and result.strip() else json.dumps(data)
        error = message[:500]
    elif isinstance(result, str) and result.strip():
        texts.append(result.strip())
    return texts, error, session


def target_is_headless(meta):
    """Whether the run being replayed was started headless rather than adopted."""
    if str(meta.get("target_headless") or "") == "1":
        return True
    target = meta.get("target")
    if not target:
        return False
    try:
        with open(os.path.join(target, "meta")) as f:
            fields = dict(line.rstrip("\n").split("=", 1)
                          for line in f if "=" in line)
    except OSError:
        return False
    return fields.get("launch") == "headless"


def ask_claude(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    folder = meta.get("respondent_dir") or meta.get("workdir")
    p, failure = run_turn(claude_command(model, session), folder, text, raw_path)
    if failure:
        return Answer(None, failure, None, model)
    texts, error, new_session = claude_answer(p)
    if (not texts and model and not target_is_headless(meta)
            and model_refused(error or p.stderr.strip()[:500])):
        # The run's model names one Claude will not run. The refused turn made an empty
        # session, so it goes with the model, and the turn runs again without either.
        # A headless run keeps its pinned model and never retries on another.
        if new_session and new_session != session:
            remove_claude_session(new_session, folder)
        model = ""
        p, failure = run_turn(claude_command("", session), folder, text, raw_path)
        if failure:
            return Answer(None, failure, None, model)
        texts, error, new_session = claude_answer(p)
    if not texts:
        if new_session and new_session != session:
            remove_claude_session(new_session, folder)
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      None, model)
    save = new_session if not session and new_session else None
    return Answer(texts[-1].strip(), None, save, model)


def codex_replay_command(model, session):
    """The command for one Codex replay respondent turn: a fresh exec in the read-only
    sandbox, or resume of that session for a later question."""
    cmd = ["codex", "exec"]
    if session:
        cmd.append("resume")
    cmd += ["--json", "--disable", "apps", "--skip-git-repo-check"]
    if model:
        cmd += ["-m", model]
    cmd += ["-c", 'sandbox_mode="read-only"']
    if session:
        cmd += [session]
    cmd += ["-"]
    return cmd


def ask_codex_replay(meta, text, raw_path):
    session = meta.get("respondent_session")
    model = meta.get("target_model")
    folder = meta.get("respondent_dir") or meta.get("workdir")
    p, failure = run_turn(codex_replay_command(model, session), folder, text, raw_path)
    if failure:
        return Answer(None, failure, None, model)
    texts, error, new_session = codex_answer(p)
    if not texts and model and model_refused(error or p.stderr.strip()[:500]):
        if new_session and new_session != session:
            remove_codex_session(new_session)
        model = ""
        p, failure = run_turn(codex_replay_command("", session), folder, text, raw_path)
        if failure:
            return Answer(None, failure, None, model)
        texts, error, new_session = codex_answer(p)
    if not texts:
        if new_session and new_session != session:
            remove_codex_session(new_session)
        return Answer(None,
                      f"the respondent gave no answer: "
                      f"{error or p.stderr.strip()[:500] or p.returncode}",
                      None, model)
    save = new_session if not session and new_session else None
    return Answer(texts[-1].strip(), None, save, model)


def remove_session(meta):
    """Delete the session a finished worker answered in, so a conversation leaves nothing
    behind in the harness, chosen by the target's driver. OpenCode deletes its fork;
    antigravity-cli deletes only its fork's files in the data folder; a copilot-cli replay
    deletes its fresh session folder under the Copilot state folder; claude deletes exactly
    its one session file under the projects root and the respondent folder; codex deletes
    its fresh rollout by session id and the respondent folder. The answers stay in the
    transcript; the worker's own session is never touched. True when something was removed."""
    worker = meta.get("target_worker")
    session = meta.get("respondent_session")
    if worker == "opencode":
        if not session:
            return False
        p = subprocess.run(["opencode", "session", "delete", session], capture_output=True,
                           stdin=subprocess.DEVNULL, cwd=meta.get("workdir") or None)
        return p.returncode == 0
    if worker == "antigravity-cli":
        return remove_antigravity_session(session, meta.get("target_session"))
    if worker == "copilot-cli":
        return remove_copilot_session(session)
    if worker == "claude":
        removed = remove_claude_session(session, meta.get("respondent_dir"))
        if remove_respondent_dir(meta):
            removed = True
        return removed
    if worker == "codex":
        removed = remove_codex_session(session)
        if remove_respondent_dir(meta):
            removed = True
        return removed
    if worker == "codex-cli":
        return remove_codex_session(session)
    return False


RESPONDENTS = {
    "opencode": ask_opencode,
    "codex-cli": ask_codex,
    "antigravity-cli": ask_antigravity,
    "copilot-cli": ask_copilot,
    "claude": ask_claude,
    "codex": ask_codex_replay,
}


def respondent_for(worker):
    """The answer function for a run of this worker driver."""
    return RESPONDENTS.get(worker, ask_codex)
