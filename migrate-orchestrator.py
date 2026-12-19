#!/usr/bin/env python3
"""Migrate Haring's saved settings and per-project records from manager to orchestrator.

Run from the new Haring code root:

    python3 migrate-orchestrator.py --backup-dir <new backup folder>
    python3 migrate-orchestrator.py --root <projects folder> --backup-dir <new backup folder>
    python3 migrate-orchestrator.py --validate --backup-dir <backup folder>
    python3 migrate-orchestrator.py --rollback <backup folder>

With no --root, project roots are found under ~/Documents/projects. With --root, the
copied fixture root is searched for project roots with .haring/ under it; if that root
also holds drivers or models, those are the saved root settings for the rehearsal, and
--haring-root can name another root settings folder.

The migration changes only structured records:
  - <project>/.haring/runs/<job>/manager is renamed to orchestrator
  - workflow-state.json implementation.managerReview becomes orchestratorReview and
    passes values manager-decides become orchestrator-decides
  - workflow-state.owners implementation.managerReview becomes orchestratorReview and
    owner manager becomes orchestrator
  - run meta effort_policy manager-decides becomes orchestrator-decides
  - queue.json owner values manager become orchestrator, and its pinned settings
    effort_policy manager-decides becomes orchestrator-decides
  - questions/<name>/meta target manager becomes orchestrator
  - saved drivers challenge manager-only becomes orchestrator-only and <kind>-pass
    manager-decides becomes orchestrator-decides
  - saved models fourth word manager-decides becomes orchestrator-decides

Historical free text in reports, events, prompts, transcripts and plan files is left
unchanged. Filename and structured-value collisions stop the migration before any write.
Every changed file is backed up and every change is validated with the new readers and a
semantic old-to-new comparison. Any validation failure during migration rolls back every
changed file.

The cutover order is in ORCHESTRATOR-MIGRATION.md beside this script, and --print-cutover-order
prints the same steps.
"""
import argparse, base64, hashlib, json, os, re, shutil, stat, sys, tempfile, time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_ROOT = os.path.expanduser("~/Documents/projects")
OLD = "manager"
NEW = "orchestrator"
OLD_DECIDES = "manager-decides"
NEW_DECIDES = "orchestrator-decides"
OLD_ONLY = "manager-only"
NEW_ONLY = "orchestrator-only"
OLD_REVIEW = "implementation.managerReview"
NEW_REVIEW = "implementation.orchestratorReview"
OWNER_STEPS = {
    "planning.research", "planning.draft", "planning.challenge",
    "planning.challengeEvaluation", "planning.chief", "planning.chiefEvaluation",
    "planning.revisedPlanChallenge", "planning.revisedPlanEvaluation",
    "planning.finalization", "planning.taskCreation",
    "implementation.execution", "implementation.orchestratorReview",
    "implementation.managerReview",
    "validation.qa", "validation.findingsEvaluation", "validation.corrections",
    "validation.finalReview",
}
CUTOVER_ORDER = """Cutover order:
1. Quiescence: stop the pulse and every worker, queue and orchestrator session that
   reads or writes project records. Let live runs land or stop them; do not cut over
   while a queue dispatcher or run is active. Record the pre-cutover code head
   (for example git -C <main> rev-parse HEAD > <cutover-dir>/PRE-CUTOVER-HEAD) before
   merging the rename code.
2. Code merge: merge the orchestrator rename code into the live checkout. Keep no old
   orchestrator session alive through the merge.
3. Settings and record migration: from the merged Haring root run
   python3 migrate-orchestrator.py --backup-dir <backup-dir>
   (or --root <projects-root> when projects live elsewhere). This migrates drivers and
   models before native agents are rendered, rewrites all project structured records,
   validates every job, and rolls all projects back if any job fails.
4. install.sh: with quiescence still held, run ./install.sh from the merged Haring root.
   It links the renamed scripts and skills and renders native Claude Code, Codex CLI and
   Copilot CLI agents from the already migrated saved settings.
5. Link and reload verification: verify installed-links and installed-flavor point into
   the merged checkout, verify every installed haring-* command resolves to it, verify
   symlinked skill and agent links resolve, and run each worker's
   agents-config check <kind> for the kinds that have saved models. Run opencode reload
   only when no OpenCode run is live (install.sh's agents-config does this when an agent
   link or file changed). Check haring-root --check under each active orchestrator.
6. Reopen: start fresh orchestrator sessions (Claude Code native agents appear only in a
   new session), reopen each job with haring-agent --job <job folder>, and restart the
   pulse only when work resumes.

Rollback, all projects together:
1. Quiesce again.
2. Run python3 migrate-orchestrator.py --rollback <backup-dir> from the new checkout to
   restore every project's records and the saved drivers/models. This script stops on a
   missing or corrupt backup before restoring anything.
3. Return the checkout to the recorded PRE-CUTOVER-HEAD (for example
   git checkout <pre-cutover-head>), then run ./install.sh from that old checkout so
   links and generated agents are recreated from the restored old settings.
4. Verify the old links and generated agents again, reload OpenCode with no live runs,
   and reopen old orchestrator sessions and jobs.
"""


class MigrationError(Exception):
    """A refusal reported before or during migration."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def decode_text(path, data):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MigrationError(f"{path}: not valid UTF-8: {exc}")


def split_eol(line):
    for eol in ("\r\n", "\n", "\r"):
        if line.endswith(eol):
            return line[:-len(eol)], eol
    return line, ""


def replace_field(content, index, value):
    tokens = list(re.finditer(r"\S+", content))
    token = tokens[index]
    return content[:token.start()] + value + content[token.end():]


def strict_json_loads(path, text):
    def no_duplicates(pairs):
        out = {}
        for key, value in pairs:
            if key in out:
                raise MigrationError(f"{path}: duplicate JSON key {key!r}")
            out[key] = value
        return out

    try:
        return json.loads(text, object_pairs_hook=no_duplicates)
    except MigrationError:
        raise
    except ValueError as exc:
        raise MigrationError(f"{path}: invalid JSON: {exc}")


def dump_json_bytes(value):
    return (json.dumps(value, indent=2) + "\n").encode("utf-8")


def rewrite_meta_value(raw, old, new):
    lead_len = len(raw) - len(raw.lstrip())
    trail_len = len(raw) - len(raw.rstrip())
    lead = raw[:lead_len]
    trail = raw[len(raw) - trail_len:] if trail_len else ""
    core = raw.strip()
    if core == old:
        return lead + new + trail, True
    if (len(core) >= 2 and core[0] == core[-1] and core[0] in ("'", '"')
            and core[1:-1] == old):
        return lead + core[0] + new + core[0] + trail, True
    return raw, False


def meta_core(raw):
    core = raw.strip()
    if len(core) >= 2 and core[0] == core[-1] and core[0] in ("'", '"'):
        return core[1:-1]
    return core


def transform_workflow_state(path, data):
    text = decode_text(path, data)
    obj = strict_json_loads(path, text)
    if not isinstance(obj, dict):
        raise MigrationError(f"{path}: workflow state is not a JSON object")
    changed = False
    impl = obj.get("implementation")
    if isinstance(impl, dict) and "managerReview" in impl:
        if "orchestratorReview" in impl:
            raise MigrationError(
                f"structured-value collision in {path}: implementation holds both "
                "managerReview and orchestratorReview")
        new_impl = {}
        for key, value in impl.items():
            if key == "managerReview":
                new_impl["orchestratorReview"] = value
            else:
                new_impl[key] = value
        obj["implementation"] = new_impl
        changed = True
    passes = obj.get("passes")
    if isinstance(passes, dict):
        for kind, value in list(passes.items()):
            if value == OLD_DECIDES:
                passes[kind] = NEW_DECIDES
                changed = True
    if not changed:
        return data, False
    return dump_json_bytes(obj), True


def transform_queue(path, data):
    text = decode_text(path, data)
    obj = strict_json_loads(path, text)
    if not isinstance(obj, dict):
        raise MigrationError(f"{path}: queue record is not a JSON object")
    changed = False
    for key in ("owner", "owner_lost_from"):
        if obj.get(key) == OLD:
            obj[key] = NEW
            changed = True
    settings = obj.get("settings")
    if isinstance(settings, dict) and settings.get("effort_policy") == OLD_DECIDES:
        settings["effort_policy"] = NEW_DECIDES
        changed = True
    events = obj.get("events")
    if isinstance(events, list):
        for event in events:
            if not isinstance(event, dict):
                continue
            for key in ("owner", "by", "previous_owner"):
                if event.get(key) == OLD:
                    event[key] = NEW
                    changed = True
    if not changed:
        return data, False
    return dump_json_bytes(obj), True


def transform_owners(path, data):
    text = decode_text(path, data)
    out = []
    entries = []
    changed = False
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        content, eol = split_eol(line)
        fields = content.split()
        changed_line = False
        if fields and fields[0] in OWNER_STEPS and len(fields) in (2, 3):
            old_step, old_who = fields[0], fields[1]
            new_step = NEW_REVIEW if old_step == OLD_REVIEW else old_step
            new_who = NEW if old_who == OLD else old_who
            if new_step != old_step or new_who != old_who:
                match = re.match(r"^(\s*)(\S+)(\s+)(\S+)(.*)$", content)
                if match:
                    content = (match.group(1) + new_step + match.group(3)
                               + new_who + match.group(5))
                    changed = True
                    changed_line = True
            normalized = tuple([new_step, new_who] + fields[2:])
            entries.append((new_step, normalized, changed_line, number))
        out.append(content + eol)
    if changed:
        by_step = {}
        for step, normalized, changed_line, number in entries:
            by_step.setdefault(step, []).append((normalized, changed_line, number))
        for step, values in by_step.items():
            if len(values) > 1 and any(item[1] for item in values):
                raise MigrationError(
                    f"structured-value collision in {path}: multiple owner lines for {step}")
    new_text = "".join(out)
    if not changed:
        return data, False
    return new_text.encode("utf-8"), True


def transform_meta(path, data, key, old_value, new_value):
    text = decode_text(path, data)
    out = []
    hits = []
    changed = False
    for number, line in enumerate(text.splitlines(keepends=True), 1):
        content, eol = split_eol(line)
        if "=" in content:
            name, raw = content.split("=", 1)
            if name == key:
                new_raw, did = rewrite_meta_value(raw, old_value, new_value)
                hits.append((number, raw))
                if did:
                    content = name + "=" + new_raw
                    changed = True
        out.append(content + eol)
    if changed and len(hits) > 1:
        lines = ", ".join(f"line {number}" for number, _ in hits)
        raise MigrationError(
            f"structured-value collision in {path}: multiple {key} entries at {lines}")
    new_text = "".join(out)
    if not changed:
        return data, False
    return new_text.encode("utf-8"), True


def transform_run_meta(path, data):
    return transform_meta(path, data, "effort_policy", OLD_DECIDES, NEW_DECIDES)


def transform_question_meta(path, data):
    return transform_meta(path, data, "target", OLD, NEW)


DRIVER_VALUES = {
    "challenge": (OLD_ONLY, NEW_ONLY,
                  {"orchestrator-only", "both", "worker-only", "none"}),
    "qa-pass": (OLD_DECIDES, NEW_DECIDES,
                {"orchestrator-decides", "always", "on-demand"}),
    "challenger-pass": (OLD_DECIDES, NEW_DECIDES,
                        {"orchestrator-decides", "always", "on-demand"}),
    "chief-pass": (OLD_DECIDES, NEW_DECIDES,
                   {"orchestrator-decides", "always", "on-demand"}),
}


def transform_drivers(path, data):
    text = decode_text(path, data)
    out = []
    old_seen = {}
    new_seen = {}
    changed = False
    for line in text.splitlines(keepends=True):
        content, eol = split_eol(line)
        fields = content.split()
        if fields and not fields[0].startswith("#") and len(fields) >= 2:
            key, value = fields[0], fields[1]
            if key in DRIVER_VALUES:
                old_value, new_value, domain = DRIVER_VALUES[key]
                if value == old_value:
                    content = replace_field(content, 1, new_value)
                    old_seen.setdefault(key, []).append(new_value)
                    changed = True
                elif value in domain:
                    new_seen.setdefault(key, []).append(value)
        out.append(content + eol)
    if changed:
        for key in sorted(set(old_seen) & set(new_seen)):
            raise MigrationError(
                f"structured-value collision in {path}: {key} has both "
                f"{DRIVER_VALUES[key][0]} and existing {new_seen[key]}")
    new_text = "".join(out)
    if not changed:
        return data, False
    return new_text.encode("utf-8"), True


def transform_models(path, data):
    text = decode_text(path, data)
    out = []
    old_seen = set()
    new_seen = set()
    changed = False
    for line in text.splitlines(keepends=True):
        content, eol = split_eol(line)
        fields = content.split()
        if fields and not fields[0].startswith("#") and len(fields) >= 4:
            key = (fields[0], fields[1])
            if fields[3] == OLD_DECIDES:
                content = replace_field(content, 3, NEW_DECIDES)
                old_seen.add(key)
                changed = True
            elif fields[3] == NEW_DECIDES:
                new_seen.add(key)
        out.append(content + eol)
    if changed:
        for worker, kind in sorted(old_seen & new_seen):
            raise MigrationError(
                f"structured-value collision in {path}: {worker} {kind} has both "
                f"{OLD_DECIDES} and {NEW_DECIDES}")
    new_text = "".join(out)
    if not changed:
        return data, False
    return new_text.encode("utf-8"), True


TRANSFORMS = {
    "workflow-state": transform_workflow_state,
    "owners": transform_owners,
    "run-meta": transform_run_meta,
    "question-meta": transform_question_meta,
    "queue": transform_queue,
    "drivers": transform_drivers,
    "models": transform_models,
}


def discover_projects(root):
    root = os.path.abspath(root)
    if not os.path.isdir(root):
        raise MigrationError(f"root is not a directory: {root}")
    projects = []
    if os.path.isdir(os.path.join(root, ".haring")):
        projects.append(root)
        return projects
    for current, dirs, _ in os.walk(root):
        dirs.sort()
        if os.path.isdir(os.path.join(current, ".haring")):
            projects.append(os.path.abspath(current))
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in (".git", ".haring")]
    return sorted(set(projects))


def scan_structured(projects, haring_root):
    files = {}
    job_dirs = {}
    job_files = {}
    selection = {}

    def add(path, kind):
        if os.path.isfile(path):
            files[os.path.abspath(path)] = kind

    add(os.path.join(haring_root, "drivers"), "drivers")
    add(os.path.join(haring_root, "models"), "models")
    for project in projects:
        project = os.path.abspath(project)
        haring = os.path.join(project, ".haring")
        add(os.path.join(haring, "drivers"), "drivers")
        add(os.path.join(haring, "models"), "models")
        questions = os.path.join(haring, "questions")
        if os.path.isdir(questions):
            for name in sorted(os.listdir(questions)):
                conv = os.path.join(questions, name)
                if os.path.isdir(conv):
                    add(os.path.join(conv, "meta"), "question-meta")
        jobs = os.path.join(haring, "jobs")
        if os.path.isdir(jobs):
            for name in sorted(os.listdir(jobs)):
                if name.startswith("."):
                    continue
                path = os.path.join(jobs, name)
                if os.path.isfile(path):
                    abspath = os.path.abspath(path)
                    files[abspath] = "selection"
                    selection[abspath] = base64.b64encode(read_bytes(abspath)).decode("ascii")
        runs = os.path.join(haring, "runs")
        names = []
        if os.path.isdir(runs):
            names = sorted(name for name in os.listdir(runs)
                           if os.path.isdir(os.path.join(runs, name)))
            for name in names:
                job = os.path.abspath(os.path.join(runs, name))
                add(os.path.join(job, "workflow-state.json"), "workflow-state")
                add(os.path.join(job, "workflow-state.owners"), "owners")
                agents = os.path.join(job, "agents")
                if os.path.isdir(agents):
                    for run_name in sorted(os.listdir(agents)):
                        run = os.path.join(agents, run_name)
                        if os.path.isdir(run):
                            add(os.path.join(run, "meta"), "run-meta")
                queues = os.path.join(job, "queues")
                if os.path.isdir(queues):
                    for queue_name in sorted(os.listdir(queues)):
                        queue = os.path.join(queues, queue_name)
                        if os.path.isdir(queue):
                            add(os.path.join(queue, "queue.json"), "queue")
                old_path = os.path.join(job, "manager")
                new_path = os.path.join(job, "orchestrator")
                has_old = os.path.lexists(old_path)
                has_new = os.path.lexists(new_path)
                if has_old and has_new:
                    raise MigrationError(
                        f"filename collision: both {old_path} and {new_path} exist")
                if has_old:
                    if not os.path.isfile(old_path) or os.path.islink(old_path):
                        raise MigrationError(f"job manager entry is not a regular file: {old_path}")
                    job_files[job] = "manager"
                elif has_new:
                    if not os.path.isfile(new_path) or os.path.islink(new_path):
                        raise MigrationError(f"job orchestrator entry is not a regular file: {new_path}")
                    job_files[job] = "orchestrator"
        job_dirs[project] = names
    return {"files": files, "job_dirs": job_dirs, "job_files": job_files,
            "selection": selection}


def stat_mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def atomic_write_bytes(path, data, mode):
    directory = os.path.dirname(path) or "."
    fd, tmp = tempfile.mkstemp(prefix=".migrate-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def restore_file(backup_path, target):
    directory = os.path.dirname(target) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".restore-", dir=directory)
    os.close(fd)
    try:
        shutil.copy2(backup_path, tmp)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def make_plan(projects, haring_root):
    state = scan_structured(projects, haring_root)
    plan = []
    for job, filename in sorted(state["job_files"].items()):
        if filename == "manager":
            old_path = os.path.join(job, "manager")
            new_path = os.path.join(job, "orchestrator")
            if os.path.lexists(new_path):
                raise MigrationError(
                    f"filename collision: both {old_path} and {new_path} exist")
            old_bytes = read_bytes(old_path)
            plan.append({
                "action": "rename", "from": old_path, "path": new_path,
                "kind": "job-file", "old_bytes": old_bytes, "new_bytes": old_bytes,
                "mode": stat_mode(old_path),
            })
    for path, kind in sorted(state["files"].items()):
        if kind == "selection":
            continue
        old_bytes = read_bytes(path)
        new_bytes, changed = TRANSFORMS[kind](path, old_bytes)
        if changed:
            plan.append({
                "action": "rewrite", "path": path, "kind": kind,
                "old_bytes": old_bytes, "new_bytes": new_bytes,
                "mode": stat_mode(path),
            })
    baseline_files = {}
    for path, kind in sorted(state["files"].items()):
        baseline_files[path] = {"kind": kind, "sha256": sha256_file(path)}
    baseline = {
        "projects": sorted(os.path.abspath(p) for p in projects),
        "job_dirs": state["job_dirs"],
        "job_files": state["job_files"],
        "files": baseline_files,
        "selection": state["selection"],
    }
    return plan, baseline


def save_manifest(backup_dir, manifest):
    path = os.path.join(backup_dir, "manifest.json")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(manifest, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def load_manifest(backup_dir):
    backup_dir = os.path.abspath(backup_dir)
    path = os.path.join(backup_dir, "manifest.json")
    try:
        with open(path) as f:
            manifest = json.load(f)
    except (OSError, ValueError) as exc:
        raise MigrationError(f"cannot read backup manifest {path}: {exc}")
    if not isinstance(manifest, dict) or manifest.get("version") != 1:
        raise MigrationError(f"unsupported backup manifest: {path}")
    return manifest


def backup_plan(backup_dir, plan, baseline, root, haring_root):
    backup_dir = os.path.abspath(backup_dir)
    if os.path.exists(backup_dir):
        if not os.path.isdir(backup_dir) or os.listdir(backup_dir):
            raise MigrationError(
                f"backup path already exists and is not empty: {backup_dir}")
    else:
        os.makedirs(backup_dir)
    files_dir = os.path.join(backup_dir, "files")
    os.makedirs(files_dir, exist_ok=True)
    changes = []
    for number, item in enumerate(plan, 1):
        source = item["from"] if item["action"] == "rename" else item["path"]
        base = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(source)) or "file"
        rel = os.path.join("files", f"{number:04d}-{base}")
        shutil.copy2(source, os.path.join(backup_dir, rel))
        change = {
            "action": item["action"],
            "path": item["path"],
            "kind": item["kind"],
            "backup": rel,
            "sha256": sha256_bytes(item["old_bytes"]),
            "mode": item["mode"],
        }
        if item["action"] == "rename":
            change["from"] = item["from"]
        changes.append(change)
    manifest = {
        "version": 1,
        "created_at": time.time(),
        "root": os.path.abspath(root),
        "haring_root": os.path.abspath(haring_root),
        "baseline": baseline,
        "changes": changes,
    }
    save_manifest(backup_dir, manifest)
    return manifest


def apply_plan(plan):
    for item in plan:
        if item["action"] == "rename":
            os.rename(item["from"], item["path"])
        else:
            atomic_write_bytes(item["path"], item["new_bytes"], item["mode"])


def verify_backups(backup_dir, manifest):
    errors = []
    for change in manifest.get("changes", []):
        path = os.path.join(backup_dir, change["backup"])
        if not os.path.isfile(path):
            errors.append(f"missing backup file: {path}")
        elif sha256_file(path) != change["sha256"]:
            errors.append(f"backup hash changed: {path}")
    return errors


def rollback(backup_dir):
    backup_dir = os.path.abspath(backup_dir)
    manifest = load_manifest(backup_dir)
    errors = verify_backups(backup_dir, manifest)
    if errors:
        raise MigrationError("cannot roll back: " + "; ".join(errors))
    actions = []
    for change in reversed(manifest["changes"]):
        backup_path = os.path.join(backup_dir, change["backup"])
        if change["action"] == "rename":
            target = change["from"]
            new_path = change["path"]
            if os.path.lexists(new_path):
                if os.path.isdir(new_path) and not os.path.islink(new_path):
                    raise MigrationError(f"cannot remove directory during rollback: {new_path}")
                os.unlink(new_path)
                actions.append(("removed", new_path))
        else:
            target = change["path"]
        if os.path.isdir(target) and not os.path.islink(target):
            raise MigrationError(f"cannot restore over a directory: {target}")
        restore_file(backup_path, target)
        actions.append(("restored", target))
    return actions


def parse_meta_lines(path, data):
    text = decode_text(path, data)
    entries = []
    for line in text.splitlines():
        content, _ = split_eol(line)
        if "=" in content:
            key, raw = content.split("=", 1)
            entries.append((key, raw, meta_core(raw)))
    return entries


def check_no_old(path, kind, data):
    errors = []
    if kind == "workflow-state":
        text = decode_text(path, data)
        obj = strict_json_loads(path, text)
        impl = obj.get("implementation") if isinstance(obj, dict) else None
        if isinstance(impl, dict) and "managerReview" in impl:
            errors.append(f"{path}: implementation.managerReview remains")
        passes = obj.get("passes") if isinstance(obj, dict) else None
        if isinstance(passes, dict):
            for key, value in passes.items():
                if value == OLD_DECIDES:
                    errors.append(f"{path}: passes.{key} remains {OLD_DECIDES}")
    elif kind == "queue":
        text = decode_text(path, data)
        obj = strict_json_loads(path, text)
        for key in ("owner", "owner_lost_from"):
            if isinstance(obj, dict) and obj.get(key) == OLD:
                errors.append(f"{path}: {key} remains {OLD}")
        settings = obj.get("settings") if isinstance(obj, dict) else None
        if isinstance(settings, dict) and settings.get("effort_policy") == OLD_DECIDES:
            errors.append(f"{path}: settings.effort_policy remains {OLD_DECIDES}")
        events = obj.get("events") if isinstance(obj, dict) else None
        if isinstance(events, list):
            for number, event in enumerate(events, 1):
                if not isinstance(event, dict):
                    continue
                for key in ("owner", "by", "previous_owner"):
                    if event.get(key) == OLD:
                        errors.append(f"{path}: event {number} {key} remains {OLD}")
    elif kind == "owners":
        text = decode_text(path, data)
        for number, line in enumerate(text.splitlines(), 1):
            fields = line.split()
            if not fields:
                continue
            if fields[0] == OLD_REVIEW:
                errors.append(f"{path}: line {number} still names {OLD_REVIEW}")
            if len(fields) >= 2 and fields[1] == OLD:
                errors.append(f"{path}: line {number} owner remains {OLD}")
    elif kind == "run-meta":
        for key, raw, value in parse_meta_lines(path, data):
            if key == "effort_policy" and value == OLD_DECIDES:
                errors.append(f"{path}: effort_policy remains {OLD_DECIDES}")
    elif kind == "question-meta":
        for key, raw, value in parse_meta_lines(path, data):
            if key == "target" and value == OLD:
                errors.append(f"{path}: target remains {OLD}")
    elif kind == "drivers":
        text = decode_text(path, data)
        for number, line in enumerate(text.splitlines(), 1):
            fields = line.split()
            if not fields or fields[0].startswith("#") or len(fields) < 2:
                continue
            key, value = fields[0], fields[1]
            if key == "challenge" and value == OLD_ONLY:
                errors.append(f"{path}: line {number} challenge remains {OLD_ONLY}")
            if key in ("qa-pass", "challenger-pass", "chief-pass") and value == OLD_DECIDES:
                errors.append(f"{path}: line {number} {key} remains {OLD_DECIDES}")
    elif kind == "models":
        text = decode_text(path, data)
        for number, line in enumerate(text.splitlines(), 1):
            fields = line.split()
            if not fields or fields[0].startswith("#") or len(fields) < 4:
                continue
            if fields[3] == OLD_DECIDES:
                errors.append(f"{path}: line {number} model effort remains {OLD_DECIDES}")
    return errors


def project_of_selection(path):
    marker = os.sep + ".haring" + os.sep + "jobs" + os.sep
    index = path.find(marker)
    return path[:index] if index >= 0 else None


def new_reader_checks(manifest, script_dir):
    errors = []
    lib_dir = os.path.join(script_dir, "lib")
    if not os.path.isdir(lib_dir):
        return [f"new reader library not found: {lib_dir}"]
    if lib_dir not in sys.path:
        sys.path.insert(0, lib_dir)
    try:
        import haring_driver
        import haring_question
        import haring_queue
        import haring_runs
        import haring_workflow
    except Exception as exc:
        return [f"could not import new readers from {lib_dir}: {exc}"]

    baseline = manifest["baseline"]
    projects = baseline["projects"]
    haring_root = manifest["haring_root"]
    known_jobs = set()
    for project, names in baseline.get("job_dirs", {}).items():
        for name in names:
            known_jobs.add(os.path.abspath(os.path.join(project, ".haring", "runs", name)))
    for path, encoded in baseline.get("selection", {}).items():
        if not os.path.isfile(path):
            continue
        data = read_bytes(path)
        if base64.b64encode(data).decode("ascii") != encoded:
            errors.append(f"selection file changed: {path}")
            continue
        try:
            lines = data.decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            errors.append(f"{path}: not UTF-8: {exc}")
            continue
        for line in lines:
            fields = line.split()
            if len(fields) != 2:
                continue
            try:
                float(fields[0])
            except ValueError:
                continue
            job_id = fields[1]
            if job_id == "-":
                continue
            project = project_of_selection(os.path.abspath(path))
            if not project:
                errors.append(f"selection file has no project: {path}")
                break
            job_path = os.path.abspath(
                os.path.join(project, ".haring", "runs", job_id))
            if job_path not in known_jobs:
                continue
            if not os.path.isdir(job_path) or not os.path.isfile(
                    os.path.join(job_path, "orchestrator")):
                errors.append(f"{path}: selected job {job_id} is missing after migration")
                continue
            try:
                resolved = haring_runs.resolve_job(job_path)
                if os.path.abspath(resolved) != os.path.abspath(job_path):
                    errors.append(f"{path}: selected job {job_id} resolved to {resolved}")
            except Exception as exc:
                errors.append(f"{path}: selected job {job_id} refused: {exc}")

    for project in projects:
        runs = os.path.join(project, ".haring", "runs")
        for job_name in baseline.get("job_dirs", {}).get(project, []):
            job = os.path.join(runs, job_name)
            has_orch = os.path.isfile(os.path.join(job, "orchestrator"))
            if job in baseline.get("job_files", {}) and not has_orch:
                errors.append(f"{job}: orchestrator job file is missing")
            if not has_orch:
                continue
            try:
                resolved = haring_runs.resolve_job(job)
                if os.path.abspath(resolved) != os.path.abspath(job):
                    errors.append(f"{job}: new reader resolved to {resolved}")
            except Exception as exc:
                errors.append(f"{job}: new reader refused job: {exc}")
            try:
                haring_workflow.show(job)
            except Exception as exc:
                errors.append(f"{job}: new workflow reader refused state: {exc}")
            owners_path = os.path.join(job, "workflow-state.owners")
            if os.path.isfile(owners_path):
                try:
                    text = read_bytes(owners_path).decode("utf-8")
                except UnicodeDecodeError as exc:
                    errors.append(f"{owners_path}: not UTF-8: {exc}")
                    text = ""
                for number, line in enumerate(text.splitlines(), 1):
                    fields = line.split()
                    if not fields:
                        continue
                    valid = (len(fields) == 2 and fields[0] in haring_workflow.STEPS
                             and fields[1] == "orchestrator") or (
                                 len(fields) == 3 and fields[0] in haring_workflow.STEPS
                                 and fields[1] == "haring" and fields[2])
                    if not valid:
                        errors.append(f"{owners_path}: new reader would ignore line {number}: {line!r}")
                try:
                    haring_workflow._read_owners(job)
                except Exception as exc:
                    errors.append(f"{owners_path}: new owner reader failed: {exc}")
            agents = os.path.join(job, "agents")
            if os.path.isdir(agents):
                for run_name in sorted(os.listdir(agents)):
                    run = os.path.join(agents, run_name)
                    meta = os.path.join(run, "meta")
                    if os.path.isdir(run) and os.path.isfile(meta):
                        try:
                            for key, raw, value in parse_meta_lines(meta, read_bytes(meta)):
                                if key == "effort_policy" and value == OLD_DECIDES:
                                    errors.append(f"{meta}: effort_policy remains {OLD_DECIDES}")
                        except MigrationError as exc:
                            errors.append(str(exc))
                        try:
                            haring_workflow.observed_step(run)
                            haring_workflow.resumed_from(run)
                        except Exception as exc:
                            errors.append(f"{meta}: new meta reader failed: {exc}")
            queues = os.path.join(job, "queues")
            if os.path.isdir(queues):
                for queue_name in sorted(os.listdir(queues)):
                    queue_dir = os.path.join(queues, queue_name)
                    if not os.path.isfile(os.path.join(queue_dir, "queue.json")):
                        continue
                    try:
                        record = haring_queue.load_record(queue_dir)
                        record_job = record.get("job")
                        if record_job and os.path.realpath(record_job) != os.path.realpath(job):
                            errors.append(f"{queue_dir}: queue job reference changed: {record_job}")
                    except Exception as exc:
                        errors.append(f"{queue_dir}: new queue reader refused record: {exc}")
        questions = os.path.join(project, ".haring", "questions")
        if os.path.isdir(questions):
            for name in sorted(os.listdir(questions)):
                conv = os.path.join(questions, name)
                meta_path = os.path.join(conv, "meta")
                if not os.path.isdir(conv) or not os.path.isfile(meta_path):
                    continue
                try:
                    meta = haring_question.read_meta(conv)
                    if meta.get("target") == OLD:
                        errors.append(f"{meta_path}: target remains {OLD}")
                except Exception as exc:
                    errors.append(f"{meta_path}: new question reader failed: {exc}")
        for path, kind in (("drivers", "drivers"), ("models", "models")):
            settings_path = os.path.join(project, ".haring", path)
            if os.path.isfile(settings_path):
                errors.extend(settings_reader_checks(settings_path, kind, haring_driver))
    for name, kind in (("drivers", "drivers"), ("models", "models")):
        settings_path = os.path.join(haring_root, name)
        if os.path.isfile(settings_path):
            errors.extend(settings_reader_checks(settings_path, kind, haring_driver))
    return errors


def settings_reader_checks(path, kind, haring_driver):
    errors = []
    try:
        text = read_bytes(path).decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [f"{path}: cannot read settings: {exc}"]
    for number, line in enumerate(text.splitlines(), 1):
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        if kind == "drivers":
            if len(fields) < 2:
                continue
            key, value = fields[0], fields[1]
            if key == "challenge":
                if value == OLD_ONLY:
                    errors.append(f"{path}: line {number} has {OLD_ONLY}")
                elif haring_driver.canonical_challenge(value) is None:
                    errors.append(f"{path}: line {number} challenge is invalid: {value!r}")
            elif key in ("qa-pass", "challenger-pass", "chief-pass"):
                if value == OLD_DECIDES:
                    errors.append(f"{path}: line {number} has {OLD_DECIDES}")
                elif haring_driver.canonical_pass(value) is None:
                    errors.append(f"{path}: line {number} {key} is invalid: {value!r}")
        elif kind == "models":
            if len(fields) >= 4 and fields[3] == OLD_DECIDES:
                errors.append(f"{path}: line {number} has model effort {OLD_DECIDES}")
    return errors


def validate_manifest(backup_dir, script_dir):
    backup_dir = os.path.abspath(backup_dir)
    manifest = load_manifest(backup_dir)
    errors = verify_backups(backup_dir, manifest)
    if errors:
        return manifest, errors
    baseline = manifest["baseline"]
    changes = manifest["changes"]
    by_path = {}
    for change in changes:
        if change["action"] == "rename":
            by_path[change["path"]] = change
        else:
            by_path[change["path"]] = change

    try:
        current_projects = discover_projects(manifest["root"])
    except MigrationError as exc:
        errors.append(str(exc))
        current_projects = []
    if sorted(current_projects) != sorted(baseline["projects"]):
        errors.append(f"project roots changed: {baseline['projects']} -> {current_projects}")
    try:
        current_state = scan_structured(baseline["projects"], manifest["haring_root"])
    except MigrationError as exc:
        errors.append(str(exc))
        current_state = {"files": {}, "job_dirs": {}, "job_files": {}, "selection": {}}
    if set(current_state["files"]) != set(baseline["files"]):
        missing = sorted(set(baseline["files"]) - set(current_state["files"]))
        extra = sorted(set(current_state["files"]) - set(baseline["files"]))
        if missing:
            errors.append(f"structured files missing: {missing}")
        if extra:
            errors.append(f"unexpected structured files: {extra}")
    if current_state["job_dirs"] != baseline["job_dirs"]:
        errors.append("job folder lists changed")
    for job_dir in baseline["job_files"]:
        old_path = os.path.join(job_dir, "manager")
        new_path = os.path.join(job_dir, "orchestrator")
        if os.path.lexists(old_path):
            errors.append(f"old job file remains: {old_path}")
        if not os.path.isfile(new_path):
            errors.append(f"new job file missing: {new_path}")

    rename_changes = [c for c in changes if c["action"] == "rename"]
    for change in rename_changes:
        old_path, new_path = change["from"], change["path"]
        if os.path.lexists(old_path):
            errors.append(f"renamed source remains: {old_path}")
        if not os.path.isfile(new_path):
            errors.append(f"renamed target missing: {new_path}")
            continue
        backup_path = os.path.join(backup_dir, change["backup"])
        if read_bytes(new_path) != read_bytes(backup_path):
            errors.append(f"renamed job file content changed: {new_path}")

    for path, info in sorted(baseline["files"].items()):
        kind = info["kind"]
        if not os.path.isfile(path):
            errors.append(f"structured file missing: {path}")
            continue
        if path in by_path:
            change = by_path[path]
            if change["action"] != "rewrite":
                continue
            backup_path = os.path.join(backup_dir, change["backup"])
            old_bytes = read_bytes(backup_path)
            new_actual = read_bytes(path)
            try:
                expected, did = TRANSFORMS[kind](path, old_bytes)
            except MigrationError as exc:
                errors.append(f"{path}: expected transform failed: {exc}")
                continue
            if not did:
                errors.append(f"{path}: planned change transforms to nothing")
                continue
            if kind in ("workflow-state", "queue"):
                try:
                    actual_obj = strict_json_loads(path, decode_text(path, new_actual))
                    expected_obj = strict_json_loads(path, decode_text(path, expected))
                    if actual_obj != expected_obj:
                        errors.append(f"{path}: semantic JSON comparison failed")
                except MigrationError as exc:
                    errors.append(str(exc))
            elif new_actual != expected:
                errors.append(f"{path}: structured comparison failed")
            for item in check_no_old(path, kind, new_actual):
                errors.append(item)
        else:
            if sha256_file(path) != info["sha256"]:
                errors.append(f"unrelated structured file changed: {path}")
            for item in check_no_old(path, kind, read_bytes(path)):
                errors.append(item)
    errors.extend(new_reader_checks(manifest, script_dir))
    return manifest, errors


def print_plan(plan):
    for item in plan:
        if item["action"] == "rename":
            print(f"rename {item['from']} -> {item['path']}")
        else:
            print(f"rewrite {item['path']} ({item['kind']})")


def run_migration(args, root, haring_root):
    if not args.backup_dir:
        raise MigrationError("migration needs --backup-dir")
    backup_dir = os.path.abspath(os.path.expanduser(args.backup_dir))
    projects = discover_projects(root)
    plan, baseline = make_plan(projects, haring_root)
    print(f"root: {os.path.abspath(root)}")
    print(f"haring root: {os.path.abspath(haring_root)}")
    print(f"projects: {len(projects)}")
    if not plan:
        print("no structured files need migration")
        return 0
    print(f"planned changes: {len(plan)}")
    print_plan(plan)
    manifest = backup_plan(backup_dir, plan, baseline, root, haring_root)
    print(f"backed up {len(manifest['changes'])} changed file(s) -> {backup_dir}")
    try:
        apply_plan(plan)
    except Exception as exc:
        print(f"apply failed: {exc}", file=sys.stderr)
        rollback(backup_dir)
        print(f"rolled back every changed file -> {backup_dir}")
        return 1
    _, errors = validate_manifest(backup_dir, SCRIPT_DIR)
    if errors:
        print("validation failed:", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        try:
            rollback(backup_dir)
            print(f"rolled back every changed file -> {backup_dir}", file=sys.stderr)
        except Exception as exc:
            print(f"automatic rollback failed: {exc}", file=sys.stderr)
        return 1
    job_count = len(manifest["baseline"]["job_files"])
    print(f"validated {job_count} job(s), {len(projects)} project(s), "
          f"{len(manifest['changes'])} changed structured record(s)")
    return 0


def run_validate(args):
    if not args.backup_dir:
        raise MigrationError("--validate needs --backup-dir")
    backup_dir = os.path.abspath(os.path.expanduser(args.backup_dir))
    manifest, errors = validate_manifest(backup_dir, SCRIPT_DIR)
    if errors:
        print("validation failed:", file=sys.stderr)
        for error in errors:
            print(f"  {error}", file=sys.stderr)
        return 1
    print(f"validation ok: {len(manifest['baseline']['job_files'])} job(s), "
          f"{len(manifest['baseline']['projects'])} project(s), "
          f"{len(manifest['changes'])} changed structured record(s); "
          "new reader and semantic comparison passed")
    return 0


def run_rollback(args):
    backup_dir = os.path.abspath(os.path.expanduser(args.rollback))
    actions = rollback(backup_dir)
    for action, path in actions:
        print(f"{action} {path}")
    restored = sum(1 for action, _ in actions if action == "restored")
    removed = sum(1 for action, _ in actions if action == "removed")
    print(f"rollback ok: restored {restored} file(s), removed {removed} migrated name(s) "
          f"from {backup_dir}")
    return 0


def parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Migrate Haring settings and project records from manager to orchestrator.",
        epilog="Cutover order and rollback steps are printed by --print-cutover-order.")
    parser.add_argument("--root", default=None,
                        help="projects root to search (default ~/Documents/projects)")
    parser.add_argument("--haring-root", default=None,
                        help="Haring root holding saved drivers/models (default: script directory)")
    parser.add_argument("--backup-dir", default=None,
                        help="new backup directory for migration, or existing one for --validate")
    parser.add_argument("--validate", action="store_true",
                        help="validate an already migrated run against its backup manifest")
    parser.add_argument("--rollback", metavar="BACKUP_DIR",
                        help="restore changed files from a backup directory")
    parser.add_argument("--print-cutover-order", action="store_true",
                        help="print the cutover and rollback order")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.print_cutover_order:
        print(CUTOVER_ORDER, end="")
        return 0
    if args.rollback and args.validate:
        print("--rollback and --validate cannot be combined", file=sys.stderr)
        return 2
    try:
        if args.rollback:
            return run_rollback(args)
        if args.validate:
            return run_validate(args)
        root = os.path.abspath(os.path.expanduser(args.root or DEFAULT_ROOT))
        if args.haring_root:
            haring_root = os.path.abspath(os.path.expanduser(args.haring_root))
        elif args.root and (os.path.exists(os.path.join(root, "drivers"))
                            or os.path.exists(os.path.join(root, "models"))):
            haring_root = root
        else:
            haring_root = SCRIPT_DIR
        return run_migration(args, root, haring_root)
    except MigrationError as exc:
        print(f"migrate-orchestrator: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
