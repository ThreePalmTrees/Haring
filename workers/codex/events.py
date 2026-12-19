"""The Codex CLI subagent worker's transcript, as the haring core reads it.

A subagent the orchestrator starts through Codex CLI writes one rollout file,
rollout-<local time>-<thread id>.jsonl: one JSON object per line, with a top-level
timestamp, type and payload. The core keeps what every worker shares — render_args, the
step clock, retry counting and the report checks — and asks the run's worker module
three questions: session(), entries() and summary(). A run with no pid in its meta asks
a fourth, alive(), which this module answers from the rollout itself: the file's age and
the last task_started that no task_complete or turn_aborted follows.

A forked subagent file starts with the child's session_meta, replays the parent's lines,
and then carries the child's own lines. A line belongs to the child when its
payload.thread_id is the child's id; the parent's replayed lines carry the parent's id.
"""
import json, os, time
from datetime import datetime

# Codex does not write a sidecar. A file that has not been written for this long belongs
# to a session that died mid-subagent, so the run reads as ended rather than live for
# ever; the same limit workers/claude/events.py uses.
STALE_AFTER = 15 * 60  # seconds


def payload(event):
    """The payload object of one line, or an empty dict."""
    value = event.get("payload") if isinstance(event, dict) else None
    return value if isinstance(value, dict) else {}


def epoch_ms(ts):
    """A rollout timestamp in epoch milliseconds, or None when it is not a moment."""
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return int(ts)
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000)
    except ValueError:
        return None


def own_thread(p):
    """Whether an item or usage record belongs to the child, not a replayed parent.

    A subagent's own thread id differs from the root session id written on the line; a
    replayed parent line carries the root id as both. A line with no root id is taken as
    the child's, which every own line of a subagent file is.
    """
    thread = p.get("thread_id")
    return isinstance(thread, str) and bool(thread) and thread != p.get("session_id")


def command_text(item):
    """A command's text: the parsed commands when there are any, else the argv."""
    parsed = item.get("parsed_cmd")
    if isinstance(parsed, list):
        cmds = [c.get("cmd") for c in parsed
                if isinstance(c, dict) and isinstance(c.get("cmd"), str)]
        if cmds:
            return "\n".join(cmds)
    command = item.get("command")
    if isinstance(command, list):
        return " ".join(str(part) for part in command)
    if isinstance(command, str):
        return command
    return "?"


def session(event):
    """The session id this event names, or None."""
    p = payload(event)
    if event.get("type") == "session_meta":
        return p.get("id") or None
    return p.get("thread_id") or None


def entries(event, seen):
    """What one line adds, as the core's entry dicts.

    Only an own item_completed line carries a step. The id is the item's own id, with the
    block's place in it for an AgentMessage and the path for a FileChange, because one
    item can carry several of those. Reasoning often has an empty summary_text, because
    Codex encrypts the thought itself; an empty summary adds no line. A SubAgentActivity
    item of kind "interacted" is the message a subagent sent the orchestrator, whose text
    Codex encrypts, so the step names its recipient rather than its words.
    """
    if event.get("type") != "event_msg":
        return []
    p = payload(event)
    if p.get("type") != "item_completed" or not own_thread(p):
        return []
    item = p.get("item") if isinstance(p.get("item"), dict) else {}
    item_id = item.get("id")
    if not item_id:
        return []
    ts = event.get("timestamp") if isinstance(event.get("timestamp"), str) else None
    itype = item.get("type")
    if itype == "AgentMessage":
        content = item.get("content")
        out = []
        for i, block in enumerate(content if isinstance(content, list) else []):
            if not isinstance(block, dict) or block.get("type") != "Text":
                continue
            key = f"{item_id}:{i}"
            if key in seen:
                continue
            seen.add(key)
            out.append({"kind": "says", "text": block.get("text") or "", "ts": ts})
        return out
    if itype == "FileChange":
        changes = item.get("changes")
        out = []
        for i, (path, change) in enumerate(changes.items() if isinstance(changes, dict)
                                           else []):
            key = f"{item_id}:{i}"
            if key in seen:
                continue
            seen.add(key)
            args = {"path": path}
            if isinstance(change, dict) and change.get("type"):
                args["change"] = change["type"]
            out.append({"kind": "tool", "name": "Edit", "args": args, "ts": ts})
        return out
    if item_id in seen:
        return []
    seen.add(item_id)
    if itype == "Reasoning":
        summary = item.get("summary_text")
        texts = [text for text in (summary if isinstance(summary, list) else [summary])
                 if isinstance(text, str) and text]
        if not texts:
            return []
        return [{"kind": "thinking", "text": "\n".join(texts), "ts": ts}]
    if itype == "CommandExecution":
        e = {"kind": "tool", "name": "Bash",
             "args": {"command": command_text(item)}, "ts": ts}
        status, code = item.get("status"), item.get("exit_code")
        if status == "failed" or code not in (None, 0):
            e["error"] = (str(item.get("aggregated_output") or "").strip()
                          or f"exit code {code}")
        return [e]
    if itype == "CollabAgentToolCall":
        args = {"tool": item.get("tool") or "?"}
        receivers = item.get("receiver_thread_ids")
        if isinstance(receivers, list) and receivers:
            args["receiver"] = ", ".join(str(r) for r in receivers)
        return [{"kind": "tool", "name": "Collab", "args": args, "ts": ts}]
    if itype == "SubAgentActivity":
        agent = item.get("agent_path") or "?"
        if item.get("kind") == "interacted":
            return [{"kind": "tool", "name": "Message",
                     "args": {"to": agent, "text": "encrypted by Codex"}, "ts": ts}]
        return [{"kind": "tool", "name": "Subagent",
                 "args": {"kind": item.get("kind") or "?", "agent": agent}, "ts": ts}]
    return [{"kind": "tool", "name": itype or "?", "args": {}, "ts": ts}]


def summary(events):
    """What the rollout says about the run: its session, final message, reason, steps
    and numbers.

    A forked file's first session_meta is the child's, so its timestamp is the run's
    start even though the parent's replayed lines that follow are older. Usage records
    and item_completed lines are counted only when they name the child's thread. Steps
    are the child's model requests, the count the other readers call turns.
    """
    child = started = None
    for d in events:
        p = payload(d)
        if d.get("type") == "session_meta" and p.get("id") and (
                p.get("parent_thread_id") or p.get("forked_from_id")):
            child, started = p["id"], epoch_ms(d.get("timestamp"))
            break
    if child is None:
        for d in events:
            p = payload(d)
            if d.get("type") == "session_meta" and p.get("id"):
                child, started = p["id"], epoch_ms(d.get("timestamp"))
                break
    sid = child
    steps = 0
    tokens = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    first = started
    last = None
    final = ""
    last_agent_message = None
    reason = None
    for d in events:
        p = payload(d)
        ms = epoch_ms(d.get("timestamp"))
        if ms is not None and (last is None or ms > last):
            last = ms
        if first is None and ms is not None:
            first = ms
        if child is not None and p.get("thread_id") not in (None, child):
            continue
        if d.get("type") == "token_usage_record" and own_thread(p):
            usage = p.get("usage") if isinstance(p.get("usage"), dict) else {}
            steps += 1
            tokens["input"] += usage.get("input_tokens") or 0
            tokens["output"] += usage.get("output_tokens") or 0
            tokens["reasoning"] += usage.get("reasoning_output_tokens") or 0
            tokens["cache_read"] += usage.get("cached_input_tokens") or 0
            tokens["cache_write"] += usage.get("cache_write_input_tokens") or 0
        if d.get("type") != "event_msg":
            continue
        if p.get("type") == "item_completed" and own_thread(p):
            item = p.get("item") if isinstance(p.get("item"), dict) else {}
            if item.get("type") == "AgentMessage":
                content = item.get("content")
                text = "".join(block.get("text") or ""
                               for block in (content if isinstance(content, list) else [])
                               if isinstance(block, dict) and block.get("type") == "Text")
                if text:
                    final = text
        elif p.get("type") == "task_complete":
            reason = "completed"
            if isinstance(p.get("last_agent_message"), str):
                last_agent_message = p["last_agent_message"]
        elif p.get("type") == "turn_aborted":
            reason = p.get("reason") or "aborted"
    if not final and last_agent_message:
        final = last_agent_message
    return {"session": sid, "final": final, "error": None, "reason": reason,
            "steps": steps, "tokens": tokens, "cost": 0.0, "first": first, "last": last}


def completed(run, meta):
    """Whether the rollout's last task_started has a task_complete or turn_aborted after it.
    A run that alive() reads as ended without one ended by silence, and may still be
    working."""
    transcript = str((meta or {}).get("transcript") or "").strip().strip("'")
    done = False
    try:
        with open(transcript) as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or d.get("type") != "event_msg":
                    continue
                kind = payload(d).get("type")
                if kind == "task_started":
                    done = False
                elif kind in ("task_complete", "turn_aborted"):
                    done = True
    except OSError:
        return False
    return done


def alive(run, meta):
    """Whether the subagent is still working, answered from the rollout itself.

    Codex writes no sidecar and no "finished" flag. The run is live when the last
    task_started it carries has no task_complete or turn_aborted after it, and the file
    was written less than STALE_AFTER ago. A run whose meta names no readable rollout has
    no evidence that the agent is going, so it reads as ended.
    """
    transcript = str((meta or {}).get("transcript") or "").strip().strip("'")
    if not transcript:
        return False
    try:
        if time.time() - os.path.getmtime(transcript) >= STALE_AFTER:
            return False
        going = False
        with open(transcript) as f:
            for line in f:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(d, dict) or d.get("type") != "event_msg":
                    continue
                kind = payload(d).get("type")
                if kind == "task_started":
                    going = True
                elif kind in ("task_complete", "turn_aborted"):
                    going = False
        return going
    except OSError:
        return False
