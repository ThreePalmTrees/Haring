"""Shared live delivery for haring-say and haring-agent queue say.

`deliver(run, message, meta)` posts one message into a run's live session with the
worker's steer program and appends it to said.jsonl with the moment it landed. It raises
SayError when the run already reported, has no steer program, is not running, has no
session, or the program refuses the message. bin/haring-say and the queue's answer and
steering commands both call it, so said.jsonl has one format for every message.
"""
import json, os, subprocess, time

import haring_events

STARTUP_WAIT = 5     # seconds to allow a just-started run to begin listening at all


class SayError(Exception):
    """A message that was not delivered, with the reason shown to the caller."""


def deliver(run, message, meta=None, startup_wait=STARTUP_WAIT):
    """Deliver message to run's live session and append said.jsonl; return its timestamp."""
    if meta is None:
        meta = {}
        try:
            with open(os.path.join(run, "meta")) as f:
                for line in f:
                    key, sep, value = line.rstrip("\n").partition("=")
                    if sep:
                        meta[key] = value.strip()
        except OSError:
            pass
    report = os.path.join(run, "report.json")
    if os.path.exists(report) and os.path.getsize(report):
        raise SayError("this run already finished and reported. There is no worker to say anything to.")
    worker_dir = haring_events.worker_dir(run)
    steer = os.path.join(worker_dir, "steer")
    if not (os.path.isfile(steer) and os.access(steer, os.X_OK)):
        agent = meta.get("agent_id") or ""
        raise SayError("this worker has no steer program; the orchestrator steers it with its own tools"
                       + (f" (agent {agent})" if agent else ""))
    deadline = time.time() + startup_wait
    while True:
        if haring_events.run_alive(run, meta):
            break
        if time.time() > deadline:
            raise SayError(f"no worker is running for {run}")
        time.sleep(0.2)
    session = haring_events.live_session(run)
    if not session:
        raise SayError(f"the worker in {run} has not started its session yet; say it again in a moment.")
    try:
        sent = subprocess.run([steer, session, message], capture_output=True, text=True)
    except OSError as exc:
        raise SayError(f"could not deliver the message: {exc}")
    if sent.returncode != 0:
        raise SayError(sent.stderr.strip() or f"the worker in {run} did not take the message")
    secs, frac = divmod(time.time(), 1)
    when = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(secs)) + ".%03dZ" % (frac * 1000)
    with open(os.path.join(run, "said.jsonl"), "a") as f:
        f.write(json.dumps({"at": when, "content": message}) + "\n")
    return when
