"""Shared helpers for the antigravity-cli worker.

The data folder, the harness-side agent and settings files, the private read paths and
the folder of the mailbox that steer and stop use all have one definition here.
"""
import json, os, re, sys, tempfile

HERE = os.path.dirname(os.path.realpath(__file__))
HARING = os.path.dirname(os.path.dirname(HERE))
LIB = os.path.join(HARING, "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
import haring_mailbox
import haring_tools
KINDS = ("worker", "qa", "interrogator", "chief", "respondent")
RECORDS = "haring-sessions"


def data_dir():
    override = os.environ.get("HARING_ANTIGRAVITY_HOME") or ""
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(os.path.expanduser("~"), ".local", "share", "haring-antigravity")


def settings_text():
    dirs = []
    files = []
    for root in haring_tools.private_roots():
        if os.path.basename(root) in (".zsh_history", ".bash_history"):
            files.append(root)
        else:
            dirs.append(root)
    deny = [f"read_file({root}/**)" for root in dirs]
    deny += [f"read_file({root})" for root in files]
    return json.dumps({"permissions": {"deny": deny}}, indent=2) + "\n"


def agent_source(kind):
    return os.path.join(HERE, "agents", kind + ".md")


def agent_target(kind):
    return os.path.join(data_dir(), "config", "agents", f"haring-{kind}.md")


def settings_path():
    return os.path.join(data_dir(), "antigravity-cli", "settings.json")


def gemini_copy():
    return os.path.join(data_dir(), "GEMINI.md")


def records_dir():
    return os.path.join(data_dir(), RECORDS)


def record_path(session):
    return os.path.join(records_dir(), session + ".json")


def marker_path(session):
    return os.path.join(records_dir(), session + ".narrowed")


def write_if_changed(path, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    if os.path.isfile(path) and not os.path.islink(path):
        try:
            with open(path, "rb") as f:
                if f.read() == data:
                    return "same"
        except OSError:
            pass
    parent = os.path.dirname(path)
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".haring-", dir=parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o644)
        existed = os.path.exists(path) or os.path.islink(path)
        os.replace(tmp, path)
        return "updated" if existed else "new"
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def install_files():
    """Write settings, all agent files and the GEMINI.md copy when they differ."""
    files = [(settings_path(), settings_text())]
    for kind in KINDS:
        with open(agent_source(kind), "rb") as f:
            files.append((agent_target(kind), f.read()))
    out = []
    for path, data in files:
        out.append((write_if_changed(path, data), path))
    source = os.path.join(os.path.expanduser("~"), ".gemini", "GEMINI.md")
    if os.path.isfile(source):
        with open(source, "rb") as f:
            body = f.read()
        out.append((write_if_changed(gemini_copy(), body), gemini_copy()))
    elif os.path.lexists(gemini_copy()):
        os.remove(gemini_copy())
        out.append(("removed", gemini_copy()))
    else:
        out.append(("skip", gemini_copy()))
    return out


def remove_files():
    out = []
    paths = [settings_path(), gemini_copy()]
    paths += [agent_target(kind) for kind in KINDS]
    for kind in KINDS:
        folder = os.path.dirname(agent_target(kind))
        if not os.path.isdir(folder):
            continue
        prefix = f"haring-{kind}-"
        for name in sorted(os.listdir(folder)):
            if not (name.startswith(prefix) and name.endswith(".md")):
                continue
            parts = name[len(prefix):-3].split("-")
            if parts and all(p in ("read", "shell", "edit") for p in parts) \
                    and len(set(parts)) == len(parts):
                paths.append(os.path.join(folder, name))
    for path in paths:
        if os.path.lexists(path):
            try:
                os.remove(path)
                out.append(("removed", path))
            except OSError as exc:
                out.append((f"error: {exc}", path))
        else:
            out.append(("absent", path))
    return out


valid_session = haring_mailbox.valid_session
write_json_atomic = haring_mailbox.write_json_atomic


def mailbox_parent():
    return os.path.join(data_dir(), "haring-mailbox")


def create_mailbox(session):
    return haring_mailbox.create(mailbox_parent(), session)


def remove_mailbox(session):
    haring_mailbox.remove(mailbox_parent(), session)


def names_private_path(text):
    if text is None:
        return False
    text = str(text)
    if not text:
        return False
    for root in haring_tools.private_roots():
        if root in text:
            return True
        real = os.path.realpath(root)
        if real != root and real in text:
            return True
    for env in ("CODEX_HOME", "COPILOT_HOME", "HARING_ANTIGRAVITY_HOME"):
        if os.environ.get(env) and env in text:
            return True
    markers = ("/.config/gcloud", "/.zsh_history", "/.bash_history")
    for marker in markers:
        if marker in text:
            return True
    if re.search(r"(?<![A-Za-z0-9._-])haring-antigravity(?![A-Za-z0-9._-])", text):
        return True
    if re.search(r"(?<![A-Za-z0-9_-])\.(?:ssh|aws|claude|codex|copilot|gemini)"
                 r"(?![A-Za-z0-9_-])", text):
        return True
    if re.search(r"(?<![A-Za-z0-9_-])\.config/gcloud(?![A-Za-z0-9_-])", text):
        return True
    return False


def resolved_path(path, workdir):
    value = os.path.expanduser(str(path))
    if not os.path.isabs(value):
        value = os.path.join(workdir, value)
    return os.path.realpath(value)


def path_is_private(path, workdir):
    real = resolved_path(path, workdir)
    for root in haring_tools.private_roots():
        root_real = os.path.realpath(root)
        if real == root_real or real.startswith(root_real + os.sep):
            return True
    return False


def outside_workdir(path, workdir):
    real = resolved_path(path, workdir)
    base = os.path.realpath(workdir)
    return not (real == base or real.startswith(base + os.sep))
