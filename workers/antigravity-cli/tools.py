#!/usr/bin/env python3
"""tools — check narrowed antigravity-cli tools and record a session's kept set.

    tools.py check <kind> <tools> <workdir>

The neutral tool names this driver offers are read, shell and edit. check exits 2 when
the list is malformed, names a tool the kind lacks, or the workdir holds a symlink
resolving outside it or unresolvable; otherwise it exits 0. An adopted native run's
events.jsonl link at exactly <workdir>/.haring/runs/<job>/agents/<run>/events.jsonl is
not refused when the meta beside it is a regular file naming the same target and the
target is a .jsonl file in ~/.claude, ~/.codex or ~/.copilot, or in CODEX_HOME or
COPILOT_HOME when set. Start uses the same helpers
to build the narrowed agent file and to record the kept set per session in the data
folder.
"""
import json, os, sys

HERE = os.path.dirname(os.path.realpath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
LIB = os.path.join(os.path.dirname(os.path.dirname(HERE)), "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
import common
import haring_tools

NEUTRAL = ("read", "shell", "edit")
AGENT_TOOLS = {
    "read": ("read_file",),
    "shell": ("run_command",),
    "edit": ("write_file", "edit_file"),
}
KIND_NEUTRAL = {
    "worker": ("read", "shell", "edit"),
    "qa": ("read", "shell"),
    "challenger": ("read", "shell"),
    "supervisor": ("read", "shell", "edit"),
    "chief": ("read", "shell"),
    "respondent": (),
}
RECORDS = common.RECORDS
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
    allowed = KIND_NEUTRAL[kind]
    lacking = [name for name in kept if name not in allowed]
    if lacking:
        raise Refused(f"the {kind} kind lacks kept tool(s): {', '.join(lacking)}")
    problem = haring_tools.workdir_symlink_problem(workdir)
    if problem:
        raise Refused(problem)
    return kept


def allowed_antigravity(kind, kept):
    neutral = KIND_NEUTRAL[kind] if kept is None else kept
    out = set()
    for name in neutral:
        out.update(AGENT_TOOLS[name])
    return out


def agent_name(kind, kept):
    if kind == "respondent":
        return "haring-respondent"
    return f"haring-{kind}-" + "-".join(kept)


def agent_path(kind, kept):
    return os.path.join(common.data_dir(), "config", "agents",
                        agent_name(kind, kept) + ".md")


def agent_text(kind, kept):
    with open(common.agent_source(kind), encoding="utf-8") as f:
        source = f.read()
    body = ""
    if source.startswith("---\n"):
        end = source.find("\n---\n", 4)
        if end != -1:
            body = source[end + 5:]
    description = (f"Haring {kind} started through workers/antigravity-cli with tools "
                   f"{' '.join(kept)}.")
    lines = ["---", f"name: {agent_name(kind, kept)}", f"description: {description}",
             "model: inherit", "tools:"]
    for name in kept:
        for tool in AGENT_TOOLS[name]:
            lines.append(f"  - {tool}")
    lines.append("---")
    if body and not body.startswith("\n"):
        body = "\n" + body
    return "\n".join(lines) + "\n" + body


def ensure_agent(kind, kept):
    name = agent_name(kind, kept)
    common.write_if_changed(agent_path(kind, kept), agent_text(kind, kept))
    return name


def record_path(session):
    return common.record_path(session)


def marker_path(session):
    return common.marker_path(session)


def write_record(session, kept):
    folder = os.path.dirname(record_path(session))
    os.makedirs(folder, exist_ok=True)
    common.write_json_atomic(record_path(session), {"tools": list(kept)})
    common.write_json_atomic(marker_path(session), {"narrowed": True})


def read_record(session):
    if not common.valid_session(session):
        raise Refused(f"invalid session id: {session}")
    path = record_path(session)
    if not os.path.lexists(path):
        if os.path.lexists(marker_path(session)):
            raise Refused(f"cannot read the kept tools record for session {session} at "
                          f"{path}: record file is missing")
        return None
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise Refused(f"cannot read the kept tools record for session {session} at "
                      f"{path}: {exc}")
    values = data.get("tools") if isinstance(data, dict) else None
    if (not isinstance(values, list) or not values
            or not all(isinstance(value, str) for value in values)):
        raise Refused(f"cannot read the kept tools record for session {session} at {path}")
    try:
        return parse_tools(",".join(values))
    except Refused as exc:
        raise Refused(f"cannot read the kept tools record for session {session} at "
                      f"{path}: {exc}")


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
