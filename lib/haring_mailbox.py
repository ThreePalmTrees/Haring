"""The mailbox through which steer and stop reach a driver's live start program.

A start program that holds its harness's session on a private pipe makes one folder per
session under its driver's mailbox parent. steer and stop write a request file there,
start answers with an ack file, and the folder is gone once the session has ended. The
antigravity-cli and codex-cli drivers use it, each with its own parent folder.
"""
import json, os, re, shutil, sys, tempfile, time, uuid

TIMEOUT = 10.0    # seconds steer and stop wait for the live start's answer
LINGER = 0.3      # seconds an answer stays readable before its mailbox is removed


def valid_session(session):
    return bool(session) and re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]*$", session) is not None


def create(parent, session):
    """Make the session's empty mailbox, readable by this user only, and return its path."""
    os.makedirs(parent, mode=0o700, exist_ok=True)
    try:
        os.chmod(parent, 0o700)
    except OSError:
        pass
    path = os.path.join(parent, session)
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


def remove(parent, session):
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


def requests(folder):
    """The waiting requests as (kind, request id, payload), oldest file name first.

    Each one is removed as it is read, so it is handed out once.
    """
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        return []
    found = []
    for name in names:
        kind, dash, rest = name.partition("-")
        if kind not in ("steer", "stop") or not dash or not rest.endswith(".json"):
            continue
        path = os.path.join(folder, name)
        try:
            with open(path) as f:
                payload = json.load(f)
            os.remove(path)
        except (OSError, ValueError):
            continue
        found.append((kind, rest[:-len(".json")], payload if isinstance(payload, dict) else {}))
    return found


def answer(folder, reqid, error=""):
    """Tell the waiting steer or stop that its request was taken, or why it was not."""
    value = {"ok": False, "error": error} if error else {"ok": True}
    try:
        write_json_atomic(os.path.join(folder, f"ack-{reqid}.json"), value)
    except OSError:
        pass


def post_request(parent, session, kind, payload):
    """Write a steer or stop request into a live session's mailbox."""
    folder = os.path.join(parent, session)
    if not os.path.isdir(folder):
        return None, None
    reqid = f"{os.getpid()}-{uuid.uuid4().hex}"
    path = os.path.join(folder, f"{kind}-{reqid}.json")
    try:
        write_json_atomic(path, payload)
    except OSError:
        return None, None
    return reqid, path


def wait_ack(parent, session, reqid, timeout):
    """Wait for start's answer to a mailbox request.

    Returns (state, value): state is "ack" with the decoded answer, "gone" when the
    mailbox disappeared, or "timeout". An answer file is removed after it is read.
    """
    folder = os.path.join(parent, session)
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


def withdraw(path):
    try:
        os.remove(path)
    except OSError:
        pass


def refusal(value, otherwise):
    """Why the live start refused, or None when it took the request."""
    if isinstance(value, dict) and value.get("ok"):
        return None
    return (value.get("error") if isinstance(value, dict) else "") or otherwise


def steer(argv, parent):
    """The whole steer program: 0 when delivered, 1 with the reason, 2 when called wrongly."""
    if len(argv) != 3:
        print("usage: steer <session> <message>", file=sys.stderr)
        return 2
    session, message = argv[1], argv[2]
    if not valid_session(session):
        print(f"steer: invalid session id: {session}", file=sys.stderr)
        return 2
    reqid, path = post_request(parent, session, "steer", {"message": message})
    if reqid is None:
        print(f"the session {session} is not working any more; its run is ending.",
              file=sys.stderr)
        return 1
    state, value = wait_ack(parent, session, reqid, TIMEOUT)
    if state == "timeout":
        withdraw(path)
        reason = f"the session {session} did not take the message within {int(TIMEOUT)} seconds"
    elif state == "gone":
        reason = f"the session {session} ended before it took the message"
    else:
        reason = refusal(value, f"the session {session} refused the message")
    if reason:
        print(reason, file=sys.stderr)
        return 1
    return 0


def stop(argv, parent):
    """The whole stop program: 0 when stopped or already ended, 1 when not, 2 when called wrongly."""
    if len(argv) != 2:
        print("usage: stop <session>", file=sys.stderr)
        return 2
    session = argv[1]
    if not valid_session(session):
        print(f"stop: invalid session id: {session}", file=sys.stderr)
        return 2
    reqid, path = post_request(parent, session, "stop", {})
    if reqid is None:
        return 0
    state, value = wait_ack(parent, session, reqid, TIMEOUT)
    if state == "gone":
        return 0
    if state == "timeout":
        withdraw(path)
        reason = f"the session {session} did not accept the stop request"
    else:
        reason = refusal(value, f"the session {session} refused the stop request")
    if reason:
        print(reason, file=sys.stderr)
        return 1
    return 0
