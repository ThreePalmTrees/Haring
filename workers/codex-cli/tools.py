#!/usr/bin/env python3
"""tools — check narrowed codex-cli tools.

    tools.py check <kind> <tools> <workdir>

The neutral tool names this driver offers are read, shell and edit. check exits 2 when
the list is malformed, omits read or shell (Codex cannot drop its shell), names a tool
the kind lacks, or the workdir holds a symlink resolving outside it or unresolvable;
otherwise it exits 0. An adopted native run's events.jsonl link at exactly
<workdir>/.haring/runs/<job>/agents/<run>/events.jsonl is not refused when the meta
beside it is a regular file naming the same target and the target is a .jsonl file in
~/.claude, ~/.codex or ~/.copilot, or in CODEX_HOME or COPILOT_HOME when set. Start maps
a kept list without edit to Codex's read-only sandbox.
"""
import os, sys

HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
import haring_tools

NEUTRAL = ("read", "shell", "edit")
KIND_NEUTRAL = {
    "worker": ("read", "shell", "edit"),
    "qa": ("read", "shell"),
    "challenger": ("read", "shell"),
    "supervisor": ("read", "shell", "edit"),
    "chief": ("read", "shell"),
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
            raise Refused(f"unknown tool name: {name} (known: read, shell, edit)")
        chosen.add(name)
    return [name for name in NEUTRAL if name in chosen]


def check(kind, text, workdir):
    if kind not in KIND_NEUTRAL:
        raise Refused(f"unknown kind: {kind}")
    kept = parse_tools(text)
    missing = [name for name in ("read", "shell") if name not in kept]
    if missing:
        raise Refused(
            "the codex-cli driver needs read and shell in --tools because Codex cannot "
            f"drop its shell (missing: {', '.join(missing)})")
    allowed = KIND_NEUTRAL[kind]
    lacking = [name for name in kept if name not in allowed]
    if lacking:
        raise Refused(f"the {kind} kind lacks kept tool(s): {', '.join(lacking)}")
    problem = haring_tools.workdir_symlink_problem(workdir)
    if problem:
        raise Refused(problem)
    return kept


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
