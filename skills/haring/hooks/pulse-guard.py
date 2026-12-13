#!/usr/bin/env python3
"""Refuse a background Bash haring-pulse call and name the supported Monitor command.

Claude Code sends this hook one PreToolUse event on stdin. Only a Bash call that sets
run_in_background and is one of the two plain forms below is refused:

    haring-pulse [args]
    cd <dir> && haring-pulse [args]

Monitor calls, foreground Bash calls and every other command are left alone. The hook
reads no transcript and writes nothing but its decision.
"""

import json
import os
import re
import sys

PLAIN = re.compile(
    r"""
    ^\s*
    (?:cd\s+(?:'[^']*'|"[^"]*"|[^\s;&|]+)\s+&&\s+)?
    (?P<command>'[^']*'|"[^"]*"|[^\s;&|]+)
    (?:[ \t]+[^\n;&|]*)?
    \s*$
    """,
    re.VERBOSE,
)


def is_plain_pulse(command):
    match = PLAIN.fullmatch(command)
    if not match:
        return False
    name = match.group("command")
    if len(name) >= 2 and name[0] == name[-1] and name[0] in ("'", '"'):
        name = name[1:-1]
    return os.path.basename(name) == "haring-pulse"


def read_event():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return None
    return event if isinstance(event, dict) else None


def main():
    event = read_event()
    if event is None or event.get("tool_name") != "Bash":
        return 0
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict) or tool_input.get("run_in_background") is not True:
        return 0
    command = tool_input.get("command")
    if not isinstance(command, str) or not is_plain_pulse(command):
        return 0
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "This Bash call starts haring-pulse in the background, so a watcher "
                "outlives the pulse. Start the pulse directly as one Monitor command: "
                "cd <project> && haring-pulse. Keep stdout and stderr separate; the "
                "Monitor command's lifetime follows the pulse."
            ),
        }
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
