"""Named profiles for Haring's saved driver, model and effort per kind.

The active profile is the live Haring-wide settings: the kind lines of
<haring-root>/drivers and the matching <driver> <kind> lines of
<haring-root>/models. The catalog <haring-root>/profiles holds the active name
and the inactive profiles, one [<name>] header followed by
<kind> <driver> <model> [<effort>] lines for each.

When the catalog is missing, every profile command reads a seeded catalog in
memory: active Current plus every profile in the tracked
<haring-root>/suggested-profiles file. A command that changes the catalog writes
it under the profiles lock only after its checks pass.

bin/haring-model runs this file for the profile commands.
"""
import contextlib, fcntl, os, sys

import haring_driver

KINDS = ("worker", "qa", "challenger", "chief", "supervisor")
LIST_KINDS = ("supervisor", "worker", "challenger", "chief", "qa")
MAX_NAME = 40
ACTIVE_NAME = "Current"


class ProfileError(Exception):
    """A refusal the command-line entry prints and exits 2 on."""


class CatalogError(Exception):
    """A catalog or suggested file that cannot be read or parsed; exits 1."""


def profiles_path(haring):
    return os.path.join(haring, "profiles")


def suggested_path(haring):
    return os.path.join(haring, "suggested-profiles")


def lock_path(haring):
    return os.path.join(haring, "profiles.lock")


def normalize_name(raw):
    """The trimmed profile name, or ProfileError when it breaks the name rules."""
    name = raw.strip(" ")
    if not name:
        raise ProfileError(f"invalid profile name: {raw!r}: the name is empty after trimming spaces")
    if len(name) > MAX_NAME:
        raise ProfileError(f"invalid profile name: {raw!r}: the name is longer than {MAX_NAME} characters")
    if "[" in name or "]" in name:
        raise ProfileError(f"invalid profile name: {raw!r}: the name contains [ or ]")
    if "\n" in name or "\r" in name:
        raise ProfileError(f"invalid profile name: {raw!r}: the name contains a newline")
    if name.startswith("-"):
        raise ProfileError(f"invalid profile name: {raw!r}: the name starts with -")
    return name


def same_name(a, b):
    return a.casefold() == b.casefold()


def _read_text(path):
    try:
        with open(path) as f:
            return f.read()
    except OSError as exc:
        raise CatalogError(f"cannot read {path}: {exc}")


def _bad(path, line_no, message):
    raise CatalogError(f"cannot parse {path} at line {line_no}: {message}")


def _parse_kind_line(path, number, line, rows, profile_name):
    fields = line.split()
    if len(fields) not in (3, 4):
        _bad(path, number, "expected `<kind> <driver> <model> [<effort>]`")
    kind, driver, model = fields[0], fields[1], fields[2]
    effort = fields[3] if len(fields) == 4 else None
    if kind not in KINDS:
        _bad(path, number, f"unknown kind: {kind}")
    if kind in rows:
        _bad(path, number, f"duplicate kind {kind} in profile {profile_name}")
    rows[kind] = (driver, model, effort)


def _parse_header(path, number, line, seen):
    if not line.endswith("]") or line.count("[") != 1 or line.count("]") != 1:
        _bad(path, number, "expected a [<name>] header")
    raw_name = line[1:-1]
    try:
        name = normalize_name(raw_name)
    except ProfileError as exc:
        raise CatalogError(f"cannot parse {path} at line {number}: {exc}")
    if name != raw_name:
        _bad(path, number, "the profile name has leading or trailing spaces")
    folded = name.casefold()
    if folded in seen:
        _bad(path, number, f"duplicate profile name: {name}")
    seen[folded] = name
    return name


def _parse_catalog_text(text, path):
    lines = text.splitlines()
    if not lines:
        raise CatalogError(f"cannot parse {path}: the file is empty")
    first = lines[0].strip()
    parts = first.split(None, 1)
    if len(parts) != 2 or parts[0] != "active":
        raise CatalogError(f"cannot parse {path} at line 1: expected `active <name>`")
    raw_active = parts[1]
    try:
        active = normalize_name(raw_active)
    except ProfileError as exc:
        raise CatalogError(f"cannot parse {path} at line 1: {exc}")
    if active != raw_active:
        raise CatalogError(f"cannot parse {path} at line 1: the active name has leading or trailing spaces")
    profiles = []
    seen = {active.casefold(): active}
    current = None
    current_name = None
    for number, raw_line in enumerate(lines[1:], start=2):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("["):
            current_name = _parse_header(path, number, line, seen)
            current = {}
            profiles.append((current_name, current))
            continue
        if current is None:
            _bad(path, number, "a kind line before any [<name>] header")
        _parse_kind_line(path, number, line, current, current_name)
    return active, profiles


def _parse_suggested_text(text, path):
    profiles = []
    seen = {}
    current = None
    current_name = None
    for number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("["):
            current_name = _parse_header(path, number, line, seen)
            current = {}
            profiles.append((current_name, current))
            continue
        if current is None:
            _bad(path, number, "a kind line before any [<name>] header")
        _parse_kind_line(path, number, line, current, current_name)
    return profiles


def read_suggested(haring):
    path = suggested_path(haring)
    return _parse_suggested_text(_read_text(path), path)


def live_profile(haring):
    """The live Haring-wide settings as kind -> (driver, model or None, effort or None)."""
    rows = {}
    for kind in LIST_KINDS:
        driver, _ = haring_driver.saved_driver(haring, kind)
        if not driver or driver == haring_driver.NOT_SET:
            continue
        model, effort, _ = haring_driver.saved_model(haring, driver, kind)
        rows[kind] = (driver, model, effort)
    return rows


def stored_rows(rows):
    """The rows that can be written to a profile: only kinds with both a driver and a model."""
    out = {}
    for kind, (driver, model, effort) in rows.items():
        if model:
            out[kind] = (driver, model, effort)
    return out


class Catalog:
    def __init__(self, active, profiles, exists):
        self.active = active
        self.profiles = profiles
        self.exists = exists

    def all_names(self):
        names = [self.active] + [name for name, _ in self.profiles]
        return sorted(names, key=lambda name: (name.casefold(), name))

    def find(self, raw_name):
        name = normalize_name(raw_name)
        if same_name(name, self.active):
            return "active", self.active, None
        for profile_name, rows in self.profiles:
            if same_name(name, profile_name):
                return "inactive", profile_name, rows
        names = ", ".join(self.all_names())
        raise ProfileError(f"unknown profile: {name}\n  the profiles are: {names}")

    def existing_name(self, raw_name):
        name = normalize_name(raw_name)
        if same_name(name, self.active):
            return self.active
        for profile_name, _ in self.profiles:
            if same_name(name, profile_name):
                return profile_name
        return None


def load_catalog(haring):
    path = profiles_path(haring)
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        suggested = read_suggested(haring)
        return Catalog(ACTIVE_NAME, [(name, dict(rows)) for name, rows in suggested], False)
    except OSError as exc:
        raise CatalogError(f"cannot read {path}: {exc}")
    active, profiles = _parse_catalog_text(text, path)
    return Catalog(active, profiles, True)


def format_catalog(catalog):
    lines = [f"active {catalog.active}"]
    for name, rows in catalog.profiles:
        lines.append(f"[{name}]")
        for kind, (driver, model, effort) in rows.items():
            line = f"{kind} {driver} {model}"
            if effort:
                line += f" {effort}"
            lines.append(line)
    return "\n".join(lines) + "\n"


def write_catalog(haring, catalog):
    path = profiles_path(haring)
    tmp = f"{path}.tmp.{os.getpid()}"
    data = format_catalog(catalog)
    try:
        with open(tmp, "w") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise CatalogError(f"cannot write {path}: {exc}")


@contextlib.contextmanager
def locked(haring):
    """Hold the profiles lock for one read and write of the catalog."""
    fd = os.open(lock_path(haring), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def active_if_exists(haring):
    path = profiles_path(haring)
    try:
        with open(path) as f:
            text = f.read()
    except FileNotFoundError:
        return ""
    except OSError as exc:
        raise CatalogError(f"cannot read {path}: {exc}")
    active, _ = _parse_catalog_text(text, path)
    return active


def list_profiles(haring):
    catalog = load_catalog(haring)
    suggested = {name.casefold() for name, _ in read_suggested(haring)}
    entries = [(catalog.active, True)] + [(name, False) for name, _ in catalog.profiles]
    entries.sort(key=lambda item: (item[0].casefold(), item[0]))
    lines = []
    for name, is_active in entries:
        line = ("* " if is_active else "") + name
        if is_active:
            line += " (Haring-wide)"
        if name.casefold() in suggested:
            line += " (suggested)"
        lines.append(line)
    return lines


def show_rows(haring, raw_name):
    catalog = load_catalog(haring)
    kind_found, _, rows = catalog.find(raw_name)
    source = live_profile(haring) if kind_found == "active" else rows
    lines = []
    for kind in LIST_KINDS:
        if kind not in source:
            lines.append("\t".join([f"{kind}:", "not set"]))
            continue
        driver, model, effort = source[kind]
        note = haring_driver.driver_unusable_reason(driver)
        if model is None:
            cells = [f"{kind}:", driver, "model not set"]
            if note:
                cells.extend(["", note])
            lines.append("\t".join(cells))
            continue
        cells = [f"{kind}:", driver, model]
        if effort:
            cells.append(effort)
            if note:
                cells.append(note)
        elif note:
            cells.extend(["", note])
        lines.append("\t".join(cells))
    return lines


def status(haring, raw_name):
    catalog = load_catalog(haring)
    kind_found, name, _ = catalog.find(raw_name)
    return f"{kind_found}\t{name}"


def driver_for(haring, raw_name, kind):
    catalog = load_catalog(haring)
    kind_found, name, rows = catalog.find(raw_name)
    if kind_found == "active":
        driver, _ = haring_driver.saved_driver(haring, kind)
        if not driver or driver == haring_driver.NOT_SET:
            raise ProfileError(
                f"the {kind} driver is not set in {os.path.join(haring, 'drivers')}; "
                f"save it with haring-agent-driver --kind {kind} --driver <driver>.")
        return driver
    if kind not in rows:
        raise ProfileError(
            f"the {kind} driver is not set in profile {name}; add one with --worker <driver>.")
    return rows[kind][0]


def suggested_name_for(haring, name):
    for suggested_name, _ in read_suggested(haring):
        if same_name(suggested_name, name):
            return suggested_name
    return None


def create_profile(haring, raw_name, raw_from=None):
    catalog = load_catalog(haring)
    name = normalize_name(raw_name)
    existing = catalog.existing_name(name)
    if existing is not None:
        raise ProfileError(f"a profile named {existing} already exists")
    if raw_from is not None:
        catalog.find(raw_from)
    with locked(haring):
        catalog = load_catalog(haring)
        name = normalize_name(raw_name)
        existing = catalog.existing_name(name)
        if existing is not None:
            raise ProfileError(f"a profile named {existing} already exists")
        if raw_from is not None:
            kind_found, source_name, source_rows = catalog.find(raw_from)
            rows = stored_rows(live_profile(haring)) if kind_found == "active" else dict(source_rows)
        else:
            source_name = catalog.active
            rows = stored_rows(live_profile(haring))
        catalog.profiles.append((name, rows))
        write_catalog(haring, catalog)
    return [f"profile {name}: created from {source_name} -> {profiles_path(haring)}"]


def remove_profile(haring, raw_name):
    def refuse_if_needed(catalog):
        kind_found, name, _ = catalog.find(raw_name)
        if kind_found == "active":
            if 1 + len(catalog.profiles) == 1:
                raise ProfileError(
                    f"refused — {name} is the only profile; the main profile cannot be removed")
            raise ProfileError(
                f'refused — {name} is the active profile; switch to another profile with '
                f'haring-model --use "<other>" before removing the active profile')
        return name

    refuse_if_needed(load_catalog(haring))
    with locked(haring):
        catalog = load_catalog(haring)
        name = refuse_if_needed(catalog)
        catalog.profiles = [(pname, rows) for pname, rows in catalog.profiles if pname != name]
        write_catalog(haring, catalog)
    return [f"profile {name}: removed -> {profiles_path(haring)}"]


def _check_rename_collision(catalog, kind_found, old_name, new_name):
    if kind_found == "active":
        if same_name(new_name, catalog.active):
            return
        existing = catalog.existing_name(new_name)
        if existing is not None:
            raise ProfileError(f"a profile named {existing} already exists")
        return
    if same_name(new_name, catalog.active):
        raise ProfileError(f"a profile named {catalog.active} already exists")
    for profile_name, _ in catalog.profiles:
        if profile_name == old_name:
            continue
        if same_name(new_name, profile_name):
            raise ProfileError(f"a profile named {profile_name} already exists")


def rename_profile(haring, raw_old, raw_new):
    catalog = load_catalog(haring)
    kind_found, old_name, _ = catalog.find(raw_old)
    new_name = normalize_name(raw_new)
    _check_rename_collision(catalog, kind_found, old_name, new_name)
    old_suggested = suggested_name_for(haring, old_name)
    new_suggested = suggested_name_for(haring, new_name)
    with locked(haring):
        catalog = load_catalog(haring)
        kind_found, old_name, _ = catalog.find(raw_old)
        new_name = normalize_name(raw_new)
        _check_rename_collision(catalog, kind_found, old_name, new_name)
        if kind_found == "active":
            catalog.active = new_name
        else:
            catalog.profiles = [(new_name if pname == old_name else pname, rows)
                                for pname, rows in catalog.profiles]
        write_catalog(haring, catalog)
    line = f"profile {old_name}: renamed to {new_name} -> {profiles_path(haring)}"
    if old_suggested and not (new_suggested and same_name(old_suggested, new_suggested)):
        line += "; the suggested setup for the old name is lost"
    return [line]


def set_kinds(haring, raw_profile, records):
    def refuse_if_needed(catalog):
        kind_found, name, rows = catalog.find(raw_profile)
        if kind_found == "active":
            raise ProfileError(
                f"profile {name} is active; edit it with a plain haring-model write")
        return name, rows

    refuse_if_needed(load_catalog(haring))
    with locked(haring):
        catalog = load_catalog(haring)
        name, rows = refuse_if_needed(catalog)
        for kind, driver, model, effort in records:
            if kind not in KINDS:
                raise ProfileError(f"unknown kind: {kind}")
            rows[kind] = (driver, model, effort)
        write_catalog(haring, catalog)


USAGE = ("usage: haring_profiles.py list | show-rows <profile> | active-if-exists | "
         "status <profile> | driver <profile> <kind> | create <profile> [--from <profile>] | "
         "remove <profile> | rename <old> <new> | set-kinds <profile>")


def main(argv):
    haring = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    try:
        command = argv[1] if len(argv) > 1 else ""
        if command == "list" and len(argv) == 2:
            for line in list_profiles(haring):
                print(line)
            return 0
        if command == "show-rows" and len(argv) == 3:
            for line in show_rows(haring, argv[2]):
                print(line)
            return 0
        if command == "active-if-exists" and len(argv) == 2:
            active = active_if_exists(haring)
            if active:
                print(active)
            return 0
        if command == "status" and len(argv) == 3:
            print(status(haring, argv[2]))
            return 0
        if command == "driver" and len(argv) == 4:
            print(driver_for(haring, argv[2], argv[3]))
            return 0
        if command == "create" and len(argv) in (3, 5) and (len(argv) == 3 or argv[3] == "--from"):
            for line in create_profile(haring, argv[2], argv[4] if len(argv) == 5 else None):
                print(line)
            return 0
        if command == "remove" and len(argv) == 3:
            for line in remove_profile(haring, argv[2]):
                print(line)
            return 0
        if command == "rename" and len(argv) == 4:
            for line in rename_profile(haring, argv[2], argv[3]):
                print(line)
            return 0
        if command == "set-kinds" and len(argv) == 3:
            records = []
            for line in sys.stdin.read().splitlines():
                if not line:
                    continue
                fields = line.split("\t")
                if len(fields) != 5:
                    raise ProfileError("bad setting record")
                kind, model, effort_field, driver, _ = fields
                effort = None if effort_field == "-" else effort_field
                records.append((kind, driver, model, effort))
            set_kinds(haring, argv[2], records)
            return 0
    except ProfileError as exc:
        print(f"haring-model: {exc}", file=sys.stderr)
        return 2
    except CatalogError as exc:
        print(f"haring-model: {exc}", file=sys.stderr)
        return 1
    print(USAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
