"""What haring-meta --brief writes: everything an interrogator should know, in one file.

    haring-meta --brief [--target <run-folder>]... [--diff <base>..<head>] [--include <file>]...

The interrogator is the orchestrator's partner, not something the orchestrator tests, so it is
briefed with everything that could help it, the way an analyst briefs the person in the
room. This writes one briefing file under <project>/.haring/briefs/ and prints its path;
the orchestrator names that path in the interrogator's task. The file lives inside the project
because a Copilot subagent cannot read outside it.

Always in the briefing, when the files exist:

- the project's .haring/FACTS.md, the durable facts the project has taught;
- the instruction files the harnesses read from the project: CLAUDE.md, AGENTS.md, GEMINI.md and
  .github/copilot-instructions.md, at the project and at each target's work directory;
- the running orchestrator's own instructions: its global instruction file and, under Claude
  Code, the memory files it keeps for this project, so what the orchestrator works under
  never depends on the orchestrator remembering to name it.

For each --target, a finished worker run the interrogator will question:

- the task as the worker was given it, without haring's project block;
- the worker's final answer;
- the rules that worker ran under, as bin/haring-prompt prints them for its kind.

Never its thinking or its tool calls: the interrogator sees the work the way a reader
of the work sees it.

--diff adds `git diff --stat -p` of that range, read in the first target's work
directory or the project. --include adds any other file whole: the conversation with the
client, the ticket, the plan. A project document such as the README is named by path in the
interrogator's task instead, because the interrogator can open it.

project is the git top level of the current directory. Exits 2 when called wrongly,
including a --target that is not a run folder or an --include that does not exist.
"""
import glob, json, os, re, subprocess, sys, time

HARING = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
import haring_driver
import haring_homes
import haring_runs
from haring_ignore import ignore_folder

USAGE = ("usage: haring-meta --brief [--target <run-folder>]... [--diff <base>..<head>] "
         "[--include <file>]...")
INSTRUCTION_FILES = ("CLAUDE.md", "AGENTS.md", "GEMINI.md",
                     os.path.join(".github", "copilot-instructions.md"))
FILE_LIMIT = 200_000     # characters of one file; past this the file is cut and says so


def die(message, code=2):
    print(f"haring-meta: {message}", file=sys.stderr)
    if code == 2:
        print(USAGE, file=sys.stderr)
    sys.exit(code)


def read_meta(run):
    with open(os.path.join(run, "meta")) as f:
        return {k: v.strip("'") for k, v in
                (l.rstrip("\n").split("=", 1) for l in f if "=" in l)}


def text_of(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if len(text) > FILE_LIMIT:
        text = text[:FILE_LIMIT] + f"\n... (cut at {FILE_LIMIT} characters; read the rest in {path})"
    return text.strip()


# Shapes a key or token takes. A briefing goes to the interrogator's model, so one that
# would carry a secret is refused rather than written: the rule every report keeps.
SECRET = re.compile(
    r"(sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|"
    r"AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{20,}|AIza[0-9A-Za-z_-]{30,}|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|"
    r"(?i:(?:api[_-]?key|secret|token|password)\s*[:=]\s*['\"]?[A-Za-z0-9_./+=-]{20,}))")


def secrets(text):
    """Each line of the briefing that looks like it holds a secret, located and masked."""
    out, where = [], "briefing"
    for line in text.splitlines():
        if line.startswith("# File: ") or line.startswith("# Target: "):
            where = line.split(": ", 1)[1]
        m = SECRET.search(line)
        if m:
            out.append(f"  {where}: ...{m.group(0)[:6]}*** ")
    return out


def orchestrator_files(project):
    """The running orchestrator's own instruction file, and its memories for this project."""
    orchestrator = haring_driver.orchestrator()
    home = os.path.expanduser("~")
    if orchestrator == "codex":
        return [os.path.join(haring_homes.codex(), "AGENTS.md")]
    if orchestrator == "copilot-cli":
        return [os.path.join(haring_homes.copilot(), "copilot-instructions.md")]
    if orchestrator == "antigravity-cli":
        return [os.path.join(home, ".gemini", "GEMINI.md")]
    files = [os.path.join(home, ".claude", "CLAUDE.md")]
    # Claude Code keeps a project's memories under a folder named from the real path of
    # the folder the session started in, with every character other than an ASCII letter
    # or digit turned into -. The running session's own transcript sits in that folder,
    # found by CLAUDE_CODE_SESSION_ID as haring-session finds it; the project's and the
    # current folder's names are tried too.
    projects = os.path.join(home, ".claude", "projects")
    folders = []
    session = os.environ.get("CLAUDE_CODE_SESSION_ID")
    if session:
        folders += [os.path.dirname(p) for p in glob.glob(os.path.join(projects, "*", session + ".jsonl"))]
    folders += [os.path.join(projects, haring_homes.claude_project_entry(w)) for w in (project, os.getcwd())]
    for folder in dict.fromkeys(folders):
        memory = os.path.join(folder, "memory")
        try:
            files += [os.path.join(memory, n) for n in sorted(os.listdir(memory)) if n.endswith(".md")]
        except OSError:
            pass
    return files


def parse(argv):
    args = {"targets": [], "diff": None, "include": []}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--target", "--diff", "--include") and i + 1 < len(argv):
            value = argv[i + 1]
            if a == "--target":
                try:
                    run = haring_runs.resolve_run(value)
                except haring_runs.RunError as exc:
                    if "ambiguous" in str(exc):
                        die(str(exc))
                    die(f"not a haring run folder: {value}")
                args["targets"].append(run)
            elif a == "--diff":
                args["diff"] = value
            else:
                if not os.path.isfile(value):
                    die(f"no such file: {value}")
                args["include"].append(os.path.abspath(value))
            i += 2
        else:
            die(f"unknown or incomplete option: {a}")
    return args


def target_part(run):
    meta = read_meta(run)
    try:
        prompt = open(os.path.join(run, "prompt.md"), errors="replace").read()
    except OSError:
        prompt = ""
    if "Quick: " in prompt:     # the project block before it is haring's, not the task
        prompt = prompt.split("Quick: ", 1)[1]
    prompt = prompt.split("\n\n---\nWrite your progress", 1)[0]
    try:
        report = json.load(open(os.path.join(run, "report.json")))
    except (OSError, ValueError):
        report = {}
    final = report.get("structured_output") or report.get("result") or "(no report yet)"
    if not isinstance(final, str):
        final = json.dumps(final, indent=1)
    kind = meta.get("kind", "worker")
    rules = subprocess.run([os.path.join(HARING, "bin", "haring-prompt"), kind],
                           capture_output=True, text=True)
    if meta.get("effort"):
        ran = (f"It ran on {meta.get('worker', 'opencode')}, model {meta.get('model', '?')}, "
               f"effort {meta['effort']}.")
    elif meta.get("agent_id"):     # an adopted subagent run can have no recorded effort
        ran = (f"It ran on {meta.get('worker', 'opencode')}, model {meta.get('model', '?')}; "
               "its effort is not recorded.")
    else:
        ran = (f"It ran on {meta.get('worker', 'opencode')}, model {meta.get('model', '?')}, "
               "at the model's default effort.")
    out = [f"# Target: the {kind} run {run}",
           ran,
           "## The task it was given", prompt.strip(),
           "## Its final answer", final.strip()]
    if rules.returncode == 0:
        out += [f"## The rules every {kind} run is given", rules.stdout.strip()]
    return "\n\n".join(out), meta.get("workdir")


def cli(argv):
    args = parse(argv)
    project = haring_runs.project_of(os.getcwd())
    parts = ["# Briefing for an interrogator",
             f"Project: {project}. Written {time.strftime('%Y-%m-%d %H:%M %Z')} by the orchestrator. "
             "Everything below is given to help you; nothing was held back."]
    workdirs = [project]
    for run in args["targets"]:
        text, workdir = target_part(run)
        parts.append(text)
        if workdir and workdir not in workdirs:
            workdirs.append(workdir)
    if args["diff"]:
        where = workdirs[1] if len(workdirs) > 1 else project
        d = subprocess.run(["git", "-C", where, "diff", "--stat", "-p", args["diff"]],
                           capture_output=True, text=True)
        diff = d.stdout if d.returncode == 0 else f"(git diff {args['diff']} failed: {d.stderr.strip()})"
        if len(diff) > FILE_LIMIT:
            diff = diff[:FILE_LIMIT] + f"\n... (cut at {FILE_LIMIT} characters)"
        parts.append(f"# What changed: git diff {args['diff']} in {where}\n\n```diff\n{diff.strip()}\n```")
    seen = set()
    sources = [os.path.join(project, ".haring", "FACTS.md")]
    sources += [os.path.join(w, name) for w in workdirs for name in INSTRUCTION_FILES]
    sources += orchestrator_files(project)
    sources += args["include"]
    for path in sources:
        real = os.path.realpath(path)
        if real in seen or not os.path.isfile(path):
            continue
        seen.add(real)
        body = text_of(path)
        if body:
            parts.append(f"# File: {path}\n\n{body}")
    found = secrets("\n\n".join(parts))
    if found:
        die("refused: the briefing would carry something shaped like a secret, and a "
            "briefing goes to the interrogator's model:\n" + "\n".join(found)
            + "\nRemove it from the file, or leave that file out.", 1)
    ignore_folder(project)
    folder = os.path.join(project, ".haring", "briefs")
    os.makedirs(folder, exist_ok=True)
    out = os.path.join(folder, time.strftime("%Y-%m-%d-%H%M%S") + f"-{os.getpid()}.md")
    with open(out, "w") as f:
        f.write("\n\n".join(parts) + "\n")
    print(out)


