"""The Copilot CLI subagent worker's transcript, as the haring core reads it.

A subagent the Copilot CLI orchestrator starts with its own `task` tool writes its lines into
the orchestrator's session log, ~/.copilot/session-state/<session>/events.jsonl, and every
line carries a top-level agentId. The run's events.jsonl holds only the lines for one
agent. The core keeps what every worker shares — render_args, the step clock, retry
counting and the report checks — and asks the run's worker module three questions:
session(), entries() and summary(). A run with no pid in its meta asks a fourth, alive(),
which this module answers from the orchestrator's log and its own age.
"""
import json, os, time
from datetime import datetime, timezone

# Copilot's tool names, under the labels every reader and the orchestrator's skill already
# use. haring-report's evidence list counts Read, Glob, Grep and Bash by these labels,
# so a worker's shell call has to arrive as Bash to count as evidence at all.
TOOL_LABELS = {
    "view": "Read", "read": "Read",
    "rg": "Grep", "grep": "Grep",
    "glob": "Glob",
    "bash": "Bash", "read_bash": "Bash", "write_bash": "Bash", "stop_bash": "Bash",
    "edit": "Edit", "str_replace": "Edit", "str_replace_editor": "Edit",
    "multi_edit": "Edit",
    "create": "Write", "write": "Write",
    "apply_patch": "Patch",
}

# haring.usage carries the run's reasoning-token total once, and the core keeps part ids
# for the whole run, so this fixed id is what makes the count arrive once.
USAGE_PART = "haring.usage:reasoning"


def moment(value):
    """An event's ISO timestamp as a datetime in UTC, or None when it is not a moment."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return datetime.fromtimestamp(value / 1000, timezone.utc)
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def iso(value):
    """An event's timestamp in the ISO 8601 UTC form ending in Z, or None."""
    parsed = moment(value)
    if parsed is None:
        return None
    return parsed.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def epoch_ms(value):
    """An event's timestamp in epoch milliseconds, or None."""
    parsed = moment(value)
    if parsed is None:
        return None
    return round(parsed.timestamp() * 1000)


def usage_tokens(data):
    """The run's token counts summed over every model in a haring.usage object."""
    tokens = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    metrics = data.get("modelMetrics") if isinstance(data, dict) else None
    if not isinstance(metrics, dict):
        return tokens
    for model in metrics.values():
        usage = model.get("usage") if isinstance(model, dict) else None
        if not isinstance(usage, dict):
            continue
        tokens["input"] += usage.get("inputTokens") or 0
        tokens["output"] += usage.get("outputTokens") or 0
        tokens["reasoning"] += usage.get("reasoningTokens") or 0
        tokens["cache_read"] += usage.get("cacheReadTokens") or 0
        tokens["cache_write"] += usage.get("cacheWriteTokens") or 0
    return tokens


def content_text(content):
    """The text in a Copilot message content, whether a string or a list of text blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                text = block.get("text")
                if not isinstance(text, str):
                    text = block.get("content") if isinstance(block.get("content"), str) else ""
                if text:
                    parts.append(text)
        return "".join(parts)
    if isinstance(content, dict):
        text = content.get("text")
        if isinstance(text, str):
            return text
        nested = content.get("content")
        return content_text(nested)
    return ""


def event_entries(event, seen):
    """The lines Copilot CLI writes for tool calls, speech, thinking and usage."""
    if event.get("ephemeral") and event.get("type") != "assistant.reasoning":
        return []
    kind = event.get("type")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    ts = iso(event.get("timestamp"))

    if kind == "tool.execution_start":
        key = data.get("toolCallId") or event.get("id")
        if not key or key in seen:
            return []
        seen.add(key)
        tool = data.get("toolName") or "?"
        args = data.get("arguments")
        return [{"kind": "tool", "name": TOOL_LABELS.get(tool, tool),
                 "args": args if isinstance(args, dict) else {}, "ts": ts}]

    if kind == "assistant.message":
        key = data.get("messageId") or event.get("id")
        text = content_text(data.get("content"))
        if not key or key in seen or not text:
            return []
        seen.add(key)
        return [{"kind": "says", "text": text, "ts": ts}]

    if kind == "assistant.reasoning":
        # This is the exception to the ephemeral guard above: a non-empty reasoning block
        # is text even though Copilot marks it ephemeral.
        key = data.get("reasoningId") or event.get("id")
        text = content_text(data.get("content"))
        if not key or key in seen or not text:
            return []
        seen.add(key)
        return [{"kind": "thinking", "text": text, "ts": ts}]

    if kind == "haring.usage":
        if USAGE_PART in seen:
            return []
        seen.add(USAGE_PART)
        return [{"kind": "thinking_tokens", "count": usage_tokens(data)["reasoning"]}]

    return []


# A Copilot session that dies mid-subagent writes no subagent.completed or
# subagent.failed, and a subagent can stop answering while the session goes on. The log is
# the orchestrator's as well as the subagent's, so the orchestrator's own writes keep the file fresh
# while a stuck subagent writes nothing: the age that counts is that of the subagent's own
# last line. Fifteen minutes without one is far past any single step a subagent takes,
# and the same silence haring-agent's watchdog stops a run for.
STALE_AFTER = 15 * 60  # seconds


def session(event):
    """The session this event names, or None.

    An adopted log carries agentId; a headless stream names its session on session.start,
    session.resume or the final result event.
    """
    kind = event.get("type")
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    if kind in ("session.start", "session.resume"):
        return data.get("sessionId") or event.get("sessionId") or event.get("agentId") or None
    return event.get("agentId") or event.get("sessionId") or data.get("sessionId") or None


def entries(event, seen):
    """What one line adds, as the core's entry dicts.

    Tool calls, speech and thinking are labelled the way every reader expects. A usage
    record adds the reasoning tokens it counted; the core keeps part ids for the whole
    run and that record's own id is what keeps each count to one.
    """
    out = event_entries(event, seen)
    if event.get("type") != "session.usage_record":
        return out
    key = event.get("id")
    if not key or key in seen:
        return out
    seen.add(key)
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    count = usage.get("reasoningTokens") or 0
    if not isinstance(count, (int, float)) or isinstance(count, bool):
        count = 0
    return out + [{"kind": "thinking_tokens", "count": int(count)}]


TOKEN_FIELDS = (
    ("input", ("inputTokens", "input_tokens", "prompt_tokens", "input")),
    ("output", ("outputTokens", "output_tokens", "completion_tokens", "output")),
    ("reasoning", ("reasoningTokens", "reasoning_tokens",
                   "reasoning_output_tokens", "reasoning")),
    ("cache_read", ("cacheReadTokens", "cache_read_input_tokens",
                    "cacheReadInputTokens", "cached_input_tokens",
                    "cache_read_tokens")),
    ("cache_write", ("cacheWriteTokens", "cache_creation_input_tokens",
                     "cacheWriteInputTokens", "cacheCreationInputTokens",
                     "cache_write_tokens")),
)


def usage_has_tokens(usage):
    """Whether a usage object really carries token counts, not just timing or billing fields."""
    if not isinstance(usage, dict):
        return False
    if isinstance(usage.get("modelMetrics"), dict):
        return True
    for _, names in TOKEN_FIELDS:
        for name in names:
            value = usage.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                return True
    return False


def token_count(usage):
    """Token counts from one Copilot usage object, in either naming style."""
    out = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    if not isinstance(usage, dict):
        return out
    if isinstance(usage.get("modelMetrics"), dict):
        return usage_tokens(usage)
    for key, names in TOKEN_FIELDS:
        for name in names:
            value = usage.get(name)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                out[key] += int(value)
                break
    return out


def add_tokens(target, source):
    for key in target:
        target[key] += source.get(key) or 0


def event_usage(event):
    """The usage object a headless usage event carries, or None."""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    usage = data.get("usage")
    if not isinstance(usage, dict):
        usage = event.get("usage")
    if not isinstance(usage, dict) and isinstance(data.get("modelMetrics"), dict):
        usage = data
    return usage if isinstance(usage, dict) else None


def summary(events):
    """What the stream says about the run: its report, its end and the numbers.

    An adopted subagent log carries agentId lines; a headless Copilot stream starts with
    session.start or session.resume and ends with result. Both use assistant.message for
    speech and assistant.turn_end for turns. A headless stream exposes only outputTokens
    on each assistant.message, counted once per messageId; a result's usage wins only
    when it actually carries token counts, else the usage events supply totals.
    """
    sid = None
    final = ""
    failed_error = None
    session_error = None
    result_error = None
    error_type = None
    completed = False
    steps = 0
    message_count = set()
    output_counted = set()
    assistant_output = 0
    tokens = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    result_tokens = dict(tokens)
    result_usage_seen = False
    result_num_turns = None
    result_cost = 0.0
    first = last = None
    for event in events:
        if not isinstance(event, dict):
            continue
        ms = epoch_ms(event.get("timestamp"))
        if ms is not None:
            first = ms if first is None else min(first, ms)
            last = ms if last is None else max(last, ms)
        sid = session(event) or sid
        kind = event.get("type")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        if kind == "assistant.message":
            text = content_text(data.get("content"))
            if text:
                final = text
                message_count.add(data.get("messageId") or event.get("id") or text)
            out = data.get("outputTokens")
            if isinstance(out, (int, float)) and not isinstance(out, bool):
                out_key = data.get("messageId") or event.get("id")
                if out_key is None:
                    assistant_output += int(out)
                elif out_key not in output_counted:
                    output_counted.add(out_key)
                    assistant_output += int(out)
        elif kind == "assistant.turn_end":
            steps += 1
        elif kind == "subagent.completed":
            completed = True
        elif kind == "subagent.failed":
            message = data.get("error")
            if message is not None:
                failed_error = message if isinstance(message, str) else str(message)
        elif kind == "session.error":
            message = data.get("message")
            if message is not None:
                session_error = message if isinstance(message, str) else str(message)
            kind_error = data.get("errorType")
            if isinstance(kind_error, str):
                error_type = kind_error
        elif kind in ("session.usage_record", "session.usage_info", "usage",
                      "assistant.usage"):
            usage = event_usage(event)
            if usage is not None:
                if kind == "session.usage_record":
                    usage = data.get("usage") if isinstance(data.get("usage"), dict) else usage
                add_tokens(tokens, token_count(usage))
        elif kind == "result":
            usage = event_usage(event)
            if usage is not None and usage_has_tokens(usage):
                result_usage_seen = True
                add_tokens(result_tokens, token_count(usage))
            exit_code = event.get("exitCode", data.get("exitCode"))
            error = (event.get("error") or data.get("error")
                     or event.get("message") or data.get("message"))
            if error:
                result_error = error if isinstance(error, str) else str(error)
            elif isinstance(exit_code, int) and not isinstance(exit_code, bool) and exit_code != 0:
                result_error = f"copilot exited with code {exit_code}"
            num_turns = event.get("numTurns", event.get("num_turns",
                                data.get("numTurns", data.get("num_turns"))))
            if isinstance(num_turns, int) and not isinstance(num_turns, bool):
                result_num_turns = num_turns
            cost = event.get("total_cost_usd", event.get("totalCostUsd"))
            if isinstance(cost, (int, float)) and not isinstance(cost, bool):
                result_cost += float(cost)
            if result_error is None and exit_code == 0 and not completed:
                error_type = "stop"
        elif kind == "error":
            message = event.get("message") or event.get("error") or data.get("message")
            if message is not None:
                result_error = message if isinstance(message, str) else str(message)
    if result_usage_seen:
        tokens = result_tokens
    else:
        tokens["output"] += assistant_output
    if steps == 0:
        if isinstance(result_num_turns, int):
            steps = result_num_turns
        elif message_count:
            steps = len(message_count)
    error = failed_error if failed_error is not None else (
        session_error if session_error is not None else result_error)
    reason = "stop" if completed else error_type
    return {"session": sid, "final": final, "error": error, "reason": reason,
            "steps": steps, "tokens": tokens, "cost": result_cost,
            "first": first, "last": last}


END_TYPES = ("subagent.completed", "subagent.failed")


def agent_state(run, meta):
    """What the orchestrator's log says about one subagent: (ended, last), or None when the
    meta names no log or agent, or the log cannot be read.

    ended is True when the agent's own end is the last word: a subagent.completed or
    subagent.failed line with nothing after it, or, after one, a continued turn that has
    gone idle. A continued turn — the orchestrator's write_agent to a finished subagent —
    writes no second end line. Copilot writes an assistant.turn_start and turn_end around
    every model call, so a turn_end alone is no end; the turn is read as idle when the
    agent's last line is a turn_end and its last assistant.message asked for no tool,
    which is when Copilot's own read_agent returned in the one measured continuation. That
    is an inference, and a later line makes the run live again. last is the newest
    timestamp of the agent's lines.
    """
    meta = meta or {}
    transcript = str(meta.get("transcript") or "").strip().strip("'")
    agent_id = str(meta.get("agent_id") or "").strip().strip("'")
    if not transcript or not agent_id:
        return None
    ended = after_end = False
    last_type = None
    asked_tools = True
    last = None
    try:
        with open(transcript, errors="ignore") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict) or event.get("agentId") != agent_id:
                    continue
                kind = event.get("type")
                if kind in END_TYPES:
                    ended, after_end = True, False
                elif ended or after_end:
                    ended, after_end = False, True
                last_type = kind
                if kind == "assistant.message":
                    data = event.get("data") if isinstance(event.get("data"), dict) else {}
                    asked_tools = bool(data.get("toolRequests"))
                when = moment(event.get("timestamp"))
                if when and (last is None or when > last):
                    last = when
    except OSError:
        return None
    if after_end and last_type == "assistant.turn_end" and not asked_tools:
        ended = True
    return ended, last


def completed(run, meta):
    """Whether the log carries this subagent's own end: a subagent.completed or
    subagent.failed line for its agent id, or a continued turn after one that has gone
    idle (see agent_state). A run that alive() reads as ended without one ended by
    silence, and may still be working."""
    state = agent_state(run, meta)
    return bool(state and state[0])


def alive(run, meta):
    """Whether the subagent is still working, answered from the orchestrator's session log.

    A run whose meta names no transcript or no agent id has no evidence that the
    subagent is going, so it reads as ended. A log that has not been written for
    STALE_AFTER is ended too, because a session that dies mid-subagent writes no
    subagent.completed or subagent.failed, and so is a subagent whose own newest
    timestamped line is STALE_AFTER old while the orchestrator goes on writing the log. Its
    own end, as agent_state reads it, is the end, whoever started reading it.
    """
    meta = meta or {}
    transcript = str(meta.get("transcript") or "").strip().strip("'")
    try:
        if time.time() - os.path.getmtime(transcript) >= STALE_AFTER:
            return False
    except OSError:
        return False
    state = agent_state(run, meta)
    if state is None or state[0]:
        return False
    last = state[1]
    return last is None or time.time() - last.timestamp() < STALE_AFTER
