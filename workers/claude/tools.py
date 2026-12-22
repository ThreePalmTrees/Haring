#!/usr/bin/env python3
"""tools — check narrowed Claude Code tools and build the deny and tool lists.

    tools.py check <kind> <tools> <workdir>

The neutral tool names this driver offers are read, glob, grep, shell and edit. check
exits 2 when the list is malformed, names a tool the kind lacks, or the workdir holds a
symlink resolving outside it or unresolvable; otherwise it exits 0. The private path
list comes from workers/antigravity-cli/common.py, the shared one the antigravity-cli
driver uses.
"""
import importlib.util, os, sys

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
    "supervisor": ("read", "glob", "grep", "shell"),
    "chief": ("read", "glob", "grep", "shell"),
}
USAGE = "usage: tools.py check <kind> <tools> <workdir>"
_COMMON = None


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


def antigravity_common():
    """workers/antigravity-cli/common.py, loaded once for the shared private path list."""
    global _COMMON
    if _COMMON is None:
        path = os.path.join(HARING, "workers", "antigravity-cli", "common.py")
        spec = importlib.util.spec_from_file_location("haring_antigravity_common", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _COMMON = module
    return _COMMON


def private_roots():
    return antigravity_common().private_roots()


def deny_rules(roots=None):
    """Claude Code --disallowedTools rules denying reads and shell text for private paths."""
    rules = []
    for root in roots if roots is not None else private_roots():
        root = os.path.normpath(os.path.abspath(str(root)))
        tail = root.lstrip("/")
        rules.append(f"Read(//{tail}/**)")
        if os.path.basename(root) in (".zsh_history", ".bash_history"):
            rules.append(f"Read(//{tail})")
        rules.append(f"Bash(*{root}*)")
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
