"""The driver a kind runs on when no drivers file names it.

Haring runs under a Claude Code manager, a Codex CLI manager or a Copilot CLI
manager, and the environment names the session: CODEX_SESSION_ID under Codex CLI,
COPILOT_AGENT_SESSION_ID under Copilot CLI, CLAUDE_CODE_SESSION_ID under Claude Code.
Under a Codex session every kind runs on codex, and under a Copilot session every kind
runs on copilot-cli. Otherwise the defaults are the ones main has always had: qa runs
on claude and every other kind on opencode. A continued run whose meta names no worker
uses the default for a worker. When more than one session variable is set, CODEX wins
over COPILOT, and both win over the Claude defaults; the environment is not expected to
name two managers at once.

The shell commands run this file, and haring-meta imports it, so the choice is made in
one place.
"""
import os, sys


def default_driver(kind):
    if os.environ.get("CODEX_SESSION_ID"):
        return "codex"
    if os.environ.get("COPILOT_AGENT_SESSION_ID"):
        return "copilot-cli"
    return "claude" if kind == "qa" else "opencode"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: haring_driver.py <kind>", file=sys.stderr)
        sys.exit(2)
    print(default_driver(sys.argv[1]))
