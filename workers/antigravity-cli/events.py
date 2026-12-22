#!/usr/bin/env python3
"""The antigravity-cli worker's event stream, as the haring core reads it.

workers/antigravity-cli/start writes line-delimited JSON objects of its own: session,
thought, tool, text, usage and error. Text and thought pieces arrive joined once per
message. Tool names and path arguments are translated to the labels and keys haring's
readers already use for Read, Bash, Write and Edit.
"""
import json, os
from datetime import datetime, timezone
import haring_live

TOOL_LABELS = {
    "read_file": "Read",
    "run_command": "Bash",
    "write_file": "Write",
    "edit_file": "Edit",
    "manage_task": "manage_task",
}
TOKEN_KEYS = ("input", "output", "reasoning", "cache_read", "cache_write")


def parse_ts(ts):
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return ts
    if not isinstance(ts, str) or not ts:
        return None
    try:
        return int(round(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000))
    except ValueError:
        return None


def first_arg(args, names):
    if not isinstance(args, dict):
        return ""
    for key, value in args.items():
        if str(key).lower() in names and value is not None:
            return value
    return ""


def canonical_args(name, args):
    if not isinstance(args, dict):
        return {}
    lower = str(name or "").lower()
    if lower == "read_file":
        path = first_arg(args, ("path", "file_path", "filepath", "file"))
        return {"path": str(path)} if path != "" else {}
    if lower in ("write_file", "edit_file"):
        path = first_arg(args, ("path", "file_path", "filepath", "file"))
        return {"path": str(path)} if path != "" else {}
    if lower == "run_command":
        command = first_arg(args, ("commandline", "command", "cmd"))
        return {"command": str(command)} if command != "" else {}
    return dict(args)


def tool_error(name, args, event):
    if event.get("error"):
        return str(event.get("error"))
    status = str(event.get("status") or "").lower()
    exit_code = event.get("exit_code")
    if status in ("failed", "error", "cancelled"):
        output = event.get("output")
        if output is None:
            output = event.get("rawOutput")
        if isinstance(output, dict):
            output = output.get("output") or output.get("error") or ""
        text = str(output or "").strip()
        if text:
            return text[:500]
        if exit_code is not None:
            return f"exit code {exit_code}"
        return f"{name} {status}"
    if exit_code not in (None, 0):
        return f"exit code {exit_code}"
    return None


def session(event):
    if isinstance(event, dict) and event.get("type") == "session":
        return event.get("session") or event.get("session_id") or event.get("sessionId") or None
    return None


def entries(event, seen):
    if not isinstance(event, dict):
        return []
    kind = event.get("type")
    ts = event.get("ts")
    if kind in ("text", "thought"):
        text = event.get("text") or ""
        key = event.get("id") or f"{kind}:{ts}:{text}"
        if key in seen:
            return []
        seen.add(key)
        return [{"kind": "says" if kind == "text" else "thinking",
                 "text": text, "ts": ts}]
    if kind == "usage":
        count = event.get("reasoning") or 0
        if count <= 0:
            return []
        key = event.get("id") or f"usage:{ts}:{count}:{event.get('input')}:{event.get('output')}"
        if key in seen:
            return []
        seen.add(key)
        return [{"kind": "thinking_tokens", "count": count}]
    if kind == "tool":
        status = str(event.get("status") or "").lower()
        if status in ("pending", "in_progress"):
            return []
        tool_id = event.get("id") or event.get("toolCallId")
        if not tool_id:
            tool_id = f"{event.get('name')}:{ts}:{event.get('arguments')}"
        if tool_id in seen:
            return []
        seen.add(tool_id)
        raw_name = str(event.get("name") or "?")
        label = TOOL_LABELS.get(raw_name, raw_name)
        args = canonical_args(raw_name, event.get("arguments") or event.get("args") or {})
        entry = {"kind": "tool", "name": label, "args": args, "ts": ts}
        error = tool_error(raw_name, args, event)
        if error:
            entry["error"] = error
        return [entry]
    return []


def summary(events, base=None):
    sid = None
    final = ""
    error = None
    reason = None
    steps = 0
    tokens = {name: 0 for name in TOKEN_KEYS}
    first = last = None
    for event in events:
        if not isinstance(event, dict):
            continue
        ts = parse_ts(event.get("ts"))
        if ts is not None:
            if first is None:
                first = ts
            last = ts
        kind = event.get("type")
        if kind == "session":
            found = session(event)
            if found:
                sid = found
        elif kind == "text":
            if event.get("text"):
                final = event.get("text")
        elif kind == "error":
            error = str(event.get("message") or event.get("error")
                        or json.dumps(event)[:500])
        elif kind == "usage":
            steps += 1
            if "reason" in event:
                reason = event.get("reason")
            for name in TOKEN_KEYS:
                tokens[name] += int(event.get(name) or 0)
    return {"session": sid, "final": final, "error": error, "reason": reason,
            "steps": steps, "tokens": tokens, "cost": 0.0,
            "first": first, "last": last}


def totals(events):
    tokens = {name: 0 for name in TOKEN_KEYS}
    found = False
    for event in events:
        if isinstance(event, dict) and event.get("type") == "usage":
            found = True
            for name in TOKEN_KEYS:
                tokens[name] += int(event.get(name) or 0)
    return tokens if found else None


def alive(run, meta):
    return haring_live.fresh(os.path.join(run, "alive"))
