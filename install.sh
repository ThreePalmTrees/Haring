#!/bin/sh
# Link haring into place. Safe to run again as often as you like.
#
# Everything is linked, not copied, so editing a file in this repository takes
# effect at once. Run this again only when you add a new script to bin/, or when
# you move this repository somewhere else.
#
# A broken link in a chosen flavor's skill folder whose target ends in a Haring skill
# path is a stale link left by a deleted checkout; install removes it. Any other link
# and any plain file in those folders is left alone.
set -e
HARING=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# The orchestrator flavors this install covers. Each owns a skills folder; claude, codex
# and copilot also own a worker: claude owns ~/.claude/skills and workers/claude, codex
# owns ~/.agents/skills and workers/codex, copilot owns <copilot home>/skills
# (lib/haring_homes.py) and workers/copilot-cli, and antigravity owns
# ~/.gemini/config/skills (lib/haring_homes.py). The other workers and the bin/ scripts
# are shared by every orchestrator.
flavors=""
usage() { echo "usage: install.sh [--flavor claude,codex,copilot,antigravity]" >&2; exit 2; }
case $# in
  0) flavors="claude codex copilot antigravity" ;;
  2)
    [ "$1" = "--flavor" ] || usage
    case $2 in
      ""|,*|*,|*,,*) usage ;;
    esac
    old_ifs=$IFS
    IFS=,
    for f in $2; do
      case $f in
        claude|codex|copilot|antigravity) : ;;
        *) IFS=$old_ifs; usage ;;
      esac
      flavors="$flavors $f"
    done
    IFS=$old_ifs
    ;;
  *) usage ;;
esac

chosen() {  # chosen <flavor>
  case " $flavors " in
    *" $1 "*) return 0 ;;
  esac
  return 1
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

flavor_worker() {  # flavor_worker <worker-name>
  case $1 in
    claude) chosen claude ;;
    codex) chosen codex ;;
    copilot-cli) chosen copilot ;;
    *) return 0 ;;
  esac
}

# Remember every link this run puts in place, so uninstall can remove exactly them.
record() {  # record <linkname>
  grep -Fqx "$1" "$HARING/installed-links" 2>/dev/null ||
    printf '%s\n' "$1" >> "$HARING/installed-links"
}

link() {  # link <target> <linkname>
  target=$1; name=$2
  if [ -L "$name" ]; then
    old=$(readlink "$name")
    if [ "$old" = "$target" ]; then printf '  same    %s\n' "$name"; record "$name"; return; fi
    ln -sfn "$target" "$name"; printf '  moved   %s\n            was %s\n' "$name" "$old"; record "$name"; return
  fi
  if [ -e "$name" ]; then
    printf '  SKIP    %s exists and is not a link. Move it aside, then run this again.\n' "$name" >&2
    mark_failed "$link_flavor"; return
  fi
  ln -sfn "$target" "$name"; printf '  new     %s\n' "$name"; record "$name"
}

failed=0
failed_flavors=""
shared_failed=0
link_flavor=""

mark_failed() {  # mark_failed <flavor>, empty for a shared part
  failed=1
  if [ -z "$1" ]; then shared_failed=1; return; fi
  case " $failed_flavors " in
    *" $1 "*) ;;
    *) failed_flavors="$failed_flavors $1" ;;
  esac
}

flavor_failed() {  # flavor_failed <flavor>
  case " $failed_flavors " in
    *" $1 "*) return 0 ;;
  esac
  return 1
}
echo "haring: $HARING"
echo
echo "skill:"
for flavor in claude codex copilot antigravity; do
  chosen "$flavor" || continue
  dir=$(skill_dir "$flavor")
  printf '  %s\n' "$dir"
  mkdir -p "$dir"
  remove_stale_skills "$dir"
  link_flavor=$flavor
  for d in "$HARING"/skills/*/; do
    [ -d "$d" ] || continue
    link "${d%/}" "$dir/$(basename "$d")"
  done
  link_flavor=""
done

echo "worker agents:"
for w in "$HARING"/workers/*/agents-config; do
  [ -f "$w" ] || continue
  wname=$(basename -- "$(dirname -- "$w")")
  flavor_worker "$wname" || continue
  case "$wname" in
    claude) wflavor=claude ;;
    codex) wflavor=codex ;;
    copilot-cli) wflavor=copilot ;;
    *) wflavor="" ;;
  esac
  "$w" install || mark_failed "$wflavor"
done

echo "scripts:"
mkdir -p "$HOME/.local/bin"
link_flavor=""
for f in "$HARING"/bin/*; do
  [ -f "$f" ] || continue
  link "$f" "$HOME/.local/bin/$(basename "$f")"
done

# Links in ~/.local/bin that no longer point at a file in this repository's bin/
for f in "$HOME"/.local/bin/haring-*; do
  [ -L "$f" ] || continue
  [ -e "$f" ] || { rm -f "$f"; printf '  removed %s (dangling)\n' "$f"; continue; }
  case "$(readlink "$f")" in
    "$HARING"/bin/*) : ;;
    *) printf '  note    %s points outside this repository\n' "$f" ;;
  esac
done

echo
case ":$PATH:" in
  *":$HOME/.local/bin:"*) : ;;
  *) echo "warning: $HOME/.local/bin is not on your PATH. Add it, or the orchestrator cannot find haring-root." >&2 ;;
esac

# Record the orchestrator flavors this install covers. A chosen flavor is recorded only when
# its skill links and its own worker installed, and no shared part failed. A flavor from an
# earlier run and not chosen now stays in the record, because its links are still in place.
chosen_list=""
for flavor in claude codex copilot antigravity; do
  if chosen "$flavor"; then
    chosen_list="${chosen_list}${chosen_list:+,}$flavor"
  fi
done
flavors_recorded=""
left_out=""
for flavor in claude codex copilot antigravity; do
  if chosen "$flavor"; then
    if [ "$shared_failed" = 0 ] && ! flavor_failed "$flavor"; then
      flavors_recorded="${flavors_recorded}${flavors_recorded:+
}$flavor"
    else
      left_out="${left_out}${left_out:+, }$flavor"
    fi
  elif grep -Fqx "$flavor" "$HARING/installed-flavor" 2>/dev/null; then
    flavors_recorded="${flavors_recorded}${flavors_recorded:+
}$flavor"
    printf '  still   %s is still installed from an earlier run. To drop it, run ./uninstall.sh, then ./install.sh --flavor %s.\n' "$flavor" "$chosen_list"
  fi
done
printf '%s\n' "$flavors_recorded" > "$HARING/installed-flavor"

if [ "$failed" != 0 ]; then
  if [ "$shared_failed" = 1 ]; then
    printf 'haring: %s left out, because a shared part did not install; /haring will refuse under every orchestrator until the lines marked SKIP above are dealt with.\n' "$left_out" >&2
  else
    printf 'haring: %s left out; /haring under %s will refuse until the lines marked SKIP above are dealt with.\n' "$left_out" "$left_out" >&2
  fi
  exit 1
fi
echo "Done. Run /haring inside any project."
echo
echo "Editing rules, schemas or reference files takes effect on the next worker you"
echo "start, except the codex and copilot-cli copies: run ./install.sh after editing kinds/."
echo "Editing SKILL.md may need a fresh session of your orchestrator, because the"
echo "skill list is read when a session begins."
