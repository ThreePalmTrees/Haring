#!/usr/bin/env python3
"""Refuse a Claude Code Agent call for a role the project sets, or with a bad effort.

Claude Code sends this hook one PreToolUse event on stdin. For an Agent call whose
subagent_type is haring-<kind> (worker, qa, interrogator, chief), a saved models line for
claude <kind> naming orchestrator-decides requires a concrete effort, and every haring call
with an effort must name one in workers/claude/efforts. A role the project's own setup
names is refused, because the installed agent carries the Haring-wide model. Every other call is left alone,
and an unreadable event, models file or efforts file allows the call because a hook fault
must not stop the orchestrator.
"""

import json
import os
import sys

HARING = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.realpath(__file__)))))
KINDS = ("worker", "qa", "interrogator", "chief")


def read_event():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return None
    return event if isinstance(event, dict) else None


def deny(reason):
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


def project_of(cwd):
    """The nearest folder at or above cwd that git tracks, or cwd itself."""
    if not isinstance(cwd, str) or not cwd:
        return None
    folder = os.path.abspath(cwd)
    while not os.path.exists(os.path.join(folder, ".git")):
        parent = os.path.dirname(folder)
        if parent == folder:
            return cwd
        folder = parent
    return folder


def decide(event, haring_driver):
    tool_input = event.get("tool_input")
    if not isinstance(tool_input, dict):
        return
    subagent_type = tool_input.get("subagent_type")
    if not isinstance(subagent_type, str) or not subagent_type.startswith("haring-"):
        return
    kind = subagent_type[len("haring-"):]
    if kind not in KINDS:
        return
    root = project_of(event.get("cwd"))
    if root and kind in haring_driver.project_rows(root):
        deny(
            f"This project sets its own {kind} in {haring_driver.project_models_path(root)}, and "
            f"this agent carries the Haring-wide model. Start it with haring-agent {kind}."
        )
        return
    try:
        with open(os.path.join(HARING, "workers", "claude", "efforts")) as f:
            levels = f.read().split()
    except OSError:
        return
    saved_word = haring_driver.saved_model(HARING, "claude", kind)[1]
    effort = tool_input.get("effort")
    has_effort = effort is not None and effort != ""
    offered = " ".join(levels)
    if saved_word == "orchestrator-decides" and (
            not has_effort or effort == "orchestrator-decides"):
        deny(
            f"The {kind} kind is saved with effort policy orchestrator-decides, so this Agent "
            f"call needs a concrete effort from workers/claude/efforts: {offered}."
        )
        return
    if has_effort and effort not in levels:
        deny(
            f"The effort {effort!r} is not a level the claude worker takes for the "
            f"{kind} kind; use one of: {offered}."
        )


def main():
    try:
        event = read_event()
        if event is None or event.get("tool_name") != "Agent":
            return 0
        sys.path.insert(0, os.path.join(HARING, "lib"))
        import haring_driver
        decide(event, haring_driver)
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
