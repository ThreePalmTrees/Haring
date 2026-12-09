"""The folder Codex CLI or Copilot CLI keeps its files in.

CODEX_HOME and COPILOT_HOME are each tool's own alternative to ~/.codex and ~/.copilot,
and no command prints the folder, so the variable is the only source. The installers run
this file, and bin/haring-pulse imports it, so every reader of a home folder agrees.
"""
import os, sys


def codex():
    return os.path.abspath(os.path.expanduser(
        os.environ.get("CODEX_HOME") or "~/.codex"))


def copilot():
    return os.path.abspath(os.path.expanduser(
        os.environ.get("COPILOT_HOME") or "~/.copilot"))


HOMES = {"codex": codex, "copilot": copilot}


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in HOMES:
        print("usage: haring_homes.py codex|copilot", file=sys.stderr)
        sys.exit(2)
    print(HOMES[sys.argv[1]]())
