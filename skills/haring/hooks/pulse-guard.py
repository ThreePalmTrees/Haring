#!/usr/bin/env python3
"""Refuse a background Bash haring-pulse call and an incomplete Monitor pulse call.

Claude Code sends this hook one PreToolUse event on stdin.
Only a Bash or Monitor call matching one of the two plain forms below is checked:

    haring-pulse [args]
    cd <dir> && haring-pulse [args]

A background Bash call in either form is denied and names the supported Monitor command.
Unquoted paths and command names may use backslash escapes.
A Monitor call in either form is denied when `--monitor` is missing, when timeout_ms is
missing, or when timeout_ms is below 1800000.
Its reason names the exact command `cd <project> && haring-pulse --monitor` and
timeout_ms 1800000.
Foreground Bash calls, Monitor calls for other commands and every other command are left
alone.
The hook reads no transcript and writes nothing but its decision.
"""

import json
import os
import re
import shlex
import sys

PLAIN = re.compile(
    r"""
    ^\s*
    (?:cd\s+(?:'[^']*'|"[^"]*"|(?:\\.|[^\s;&|\\])+)\s+&&\s+)?
    (?P<command>'[^']*'|"[^"]*"|(?:\\.|[^\s;&|\\])+)
    (?P<args>(?:[ \t]+[^\n;&|]*)?)
    \s*$
    """,
    re.VERBOSE,
)
MONITOR_TIMEOUT_MS = 1800000
SUPPORTED_MONITOR = "cd <project> && haring-pulse --monitor"


def plain_pulse_args(command):
    """The argument text of a plain pulse command, or None when it is not one."""
    match = PLAIN.fullmatch(command)
    if not match:
        return None
    name = match.group("command")
    if len(name) >= 2 and name[0] == name[-1] and name[0] in ("'", '"'):
        name = name[1:-1]
    if os.path.basename(name) != "haring-pulse":
        return None
    return match.group("args") or ""


def has_monitor_arg(args):
    """Whether the pulse argument text carries --monitor as a word of its own."""
    try:
        tokens = shlex.split(args)
    except ValueError:
        tokens = args.split()
    return "--monitor" in tokens


def deny(reason):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))
    return 0


def read_event():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return None
    return event if isinstance(event, dict) else None


def main():
    event = read_event()
    if event is None:
        return 0
    tool = event.get("tool_name")
    if tool not in ("Bash", "Monitor"):
        return 0
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    command = tool_input.get("command")
    if not isinstance(command, str):
        return 0
    args = plain_pulse_args(command)
    if args is None:
        return 0
    if tool == "Bash":
        if tool_input.get("run_in_background") is not True:
            return 0
        return deny(
            "This Bash call starts haring-pulse in the background, so a watcher "
            "outlives the pulse. Start the pulse directly as one Monitor command: "
            f"{SUPPORTED_MONITOR} with timeout_ms 1800000. Keep stdout and stderr "
            "separate; the Monitor command's lifetime follows the pulse."
        )
    if not has_monitor_arg(args):
        return deny(
            "This Monitor call starts haring-pulse without --monitor. Use exactly "
            f"{SUPPORTED_MONITOR} with timeout_ms 1800000; this call's command was "
            f"`{command}`."
        )
    timeout = tool_input.get("timeout_ms")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or timeout < MONITOR_TIMEOUT_MS:
        shown = "missing" if timeout is None else timeout
        return deny(
            f"This Monitor call has timeout_ms {shown}, which is missing or below "
            f"timeout_ms 1800000. Use exactly {SUPPORTED_MONITOR} with timeout_ms "
            f"1800000; this call's command was `{command}`."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
