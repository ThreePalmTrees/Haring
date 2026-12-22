"""Shared checks for narrowed worker runs.

    haring_tools.workdir_symlink_problem(workdir)

Returns None when every symlink under workdir resolves to workdir or below it, or the
refusal sentence when one resolves outside or cannot be resolved. The scan does not
follow symlinked directories and reports a scan error as a refusal sentence too.
"""
import os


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
