"""How one moment of the pulse's output fits in one notification.

Under Claude Code's Monitor every stdout line wakes the manager, and lines printed within
200 milliseconds arrive as one notification that is cut at 3,000 characters with the
start kept. So a pass cannot simply print what it found: what one moment prints has to be
chosen before it is printed, with the lines the manager acts on first and the newest steps
next. This module holds that choice — the row one step becomes, the tag a run is named by,
and the share of the notification each run gets. It reads no file and no clock: the caller
passes the moment the rows are stamped with.
"""
from haring_events import ts_value

# 3,000 is where Claude Code cuts a notification; 2,800 leaves the margin under the cut.
NOTIFY_CHARS = 2800
# 500 is the cap lib/haring_events.py puts on one argument value, so a row reads alike.
ROW_CAP = 500


def fmt_elapsed(seconds):
    """A length of time as the pulse writes it, "4m07s"."""
    s = max(0, int(seconds))
    return f"{s // 60}m{s % 60:02d}s"


def run_tag(run_name):
    """The short name a run is printed by: its kind and id.

    A run is named for its start, as 2026-12-06-032400-worker-41175, and the tag is what
    follows the fourth dash, worker-41175. A name with fewer dashes is its own tag.
    """
    parts = run_name.split("-")
    return "-".join(parts[4:]) if len(parts) > 4 else run_name


def cut(text, cap=ROW_CAP):
    """text when it fits in cap characters, else its first cap-1 characters and an ellipsis."""
    return text if len(text) <= cap else text[:cap - 1] + "…"


def step_rows(tag, start, entries, now):
    """One row per line of each entry, the row as the notification prints it.

    An entry is the reader's (label, text, timestamp). A block arrives as one entry
    carrying its whole text, so each of its lines becomes a row; an entry with no text
    still gives its one row. The elapsed time is counted from the event's own timestamp,
    falling back to now when it carries none, both from the run's start, so a row says
    when that step happened rather than when this pass ran.
    """
    rows = []
    for label, text, ts in entries:
        stamp = ts_value(ts) if ts else now
        head = f"{tag} {fmt_elapsed(stamp - start)} {label}"
        for line in (text.splitlines() or [""]):
            rows.append(cut(f"{head} {line}"))
    return rows


def drop_line(tag, name, rows):
    """Where a run's rows left out of one notification can be read."""
    return (f"{tag} {sum(_size(row) for row in rows)} earlier characters dropped; "
            f"haring-transcript {name} has them")


def _size(text):
    """What one line costs of the notification: its characters and the newline after them."""
    return len(text) + 1


def fit(lines, runs, budget=NOTIFY_CHARS):
    """The lines to print in one moment, in the order to print them.

    lines are printed whole and first: an end line, a question, a cadence change or a
    quiet line is what the manager acts on, and it must be read even when the steps
    overflow. What is left of budget is shared among the runs, a run needing less than its
    share leaving the rest to the others. Each run keeps its newest rows; when it drops
    older ones, a line naming haring-transcript and the run comes before the rows kept and
    counts inside the run's share. A share too small for a whole row and that line keeps
    the newest row cut to fit, because the newest step is what the manager acts on.
    """
    out = list(lines)
    used = sum(_size(line) for line in out)
    pending = [(i, tag, name, list(rows)) for i, (tag, name, rows) in enumerate(runs) if rows]
    blocks = {}   # run index -> the lines that run keeps, in the order they print
    while pending:
        share = max(budget - used, 0) // len(pending)
        needs = [sum(_size(row) for row in rows) for _, _, _, rows in pending]
        small = [(item, need) for item, need in zip(pending, needs) if need <= share]
        if not small:
            break
        for item, need in small:
            pending.remove(item)
            blocks[item[0]] = item[3]
            used += need
    if pending:
        share = max(budget - used, 0) // len(pending)
        for i, tag, name, rows in pending:
            # The longest drop line this run can print, reserved before any row is kept,
            # so its own digits can only make the real one shorter.
            longest = drop_line(tag, name, rows)
            space, kept = share - _size(longest), []   # kept is newest first
            for row in reversed(rows):
                if _size(row) > space:
                    break
                kept.append(row)
                space -= _size(row)
            if not kept:
                if space < 2:
                    # Too little room for the drop line and a row: the newest step is
                    # what the manager acts on, so it is kept cut to the share.
                    blocks[i] = [cut(rows[-1], share - 1)] if share > 1 else []
                    continue
                # No whole row fits beside the notice: keep the newest row cut to the room.
                kept.append(cut(rows[-1], space - 1))
            dropped = rows[:len(rows) - len(kept)]
            blocks[i] = [drop_line(tag, name, dropped)] + list(reversed(kept))
    for i in range(len(runs)):
        out.extend(blocks.get(i, []))
    return out
