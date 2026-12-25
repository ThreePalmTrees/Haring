#!/usr/bin/env python3
"""Print the Haring watcher recipe when Claude Code reports a compaction.

SessionStart adds this plain text to the orchestrator's context. The skill's frontmatter runs
it only for the compact source, and the script checks that again so another source can
never print it.
"""

import json
import sys

REMINDER = """Haring after compaction: use the supported watcher again.
Start the watcher as one Monitor command with timeout_ms 1800000, not a Bash background task:
  cd <project> && haring-watch --monitor
When the watcher prints its stopping line before Monitor's 30-minute limit, start the same Monitor command again.
Keep stdout and stderr separate.
The watcher exits when the last run it watched ends, even in the middle of a job; start it again before the next launch.
A background Bash watcher or a second watcher in the same project is a leak; a job in another project has its own.
A background Bash haring-watch call is refused by the haring skill's PreToolUse hook.
When the watcher ends, check the background task list and stop only the Haring tasks you started for this job.
For every ordinary background shell, read its completion and check that list before starting the next thing.
Give a noninteractive search a file operand; grep pattern with no file waits on standard input."""


def main():
    try:
        event = json.load(sys.stdin)
    except (ValueError, OSError):
        return 0
    if not isinstance(event, dict):
        return 0
    if event.get("hook_event_name") != "SessionStart" or event.get("source") != "compact":
        return 0
    print(REMINDER)
    return 0


if __name__ == "__main__":
    sys.exit(main())
