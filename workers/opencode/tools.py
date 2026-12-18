#!/usr/bin/env python3
"""tools — check or install a narrowed OpenCode session's permissions.

    tools.py check <kind> <tools> <workdir>
    tools.py create <kind> <tools> <session> <workdir>
    tools.py fork <session>
    tools.py fork <session> <kind> <tools> <workdir>
    tools.py instructions <workdir>

A narrowed run keeps only the neutral tools named in the comma list, mapped to OpenCode
actions read, glob, grep, shell and edit. Its session rules start with deny "*" "*" and
allow each kept action with "*", then copy every inherited rule from the haring-<kind>
agent whose effect is not allow and whose action matches a kept action. The session
therefore can only remove tools and inherited path denies still win. `check` refuses
before launch when the inherited rules deny a kept tool for resource "*"; `create`
creates the session, then reads it back and stops if the stored rules differ from what
was sent. Every narrowed check, create and fork refuses a workdir holding a symlink whose
target, existing or not, resolves outside the workdir or cannot be resolved. `fork` with kind and tools
builds fresh rules from that agent's current rules, forks through the API, applies the
rules and reads them back. `fork` without tools prints nothing for an unnarrowed session
and refuses a session that stores permissions. `instructions` refuses a workdir whose
tree holds a file or folder named AGENTS.md, or whose root or ancestors up to $HOME (or
/ outside $HOME) hold AGENTS.md, opencode.json, opencode.jsonc or .opencode, compared
case-insensitively; the tree walk does not follow symlinks. Exits 2 when called wrongly
or when a tool, symlink, instruction path or continuation is refused, and 1 when an
agent rule list or session cannot be read, created or forked.
"""
import fnmatch, json, os, sys, urllib.parse
import api

NEUTRAL = {"read": "read", "glob": "glob", "grep": "grep", "shell": "shell", "edit": "edit"}


class Refused(Exception):
    pass


class Failed(Exception):
    pass


def one_line(text):
    return " ".join(str(text).split())[:300]


def parse_tools(text):
    if not text:
        raise Refused("--tools needs a non-empty comma list of tool names")
    kept = []
    for name in text.split(","):
        if not name:
            raise Refused("--tools has an empty tool name")
        if name not in NEUTRAL:
            raise Refused(f"unknown tool name: {name} (known: read, glob, grep, shell, edit)")
        if name not in kept:
            kept.append(name)
    return kept


def agent_rules(kind, workdir):
    workdir = os.path.abspath(workdir)
    query = urllib.parse.quote(workdir, safe="")
    # Listing agents waits for a location's plugins to finish activating. Asking for one
    # agent directly does not, so a location's first request can still lack the agent.
    ok, answer = api.opencode_api("GET", f"/api/agent?location%5Bdirectory%5D={query}")
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not read the agent list for {workdir}: {reason}")
    path = f"/api/agent/haring-{kind}?location%5Bdirectory%5D={query}"
    ok, answer = api.opencode_api("GET", path)
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not read the rules for haring-{kind}: {reason}")
    try:
        payload = json.loads(answer)
    except ValueError:
        raise Failed(f"could not read the rules for haring-{kind}: {one_line(answer)}")
    data = payload.get("data") if isinstance(payload, dict) else None
    rules = data.get("permissions") if isinstance(data, dict) else None
    if not isinstance(rules, list):
        raise Failed(f"could not read the rules for haring-{kind}: no permissions list")
    parsed = []
    for rule in rules:
        if (not isinstance(rule, dict)
                or not isinstance(rule.get("action"), str)
                or not isinstance(rule.get("resource"), str)
                or rule.get("effect") not in ("allow", "deny", "ask")):
            raise Failed(f"could not read the rules for haring-{kind}: malformed rule")
        parsed.append({"action": rule["action"], "resource": rule["resource"],
                       "effect": rule["effect"]})
    return parsed


def refused_tools(kept, rules):
    denied = []
    for name in kept:
        action = NEUTRAL[name]
        effect = "ask"
        for rule in rules:
            if (fnmatch.fnmatchcase(action, rule["action"])
                    and fnmatch.fnmatchcase("*", rule["resource"])):
                effect = rule["effect"]
        if effect == "deny":
            denied.append(name)
    return denied


def session_rules(kept, inherited):
    actions = [NEUTRAL[name] for name in kept]
    rules = [{"action": "*", "resource": "*", "effect": "deny"}]
    for action in actions:
        rules.append({"action": action, "resource": "*", "effect": "allow"})
    for rule in inherited:
        if rule["effect"] != "allow" and any(fnmatch.fnmatchcase(a, rule["action"]) for a in actions):
            rules.append(dict(rule))
    return rules


def create_session(kind, session, workdir, rules):
    workdir = os.path.abspath(workdir)
    ok, answer = api.opencode_api("POST", "/api/session", {
        "id": session,
        "agent": f"haring-{kind}",
        "location": {"directory": workdir},
        "permissions": rules,
    })
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not create the narrowed session: {reason}")
    ok, answer = api.opencode_api("GET", f"/api/session/{session}")
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not read the narrowed session {session}: {reason}")
    try:
        payload = json.loads(answer)
    except ValueError:
        raise Failed(f"could not read the narrowed session {session}: {one_line(answer)}")
    data = payload.get("data") if isinstance(payload, dict) else None
    stored = data.get("permissions") if isinstance(data, dict) else None
    if stored != rules:
        raise Failed(f"the narrowed session {session} stored permissions that differ from what was sent")


def valid_rules(rules):
    return isinstance(rules, list) and all(
        isinstance(rule, dict)
        and isinstance(rule.get("action"), str)
        and isinstance(rule.get("resource"), str)
        and rule.get("effect") in ("allow", "deny", "ask")
        for rule in rules)


def refuse_external_links(workdir):
    root = os.path.abspath(workdir)
    base = os.path.realpath(root)
    bad = []
    stack = [root]
    try:
        while stack:
            directory = stack.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    path = entry.path
                    if entry.is_symlink():
                        rel = os.path.relpath(path, root)
                        try:
                            target = os.path.realpath(path)
                        except OSError:
                            bad.append((rel, None))
                            continue
                        prefix = base.rstrip(os.sep) + os.sep
                        if target != base and not target.startswith(prefix):
                            bad.append((rel, target))
                    elif entry.is_dir(follow_symlinks=False):
                        stack.append(path)
    except OSError as exc:
        raise Refused(f"could not scan workdir {workdir}: {exc}")
    if bad:
        shown = ", ".join(f"{rel} -> {target or 'unresolvable'}" for rel, target in bad[:5])
        more = f", and {len(bad) - 5} more" if len(bad) > 5 else ""
        noun = "symlink" if len(bad) == 1 else "symlinks"
        raise Refused(
            f"workdir {workdir} has {len(bad)} {noun} resolving outside it or unresolvable: "
            f"{shown}{more}")


def refuse_instructions(workdir):
    root = os.path.realpath(workdir)
    home = os.path.realpath(os.path.expanduser("~"))
    under_home = root == home or root.startswith(home.rstrip(os.sep) + os.sep)
    stop = home if under_home else os.sep
    config_names = {"opencode.json", "opencode.jsonc", ".opencode"}
    bad = []
    try:
        stack = [root]
        while stack:
            directory = stack.pop()
            with os.scandir(directory) as entries:
                for entry in entries:
                    if entry.name.lower() == "agents.md":
                        bad.append(entry.path)
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
        directory = root
        while True:
            with os.scandir(directory) as entries:
                for entry in entries:
                    name = entry.name.lower()
                    if name in config_names or (directory != root and name == "agents.md"):
                        bad.append(entry.path)
            if directory == stop:
                break
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent
    except OSError as exc:
        raise Refused(f"could not scan workdir {workdir}: {exc}")
    if bad:
        bad.sort(key=lambda path: os.path.relpath(path, root))
        shown = ", ".join(os.path.relpath(path, root) for path in bad[:5])
        more = f", and {len(bad) - 5} more" if len(bad) > 5 else ""
        noun = "path" if len(bad) == 1 else "paths"
        raise Refused(
            f"workdir {workdir} has {len(bad)} instruction or configuration {noun} "
            f"OpenCode would load: {shown}{more}")


def narrowed_rules(kind, text, workdir):
    kept = parse_tools(text)
    refuse_external_links(workdir)
    inherited = agent_rules(kind, workdir)
    denied = refused_tools(kept, inherited)
    if denied:
        raise Refused(
            f'the inherited rules for kind {kind} deny kept tool(s) '
            f'{", ".join(denied)} for resource "*"')
    return session_rules(kept, inherited)


def fork_session(parent):
    ok, answer = api.opencode_api("GET", f"/api/session/{parent}")
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not read the session to continue {parent}: {reason}")
    try:
        payload = json.loads(answer)
    except ValueError:
        raise Failed(f"could not read the session to continue {parent}: {one_line(answer)}")
    data = payload.get("data") if isinstance(payload, dict) else None
    rules = data.get("permissions") if isinstance(data, dict) else None
    if rules is None or rules == []:
        return None
    if not valid_rules(rules):
        raise Failed(f"could not read the permissions of session {parent}")
    raise Refused(f"session {parent} has narrowed permissions; pass --tools to continue it")


def fork_with_rules(parent, rules):
    ok, answer = api.opencode_api("POST", f"/api/session/{parent}/fork", {})
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not fork session {parent}: {reason}")
    try:
        payload = json.loads(answer)
    except ValueError:
        raise Failed(f"could not read the fork of {parent}: {one_line(answer)}")
    data = payload.get("data") if isinstance(payload, dict) else None
    forked = data.get("id") if isinstance(data, dict) else None
    if not isinstance(forked, str) or not forked:
        raise Failed(f"could not read the new session id for the fork of {parent}")
    ok, answer = api.opencode_api("PATCH", f"/api/session/{forked}", {"permissions": rules})
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not apply the narrowed rules to fork {forked}: {reason}")
    ok, answer = api.opencode_api("GET", f"/api/session/{forked}")
    if not ok:
        reason = one_line(answer) or "the OpenCode server did not answer"
        raise Failed(f"could not read back fork {forked}: {reason}")
    try:
        payload = json.loads(answer)
    except ValueError:
        raise Failed(f"could not read back fork {forked}: {one_line(answer)}")
    data = payload.get("data") if isinstance(payload, dict) else None
    stored = data.get("permissions") if isinstance(data, dict) else None
    if stored != rules:
        raise Failed(f"fork {forked} stored permissions that differ from what was sent")
    return forked


def main(argv):
    if len(argv) == 2 and argv[0] == "instructions":
        prefix = "haring-agent: "
        try:
            refuse_instructions(argv[1])
        except Refused as exc:
            print(prefix + str(exc), file=sys.stderr)
            return 2
        return 0
    if len(argv) == 2 and argv[0] == "fork":
        try:
            forked = fork_session(argv[1])
        except Refused as exc:
            print("start: " + str(exc), file=sys.stderr)
            return 2
        except Failed as exc:
            print("start: " + str(exc), file=sys.stderr)
            return 1
        if forked:
            print(forked)
        return 0
    if len(argv) == 5 and argv[0] == "fork":
        try:
            parent, kind, text, workdir = argv[1:]
            rules = narrowed_rules(kind, text, workdir)
            forked = fork_with_rules(parent, rules)
        except Refused as exc:
            print("start: " + str(exc), file=sys.stderr)
            return 2
        except Failed as exc:
            print("start: " + str(exc), file=sys.stderr)
            return 1
        print(forked)
        return 0
    if len(argv) == 4 and argv[0] == "check":
        prefix = "haring-agent: "
        try:
            kind, text, workdir = argv[1:]
            narrowed_rules(kind, text, workdir)
        except Refused as exc:
            print(prefix + str(exc), file=sys.stderr)
            return 2
        except Failed as exc:
            print(prefix + str(exc), file=sys.stderr)
            return 1
        return 0
    if len(argv) == 5 and argv[0] == "create":
        prefix = "start: "
        try:
            kind, text, session, workdir = argv[1:]
            create_session(kind, session, workdir, narrowed_rules(kind, text, workdir))
        except Refused as exc:
            print(prefix + str(exc), file=sys.stderr)
            return 2
        except Failed as exc:
            print(prefix + str(exc), file=sys.stderr)
            return 1
        return 0
    print("usage: tools.py check <kind> <tools> <workdir>\n"
          "       tools.py create <kind> <tools> <session> <workdir>\n"
          "       tools.py fork <session>\n"
          "       tools.py fork <session> <kind> <tools> <workdir>\n"
          "       tools.py instructions <workdir>", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
