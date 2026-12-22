"""Queue request bridge for headless codex-cli supervisors.

The codex-cli driver runs `codex exec` inside Codex's sandbox while `start` stays outside
it. A supervisor's `haring-agent queue ...` call inside the sandbox writes a JSON request
file in its run folder; the start process's bridge runs the same queue command with the
supervisor's environment and writes a JSON response. Clients wait for the response and
fail clearly when that start program is gone.

    python3 lib/haring_codex_queue.py client <run-folder> queue ...

Request files live directly in the run folder as queue-request-<id>.json and responses as
queue-response-<id>.json. Only a JSON list whose first argument is `queue` is accepted;
the command runs directly from the list, never through a shell.
"""
import errno, fcntl, json, os, subprocess, sys, threading, time, uuid

HERE = os.path.dirname(os.path.realpath(__file__))
HARING = os.path.dirname(HERE)
BRIDGE_ENV = "HARING_CODEX_QUEUE_BRIDGE"
LOCK_NAME = "queue-bridge.lock"
ALIVE_NAME = "queue-bridge.alive"
REQUEST_PREFIX = "queue-request-"
RESPONSE_PREFIX = "queue-response-"
POLL_SECONDS = 0.05
GONE_MESSAGE = ("haring-agent: refused — the codex-cli supervisor start program is gone; "
                "queue commands cannot run.")


class BridgeError(Exception):
    pass


def canonical(path):
    return os.path.realpath(os.path.abspath(path))


def haring_agent():
    return os.path.join(HARING, "bin", "haring-agent")


def remove_stale(run_dir):
    """Remove request and response files left by an earlier start of this run."""
    try:
        names = os.listdir(run_dir)
    except OSError:
        return
    for name in names:
        if name.startswith(REQUEST_PREFIX) or name.startswith(RESPONSE_PREFIX):
            try:
                os.unlink(os.path.join(run_dir, name))
            except OSError:
                pass


def atomic_json(path, value):
    directory = os.path.dirname(path)
    base = os.path.basename(path)
    tmp = os.path.join(directory, f".{base}.{os.getpid()}.tmp")
    with open(tmp, "w") as f:
        json.dump(value, f)
        f.write("\n")
    os.replace(tmp, path)


class Server:
    """The start process's queue bridge: watches requests and runs them side by side."""

    def __init__(self, run_dir, env):
        self.run_dir = canonical(run_dir)
        self.lock_path = os.path.join(self.run_dir, LOCK_NAME)
        self.alive_path = os.path.join(self.run_dir, ALIVE_NAME)
        self.env = dict(env)
        self.env.pop(BRIDGE_ENV, None)
        self.env.setdefault("HARING_NESTED", self.run_dir)
        self.stop_event = threading.Event()
        self.lock_fd = None
        self.thread = None
        self.seen = set()

    def start(self):
        os.makedirs(self.run_dir, exist_ok=True)
        self.lock_fd = os.open(self.lock_path, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            os.close(self.lock_fd)
            self.lock_fd = None
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                raise BridgeError("another codex-cli supervisor start is already serving "
                                  f"this run: {self.run_dir}")
            raise
        remove_stale(self.run_dir)
        try:
            with open(self.alive_path, "w") as f:
                f.write(f"{os.getpid()}\n")
        except OSError:
            pass
        self.thread = threading.Thread(target=self.scan_loop, daemon=True)
        self.thread.start()
        return self

    def close(self):
        self.stop_event.set()
        if self.thread is not None:
            self.thread.join(timeout=1.0)
        try:
            os.unlink(self.alive_path)
        except OSError:
            pass
        if self.lock_fd is not None:
            try:
                fcntl.flock(self.lock_fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self.lock_fd)
            except OSError:
                pass
            self.lock_fd = None
        try:
            os.unlink(self.lock_path)
        except OSError:
            pass

    def touch_alive(self):
        try:
            with open(self.alive_path, "a"):
                pass
            os.utime(self.alive_path, None)
        except OSError:
            pass

    def scan_loop(self):
        while not self.stop_event.is_set():
            self.touch_alive()
            try:
                names = sorted(os.listdir(self.run_dir))
            except OSError:
                names = []
            for name in names:
                if not name.startswith(REQUEST_PREFIX) or not name.endswith(".json"):
                    continue
                if name in self.seen:
                    continue
                self.seen.add(name)
                path = os.path.join(self.run_dir, name)
                threading.Thread(target=self.handle_request, args=(name, path),
                                 daemon=True).start()
            self.stop_event.wait(POLL_SECONDS)

    def write_response(self, request_name, value):
        request_id = request_name[len(REQUEST_PREFIX):-len(".json")]
        response_path = os.path.join(
            self.run_dir, f"{RESPONSE_PREFIX}{request_id}.json")
        try:
            atomic_json(response_path, value)
        except OSError:
            pass

    def handle_request(self, request_name, path):
        response = {"returncode": 1, "stdout": "", "stderr": ""}
        try:
            try:
                with open(path) as f:
                    request = json.load(f)
            except (OSError, ValueError) as exc:
                response["returncode"] = 2
                response["stderr"] = f"haring-agent: refused — unreadable queue request: {exc}\n"
                self.write_response(request_name, response)
                return
            if not isinstance(request, dict):
                raise BridgeError("request is not a JSON object")
            args = request.get("args")
            folder = request.get("folder")
            if not isinstance(args, list) or not all(isinstance(arg, str) for arg in args):
                response["returncode"] = 2
                response["stderr"] = ("haring-agent: refused — queue request arguments must "
                                      "be a JSON list of strings\n")
                self.write_response(request_name, response)
                return
            if not args or args[0] != "queue":
                response["returncode"] = 2
                response["stderr"] = ("haring-agent: refused — codex-cli supervisor bridge "
                                      "accepts only queue commands\n")
                self.write_response(request_name, response)
                return
            if not isinstance(folder, str) or not folder:
                response["returncode"] = 2
                response["stderr"] = ("haring-agent: refused — queue request has no folder\n")
                self.write_response(request_name, response)
                return
            if not os.path.isdir(folder):
                response["returncode"] = 2
                response["stderr"] = (f"haring-agent: refused — queue request folder is gone: "
                                      f"{folder}\n")
                self.write_response(request_name, response)
                return
            result = subprocess.run([haring_agent(), *args], cwd=folder, env=self.env,
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                    errors="replace")
            response = {"returncode": result.returncode,
                        "stdout": result.stdout or "",
                        "stderr": result.stderr or ""}
        except BridgeError as exc:
            response["returncode"] = 2
            response["stderr"] = f"haring-agent: refused — {exc}\n"
        except Exception as exc:
            response["returncode"] = 1
            response["stderr"] = f"haring-agent: queue request failed: {exc}\n"
        self.write_response(request_name, response)


def server_alive(run_dir):
    """Whether this run's start process still holds the bridge lock."""
    lock_path = os.path.join(run_dir, LOCK_NAME)
    try:
        fd = os.open(lock_path, os.O_RDWR)
    except FileNotFoundError:
        return False
    except OSError:
        # A sandbox that refuses opening the lock still leaves the heartbeat readable.
        alive_path = os.path.join(run_dir, ALIVE_NAME)
        try:
            return time.time() - os.path.getmtime(alive_path) < 5.0
        except OSError:
            return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                return True
            try:
                alive_path = os.path.join(run_dir, ALIVE_NAME)
                return time.time() - os.path.getmtime(alive_path) < 5.0
            except OSError:
                return False
        else:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:
                pass
            return False
    finally:
        os.close(fd)


def request(run_dir, argv):
    """Run one queue command inside the sandbox by asking start's bridge."""
    run_dir = canonical(run_dir) if run_dir else ""
    if not run_dir or not os.path.isdir(run_dir) or not server_alive(run_dir):
        sys.stderr.write(GONE_MESSAGE + "\n")
        return 2
    request_id = uuid.uuid4().hex
    request_name = f"{REQUEST_PREFIX}{request_id}.json"
    request_path = os.path.join(run_dir, request_name)
    response_path = os.path.join(run_dir, f"{RESPONSE_PREFIX}{request_id}.json")
    try:
        atomic_json(request_path, {"args": list(argv), "folder": os.getcwd()})
    except OSError as exc:
        sys.stderr.write(f"haring-agent: refused — could not write queue request: {exc}\n")
        return 2
    while True:
        if os.path.isfile(response_path):
            try:
                with open(response_path) as f:
                    response = json.load(f)
            except (OSError, ValueError) as exc:
                sys.stderr.write(f"haring-agent: refused — unreadable queue response: {exc}\n")
                return 2
            if not isinstance(response, dict):
                sys.stderr.write("haring-agent: refused — malformed queue response\n")
                return 2
            if response.get("stdout"):
                sys.stdout.write(str(response.get("stdout")))
                sys.stdout.flush()
            if response.get("stderr"):
                sys.stderr.write(str(response.get("stderr")))
                sys.stderr.flush()
            try:
                return int(response.get("returncode"))
            except (TypeError, ValueError):
                return 1
        if not server_alive(run_dir):
            sys.stderr.write(GONE_MESSAGE + "\n")
            return 2
        time.sleep(POLL_SECONDS)


def main(argv):
    if len(argv) >= 2 and argv[0] == "client":
        return request(argv[1], argv[2:])
    print("usage: haring_codex_queue.py client <run-folder> queue ...", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
