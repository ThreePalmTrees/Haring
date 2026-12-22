"""Shared helpers for the antigravity-cli worker.

The data folder, the harness-side agent and settings files, the private read paths and
the mailbox that steer and stop use all have one definition here.
"""
import json, os, re, shutil, sys, tempfile, time, uuid

HERE = os.path.dirname(os.path.realpath(__file__))
HARING = os.path.dirname(os.path.dirname(HERE))
KINDS = ("worker", "qa", "challenger", "chief", "supervisor", "respondent")
RECORDS = "haring-sessions"


def data_dir():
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
        data_dir(),
    ]
    for name in ("CODEX_HOME", "COPILOT_HOME"):
        value = os.environ.get(name) or ""
        if value:
            roots.append(os.path.abspath(os.path.expanduser(value)))
    return [os.path.normpath(root) for root in roots]


def settings_text():
    dirs = []
    files = []
    for root in private_roots():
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


def valid_session(session):
    return bool(session) and re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", session) is not None


def mailbox_parent():
    return os.path.join(data_dir(), "haring-mailbox")


def mailbox_dir(session):
    return os.path.join(mailbox_parent(), session)


def create_mailbox(session):
    parent = mailbox_parent()
    os.makedirs(parent, mode=0o700, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    path = mailbox_dir(session)
    if os.path.islink(path) or (os.path.exists(path) and not os.path.isdir(path)):
        os.unlink(path)
    if os.path.isdir(path):
        for name in os.listdir(path):
            entry = os.path.join(path, name)
            try:
                if os.path.isdir(entry) and not os.path.islink(entry):
                    shutil.rmtree(entry)
                else:
                    os.unlink(entry)
            except OSError:
                pass
    else:
        os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def remove_mailbox(session):
    parent = mailbox_parent()
    path = os.path.join(parent, session)
    if os.path.islink(path) or os.path.isfile(path):
        try:
            os.unlink(path)
        except OSError:
            pass
    elif os.path.isdir(path):
        shutil.rmtree(path, ignore_errors=True)
    try:
        os.rmdir(parent)
    except OSError:
        pass


def write_json_atomic(path, value):
    parent = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".haring-", dir=parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(value, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def post_request(session, kind, payload):
    """Write a steer or stop request into a live session's mailbox."""
    folder = mailbox_dir(session)
    if not os.path.isdir(folder):
        return None, None
    reqid = f"{os.getpid()}-{uuid.uuid4().hex}"
    name = f"{kind}-{reqid}.json"
    path = os.path.join(folder, name)
    try:
        write_json_atomic(path, payload)
    except OSError:
        return None, None
    return reqid, path


def wait_ack(session, reqid, timeout):
    """Wait for start's answer to a mailbox request.

    Returns (state, value): state is "ack" with the decoded answer, "gone" when the
    mailbox disappeared, or "timeout". An answer file is removed after it is read.
    """
    folder = mailbox_dir(session)
    ack = os.path.join(folder, f"ack-{reqid}.json")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with open(ack) as f:
                value = json.load(f)
            try:
                os.remove(ack)
            except OSError:
                pass
            return "ack", value
        except (OSError, ValueError):
            pass
        if not os.path.isdir(folder):
            return "gone", None
        time.sleep(0.05)
    return "timeout", None


def names_private_path(text):
    if text is None:
        return False
    text = str(text)
    if not text:
        return False
    for root in private_roots():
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
    for root in private_roots():
        root_real = os.path.realpath(root)
        if real == root_real or real.startswith(root_real + os.sep):
            return True
    return False


def outside_workdir(path, workdir):
    real = resolved_path(path, workdir)
    base = os.path.realpath(workdir)
    return not (real == base or real.startswith(base + os.sep))
