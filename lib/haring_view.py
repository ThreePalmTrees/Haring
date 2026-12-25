"""How one moment of the watcher's output fits in one notification.

Under Claude Code's Monitor every stdout line wakes the orchestrator, and lines printed within
200 milliseconds arrive as one notification that is cut at 3,000 characters with the
start kept. So a pass cannot simply print what it found: what one moment prints has to be
chosen before it is printed, with the lines the orchestrator acts on first and the newest steps
next. This module holds that choice — the row one step becomes, the tag a run is named by,
and the share of the notification each run gets. It reads no file and no clock: the caller
passes the moment the rows are stamped with.
"""
import os, shlex

from haring_events import ts_value

# 3,000 is where Claude Code cuts a notification; 2,800 leaves the margin under the cut.
NOTIFY_CHARS = 2800
# 500 is the cap lib/haring_events.py puts on one argument value, so a row reads alike.
ROW_CAP = 500
# A thinking or speech block keeps its last three lines in the live view: the ending of
# a thought is the part that says whether the route is wrong, and three rows leave the
# client's panel room for the steps around it.
LIVE_BLOCK_LINES = 3
# A run whose events.jsonl has not been written for this long has stopped generating
# rather than thinking — a worker generating a thought writes to the file as it goes —
# though a worker running a long command also generates nothing while it waits, and one
# verification command alone ran 120 seconds. The run's own stall guard in bin/haring-agent
# stops it after 900 seconds of silence, so this line gives the orchestrator about twelve
# minutes of warning before the run stops itself.
SILENT_AFTER = 180


def fmt_elapsed(seconds):
    """A length of time as the watcher writes it, "4m07s"."""
    s = max(0, int(seconds))
    return f"{s // 60}m{s % 60:02d}s"


def run_tag(kind, model="", effort="", ordinal=1):
    """The name a run is printed by: its kind, model and effort, plus #n for a repeat.

    model is the bare model name with any provider up to and including the last "/"
    removed; an empty model is "model-unknown". effort is left out when empty. ordinal is
    the run's place by folder name among runs in the same agents/ folder with the same
    kind, model and effort, ended runs included: an ordinal of 2 or more ends the tag
    with #n.
    """
    model = str(model or "").strip().strip("'")
    model = model.rsplit("/", 1)[-1] or "model-unknown"
    parts = [str(kind or "").strip().strip("'"), model]
    effort = str(effort or "").strip().strip("'")
    if effort:
        parts.append(effort)
    tag = "-".join(parts)
    return f"{tag}#{ordinal}" if ordinal and ordinal >= 2 else tag


def cut(text, cap=ROW_CAP):
    """text when it fits in cap characters, else its first cap-1 characters and an ellipsis."""
    return text if len(text) <= cap else text[:cap - 1] + "…"


def _row(start, label, text, ts, now):
    """One row of either view: when the step happened, the label and the text.

    The elapsed time is counted from the event's own timestamp, falling back to now when
    it carries none, both from the run's start, so a row says when that step happened
    rather than when this pass ran.
    """
    stamp = ts_value(ts) if ts else now
    return cut(f"{fmt_elapsed(stamp - start)} {label} {text}")


def step_rows(start, entries, now):
    """One row per line of each entry, the row as the notification prints it.

    An entry is the reader's (label, text, timestamp). A block arrives as one entry
    carrying its whole text, so each of its lines becomes a row; an entry with no text
    still gives its one row.
    """
    rows = []
    for label, text, ts in entries:
        for line in (text.splitlines() or [""]):
            rows.append(_row(start, label, line, ts, now))
    return rows


def live_rows(start, entries, now):
    """One batch of entries as the live view's rows, folded the way haring-wait showed.

    A run of the same tool folds onto one row at its second call and at each doubling:
    "x{n} {text}" when every argument in the run was the same, and
    "x{n} {k} different, last: {text}" when they were not. A different tool resets the
    fold; a thinking, speech or orchestrator block leaves it, as haring-wait's shown did. A
    block keeps its last LIVE_BLOCK_LINES lines, behind one row counting the lines left
    out.
    """
    rows = []
    tool, n, doubling, args = None, 0, 2, set()
    for label, text, ts in entries:
        if label in ("thinking", "says", "orchestrator"):
            lines = text.splitlines()
            if len(lines) > LIVE_BLOCK_LINES:
                rows.append(_row(start, label,
                                 f"{len(lines) - LIVE_BLOCK_LINES} earlier lines of this "
                                 f"block not shown", ts, now))
                lines = lines[-LIVE_BLOCK_LINES:]
            for line in lines:
                rows.append(_row(start, label, line, ts, now))
        elif label == "api_retry":
            rows.append(_row(start, label, text, ts, now))
        elif label == tool:
            n += 1
            args.add(text)
            if n >= doubling:
                counted = (f"x{n} {text}" if len(args) == 1
                           else f"x{n} {len(args)} different, last: {text}")
                rows.append(_row(start, label, counted, ts, now))
                doubling = n * 2
        else:
            tool, n, doubling, args = label, 1, 2, {text}
            rows.append(_row(start, label, text, ts, now))
    return rows


def silence_text(no_step, unwritten, has_thought, thinking_tokens, subagent=False):
    """What a silent run is doing, after the head: the one wording both views print.

    A stream unwritten for SILENT_AFTER seconds says it has been silent; a run that has
    thought says how many thinking tokens its thoughts have cost; anything else says
    there has been no action, with no claim about thinking.

    A silent subagent is worded apart. haring-agent stops its own runs after fifteen
    minutes of silence, so "may still be thinking" is safe to read there; a subagent has
    no such watchdog and no tool stops it, and an orchestrator told it may be thinking waited
    on a stuck one until the client asked. Its line says it may be thinking or stuck,
    since from here the two look the same, and that the client is to be told.
    """
    if unwritten >= SILENT_AFTER and subagent:
        return (f"silent for {fmt_elapsed(unwritten)}: nothing written to events.jsonl; "
                f"this subagent may be thinking or stuck, and no watchdog or tool stops "
                f"it: tell the client now")
    if unwritten >= SILENT_AFTER:
        return (f"silent for {fmt_elapsed(unwritten)}: nothing written to events.jsonl; "
                f"a thought shows only when it ends, so the worker may still be thinking")
    if has_thought:
        return (f"thinking, no step for {fmt_elapsed(no_step)}, {thinking_tokens:,} "
                f"thinking tokens, events.jsonl written {fmt_elapsed(unwritten)} ago")
    return (f"no action for {fmt_elapsed(no_step)}, events.jsonl written "
            f"{fmt_elapsed(unwritten)} ago")


def drop_line(name, rows):
    """Where a run's rows left out of one notification can be read."""
    return (f"{sum(_size(row) for row in rows)} earlier characters dropped; "
            f"haring-transcript {shlex.quote(name)} has them")


def _size(text):
    """What one line costs of the notification: its characters and the newline after them."""
    return len(text) + 1


def _header(tag, name):
    """The line that opens a run's block in the notification."""
    return f"{tag} ({os.path.basename(name)}):"


def fit(lines, runs, budget=NOTIFY_CHARS, header=""):
    """The lines to print in one moment, in the order to print them.

    lines are printed whole and first: an end line, a question, a stuck line or a scheduled
    silence line is what the orchestrator acts on, and it must be read even when the steps
    overflow. When header is given and there are step rows, it comes after lines and
    before them, counted inside budget. What is left is shared among the runs, a run
    needing less than its share leaving the rest to the others. Each run's block opens
    with its tag and run folder name, and the header is counted inside that run's share.
    Each run keeps its newest rows; when it drops older ones, a line naming haring-transcript
    and the run comes before the rows kept and counts inside the run's share. A share too
    small for a whole row and that line keeps the newest row cut to fit, because the
    newest step is what the orchestrator acts on.
    """
    out = list(lines)
    if header and runs:
        out.append(header)
    used = sum(_size(line) for line in out)
    pending = [(i, tag, name, list(rows)) for i, (tag, name, rows) in enumerate(runs) if rows]
    blocks = {}   # run index -> the lines that run keeps, in the order they print
    while pending:
        share = max(budget - used, 0) // len(pending)
        needs = [_size(_header(tag, name)) + sum(_size(row) for row in rows)
                 for _, tag, name, rows in pending]
        small = [(item, need) for item, need in zip(pending, needs) if need <= share]
        if not small:
            break
        for item, need in small:
            pending.remove(item)
            i, tag, name, rows = item
            blocks[i] = [_header(tag, name)] + rows
            used += need
    if pending:
        share = max(budget - used, 0) // len(pending)
        for i, tag, name, rows in pending:
            header_line = _header(tag, name)
            # The longest drop line this run can print, and the header, reserved before
            # any row is kept, so its own digits can only make the real one shorter.
            longest = drop_line(name, rows)
            space = share - _size(header_line) - _size(longest)
            kept = []   # newest first
            for row in reversed(rows):
                if _size(row) > space:
                    break
                kept.append(row)
                space -= _size(row)
            if not kept:
                if space < 2:
                    # Too little room for the header, drop line and a row: the newest step
                    # is what the orchestrator acts on, so it is kept cut to the share.
                    blocks[i] = [cut(rows[-1], share - 1)] if share > 1 else []
                    continue
                # No whole row fits beside the header and the notice: keep the newest row
                # cut to the room left.
                kept.append(cut(rows[-1], space - 1))
            dropped = rows[:len(rows) - len(kept)]
            blocks[i] = ([header_line, drop_line(name, dropped)]
                         + list(reversed(kept)))
    for i in range(len(runs)):
        out.extend(blocks.get(i, []))
    return out
