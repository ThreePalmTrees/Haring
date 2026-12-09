"""The folder haring writes into a project, kept out of the project's history.

haring writes under .haring/ in a project, and that folder ignores itself with a
.gitignore holding one line, "*". The file belongs to haring's folder, not the project,
so the project's own .gitignore is never read or written. bin/haring-agent and
bin/haring-agent-driver run this file, and bin/haring-pulse imports it, so every path
that writes into the folder leaves it ignored.
"""
import os, sys


def ignore_folder(project):
    """Create project/.haring and write the file that makes git ignore it."""
    folder = os.path.join(project, ".haring")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, ".gitignore")
    # A link in the way is removed, never written through: a project could otherwise
    # point it at its own .gitignore and have that file changed.
    if os.path.islink(path):
        os.remove(path)
    with open(path, "w") as f:
        f.write("*\n")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: haring_ignore.py <project>", file=sys.stderr)
        sys.exit(2)
    ignore_folder(sys.argv[1])
