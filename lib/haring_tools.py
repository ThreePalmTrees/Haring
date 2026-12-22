"""Shared checks and path lists for worker runs.

    haring_tools.workdir_symlink_problem(workdir)
    haring_tools.private_roots()

workdir_symlink_problem returns None when every symlink under workdir resolves to
workdir or below it, or the refusal sentence when one resolves outside or cannot be
resolved. private_roots lists the folders and history files every harness must keep
out of a worker's reach.
"""
import os


def antigravity_data_dir():
    override = os.environ.get("HARING_ANTIGRAVITY_HOME") or ""
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(os.path.expanduser("~"), ".local", "share", "haring-antigravity")


def private_roots():
    home = os.path.expanduser("~")
    roots = [
        os.path.join(home, ".ssh"),
        os.path.join(home, ".aws"),
        os.path.join(home, ".config", "gcloud"),
        os.path.join(home, ".zsh_history"),
        os.path.join(home, ".bash_history"),
        os.path.join(home, ".claude"),
        os.path.join(home, ".codex"),
        os.path.join(home, ".copilot"),
        os.path.join(home, ".gemini"),
        antigravity_data_dir(),
    ]
    for name in ("CODEX_HOME", "COPILOT_HOME"):
        value = os.environ.get(name) or ""
        if value:
            roots.append(os.path.abspath(os.path.expanduser(value)))
    return [os.path.normpath(root) for root in roots]


def workdir_symlink_problem(workdir):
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
        return f"could not scan workdir {workdir}: {exc}"
    if not bad:
        return None
    shown = ", ".join(f"{rel} -> {target or 'unresolvable'}" for rel, target in bad[:5])
    more = f", and {len(bad) - 5} more" if len(bad) > 5 else ""
    noun = "symlink" if len(bad) == 1 else "symlinks"
    return (f"workdir {workdir} has {len(bad)} {noun} resolving outside it or "
            f"unresolvable: {shown}{more}")
