#!/usr/bin/env python3
"""The setup flow install.sh opens in a terminal.

    haring_setup.py

It draws on /dev/tty and prints the answers on stdout, one key=value per line: flavors
(the chosen orchestrator flavors, comma separated), opencode (yes or no), chief-pass,
interrogator-pass, interrogate and qa-pass. interrogate is left out when the interrogator
is No, so the saved line stays. install.sh saves the answers and installs; this file
writes nothing.

The first values shown are the Haring-wide saved ones, else Haring's defaults. Esc, q,
Ctrl-C and the end of input cancel: it says so on stderr and exits 130.
"""
import os, select, shutil, signal, sys, termios

import haring_driver

# label, saved value, what it means
ROLE_CHOICES = (("No", "on-demand", "runs only when you ask for it"),
                ("Always", "always", "runs in every job"),
                ("Orchestrator decides", "orchestrator-decides",
                 "runs when the job seems to need it"))
TARGET_CHOICES = (("Orchestrator only", "orchestrator-only", "its plan, before work starts"),
                  ("Workers only", "worker-only", "each worker's finished work"),
                  ("Both", "both", "the plan and the finished work"))
# key, the question, what it is about, its name on the last screen, its choices
QUESTIONS = (
    ("chief-pass", "Should a Chief be consulted?",
     "The Chief gives a second opinion on the plan before work starts.",
     "Chief", ROLE_CHOICES),
    ("interrogator-pass", "Should an Interrogator be used?",
     "The Interrogator asks short questions that help an agent spot its mistakes.",
     "Interrogator", ROLE_CHOICES),
    ("interrogate", "Who should the Interrogator question?",
     "The Orchestrator is the agent you talk to. Workers do the tasks it hands out.",
     "Interrogator questions", TARGET_CHOICES),
    ("qa-pass", "Should QA run?",
     "QA looks for bugs and missed requirements in the finished changes.",
     "QA", ROLE_CHOICES),
)
TARGETS_ABOUT = "The tools you will start Haring from. OpenCode can only run its agents."
OPENCODE = "opencode"
TITLE = "HARING SETUP"
LATER = "You can change these after setup too. Ask your agent."

# Style names to SGR codes. The colors are the 16 basic ones, so they follow the
# terminal's own theme; NO_COLOR drops them and keeps bold, dim and italic.
STYLES = {"": ("", ""), "title": ("1", "36"), "question": ("1", ""), "row": ("1", "35"),
          "on": ("1", "32"), "dim": ("2", ""), "note": ("3", ""), "warn": ("", "31")}


class Cancelled(Exception):
    pass


def install_targets():
    """The targets offered: a flavor name of install.sh or opencode, and its label."""
    targets = [("claude", "Claude Code"), ("codex", "Codex CLI"),
               ("antigravity", "Antigravity CLI"), (OPENCODE, "OpenCode")]
    if shutil.which("copilot"):
        targets.append(("copilot", "GitHub Copilot CLI"))
    return targets


def saved_values(haring):
    """The Haring-wide settings in force; no project file is read."""
    no_project = os.devnull
    values = {kind + "-pass": haring_driver.settle_pass(no_project, haring, kind)[0]
              for kind in ("chief", "interrogator", "qa")}
    values["interrogate"] = haring_driver.settle_interrogate(no_project, haring)[0]
    if values["interrogate"] == "none":
        values["interrogator-pass"] = "on-demand"
        values["interrogate"] = haring_driver.INTERROGATE_DEFAULT
    return values


def asked(values):
    """The questions that apply: nobody is questioned when the interrogator is No."""
    return [q for q in QUESTIONS
            if q[0] != "interrogate" or values["interrogator-pass"] != "on-demand"]


def blocked(chosen):
    """Why these targets cannot be installed, or an empty string when they can."""
    if not chosen:
        return "Select at least one to continue."
    if chosen == {OPENCODE}:
        return "OpenCode only runs agents. Select a tool to run Haring in too."
    return ""


# A screen is a list of lines, a line a list of (style, text) parts.

def row(current, parts):
    return [("row", "  ❯ " if current else "    ")] + parts


def option(current, selected, label, about=""):
    return row(current, [("on", "[*]") if selected else ("dim", "[ ]"),
                         ("row" if current else "", " " + label), ("dim", about)])


def button(current, label, usable=True):
    style = "dim" if not usable else "row" if current else "question"
    return row(current, [(style, "  " + label)])


def head(question, about=""):
    lines = [[], [("title", "  " + TITLE)], [], [("question", "  " + question)]]
    return lines + ([[("dim", "  " + about)]] if about else []) + [[]]


def keys(text):
    return [[], [("dim", "  ↑/↓ move   " + text)]]


def targets_screen(targets, chosen, at):
    why = blocked(chosen)
    lines = head("What should Haring be installed for?", TARGETS_ABOUT)
    lines += [option(at == i, name in chosen, label)
              for i, (name, label) in enumerate(targets)]
    lines += [[], button(at == len(targets), "Next", not why)]
    if why:
        lines += [[("warn", "  " + why)]]
    return lines + keys("space/enter select or deselect")


def question_screen(question, value, at):
    key, text, about, _, choices = question
    width = max(len(label) for label, _, _ in choices) + 2
    number = [q[0] for q in QUESTIONS].index(key) + 1
    lines = head(f"({number}/{len(QUESTIONS)}) {text}", about)
    lines += [option(at == i, saved == value, label.ljust(width), meaning)
              for i, (label, saved, meaning) in enumerate(choices)]
    return lines + keys("enter choose")


def edits_screen(values, at):
    lines = head("Any last-minute edits?")
    questions = asked(values)
    for i, (key, _, _, name, choices) in enumerate(questions):
        label = next(text for text, saved, _ in choices if saved == values[key])
        lines.append(row(at == i, [("row" if at == i else "", name + ": "), ("on", label)]))
    lines += [[], [("note", "  " + LATER)], [], button(at == len(questions), "Finish")]
    return lines + keys("enter edit or finish")


def fit(lines, height):
    """The lines that fit the window: blank ones go first, then those far from the cursor."""
    if len(lines) > height:
        lines = [line for line in lines if line]
    if len(lines) > height:
        at = next((i for i, line in enumerate(lines) if "❯" in line[0][1]), 0)
        first = min(max(0, at - height // 2), len(lines) - height)
        lines = lines[first:first + height]
    return lines


def paint(lines, width, height, color):
    """One whole frame, each line cut at the window's width."""
    out = []
    for line in fit(lines, height):
        left, text = width, ""
        for style, part in line:
            part = part[:left]
            left -= len(part)
            codes = ";".join(c for c in (STYLES[style][0], STYLES[style][1] if color else "") if c)
            text += f"\x1b[{codes}m{part}\x1b[0m" if codes and part else part
        out.append(text + "\x1b[K")
    return "\x1b[H" + "\r\n".join(out) + "\x1b[J"


class Terminal:
    """The terminal in key-by-key mode on the alternate screen, put back on exit."""

    def __init__(self):
        self.fd = os.open("/dev/tty", os.O_RDWR)
        self.color = not os.environ.get("NO_COLOR")
        self.lines = []

    def __enter__(self):
        self.saved = termios.tcgetattr(self.fd)
        mode = termios.tcgetattr(self.fd)
        # No echo, no line editing, and Ctrl-C arrives as a key like the others.
        mode[3] &= ~(termios.ECHO | termios.ICANON | termios.ISIG)
        mode[6][termios.VMIN], mode[6][termios.VTIME] = 1, 0
        for name in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(name, self.stop)
        signal.signal(signal.SIGWINCH, lambda *_: self.draw())
        try:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, mode)
            self.write("\x1b[?1049h\x1b[?25l")
        except BaseException:
            self.restore()
            raise
        return self

    def __exit__(self, *_):
        signal.signal(signal.SIGWINCH, signal.SIG_DFL)
        self.restore()

    def restore(self):
        try:
            self.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        finally:
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)

    @staticmethod
    def stop(number, _):
        raise SystemExit(128 + number)

    def write(self, text):
        data = text.encode()
        while data:
            data = data[os.write(self.fd, data):]

    def show(self, lines):
        self.lines = lines
        self.draw()

    def draw(self):
        width, height = os.get_terminal_size(self.fd)
        # A terminal that does not say its size reports 0.
        self.write(paint(self.lines, width or 80, height or 24, self.color))

    def byte(self):
        data = os.read(self.fd, 1)
        if not data:
            raise Cancelled
        return data

    def key(self):
        """up, down, space or enter; cancelling raises, and any other key is skipped."""
        while True:
            data = self.byte()
            if data in (b"\r", b"\n"):
                return "enter"
            if data == b" ":
                return "space"
            if data in (b"\x03", b"\x04", b"q"):
                raise Cancelled
            if data != b"\x1b":
                continue
            # A lone Esc is followed by nothing; an arrow key sends its other bytes at once.
            if not select.select([self.fd], [], [], 0.1)[0]:
                raise Cancelled
            if self.byte() not in (b"[", b"O"):
                continue
            data = self.byte()
            while not b"\x40" <= data <= b"\x7e":
                data = self.byte()
            if data in (b"A", b"B"):
                return "up" if data == b"A" else "down"


def move(key, at, last):
    return max(0, at - 1) if key == "up" else min(last, at + 1) if key == "down" else at


def ask_targets(term, targets):
    chosen, at = {name for name, _ in targets}, 0
    while True:
        term.show(targets_screen(targets, chosen, at))
        key = term.key()
        if at < len(targets) and key in ("space", "enter"):
            chosen ^= {targets[at][0]}
        elif key == "enter" and not blocked(chosen):
            return chosen
        at = move(key, at, len(targets))


def ask_question(term, question, value):
    choices = question[4]
    at = [saved for _, saved, _ in choices].index(value)
    while True:
        term.show(question_screen(question, value, at))
        key = term.key()
        if key == "enter":
            return choices[at][1]
        at = move(key, at, len(choices) - 1)


def ask_edits(term, values):
    at = len(asked(values))
    while True:
        questions = asked(values)
        term.show(edits_screen(values, at))
        key = term.key()
        if key == "enter":
            if at == len(questions):
                return
            values[questions[at][0]] = ask_question(term, questions[at],
                                                    values[questions[at][0]])
        at = move(key, at, len(questions))


def flow(term, targets, values):
    chosen = ask_targets(term, targets)
    for question in QUESTIONS:
        if question in asked(values):
            values[question[0]] = ask_question(term, question, values[question[0]])
    ask_edits(term, values)
    return chosen


def main():
    if len(sys.argv) != 1:
        print("usage: haring_setup.py", file=sys.stderr)
        return 2
    targets, values = install_targets(), saved_values(haring_driver.HARING)
    try:
        with Terminal() as term:
            chosen = flow(term, targets, values)
    except Cancelled:
        print("Nothing was installed.", file=sys.stderr)
        return 130
    print("flavors=" + ",".join(name for name, _ in targets
                                if name in chosen and name != OPENCODE))
    print("opencode=" + ("yes" if OPENCODE in chosen else "no"))
    for key, *_ in asked(values):
        print(f"{key}={values[key]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
