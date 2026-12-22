#!/usr/bin/env python3
"""tools — check narrowed Claude Code tools and build the deny and tool lists.

    tools.py check <kind> <tools> <workdir>

The neutral tool names this driver offers are read, glob, grep, shell and edit. check
exits 2 when the list is malformed, names a tool the kind lacks, or the workdir holds a
symlink resolving outside it or unresolvable; otherwise it exits 0. An adopted native
run's events.jsonl link at exactly <workdir>/.haring/runs/<job>/agents/<run>/events.jsonl
is not refused when the meta beside it is a regular file naming the same target and the
target is a .jsonl file in ~/.claude, ~/.codex or ~/.copilot, or in CODEX_HOME or
COPILOT_HOME when set. The private path
list comes from lib/haring_tools.py, shared with the other drivers.
"""
import os, sys

HERE = os.path.dirname(os.path.realpath(__file__))
HARING = os.path.dirname(os.path.dirname(HERE))
LIB = os.path.join(HARING, "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
import haring_tools

NEUTRAL = ("read", "glob", "grep", "shell", "edit")
CLAUDE_TOOLS = {
    "read": ("Read",),
    "glob": ("Glob",),
    "grep": ("Grep",),
    "shell": ("Bash",),
    "edit": ("Edit", "Write"),
}
KIND_NEUTRAL = {
    "worker": ("read", "glob", "grep", "shell", "edit"),
    "qa": ("read", "glob", "grep", "shell"),
    "challenger": ("read", "glob", "grep", "shell"),
    "supervisor": ("read", "glob", "grep", "shell", "edit"),
    "chief": ("read", "glob", "grep", "shell"),
}
USAGE = "usage: tools.py check <kind> <tools> <workdir>"


class Refused(Exception):
    pass


def parse_tools(text):
    if not text:
        raise Refused("--tools needs a non-empty comma list of tool names")
    chosen = set()
    for name in str(text).split(","):
        if not name:
            raise Refused("--tools has an empty tool name")
        if name not in NEUTRAL:
            raise Refused(f"unknown tool name: {name} (known: read, glob, grep, shell, edit)")
        chosen.add(name)
    return [name for name in NEUTRAL if name in chosen]


def check(kind, text, workdir):
    if kind not in KIND_NEUTRAL:
        raise Refused(f"unknown kind: {kind}")
    kept = parse_tools(text)
    allowed = KIND_NEUTRAL[kind]
    lacking = [name for name in kept if name not in allowed]
    if lacking:
        raise Refused(f"the {kind} kind lacks kept tool(s): {', '.join(lacking)}")
    problem = haring_tools.workdir_symlink_problem(workdir)
    if problem:
        raise Refused(problem)
    return kept


def claude_tools(kind, kept=None):
    """The comma list of Claude Code tool names for this kind and narrowed list."""
    neutral = KIND_NEUTRAL[kind] if kept is None else kept
    names = []
    for name in neutral:
        names.extend(CLAUDE_TOOLS[name])
    return ",".join(names)


def private_roots():
    return haring_tools.private_roots()


def shell_part(root):
    """The shell-text portion matching a private path, including its folder part.

    A folder under the home directory matches the way workers/opencode/agents/worker.md
    writes its shell rules, such as */.ssh* or *.zsh_history*; any other root stays whole.
    """
    home = os.path.normpath(os.path.abspath(os.path.expanduser("~")))
    root = os.path.normpath(os.path.abspath(str(root)))
    prefix = home.rstrip(os.sep) + os.sep
    if root.startswith(prefix):
        relative = root[len(prefix):]
        if os.path.basename(root) in (".zsh_history", ".bash_history"):
            return "*" + relative + "*"
        return "*/" + relative + "*"
    return "*" + root + "*"


def deny_rules(roots=None):
    """Claude Code --disallowedTools rules denying private path reads, edits and shell text.

    Claude Code applies an Edit rule to all its built-in file-editing tools, so matching
    Edit rules cover Write and NotebookEdit too.
    """
    rules = []
    for root in roots if roots is not None else private_roots():
        root = os.path.normpath(os.path.abspath(str(root)))
        tail = root.lstrip("/")
        rules.append(f"Read(//{tail}/**)")
        rules.append(f"Edit(//{tail}/**)")
        if os.path.basename(root) in (".zsh_history", ".bash_history"):
            rules.append(f"Read(//{tail})")
            rules.append(f"Edit(//{tail})")
        rules.append(f"Bash({shell_part(root)})")
    return rules


def main(argv):
    if len(argv) == 4 and argv[0] == "check":
        try:
            check(argv[1], argv[2], argv[3])
        except Refused as exc:
            print("haring-agent: " + str(exc), file=sys.stderr)
            return 2
        return 0
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
