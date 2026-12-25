#!/usr/bin/env python3
"""The one test of whether a heartbeat file was written recently.

    fresh <path>            from Python: haring_live.fresh(path)
    python3 lib/haring_live.py fresh <path>

A file is fresh when it exists and its modification time is less than HEARTBEAT_LIMIT
seconds ago. That is the whole of haring's liveness test: a watcher and a run each keep a
file touched while they live, and anything asking whether one is alive reads the age of
that file instead of signalling a pid or asking ps. A file's age can be read from any
sandbox, while a signal to a process another shell call started is refused by some.

As a command it exits 0 when the file is fresh and 1 when it is not, so a shell caller
tests the exit status. A missing file is not fresh.

The same module writes the stop request: request_stop(run) creates <run>/stopped with at=
and user=, and the run's own runner acts on that file. Writing a file works from any
sandbox, where a signal to a process another shell call started is refused.
"""
import os, sys, time

HEARTBEAT_LIMIT = 5  # seconds a heartbeat file stays fresh after its last write


def fresh(path, limit=HEARTBEAT_LIMIT):
    """True when path exists and was written less than limit seconds ago."""
    try:
        return time.time() - os.path.getmtime(path) < limit
    except OSError:
        return False


def request_stop(run):
    """Ask a run's runner to end it by writing <run>/stopped.

    The marker carries at= and user=, the two lines haring-watch reads to report a stop
    on purpose. It is created exclusively, so a request against a run already asked to
    stop writes nothing and leaves the first time and user standing.
    """
    path = os.path.join(run, "stopped")
    try:
        marker = open(path, "x")
    except FileExistsError:
        return
    with marker:
        marker.write(f"at={time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
        marker.write(f"user={os.environ.get('USER') or '?'}\n")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] != "fresh":
        print("usage: haring_live.py fresh <path>", file=sys.stderr)
        sys.exit(2)
    sys.exit(0 if fresh(sys.argv[2]) else 1)
