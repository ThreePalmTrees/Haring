#!/usr/bin/env python3
"""Mark a native Claude supervisor Bash call and record its turn.

Claude Code sends this hook one PreToolUse event on stdin. Only a Bash call whose
transcript and sidecar verify as agentType haring-supervisor is marked: the run is
found or adopted under the lock shared with the pulse, the native turn marker records
the time and transcript position, and updatedInput prefixes the command with the
verified supervisor session and agent id. No permissionDecision is returned, so the
hook neither approves nor denies the shell command.
"""
import json
import os
import shlex
import sys

HARING = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.realpath(__file__)))))
sys.path.insert(0, os.path.join(HARING, "lib"))


def main():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return 0
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return 0
    command = tool_input.get("command")
    if not isinstance(command, str):
        return 0
    try:
        import haring_identity
        run, facts = haring_identity.ensure_native_run(event, create=True)
        haring_identity.mark_turn(run, facts)
    except Exception:
        # A hook fault must never stop or decide the shell command.
        return 0
    marker = ("HARING_SUPERVISOR_SESSION=" + shlex.quote(facts["session"]) + " " +
              "HARING_SUPERVISOR_AGENT=" + shlex.quote(facts["agent_id"]) +
              "; export HARING_SUPERVISOR_SESSION HARING_SUPERVISOR_AGENT; ")
    updated = dict(tool_input)
    updated["command"] = marker + command
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "updatedInput": updated,
        }
    }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
