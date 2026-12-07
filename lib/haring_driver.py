"""The driver a kind runs on when no drivers file names it.

Haring runs under a Claude Code manager or a Codex CLI manager, and the environment
names the session: CODEX_SESSION_ID is set under Codex CLI, CLAUDE_CODE_SESSION_ID
under Claude Code. Under a Codex session every kind runs on codex. Otherwise the
defaults are the ones main has always had: qa runs on claude and every other kind on
opencode. A continued run whose meta names no worker uses the default for a worker.

The shell commands run this file, and haring-meta imports it, so the choice is made in
one place.
"""
import os, sys


def default_driver(kind):
    if os.environ.get("CODEX_SESSION_ID"):
        return "codex"
    return "claude" if kind == "qa" else "opencode"


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: haring_driver.py <kind>", file=sys.stderr)
        sys.exit(2)
    print(default_driver(sys.argv[1]))
