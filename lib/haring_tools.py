"""Shared checks and path lists for worker runs.

    haring_tools.workdir_symlink_problem(workdir)
    haring_tools.private_roots()

workdir_symlink_problem returns None when every symlink under workdir resolves to
workdir or below it, or the refusal sentence when one resolves outside or cannot be
resolved. One outside link is accepted: a run's events.jsonl at exactly
<workdir>/.haring/runs/<job>/agents/<run>/events.jsonl, when the meta beside it is a
regular file whose transcript value resolves to the same target, and the target ends in
.jsonl inside the home folder's .claude, .codex or .copilot, or inside CODEX_HOME or
COPILOT_HOME when set. That is how an adopted native run reads its own transcript.
private_roots lists the folders and history files every harness must keep out of a
worker's reach.
"""
import os, stat


def _adopted_transcript_roots():
    """Folders holding the transcripts adopted native runs link from events.jsonl."""
    home = os.path.expanduser("~")
    roots = [os.path.join(home, name) for name in (".claude", ".codex", ".copilot")]
    for name in ("CODEX_HOME", "COPILOT_HOME"):
        value = os.environ.get(name) or ""
        if value:
            roots.append(os.path.abspath(os.path.expanduser(value)))
    return [os.path.realpath(root) for root in roots]


def _adopted_events_link(root, path, target):
    """Whether an outside symlink is an adopted native run's events.jsonl link."""
    rel = os.path.relpath(path, root)
    parts = rel.split(os.sep)
    if (len(parts) != 6 or parts[0] != ".haring" or parts[1] != "runs"
            or not parts[2] or parts[3] != "agents" or not parts[4]
            or parts[5] != "events.jsonl"):
        return False
    meta = os.path.join(os.path.dirname(path), "meta")
    try:
        if not stat.S_ISREG(os.lstat(meta).st_mode):
            return False
        fields = {}
        with open(meta) as f:
            for line in f:
                key, sep, value = line.rstrip("\n").partition("=")
                if not sep:
                    continue
                value = value.strip()
                if len(value) > 1 and value[0] == value[-1] == "'":
                    value = value[1:-1]
                fields[key] = value
        transcript = fields.get("transcript") or ""
    except (OSError, UnicodeDecodeError):
        return False
    if not transcript:
        return False
    if not os.path.isabs(transcript):
        transcript = os.path.join(os.path.dirname(meta), transcript)
    try:
        if os.path.realpath(transcript) != target:
            return False
    except OSError:
        return False
    if not target.endswith(".jsonl"):
        return False
    for folder in _adopted_transcript_roots():
        if target.startswith(folder.rstrip(os.sep) + os.sep):
            return True
    return False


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
                            if not _adopted_events_link(root, path, target):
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
