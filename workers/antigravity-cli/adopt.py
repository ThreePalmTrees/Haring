"""Adoption of Antigravity CLI subagents as haring runs.

Antigravity CLI is an orchestrator here, but Haring has no native Antigravity subagent
driver: agent files cannot hold the saved model and effort. This module adopts nothing, so
the watcher loads it under an Antigravity orchestrator and reports no adopted subagents.

bin/haring-watch loads this module for an Antigravity CLI orchestrator alone and calls
session() once, before_scan() every one-second look, adopt() after every scan, finish()
for an ended run, and grown() and reopen() for a continued run.
"""


def session():
    """The Antigravity CLI session this watcher adopts from, or "" because it adopts nothing."""
    return ""


def before_scan(project, settled):
    """Nothing to read or mirror before the scan."""


def adopt(project, known):
    """No Antigravity subagent is adopted."""
    return []


def finish(run, meta):
    """No Antigravity run is adopted, so there is nothing to make whole."""
    return True


def grown(run, meta):
    """No Antigravity subagent is followed for a continued turn."""
    return False


def reopen(run, meta):
    """No Antigravity subagent is reopened."""
    return True
