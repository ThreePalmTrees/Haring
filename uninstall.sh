#!/bin/sh
# Unlink haring from this machine, the way install.sh linked it in.
#
#   ./uninstall.sh
#   ./uninstall.sh --preserve-preferences
#   ./uninstall.sh --driver <name>
#
# A link is removed when its target is inside this repository, or when it is broken and its target ends in a Haring skill path left by a deleted checkout.
# A plain file, a live link that points elsewhere, and any other broken link are left alone.
# The plain form reads the record that install.sh wrote, so it removes exactly the links install made.
# A plain file named haring* in one of the folders install.sh writes to is listed at the end, to delete by hand.
# Nothing else is touched: no project's .haring/ folder or .gitignore is read or written.
#
# A full uninstall that succeeds removes <haring-root>/models, <haring-root>/drivers, <haring-root>/profiles, <haring-root>/profiles.old and <haring-root>/profiles.lock and says so in one line each; a missing file is not an error.
# --preserve-preferences runs the same uninstall and keeps those files, saying so in one line.
# When the uninstall fails, those preference files are kept so a failed uninstall never loses them.
# --driver runs only that driver's agents-config remove, so one driver's agent links go and every other link stays, and it never touches any preference file.
# --preserve-preferences with --driver is refused with usage.
set -e
HARING=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

removed=0
leftover=0

usage() {
  echo "usage: uninstall.sh [--preserve-preferences]" >&2
  echo "       uninstall.sh --driver <name>" >&2
  exit 2
}

# Remove one link when its target is inside the repository, or inside the folder given.
remove() {  # remove <linkname> [<target-folder>]
  name=$1
  prefix=${2:-$HARING}
  [ -L "$name" ] || return 0
  target=$(readlink "$name")
  case "$target" in
    "$prefix"/*) rm -f "$name"; printf '  removed %s\n' "$name"
                 removed=$((removed + 1)) ;;
    *) printf '  note    %s points somewhere else; left it\n' "$name" ;;
  esac
}

# Name every plain file called haring* left in a folder install.sh writes to.
leftovers() {  # leftovers <folder>
  for name in "$1"/haring*; do
    [ -f "$name" ] && [ ! -L "$name" ] || continue
    if [ "$leftover" = 0 ]; then
      echo
      echo "left over (plain files, not links):"
    fi
    printf '  left    %s\n' "$name"
    leftover=$((leftover + 1))
  done
}

skill_dir() {  # skill_dir <flavor>
  case $1 in
    claude) printf '%s\n' "$HOME/.claude/skills" ;;
    codex) printf '%s\n' "$HOME/.agents/skills" ;;
    copilot) printf '%s/skills\n' "$(python3 "$HARING/lib/haring_homes.py" copilot)" ;;
    antigravity) printf '%s/config/skills\n' "$(python3 "$HARING/lib/haring_homes.py" antigravity)" ;;
  esac
}

remove_stale_skills() {  # remove_stale_skills <dir>
  for name in "$1"/*; do
    [ -L "$name" ] || continue
    [ -e "$name" ] && continue
    target=$(readlink "$name")
    case "$target" in
      */skills/haring|*/skills/haring-*|*/skills/*-haring-*|*/skills/*-haring)
        rm -f "$name"; printf '  removed %s (stale link to %s)\n' "$name" "$target" ;;
    esac
  done
}

worker_names() {
  for d in "$HARING"/workers/*; do
    [ -f "$d/agents-config" ] || continue
    basename "$d"
  done
}

# Remove one saved preference file and say so in one line; a missing file is not an error.
remove_preference() {  # remove_preference <name>
  file=$HARING/$1
  if [ -e "$file" ] || [ -L "$file" ]; then
    rm -f "$file" || {
      echo "uninstall.sh: could not remove $file" >&2
      exit 1; }
    printf '  removed %s\n' "$file"
  else
    printf '  not present %s\n' "$file"
  fi
}

preserve=""
if [ $# -gt 0 ]; then
  case "$1" in
    --preserve-preferences)
      [ $# -eq 1 ] || usage
      preserve=1
      ;;
    --driver)
      [ $# -eq 2 ] && [ -n "$2" ] || usage
      driver=$2
      found=""
      for name in $(worker_names); do
        if [ "$name" = "$driver" ]; then found=1; fi
      done
      [ -n "$found" ] || {
        echo "uninstall.sh: no driver named $driver. The drivers here are:" >&2
        for name in $(worker_names); do echo "  $name" >&2; done
        exit 2; }
      exec "$HARING/workers/$driver/agents-config" remove
      ;;
    *) usage ;;
  esac
fi

failed=0
echo "haring: $HARING"
echo
echo "links:"
record=$HARING/installed-links
parents=""
if [ -f "$record" ]; then
  while IFS= read -r name; do
    [ -n "$name" ] || continue
    remove "$name"
    parent=$(dirname -- "$name")
    if ! printf '%s\n' "$parents" | grep -Fqx "$parent"; then
      parents="$parents
$parent"
    fi
  done < "$record"
else
  echo "  no installed-links record: run ./install.sh once to record the links already in place."
fi

# A stale link can be in any flavor's skill folder, not only a recorded flavor's.
for flavor in claude codex copilot antigravity; do
  dir=$(skill_dir "$flavor")
  [ -d "$dir" ] || continue
  remove_stale_skills "$dir"
done

echo "worker agents:"
for w in "$HARING"/workers/*/agents-config; do
  [ -f "$w" ] || continue
  "$w" remove || failed=1
done

# Leftovers once in each folder the record named, plus the workers' agent folders.
old_ifs=$IFS
IFS='
'
for dir in $parents; do
  [ -n "$dir" ] || continue
  leftovers "$dir"
done
IFS=$old_ifs
leftovers "$HOME/.claude/agents"
leftovers "$HOME/.config/opencode/agents"

rm -f "$HARING/installed-links" "$HARING/installed-flavor"

echo
if [ "$failed" != 0 ]; then
  echo "Some worker links could not be removed." >&2
  exit 1
fi
if [ -n "$preserve" ]; then
  echo "preferences kept: $HARING/models, $HARING/drivers, $HARING/profiles, $HARING/profiles.old and $HARING/profiles.lock (--preserve-preferences)"
else
  remove_preference models
  remove_preference drivers
  remove_preference profiles
  remove_preference profiles.old
  remove_preference profiles.lock
fi
if [ "$leftover" -gt 0 ]; then
  echo "$leftover plain file(s) named haring* were left alone; delete them by hand."
fi
echo "Done. Removed the links that pointed into $HARING."
