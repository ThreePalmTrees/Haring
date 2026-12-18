#!/usr/bin/env python3
"""Decide when a run has been silent long enough for the watchdog to stop it.

    python3 lib/haring_stall.py check <run> <limit> <now> <checked> <silence> <size> <mtime>

The runner calls `check` every 15 seconds with the current clock.
Silence grows only over observed intervals: an interval longer than OBSERVATION_GAP_SECONDS is an observation gap, so it is not counted and its <run>/gaps line is best effort.
Any change to events.jsonl in size or mtime resets the silence count to zero.
The stop itself stays in the runner: this module only reports when counted silence reaches the limit.
"""
import os, sys
from datetime import datetime

CHECK_SECONDS = 15  # seconds between watchdog checks in run.sh
OBSERVATION_GAP_SECONDS = 4 * CHECK_SECONDS  # four missed 15-second checks
DEFAULT_STALL_SECONDS = 900


def initial_state():
    """The state before the watchdog's first check."""
    return {"checked": None, "silence": 0, "size": None, "mtime": None, "stop": False}


def _events_sig(run):
    """The size and mtime_ns of events.jsonl, or None when it does not exist."""
    try:
        st = os.stat(os.path.join(run, "events.jsonl"))
    except OSError:
        return None
    return st.st_size, st.st_mtime_ns


def _iso_local(when):
    """Epoch seconds as local ISO time without a UTC offset."""
    return datetime.fromtimestamp(when).strftime("%Y-%m-%dT%H:%M:%S")


def check(run, state, now, limit=DEFAULT_STALL_SECONDS):
    """One watchdog check at epoch time now; return the next state.

    state carries checked, silence, size and mtime from the previous check.
    A change in events.jsonl's size or mtime resets silence to zero.
    An interval over OBSERVATION_GAP_SECONDS is not counted, and its <run>/gaps line is best effort.
    The returned state's stop is True once counted silence reaches limit.
    """
    previous = state.get("checked")
    silence = state.get("silence", 0)
    seen = _events_sig(run)
    size = None if seen is None else seen[0]
    mtime = None if seen is None else seen[1]
    first_sighting = state.get("size") is None
    changed = seen is not None and (
        first_sighting or size != state.get("size") or mtime != state.get("mtime")
    )
    elapsed = None if previous is None else now - previous
    gap = elapsed is not None and elapsed > OBSERVATION_GAP_SECONDS
    if gap:
        try:
            with open(os.path.join(run, "gaps"), "a") as f:
                f.write(f"from={_iso_local(previous)} to={_iso_local(now)}\n")
        except OSError:
            pass
    if changed:
        silence = 0
    elif seen is not None and elapsed is not None and not gap and elapsed >= 0:
        silence += elapsed
    return {
        "checked": now,
        "silence": silence,
        "size": size,
        "mtime": mtime,
        "stop": seen is not None and silence >= limit,
    }


def _number(text):
    """Parse a CLI number, preserving integers when there is no decimal point."""
    if text == "-":
        return None
    try:
        return int(text)
    except ValueError:
        return float(text)


def _text(value):
    return "-" if value is None else str(value)


if __name__ == "__main__":
    if len(sys.argv) != 9 or sys.argv[1] != "check":
        print("usage: haring_stall.py check <run> <limit> <now> "
              "<checked> <silence> <size> <mtime>", file=sys.stderr)
        sys.exit(2)
    run, limit_arg, now_arg, checked_arg, silence_arg, size_arg, mtime_arg = sys.argv[2:]
    initial = {
        "checked": _number(checked_arg),
        "silence": _number(silence_arg) or 0,
        "size": _number(size_arg),
        "mtime": _number(mtime_arg),
    }
    result = check(run, initial, _number(now_arg), _number(limit_arg))
    status = "stop" if result["stop"] else "wait"
    print(" ".join(_text(result[key]) for key in ("checked", "silence", "size", "mtime"))
          + " " + status)
