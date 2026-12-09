#!/bin/sh
# Link haring into place. Safe to run again as often as you like.
#
# Everything is linked, not copied, so editing a file in this repository takes
# effect at once. Run this again only when you add a new script to bin/, or when
# you move this repository somewhere else.
set -e
HARING=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

# The manager flavors this install covers. Each owns a skills folder and a worker:
# claude owns ~/.claude/skills and workers/claude, codex owns ~/.agents/skills and
# workers/codex, copilot owns <copilot home>/skills (lib/haring_homes.py) and workers/copilot-cli. The other
# workers and the bin/ scripts are shared by every manager.
flavors=""
usage() { echo "usage: install.sh [--flavor claude,codex,copilot]" >&2; exit 2; }
case $# in
  0) flavors="claude codex copilot" ;;
  2)
    [ "$1" = "--flavor" ] || usage
    case $2 in
      ""|,*|*,|*,,*) usage ;;
    esac
    old_ifs=$IFS
    IFS=,
    for f in $2; do
      case $f in
        claude|codex|copilot) : ;;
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
  esac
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
    failed=1; return
  fi
  ln -sfn "$target" "$name"; printf '  new     %s\n' "$name"; record "$name"
}

failed=0
echo "haring: $HARING"
echo
echo "skill:"
for flavor in claude codex copilot; do
  chosen "$flavor" || continue
  dir=$(skill_dir "$flavor")
  printf '  %s\n' "$dir"
  mkdir -p "$dir"
  for d in "$HARING"/skills/*/; do
    [ -d "$d" ] || continue
    link "${d%/}" "$dir/$(basename "$d")"
  done
done

echo "worker agents:"
for w in "$HARING"/workers/*/agents-config; do
  [ -f "$w" ] || continue
  flavor_worker "$(basename -- "$(dirname -- "$w")")" || continue
  "$w" install || failed=1
done

echo "scripts:"
mkdir -p "$HOME/.local/bin"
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
  *) echo "warning: $HOME/.local/bin is not on your PATH. Add it, or the manager cannot find haring-root." >&2 ;;
esac

[ "$failed" = 0 ] || { echo "Nothing else to do until the lines marked SKIP are dealt with." >&2; exit 1; }

# Record the manager flavors this install covers. A flavor from an earlier run and not
# chosen now stays in the record, because its links are still in place.
chosen_list=""
for flavor in claude codex copilot; do
  if chosen "$flavor"; then
    chosen_list="${chosen_list}${chosen_list:+,}$flavor"
  fi
done
flavors_recorded=""
for flavor in claude codex copilot; do
  if chosen "$flavor"; then
    flavors_recorded="${flavors_recorded}${flavors_recorded:+
}$flavor"
  elif grep -Fqx "$flavor" "$HARING/installed-flavor" 2>/dev/null; then
    flavors_recorded="${flavors_recorded}${flavors_recorded:+
}$flavor"
    printf '  still   %s is still installed from an earlier run. To drop it, run ./uninstall.sh, then ./install.sh --flavor %s.\n' "$flavor" "$chosen_list"
  fi
done
printf '%s\n' "$flavors_recorded" > "$HARING/installed-flavor"

echo "Done. Run /haring inside any project."
echo
echo "Editing rules, schemas or reference files takes effect on the next worker you"
echo "start, except the codex and copilot-cli copies: run ./install.sh after editing kinds/."
echo "Editing SKILL.md may need a fresh session of your manager, because the"
echo "skill list is read when a session begins."
