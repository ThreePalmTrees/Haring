"""The Codex CLI worker's event stream, as the haring core reads it.

start writes the shape `codex exec --json` has, one JSON object per line: thread.started names the thread,
item.started and item.completed carry the turn's items, and turn.completed carries the
usage. The stream has no timestamps of its own, so every entry's `ts` is None and the
core places it with the time it read the line.

The core keeps what every worker shares — render_args, the step clock, retry counting
and the report checks — and asks the run's worker module three questions: session(),
entries() and summary(). A worker whose stream reports the thread's running totals also
defines totals() so a continued run can subtract its parent's total.
"""

# A kind's limits are the sandbox start gives the thread, not an agent file, so
# this module only has to read the stream. haring's tool labels are used where Codex has
# the same call: Read, Glob, Grep and Bash are the ones haring-report counts as evidence.
TOOL_LABELS = {"read": "Read", "glob": "Glob", "grep": "Grep",
               "command_execution": "Bash", "file_change": "Edit",
               "collab_tool_call": "Collab"}
TOKEN_KEYS = {"input": "input_tokens", "output": "output_tokens",
              "reasoning": "reasoning_output_tokens",
              "cache_read": "cached_input_tokens",
              "cache_write": "cache_write_input_tokens"}


def session(event):
    """The thread id this event names, or None."""
    if event.get("type") == "thread.started":
        return event.get("thread_id") or None
    return None


def item_of(event):
    """The item of an item event, or an empty dict."""
    item = event.get("item")
    return item if isinstance(item, dict) else {}


def command_text(item):
    """A command_execution item's command, as the one string Codex reports."""
    command = item.get("command")
    if isinstance(command, list):
        return " ".join(str(part) for part in command)
    if isinstance(command, str):
        return command
    return "?"


def file_changes(item):
    """A file_change item's changes as (path, change) pairs.

    Codex reports the changes as a list of objects with a path and a kind; the subagent
    rollout writes the same thing as a mapping from path to change.
    """
    changes = item.get("changes")
    out = []
    if isinstance(changes, dict):
        for path, change in changes.items():
            kind = change.get("type") if isinstance(change, dict) else change
            out.append((path, kind))
    elif isinstance(changes, list):
        for change in changes:
            if not isinstance(change, dict) or not change.get("path"):
                continue
            out.append((change["path"], change.get("kind") or change.get("type")))
    return out


def entry_for_item(item, ts):
    """One tool or speech entry for an item, or None when it says nothing."""
    itype = item.get("type") or ""
    if itype == "agent_message":
        return {"kind": "says", "text": item.get("text") or "", "ts": ts}
    if itype == "command_execution":
        e = {"kind": "tool", "name": "Bash", "args": {"command": command_text(item)},
             "ts": ts}
        status, code = item.get("status"), item.get("exit_code")
        if status == "failed" or code not in (None, 0):
            e["error"] = (str(item.get("aggregated_output") or "").strip()
                          or f"exit code {code}")
        return e
    if itype == "collab_tool_call":
        args = {"tool": item.get("tool") or "?"}
        receivers = item.get("receiver_thread_ids")
        if isinstance(receivers, list) and receivers:
            args["receiver"] = ", ".join(str(r) for r in receivers)
        return {"kind": "tool", "name": "Collab", "args": args, "ts": ts}
    return None


def entries(event, seen):
    """What one event adds, as the core's entry dicts.

    Only a completed item is a step, because item.started names the same id and would
    report the call twice. An error item is Codex's warning about its own invocation and
    says nothing about the run's work; the run's error is the top-level error event,
    which summary() reads.
    """
    kind = event.get("type")
    if kind == "turn.completed":
        usage = event.get("usage") if isinstance(event.get("usage"), dict) else {}
        key = "turn.completed:" + str(sorted(usage.items()))
        if key in seen:
            return []
        seen.add(key)
        return [{"kind": "thinking_tokens",
                 "count": usage.get("reasoning_output_tokens") or 0}]
    if kind != "item.completed":
        return []
    item = item_of(event)
    item_id = item.get("id")
    if not item_id:
        return []
    if item.get("type") == "file_change":
        out = []
        for i, (path, change) in enumerate(file_changes(item)):
            key = f"{item_id}:{i}"
            if key in seen:
                continue
            seen.add(key)
            args = {"path": path}
            if change:
                args["change"] = change
            name = "Write" if change == "add" else "Edit"
            out.append({"kind": "tool", "name": name, "args": args, "ts": None})
        return out
    if item_id in seen:
        return []
    entry = entry_for_item(item, None)
    if entry is None:
        return []
    seen.add(item_id)
    return [entry]


def turn_tokens(event):
    """One turn.completed event's usage under summary()'s token names."""
    usage = event.get("usage") if isinstance(event.get("usage"), dict) else {}
    return {name: usage.get(key) or 0 for name, key in TOKEN_KEYS.items()}


def summary(events, base=None):
    """What the stream says about the run: its thread, final message, error, steps and
    numbers.

    Codex reports no cost and no event times, so cost is 0.0 and first and last are
    None. A turn.completed is one finished step. Each turn adds the increase over the
    thread's previous totals, which start at base when given or zero; a field that went
    down counts its own value. The final message is the last completed agent_message,
    which is the report when the output schema held the turn to it.
    """
    sid = None
    final = ""
    error = None
    reason = None
    steps = 0
    tokens = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    before = {name: 0 for name in TOKEN_KEYS}
    if isinstance(base, dict):
        for name in before:
            before[name] = base.get(name) or 0
    for event in events:
        kind = event.get("type")
        if kind == "thread.started":
            sid = event.get("thread_id") or sid
        elif kind == "item.completed":
            item = item_of(event)
            if item.get("type") == "agent_message" and item.get("text"):
                final = item["text"]
        elif kind == "turn.completed":
            steps += 1
            reason = "completed"
            current = turn_tokens(event)
            for name, value in current.items():
                tokens[name] += value - before[name] if value >= before[name] else value
                before[name] = value
        elif kind == "turn.failed":
            reason = "failed"
            failure = event.get("error")
            if isinstance(failure, dict):
                failure = failure.get("message")
            if failure and not error:
                error = failure
        elif kind == "error":
            error = event.get("message") or str(event)[:500]
    return {"session": sid, "final": final, "error": error, "reason": reason,
            "steps": steps, "tokens": tokens, "cost": 0.0, "first": None, "last": None}


def totals(events):
    """The token totals after the last turn.completed in a stream, or None.

    The values use summary()'s token names, so a continued run can pass its parent's
    totals to summary() as base.
    """
    total = None
    for event in events:
        if event.get("type") == "turn.completed":
            total = turn_tokens(event)
    return total
