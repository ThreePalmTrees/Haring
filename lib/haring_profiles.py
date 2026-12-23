"""Named profiles for Haring's saved driver, model and effort per kind.

A profile name Haring provides means the rows in <haring-root>/suggested-profiles.
A user-created profile means the rows stored in <haring-root>/profiles; the live
settings in <haring-root>/drivers and <haring-root>/models are the active profile
when it is user-created. The catalog holds the active name, the user-created
profiles and the copy and switching records for format 2.

When the catalog is missing, profile commands read a catalog in memory with
active Current and no user profiles; shipped profiles come from
<suggested-profiles>. A command that changes the catalog writes it under the
profiles lock only after its checks pass. An old-format catalog is backed up
once as profiles.old and rewritten as format 2 at its first write.

bin/haring-model runs this file for the profile commands.
"""
import contextlib, fcntl, os, subprocess, sys, unicodedata

import haring_driver

KINDS = ("worker", "qa", "challenger", "chief", "supervisor")
LIST_KINDS = ("supervisor", "worker", "challenger", "chief", "qa")
MAX_NAME = 60
ACTIVE_NAME = "Current"
FORMAT_LINE = "format 2"

_NOTICES = []


def _notice(message):
    if message not in _NOTICES:
        _NOTICES.append(message)


def drain_notices():
    notices = list(_NOTICES)
    _NOTICES.clear()
    return notices


class ProfileError(Exception):
    """A refusal the command-line entry prints and exits 2 on."""


class CatalogError(Exception):
    """A catalog or suggested file that cannot be read or parsed; exits 1."""


def profiles_path(haring):
    return os.path.join(haring, "profiles")


def old_profiles_path(haring):
    return os.path.join(haring, "profiles.old")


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
    if '"' in name:
        raise ProfileError(f"invalid profile name: {raw!r}: the name contains a double quote")
    if any(unicodedata.category(ch) == "Cc" for ch in name):
        raise ProfileError(f"invalid profile name: {raw!r}: the name contains a control character")
    if name.startswith("-"):
        raise ProfileError(f"invalid profile name: {raw!r}: the name starts with -")
    if name == "*":
        raise ProfileError(f"invalid profile name: {raw!r}: the name * is reserved")
    return name


def same_name(a, b):
    return a is not None and b is not None and a.casefold() == b.casefold()


def _read_text(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"cannot read {path}: {exc}")


def _bad(path, line_no, message):
    raise CatalogError(f"cannot parse {path} at line {line_no}: {message}")


def _parse_tab_name(path, number, raw, field):
    try:
        name = normalize_name(raw)
    except ProfileError as exc:
        raise CatalogError(f"cannot parse {path} at line {number}: {exc}")
    if name != raw:
        _bad(path, number, f"the {field} has leading or trailing spaces")
    return name


def _parse_kind_line(path, number, line, rows, profile_name, allow_driver_only=False):
    fields = line.split()
    if allow_driver_only and len(fields) == 2:
        kind, driver = fields
        model, effort = None, None
    elif len(fields) in (3, 4):
        kind, driver, model = fields[0], fields[1], fields[2]
        effort = fields[3] if len(fields) == 4 else None
    else:
        _bad(path, number, "expected `<kind> <driver> <model> [<effort>]`")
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
    switching = None
    copies = []
    copy_seen = {}
    pulse_default = None
    pulses = []
    pulse_seen = set()
    fmt = 1
    fmt_seen = False
    body = []
    for number, raw_line in enumerate(lines[1:], start=2):
        line = raw_line.strip()
        if not line:
            continue
        if line == FORMAT_LINE:
            if fmt_seen:
                _bad(path, number, "duplicate format line")
            fmt = 2
            fmt_seen = True
            continue
        if line.startswith("worker-pulse\t"):
            fields = line.split("\t")
            if len(fields) != 3:
                _bad(path, number, "expected `worker-pulse<TAB><name|*><TAB>quiet|normal`")
            value = fields[2]
            if value not in ("quiet", "normal"):
                _bad(path, number, "a worker-pulse value must be quiet or normal")
            if fields[1] == "*":
                if pulse_default is not None:
                    _bad(path, number, "duplicate worker-pulse line for all profiles")
                pulse_default = value
            else:
                name = _parse_tab_name(path, number, fields[1], "worker-pulse profile")
                if name.casefold() in pulse_seen:
                    _bad(path, number, f"duplicate worker-pulse line for profile: {name}")
                pulse_seen.add(name.casefold())
                pulses.append((name, value))
            continue
        if line.startswith("switching\t"):
            if switching is not None:
                _bad(path, number, "duplicate switching line")
            fields = line.split("\t")
            if len(fields) != 3:
                _bad(path, number, "expected `switching<TAB><from><TAB><to>`")
            from_name = _parse_tab_name(path, number, fields[1], "switching name")
            to_name = _parse_tab_name(path, number, fields[2], "switching name")
            switching = (from_name, to_name)
            continue
        if line.startswith("switching "):
            if switching is not None:
                _bad(path, number, "duplicate switching line")
            rest = line[len("switching "):]
            if " -> " not in rest:
                _bad(path, number, "expected `switching <from> -> <to>`")
            raw_from, raw_to = rest.split(" -> ", 1)
            try:
                from_name = normalize_name(raw_from)
                to_name = normalize_name(raw_to)
            except ProfileError as exc:
                raise CatalogError(f"cannot parse {path} at line {number}: {exc}")
            if from_name != raw_from or to_name != raw_to:
                _bad(path, number, "a switching name has leading or trailing spaces")
            switching = (from_name, to_name)
            continue
        if line.startswith("copy\t"):
            if fmt != 2:
                _bad(path, number, "a copy line needs the format 2 line before it")
            fields = line.split("\t")
            if len(fields) != 4:
                _bad(path, number, "expected `copy<TAB><name><TAB><source><TAB><shipped base>`")
            name = _parse_tab_name(path, number, fields[1], "copy name")
            source = None if fields[2] == "-" else _parse_tab_name(path, number, fields[2], "copy source")
            base = None if fields[3] == "-" else _parse_tab_name(path, number, fields[3], "copy base")
            if name.casefold() in copy_seen:
                _bad(path, number, f"duplicate copy line for profile: {name}")
            copy_seen[name.casefold()] = name
            copies.append((name, source, base))
            continue
        body.append((number, line))
    profiles = []
    seen = {} if switching is not None else {active.casefold(): active}
    current = None
    current_name = None
    for number, line in body:
        if line.startswith("["):
            current_name = _parse_header(path, number, line, seen)
            current = {}
            profiles.append((current_name, current))
            continue
        if current is None:
            _bad(path, number, "a kind line before any [<name>] header")
        _parse_kind_line(path, number, line, current, current_name, allow_driver_only=True)
    return active, profiles, switching, copies, fmt, pulse_default, pulses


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
        _parse_kind_line(path, number, line, current, current_name, allow_driver_only=False)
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
    """The rows to save in a profile, including a driver with no model."""
    return dict(rows)


def _copy_entry(catalog, name):
    for index, (cname, source, base) in enumerate(catalog.copies):
        if same_name(cname, name):
            return index, (cname, source, base)
    return None, None


def _base_for(catalog, name):
    _, entry = _copy_entry(catalog, name)
    return entry[2] if entry else None


def _set_copy(catalog, name, source, base):
    for index, (cname, _, _) in enumerate(catalog.copies):
        if same_name(cname, name):
            catalog.copies[index] = (name, source, base)
            return
    catalog.copies.append((name, source, base))


def _drop_copy(catalog, name):
    catalog.copies = [entry for entry in catalog.copies if not same_name(entry[0], name)]


def _rename_copies(catalog, old, new):
    updated = []
    for cname, source, base in catalog.copies:
        if same_name(cname, old):
            cname = new
        if source is not None and same_name(source, old):
            source = new
        updated.append((cname, source, base))
    catalog.copies = updated


def _clear_copy_sources(catalog, name):
    updated = []
    for cname, source, base in catalog.copies:
        if source is not None and same_name(source, name):
            source = None
        updated.append((cname, source, base))
    catalog.copies = updated


def _copy_source(catalog, name):
    _, entry = _copy_entry(catalog, name)
    return entry[1] if entry else None


def _pulse_for(catalog, name):
    for pname, value in catalog.pulses:
        if same_name(pname, name):
            return value
    return None


def _set_pulse(catalog, name, value):
    for index, (pname, _) in enumerate(catalog.pulses):
        if same_name(pname, name):
            catalog.pulses[index] = (name, value)
            return
    catalog.pulses.append((name, value))


def _drop_pulse(catalog, name):
    catalog.pulses = [entry for entry in catalog.pulses if not same_name(entry[0], name)]


def _rename_pulse(catalog, old, new):
    updated = []
    for pname, value in catalog.pulses:
        if same_name(pname, old):
            pname = new
        updated.append((pname, value))
    catalog.pulses = updated


def _custom_name(base, number):
    tail = " (custom)" if number == 1 else f" (custom {number})"
    head = base
    if len(head) + len(tail) > MAX_NAME:
        head = head[:MAX_NAME - len(tail)].rstrip(" ")
    return head + tail


def _free_custom_name(base, used):
    number = 1
    while True:
        candidate = _custom_name(base, number)
        if candidate.casefold() not in used:
            return candidate
        number += 1


class Catalog:
    def __init__(self, active, profiles, exists, switching=None, copies=None,
                 old_format=False, dropped=None, pulse_default=None, pulses=None):
        self.active = active
        self.profiles = profiles
        self.exists = exists
        self.switching = switching
        self.copies = list(copies or [])
        self.old_format = old_format
        self.dropped = list(dropped or [])
        self.pulse_default = pulse_default
        self.pulses = list(pulses or [])

    def all_names(self, suggested=()):
        names = []
        seen = set()
        for name in [self.active] + [name for name, _ in self.profiles] + list(suggested):
            folded = name.casefold()
            if folded not in seen:
                seen.add(folded)
                names.append(name)
        return sorted(names, key=lambda name: (name.casefold(), name))

    def existing_name(self, raw_name):
        name = normalize_name(raw_name)
        if same_name(name, self.active):
            return self.active
        for profile_name, _ in self.profiles:
            if same_name(name, profile_name):
                return profile_name
        return None


def _suggested_for(haring, name, suggested=None):
    if suggested is None:
        suggested = read_suggested(haring)
    for suggested_name, rows in suggested:
        if same_name(suggested_name, name):
            return suggested_name, dict(rows)
    return None, None


def suggested_name_for(haring, name):
    suggested_name, _ = _suggested_for(haring, name)
    return suggested_name


def resolve_named(haring, catalog, raw_name, suggested=None):
    """Which rows a profile name means: shipped, active (live) or inactive user rows."""
    name = normalize_name(raw_name)
    if suggested is None:
        suggested = read_suggested(haring)
    shipped_name, shipped_rows = _suggested_for(haring, name, suggested)
    if shipped_name is not None:
        return "shipped", shipped_name, shipped_rows
    if same_name(name, catalog.active):
        return "active", catalog.active, live_profile(haring)
    for profile_name, rows in catalog.profiles:
        if same_name(name, profile_name):
            return "inactive", profile_name, rows
    names = ", ".join(catalog.all_names(name for name, _ in suggested))
    raise ProfileError(f"unknown profile: {name}\n  the profiles are: {names}")


def load_catalog(haring):
    path = profiles_path(haring)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return Catalog(ACTIVE_NAME, [], False)
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"cannot read {path}: {exc}")
    active, raw_profiles, switching, copies, fmt, pulse_default, pulses = _parse_catalog_text(text, path)
    suggested = read_suggested(haring)
    if fmt == 1:
        suggested_map = {name.casefold(): (name, rows) for name, rows in suggested}
        profiles = []
        dropped = []
        for name, rows in raw_profiles:
            entry = suggested_map.get(name.casefold())
            if entry is not None:
                suggested_name, suggested_rows = entry
                dropped.append((suggested_name, rows != suggested_rows))
            else:
                profiles.append((name, rows))
        return Catalog(active, profiles, True, switching, copies, old_format=True,
                       dropped=dropped, pulse_default=pulse_default, pulses=pulses)
    suggested_names = {name.casefold(): name for name, _ in suggested}
    used = {active.casefold()}
    used.update(name.casefold() for name, _ in raw_profiles)
    used.update(suggested_names)
    renames = {}
    profiles = []
    for name, rows in raw_profiles:
        if name.casefold() in suggested_names:
            new_name = _free_custom_name(name, used)
            used.add(new_name.casefold())
            renames[name.casefold()] = new_name
            profiles.append((new_name, rows))
            _notice(
                f"Haring now provides profile {name}; your saved profile is renamed to "
                f"{new_name} so it is kept")
        else:
            profiles.append((name, rows))
    if renames:
        updated = []
        for cname, source, base in copies:
            if cname.casefold() in renames:
                cname = renames[cname.casefold()]
            if source is not None and source.casefold() in renames:
                source = renames[source.casefold()]
            updated.append((cname, source, base))
        copies = updated
        updated_pulses = []
        for pname, value in pulses:
            if pname.casefold() in renames:
                pname = renames[pname.casefold()]
            updated_pulses.append((pname, value))
        pulses = updated_pulses
    return Catalog(active, profiles, True, switching, copies, old_format=False,
                   pulse_default=pulse_default, pulses=pulses)


def format_catalog(catalog):
    lines = [f"active {catalog.active}", FORMAT_LINE]
    if catalog.switching:
        lines.append("\t".join(["switching", catalog.switching[0], catalog.switching[1]]))
    for name, source, base in sorted(catalog.copies, key=lambda item: (item[0].casefold(), item[0])):
        lines.append("\t".join(["copy", name, source or "-", base or "-"]))
    for name, value in sorted(catalog.pulses, key=lambda item: (item[0].casefold(), item[0])):
        lines.append("\t".join(["worker-pulse", name, value]))
    if catalog.pulse_default is not None:
        lines.append("\t".join(["worker-pulse", "*", catalog.pulse_default]))
    for name, rows in catalog.profiles:
        lines.append(f"[{name}]")
        for kind, (driver, model, effort) in rows.items():
            line = f"{kind} {driver}"
            if model is not None:
                line += f" {model}"
                if effort:
                    line += f" {effort}"
            lines.append(line)
    return "\n".join(lines) + "\n"


def _write_file(path, text):
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    except OSError as exc:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise CatalogError(f"cannot write {path}: {exc}")


def write_catalog(haring, catalog):
    if catalog.old_format:
        old_path = old_profiles_path(haring)
        if not os.path.exists(old_path):
            _write_file(old_path, _read_text(profiles_path(haring)))
        differed = [name for name, changed in catalog.dropped if changed]
        if differed:
            names = ", ".join(differed)
            _notice(
                f"profiles migrated to format 2; dropped saved copies that differed from "
                f"Haring's version: {names}; the old file is kept as {old_path}")
        else:
            _notice(
                f"profiles migrated to format 2; no saved copy differed from Haring's "
                f"version; the old file is kept as {old_path}")
        catalog.old_format = False
        catalog.dropped = []
    _write_file(profiles_path(haring), format_catalog(catalog))


@contextlib.contextmanager
def locked(haring):
    """Hold the profiles lock for one read and write of the catalog, drivers or models."""
    if os.environ.get("HARING_PROFILES_LOCK_HELD") == "1":
        yield
        return
    fd = os.open(lock_path(haring), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def run_locked(haring, command):
    """Run a command while holding the profiles lock, marking the child as holding it."""
    env = dict(os.environ)
    env["HARING_PROFILES_LOCK_HELD"] = "1"
    with locked(haring):
        return subprocess.call(command, env=env)


def active_if_exists(haring):
    path = profiles_path(haring)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"cannot read {path}: {exc}")
    active, _, _, _, _, _, _ = _parse_catalog_text(text, path)
    return active


def _profile_differences_from(haring, catalog):
    if not os.path.exists(profiles_path(haring)):
        return []
    suggested = read_suggested(haring)
    shipped_name, shipped_rows = _suggested_for(haring, catalog.active, suggested)
    if shipped_name is None:
        return []
    live = live_profile(haring)
    return [kind for kind in LIST_KINDS if live.get(kind) != shipped_rows.get(kind)]


def _all_profile_pulse(catalog):
    return catalog.pulse_default or "normal"


def worker_pulse_in_force(haring):
    """The worker pulse choice now in force from the active profile and all profiles."""
    catalog = load_catalog(haring)
    return _pulse_for(catalog, catalog.active) or _all_profile_pulse(catalog)


def default_worker_pulse(haring):
    """The default worker pulse for a launch or adoption, normal when the catalog is unreadable."""
    try:
        return worker_pulse_in_force(haring)
    except CatalogError:
        return "normal"


def set_worker_pulse(haring, raw_value, raw_profile=None):
    if raw_value not in ("quiet", "normal", "default"):
        raise ProfileError("--worker-pulse needs quiet, normal or default")
    with locked(haring):
        catalog = load_catalog(haring)
        suggested = read_suggested(haring)
        if raw_profile is None:
            cleared = sorted((name for name, _ in catalog.pulses),
                             key=lambda name: (name.casefold(), name))
            if raw_value == "default":
                value = "normal"
                changed = catalog.pulse_default is not None or bool(catalog.pulses)
                catalog.pulse_default = None
                catalog.pulses = []
            else:
                value = raw_value
                changed = True
                catalog.pulse_default = value
                catalog.pulses = []
            if changed:
                write_catalog(haring, catalog)
            line = f"worker pulse: {value} for all profiles"
            if cleared:
                line += f"; cleared single-profile values for: {', '.join(cleared)}"
            else:
                line += "; no single-profile values to clear"
            return [line + (f" -> {profiles_path(haring)}" if changed else "")]
        _, name, _ = resolve_named(haring, catalog, raw_profile, suggested)
        if raw_value == "default":
            if _pulse_for(catalog, name) is None:
                return [f"worker pulse for {name}: default (all profiles: {_all_profile_pulse(catalog)})"]
            _drop_pulse(catalog, name)
            write_catalog(haring, catalog)
            return [f"worker pulse for {name}: default (all profiles: {_all_profile_pulse(catalog)}) -> {profiles_path(haring)}"]
        _set_pulse(catalog, name, raw_value)
        write_catalog(haring, catalog)
        return [f"worker pulse for {name}: {raw_value} -> {profiles_path(haring)}"]


def profile_differences(haring, active_name=None):
    """Roles where the live settings differ from the shipped version of the active profile."""
    if not os.path.exists(profiles_path(haring)):
        return []
    catalog = load_catalog(haring)
    active = active_name if active_name is not None else catalog.active
    if not active or not same_name(active, catalog.active):
        return []
    return _profile_differences_from(haring, catalog)


def profile_header(haring):
    if not os.path.exists(profiles_path(haring)):
        return ""
    catalog = load_catalog(haring)
    differs = _profile_differences_from(haring, catalog)
    extra = f"; differs from Haring's version: {', '.join(differs)}" if differs else ""
    return f"Profile: {catalog.active} (Haring-wide{extra})"


def active_shipped_name(haring):
    if not os.path.exists(profiles_path(haring)):
        return ""
    catalog = load_catalog(haring)
    suggested = read_suggested(haring)
    shipped_name, _ = _suggested_for(haring, catalog.active, suggested)
    return shipped_name or ""


def lifetime_note(haring):
    shipped_name = active_shipped_name(haring)
    if not shipped_name:
        return ""
    return (f'note: this change to {shipped_name} lasts until {shipped_name} is set '
            f'again or another profile is chosen; keep it with haring-model --create "<name>"')


def list_profiles(haring):
    catalog = load_catalog(haring)
    suggested = read_suggested(haring)
    entries = {}

    def add(name, is_active):
        folded = name.casefold()
        if folded not in entries:
            entries[folded] = [name, is_active]
        elif is_active:
            entries[folded][0] = name
            entries[folded][1] = True

    add(catalog.active, True)
    for name, _ in catalog.profiles:
        add(name, False)
    for name, _ in suggested:
        add(name, False)
    suggested_folded = {name.casefold() for name, _ in suggested}
    lines = []
    for folded in sorted(entries, key=lambda key: (key, entries[key][0])):
        name, is_active = entries[folded]
        line = ("* " if is_active else "") + name
        if is_active:
            line += " (Haring-wide)"
        if name.casefold() in suggested_folded:
            line += " (suggested)"
        lines.append(line)
    return lines


def show_rows(haring, raw_name):
    catalog = load_catalog(haring)
    _, _, source = resolve_named(haring, catalog, raw_name)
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
    name = normalize_name(raw_name)
    suggested = read_suggested(haring)
    shipped_name, _ = _suggested_for(haring, name, suggested)
    if shipped_name is not None:
        return f"shipped\t{shipped_name}"
    if same_name(name, catalog.active):
        return f"active\t{catalog.active}"
    for profile_name, _ in catalog.profiles:
        if same_name(name, profile_name):
            return f"inactive\t{profile_name}"
    names = ", ".join(catalog.all_names(name for name, _ in suggested))
    raise ProfileError(f"unknown profile: {name}\n  the profiles are: {names}")


def driver_for(haring, raw_name, kind):
    catalog = load_catalog(haring)
    kind_found, name, rows = resolve_named(haring, catalog, raw_name)
    if kind_found == "active":
        driver, _ = haring_driver.saved_driver(haring, kind)
        if not driver or driver == haring_driver.NOT_SET:
            raise ProfileError(
                f"the {kind} driver is not set in {os.path.join(haring, 'drivers')}; "
                f"save it with haring-agent-driver --kind {kind} --driver <driver>.")
        return driver
    if kind not in rows:
        raise ProfileError(
            f"the {kind} driver is not set in profile {name}; add one with --driver <driver>.")
    return rows[kind][0]


def _refuse_shipped_create(name):
    raise ProfileError(
        f'refused — {name} is a profile Haring provides; use it with haring-model --use "{name}" '
        f'or make your own with haring-model --create "{name} (custom)" --from "{name}"')


def create_profile(haring, raw_name, raw_from=None):
    catalog = load_catalog(haring)
    name = normalize_name(raw_name)
    shipped_name = suggested_name_for(haring, name)
    if shipped_name is not None:
        _refuse_shipped_create(shipped_name)
    existing = catalog.existing_name(name)
    if existing is not None:
        raise ProfileError(f"a profile named {existing} already exists")
    if raw_from is not None:
        resolve_named(haring, catalog, raw_from)
    with locked(haring):
        catalog = load_catalog(haring)
        name = normalize_name(raw_name)
        shipped_name = suggested_name_for(haring, name)
        if shipped_name is not None:
            _refuse_shipped_create(shipped_name)
        existing = catalog.existing_name(name)
        if existing is not None:
            raise ProfileError(f"a profile named {existing} already exists")
        if raw_from is not None:
            kind_found, source_name, source_rows = resolve_named(haring, catalog, raw_from)
            rows = stored_rows(source_rows)
            if kind_found == "shipped":
                base = source_name
            else:
                base = _base_for(catalog, source_name)
        else:
            rows = stored_rows(live_profile(haring))
            active_shipped = suggested_name_for(haring, catalog.active)
            if active_shipped is not None:
                source_name = active_shipped
                base = active_shipped
            else:
                source_name = catalog.active
                base = _base_for(catalog, catalog.active)
        catalog.profiles.append((name, rows))
        _set_copy(catalog, name, source_name, base)
        source_pulse = _pulse_for(catalog, source_name)
        if source_pulse is not None:
            _set_pulse(catalog, name, source_pulse)
        write_catalog(haring, catalog)
    return [f"profile {name}: created from {source_name} -> {profiles_path(haring)}"]


def remove_profile(haring, raw_name):
    def refuse_if_needed(catalog):
        name = normalize_name(raw_name)
        shipped_name = suggested_name_for(haring, name)
        if shipped_name is not None:
            raise ProfileError(
                f'refused — {shipped_name} is a profile Haring provides and cannot be removed; '
                f'change a copy with haring-model --profile "{shipped_name}" --kind <kind> '
                f'--model <model> ...')
        if same_name(name, catalog.active):
            if 1 + len(catalog.profiles) == 1:
                raise ProfileError(
                    f"refused — {catalog.active} is the only profile; the main profile cannot be removed")
            raise ProfileError(
                f'refused — {catalog.active} is the active profile; switch to another profile with '
                f'haring-model --use "<other>" before removing the active profile')
        for profile_name, _ in catalog.profiles:
            if same_name(name, profile_name):
                return profile_name
        suggested = read_suggested(haring)
        names = ", ".join(catalog.all_names(name for name, _ in suggested))
        raise ProfileError(f"unknown profile: {name}\n  the profiles are: {names}")

    refuse_if_needed(load_catalog(haring))
    with locked(haring):
        catalog = load_catalog(haring)
        name = refuse_if_needed(catalog)
        catalog.profiles = [(pname, rows) for pname, rows in catalog.profiles if not same_name(pname, name)]
        _drop_copy(catalog, name)
        _clear_copy_sources(catalog, name)
        _drop_pulse(catalog, name)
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
    new_name = normalize_name(raw_new)

    def refuse_and_find(catalog):
        old_name = normalize_name(raw_old)
        shipped_old = suggested_name_for(haring, old_name)
        if shipped_old is not None:
            raise ProfileError(
                f'refused — {shipped_old} is a profile Haring provides and cannot be renamed; '
                f'make your own with haring-model --create "{new_name}" --from "{shipped_old}"')
        shipped_new = suggested_name_for(haring, new_name)
        if shipped_new is not None:
            raise ProfileError(
                f"a profile named {shipped_new} already exists (Haring provides it); choose another name")
        if same_name(old_name, catalog.active):
            kind_found, old_canonical = "active", catalog.active
        else:
            kind_found, old_canonical = None, None
            for profile_name, _ in catalog.profiles:
                if same_name(old_name, profile_name):
                    kind_found, old_canonical = "inactive", profile_name
                    break
            if kind_found is None:
                suggested = read_suggested(haring)
                names = ", ".join(catalog.all_names(name for name, _ in suggested))
                raise ProfileError(f"unknown profile: {old_name}\n  the profiles are: {names}")
        _check_rename_collision(catalog, kind_found, old_canonical, new_name)
        return kind_found, old_canonical

    refuse_and_find(load_catalog(haring))
    with locked(haring):
        catalog = load_catalog(haring)
        kind_found, old_name = refuse_and_find(catalog)
        if kind_found == "active":
            catalog.active = new_name
        else:
            catalog.profiles = [(new_name if pname == old_name else pname, rows)
                                for pname, rows in catalog.profiles]
        _rename_copies(catalog, old_name, new_name)
        _rename_pulse(catalog, old_name, new_name)
        write_catalog(haring, catalog)
    return [f"profile {old_name}: renamed to {new_name} -> {profiles_path(haring)}"]


def _used_names(catalog, suggested):
    used = {catalog.active.casefold()}
    used.update(name.casefold() for name, _ in catalog.profiles)
    used.update(name.casefold() for name, _ in suggested)
    return used


def _user_profile_destination(haring, catalog, suggested, name):
    if same_name(name, catalog.active):
        shipped_name, _ = _suggested_for(haring, catalog.active, suggested)
        if shipped_name is None:
            return "active", catalog.active
    for profile_name, _ in catalog.profiles:
        if same_name(name, profile_name):
            return "inactive", profile_name
    return None, None


def _resolve_edit_plan(haring, catalog, suggested, raw_source, raw_as=None):
    source_kind, source_name, _ = resolve_named(haring, catalog, raw_source, suggested)
    if raw_as is not None:
        dest = normalize_name(raw_as)
        shipped_dest, _ = _suggested_for(haring, dest, suggested)
        if shipped_dest is not None:
            raise ProfileError(
                f'refused — {shipped_dest} is a profile Haring provides and cannot be the destination; '
                f'choose another name')
        dest_kind, dest_name = _user_profile_destination(haring, catalog, suggested, dest)
        if dest_kind is not None:
            own_profile = source_kind != "shipped" and same_name(source_name, dest_name)
            earlier_copy = same_name(_copy_source(catalog, dest_name), source_name)
            if own_profile or earlier_copy:
                return dest_kind, dest_name, "reused", source_kind, source_name
            raise ProfileError(
                f"refused — a profile named {dest_name} already exists and is not a copy made "
                f"from {source_name}; choose another name")
        return "new", dest, "made", source_kind, source_name
    candidate = _custom_name(source_name, 1)
    used = _used_names(catalog, suggested)
    if candidate.casefold() in used:
        dest_kind, dest_name = _user_profile_destination(haring, catalog, suggested, candidate)
        if dest_kind is not None and same_name(_copy_source(catalog, dest_name), source_name):
            return dest_kind, dest_name, "reused", source_kind, source_name
        number = 2
        while True:
            candidate = _custom_name(source_name, number)
            if candidate.casefold() not in used:
                return "new", candidate, "made", source_kind, source_name
            number += 1
    return "new", candidate, "made", source_kind, source_name


def edit_plan(haring, raw_source, raw_as=None):
    catalog = load_catalog(haring)
    suggested = read_suggested(haring)
    return _resolve_edit_plan(haring, catalog, suggested, raw_source, raw_as)


def edit_profile(haring, raw_source, records, raw_as=None):
    with locked(haring):
        catalog = load_catalog(haring)
        suggested = read_suggested(haring)
        dest_kind, dest_name, mode, source_kind, source_name = _resolve_edit_plan(
            haring, catalog, suggested, raw_source, raw_as)
        if dest_kind == "active":
            raise ProfileError(
                f"profile {dest_name} is active; edit it with a plain haring-model write")
        if dest_kind == "new":
            _, _, source_rows = resolve_named(haring, catalog, raw_source, suggested)
            rows = stored_rows(source_rows)
            base = source_name if source_kind == "shipped" else _base_for(catalog, source_name)
            catalog.profiles.append((dest_name, rows))
            _set_copy(catalog, dest_name, source_name, base)
            source_pulse = _pulse_for(catalog, source_name)
            if source_pulse is not None:
                _set_pulse(catalog, dest_name, source_pulse)
        else:
            rows = None
            for profile_name, profile_rows in catalog.profiles:
                if same_name(profile_name, dest_name):
                    dest_name, rows = profile_name, profile_rows
                    break
            if rows is None:
                raise ProfileError(f"profile {dest_name} was removed before the edit could be written")
        for kind, driver, model, effort in records:
            if kind not in KINDS:
                raise ProfileError(f"unknown kind: {kind}")
            rows[kind] = (driver, model, effort)
        write_catalog(haring, catalog)
    return dest_kind, dest_name, mode, source_name


def format_rows(rows):
    lines = []
    for kind in KINDS:
        if kind in rows:
            driver, model, effort = rows[kind]
            lines.append("\t".join([kind, driver, model or "-", effort or "-"]))
    return lines


def rows_for(haring, raw_name):
    catalog = load_catalog(haring)
    _, _, rows = resolve_named(haring, catalog, raw_name)
    return format_rows(rows)


def _read_lines(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []
    except (OSError, UnicodeDecodeError) as exc:
        raise CatalogError(f"cannot read {path}: {exc}")


def _join_lines(lines):
    return "\n".join(lines) + ("\n" if lines else "")


def _require_complete(rows, profile_name):
    for kind in ("worker", "qa", "challenger", "chief"):
        if kind not in rows or not rows[kind][1]:
            raise ProfileError(f"profile {profile_name} is missing a driver or model for {kind}")
    if "supervisor" in rows and not rows["supervisor"][1]:
        raise ProfileError(f"profile {profile_name} is missing a driver or model for supervisor")


def _row_summary(row):
    if row is None:
        return "not set"
    driver, model, effort = row
    text = f"{driver} {model}" if model is not None else f"{driver} (model not set)"
    if effort:
        text += f" {effort}"
    return text


def _write_switch_live(haring, rows):
    """Write destination rows into drivers and models in place, keeping non-kind and dormant lines."""
    drivers_path = os.path.join(haring, "drivers")
    models_path = os.path.join(haring, "models")
    driver_lines = _read_lines(drivers_path)
    last_driver = {}
    for index, line in enumerate(driver_lines):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            fields = stripped.split()
            if fields and fields[0] in KINDS:
                last_driver[fields[0]] = index
    drivers_out = []
    driver_done = set()
    for index, line in enumerate(driver_lines):
        stripped = line.strip()
        fields = stripped.split() if stripped and not stripped.startswith("#") else []
        if fields and fields[0] in KINDS:
            kind = fields[0]
            if kind in rows:
                if last_driver.get(kind) == index and kind not in driver_done:
                    drivers_out.append(f"{kind} {rows[kind][0]}")
                    driver_done.add(kind)
            continue
        drivers_out.append(line)
    for kind in KINDS:
        if kind in rows and kind not in driver_done:
            drivers_out.append(f"{kind} {rows[kind][0]}")

    model_lines = _read_lines(models_path)
    models_pairs = {(rows[kind][0], kind): kind for kind in rows}
    last_model = {}
    for index, line in enumerate(model_lines):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            fields = stripped.split()
            if len(fields) >= 2 and (fields[0], fields[1]) in models_pairs:
                last_model[(fields[0], fields[1])] = index
    models_out = []
    model_done = set()
    for index, line in enumerate(model_lines):
        stripped = line.strip()
        fields = stripped.split() if stripped and not stripped.startswith("#") else []
        pair = (fields[0], fields[1]) if len(fields) >= 2 else None
        if pair in models_pairs:
            if last_model.get(pair) == index and pair not in model_done:
                kind = models_pairs[pair]
                driver, model, effort = rows[kind]
                line = f"{driver} {kind} {model}"
                if effort:
                    line += f" {effort}"
                models_out.append(line)
                model_done.add(pair)
            continue
        models_out.append(line)
    for kind in KINDS:
        if kind in rows:
            pair = (rows[kind][0], kind)
            if pair not in model_done:
                driver, model, effort = rows[kind]
                line = f"{driver} {kind} {model}"
                if effort:
                    line += f" {effort}"
                models_out.append(line)

    _write_file(drivers_path, _join_lines(drivers_out))
    _write_file(models_path, _join_lines(models_out))
    workers = []
    for kind in KINDS:
        if kind in rows:
            driver = rows[kind][0]
            if driver not in workers:
                workers.append(driver)
    return workers


def _model_line(driver, kind, model, effort):
    line = f"{driver} {kind} {model}"
    if effort:
        line += f" {effort}"
    return line


def _write_role_live(haring, kind, row):
    """Reset one role live, writing models before drivers so an interruption keeps the old role working."""
    driver, model, effort = row
    models_path = os.path.join(haring, "models")
    model_lines = _read_lines(models_path)
    last_model = None
    for index, line in enumerate(model_lines):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            fields = stripped.split()
            if len(fields) >= 2 and fields[0] == driver and fields[1] == kind:
                last_model = index
    new_models = []
    replaced = False
    for index, line in enumerate(model_lines):
        stripped = line.strip()
        fields = stripped.split() if stripped and not stripped.startswith("#") else []
        if len(fields) >= 2 and fields[0] == driver and fields[1] == kind:
            if index == last_model and not replaced:
                new_models.append(_model_line(driver, kind, model, effort))
                replaced = True
            continue
        new_models.append(line)
    if not replaced:
        new_models.append(_model_line(driver, kind, model, effort))
    _write_file(models_path, _join_lines(new_models))

    drivers_path = os.path.join(haring, "drivers")
    driver_lines = _read_lines(drivers_path)
    last_driver = None
    for index, line in enumerate(driver_lines):
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            fields = stripped.split()
            if fields and fields[0] == kind:
                last_driver = index
    new_drivers = []
    replaced = False
    for index, line in enumerate(driver_lines):
        stripped = line.strip()
        fields = stripped.split() if stripped and not stripped.startswith("#") else []
        if fields and fields[0] == kind:
            if index == last_driver and not replaced:
                new_drivers.append(f"{kind} {driver}")
                replaced = True
            continue
        new_drivers.append(line)
    if not replaced:
        new_drivers.append(f"{kind} {driver}")
    _write_file(drivers_path, _join_lines(new_drivers))
    return [driver]


def use_profile(haring, raw_to, project=None):
    with locked(haring):
        catalog = load_catalog(haring)
        kind_found, to_name, dest_rows = resolve_named(haring, catalog, raw_to)
        if kind_found == "active":
            raise ProfileError(f"profile {to_name} is already active")
        _require_complete(dest_rows, to_name)
        old_name = catalog.active
        old_live = live_profile(haring)
        messages = []
        suggested = read_suggested(haring)
        out_shipped, out_rows = _suggested_for(haring, old_name, suggested)
        same_shipped_refresh = (out_shipped is not None and kind_found == "shipped"
                                and same_name(out_shipped, to_name))
        if out_shipped is not None:
            if not same_shipped_refresh:
                for kind in LIST_KINDS:
                    if old_live.get(kind) != out_rows.get(kind):
                        messages.append(
                            f"profile {out_shipped}: dropped change to {kind}: "
                            f"{_row_summary(old_live.get(kind))} -> {_row_summary(out_rows.get(kind))}")
        else:
            outgoing = stored_rows(old_live)
            catalog.profiles = [(pname, rows) for pname, rows in catalog.profiles
                                if not same_name(pname, old_name)]
            catalog.profiles.append((old_name, outgoing))
        if kind_found == "shipped":
            for kind in LIST_KINDS:
                if old_live.get(kind) != dest_rows.get(kind):
                    messages.append(
                        f"profile {to_name}: replaced {kind}: "
                        f"{_row_summary(old_live.get(kind))} -> {_row_summary(dest_rows.get(kind))}")
            if project:
                project_file = os.path.join(project, ".haring", "drivers")
                for kind in LIST_KINDS:
                    if kind not in dest_rows:
                        continue
                    project_driver = haring_driver.driver_from_file(project_file, kind)
                    if project_driver and project_driver != dest_rows[kind][0]:
                        messages.append(
                            f"project override: {kind} runs on {project_driver} in this project "
                            f"({project_file}), not {dest_rows[kind][0]}")
        catalog.switching = (old_name, to_name)
        write_catalog(haring, catalog)
        workers = _write_switch_live(haring, dest_rows)
        catalog.profiles = [(pname, rows) for pname, rows in catalog.profiles
                            if not same_name(pname, to_name)]
        catalog.active = to_name
        catalog.switching = None
        write_catalog(haring, catalog)
    return old_name, to_name, workers, "supervisor" not in dest_rows, messages


def recover_switch(haring):
    if not os.path.exists(profiles_path(haring)):
        return None
    catalog = load_catalog(haring)
    if not catalog.switching:
        return None
    with locked(haring):
        catalog = load_catalog(haring)
        if not catalog.switching:
            return None
        from_name, to_name = catalog.switching
        suggested = read_suggested(haring)
        shipped_name, shipped_rows = _suggested_for(haring, to_name, suggested)
        if shipped_name is not None:
            dest_name, dest_rows = shipped_name, shipped_rows
        else:
            dest_name = None
            dest_rows = None
            for profile_name, rows in catalog.profiles:
                if same_name(profile_name, to_name):
                    dest_name = profile_name
                    dest_rows = rows
                    break
            if dest_rows is None:
                raise CatalogError(
                    f"cannot finish switch in {profiles_path(haring)}: profile {to_name} is missing")
        _require_complete(dest_rows, dest_name)
        workers = _write_switch_live(haring, dest_rows)
        catalog.profiles = [(pname, rows) for pname, rows in catalog.profiles
                            if not same_name(pname, dest_name)]
        catalog.active = dest_name
        catalog.switching = None
        write_catalog(haring, catalog)
    return from_name, dest_name, workers, "supervisor" not in dest_rows


def _normalize_restore_kind(kind):
    if kind is not None and kind not in KINDS:
        raise ProfileError(f"unknown kind: {kind}\n  the kinds are: {' '.join(KINDS)}")
    return kind


def _restore_context(haring, catalog, suggested, raw_profile):
    kind_found, name, rows = resolve_named(haring, catalog, raw_profile, suggested)
    if kind_found == "shipped":
        status = "active_shipped" if same_name(name, catalog.active) else "inactive_shipped"
        return status, name, name, dict(rows)
    base = _base_for(catalog, name)
    if base is None:
        raise ProfileError(
            f"refused — profile {name} is user-created and has no shipped base; "
            f"copy a Haring-provided profile first")
    shipped_base, shipped_rows = _suggested_for(haring, base, suggested)
    if shipped_base is None:
        raise ProfileError(
            f"refused — profile {name} has shipped base {base}, which Haring no longer provides")
    status = "active_user" if kind_found == "active" else "inactive_user"
    return status, name, shipped_base, dict(shipped_rows)


def restore_rows(haring, raw_profile, kind=None):
    kind = _normalize_restore_kind(kind)
    catalog = load_catalog(haring)
    suggested = read_suggested(haring)
    status, name, base_name, base_rows = _restore_context(haring, catalog, suggested, raw_profile)
    if kind is not None and kind not in base_rows:
        raise ProfileError(f"profile {base_name} has no {kind} role to restore")
    status_name = "active" if status.startswith("active") else "inactive"
    return [f"{status_name}\t{name}"] + format_rows(base_rows)


def restore_inactive(haring, raw_profile, kind=None):
    kind = _normalize_restore_kind(kind)
    catalog = load_catalog(haring)
    suggested = read_suggested(haring)
    status, name, base_name, base_rows = _restore_context(haring, catalog, suggested, raw_profile)
    if status.startswith("active"):
        raise ProfileError(f"profile {name} is active; restore it as the active profile")
    if kind is not None and kind not in base_rows:
        raise ProfileError(f"profile {base_name} has no {kind} role to restore")
    if status == "inactive_shipped":
        lines = [f"profile {name} is provided by Haring and is not active; nothing to reset."]
        copies = {}
        for cname, source, base in catalog.copies:
            if base is not None and same_name(base, base_name):
                dest_kind, _ = _user_profile_destination(haring, catalog, suggested, cname)
                if dest_kind is not None:
                    copies[cname.casefold()] = cname
        suffix = f" --kind {kind}" if kind else ""
        if copies:
            for cname in sorted(copies.values(), key=lambda item: (item.casefold(), item)):
                lines.append(
                    f'  copy {cname}: reset it with haring-model --restore-defaults "{cname}"{suffix}')
        else:
            lines.append(f"  no copies of {name} exist")
        return lines
    with locked(haring):
        catalog = load_catalog(haring)
        suggested = read_suggested(haring)
        status, name, base_name, base_rows = _restore_context(haring, catalog, suggested, raw_profile)
        if status != "inactive_user":
            raise ProfileError(f"profile {name} is active; restore it as the active profile")
        if kind is not None and kind not in base_rows:
            raise ProfileError(f"profile {base_name} has no {kind} role to restore")
        updated = False
        new_profiles = []
        for profile_name, rows in catalog.profiles:
            if same_name(profile_name, name):
                if kind is None:
                    new_profiles.append((profile_name, dict(base_rows)))
                else:
                    rows[kind] = base_rows[kind]
                    new_profiles.append((profile_name, rows))
                updated = True
            else:
                new_profiles.append((profile_name, rows))
        if not updated:
            raise ProfileError(f"profile {name} was removed before the restore could be written")
        catalog.profiles = new_profiles
        write_catalog(haring, catalog)
    label_kind = f" ({kind})" if kind else ""
    return [f"profile {name}: restored defaults{label_kind} -> {profiles_path(haring)}"]


def restore_active(haring, raw_profile, kind=None):
    kind = _normalize_restore_kind(kind)
    catalog = load_catalog(haring)
    suggested = read_suggested(haring)
    status, name, base_name, base_rows = _restore_context(haring, catalog, suggested, raw_profile)
    if not status.startswith("active"):
        raise ProfileError(f"profile {name} is not active; restore it as an inactive profile")
    if kind is not None and kind not in base_rows:
        raise ProfileError(f"profile {base_name} has no {kind} role to restore")
    with locked(haring):
        catalog = load_catalog(haring)
        suggested = read_suggested(haring)
        status, name, base_name, base_rows = _restore_context(haring, catalog, suggested, raw_profile)
        if not status.startswith("active"):
            raise ProfileError(f"profile {name} is not active; restore it as an inactive profile")
        if kind is not None and kind not in base_rows:
            raise ProfileError(f"profile {base_name} has no {kind} role to restore")
        if kind is not None:
            workers = _write_role_live(haring, kind, base_rows[kind])
            unset = False
        else:
            _require_complete(base_rows, base_name)
            workers = _write_switch_live(haring, base_rows)
            unset = "supervisor" not in base_rows
    return name, workers, unset


USAGE = ("usage: haring_profiles.py list | show-rows <profile> | active-if-exists | "
         "profile-header | active-shipped | lifetime-note | differs <profile> | status <profile> | "
         "driver <profile> <kind> | rows <profile> | create <profile> [--from <profile>] | "
         "remove <profile> | rename <old> <new> | edit-plan <profile> [<destination>] | "
         "edit-profile <profile> [<destination>] | use <profile> [<project>] | "
         "recover | restore-rows <profile> [<kind>] | restore-inactive <profile> [<kind>] | "
         "restore-active <profile> [<kind>] | worker-pulse | "
         "set-worker-pulse <quiet|normal|default> [<profile>] | run-locked <haring> <command...>")


def _run_command(haring, argv):
    command = argv[1] if len(argv) > 1 else ""
    if command == "run-locked" and len(argv) >= 4:
        return run_locked(argv[2], argv[3:])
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
    if command == "profile-header" and len(argv) == 2:
        header = profile_header(haring)
        if header:
            print(header)
        return 0
    if command == "active-shipped" and len(argv) == 2:
        shipped_name = active_shipped_name(haring)
        if shipped_name:
            print(shipped_name)
        return 0
    if command == "lifetime-note" and len(argv) == 2:
        note = lifetime_note(haring)
        if note:
            print(note)
        return 0
    if command == "differs" and len(argv) == 3:
        print(" ".join(profile_differences(haring, argv[2])))
        return 0
    if command == "status" and len(argv) == 3:
        print(status(haring, argv[2]))
        return 0
    if command == "driver" and len(argv) == 4:
        print(driver_for(haring, argv[2], argv[3]))
        return 0
    if command == "rows" and len(argv) == 3:
        for line in rows_for(haring, argv[2]):
            print(line)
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
    if command == "edit-plan" and len(argv) in (3, 4):
        dest_kind, dest_name, mode, source_kind, source_name = edit_plan(
            haring, argv[2], argv[3] if len(argv) == 4 else None)
        print("\t".join(["plan", dest_kind, dest_name, mode, source_kind, source_name]))
        return 0
    if command == "edit-profile" and len(argv) in (3, 4):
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
        dest_kind, dest_name, mode, source_name = edit_profile(
            haring, argv[2], records, argv[3] if len(argv) == 4 else None)
        print("\t".join(["edited", dest_kind, dest_name, mode, source_name]))
        return 0
    if command == "use" and len(argv) in (3, 4):
        old_name, to_name, workers, unset, messages = use_profile(
            haring, argv[2], argv[3] if len(argv) == 4 else None)
        print("\t".join(["switched", old_name, to_name, " ".join(workers), "1" if unset else "0"]))
        for message in messages:
            print(message)
        return 0
    if command == "recover" and len(argv) == 2:
        meta = recover_switch(haring)
        if meta:
            old_name, to_name, workers, unset = meta
            print("\t".join(["recovered", old_name, to_name, " ".join(workers), "1" if unset else "0"]))
        else:
            drain_notices()
        return 0
    if command == "restore-rows" and len(argv) in (3, 4):
        for line in restore_rows(haring, argv[2], argv[3] if len(argv) == 4 else None):
            print(line)
        return 0
    if command == "restore-inactive" and len(argv) in (3, 4):
        for line in restore_inactive(haring, argv[2], argv[3] if len(argv) == 4 else None):
            print(line)
        return 0
    if command == "restore-active" and len(argv) in (3, 4):
        profile_name, workers, unset = restore_active(
            haring, argv[2], argv[3] if len(argv) == 4 else None)
        print("\t".join(["restored", profile_name, " ".join(workers), "1" if unset else "0"]))
        return 0
    if command == "worker-pulse" and len(argv) == 2:
        print(worker_pulse_in_force(haring))
        return 0
    if command == "set-worker-pulse" and len(argv) in (3, 4):
        for line in set_worker_pulse(haring, argv[2], argv[3] if len(argv) == 4 else None):
            print(line)
        return 0
    print(USAGE, file=sys.stderr)
    return 2


def main(argv):
    haring = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    quiet_notices = len(argv) > 1 and argv[1] in (
        "status", "rows", "driver", "active-if-exists", "restore-rows",
        "active-shipped", "lifetime-note", "edit-plan", "worker-pulse")
    try:
        code = _run_command(haring, argv)
    except ProfileError as exc:
        print(f"haring-model: {exc}", file=sys.stderr)
        code = 2
    except CatalogError as exc:
        print(f"haring-model: {exc}", file=sys.stderr)
        code = 1
    notices = drain_notices()
    if not quiet_notices:
        for notice in notices:
            print(f"haring-model: {notice}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv))
