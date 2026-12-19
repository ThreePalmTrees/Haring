# Orchestrator cutover

This is the cutover order for renaming manager to orchestrator in one live Haring
checkout and in every project's saved settings and structured records. The migration
script `migrate-orchestrator.py` is temporary; it is not a `bin/` command and is deleted
after the cutover is accepted.

## Before cutover

Record the pre-cutover code head on the live checkout before merging any rename commit:

```
PRE_CUTOVER=$(git -C <haring-root> rev-parse HEAD)
printf '%s\n' "$PRE_CUTOVER" > <cutover-dir>/PRE-CUTOVER-HEAD
```

Keep `<cutover-dir>` outside every project's `.haring/` folder.

## Cutover order

1. Quiescence. Stop the pulse and every worker, queue dispatcher and orchestrator
   session that reads or writes Haring records. Let running work land or stop it. Do not
   cut over while any queue or run is live, and do not keep an old orchestrator session
   alive across the cutover. No new work starts until reopen.

2. Code merge. Merge the orchestrator rename code into the live checkout. The old
   readers cannot read renamed values and the new readers cannot read old values, so the
   next step runs immediately while quiescent.

3. Settings and record migration. From the merged Haring root run:

   ```
   python3 migrate-orchestrator.py --backup-dir <new-backup-dir>
   ```

   Use `--root <projects-root>` when projects do not live under `~/Documents/projects`.
   Use `--haring-root <dir>` when the saved root `drivers` and `models` live elsewhere.
   The script backs up every changed file before writing, stops before any write on a
   filename or structured-value collision, rewrites saved root and per-project
   `drivers`/`models` and structured project records, validates every job with the new
   readers, and compares old and new structured records semantically including
   timestamps, counts, references, selected job identity and unrelated fields. If any
   validation fails, it rolls back every changed file across every project and exits
   nonzero.

   This migration runs before `install.sh` so native agent files are rendered from the
   migrated `models` and `drivers`.

4. Install. With quiescence still held run:

   ```
   ./install.sh
   ```

   This links the renamed scripts and skills and regenerates native Claude Code, Codex
   CLI and Copilot CLI agent files from the migrated settings. OpenCode is reloaded only
   when its agent links or files changed, and only while no OpenCode run is live.

5. Link and reload verification. Verify that `installed-links` and `installed-flavor`
   in the merged Haring root are present and name the expected links and flavors, that
   every recorded link resolves into the merged checkout, and that the `haring-*`
   commands on `PATH` resolve there. Verify that skill links and each generated agent
   file is present and current; for workers with saved models run the worker's
   `workers/<worker>/agents-config check <kind>` for each installed kind. Verify each
   active orchestrator's installation with `haring-root --check` in a fresh session for
   that orchestrator. Run `opencode reload` only with no OpenCode run live if a reload
   was not already performed by the installer.

6. Reopen. Start fresh orchestrator sessions so new Claude Code agents are visible,
   reopen each job with `haring-agent --job <job-folder-name>`, and restart the pulse
   when work resumes.

## Rollback

Rollback covers code, links, generated agents, saved settings and every project's
records, and must run for all projects together:

1. Quiesce again: stop the pulse, queues, workers and orchestrator sessions.

2. From the new checkout, before moving the code head, restore saved settings and every
   project's changed records from the recorded backup:

   ```
   python3 migrate-orchestrator.py --rollback <backup-dir>
   ```

   The script verifies every backup file before changing anything, restores every
   original file, and removes each migrated job `orchestrator` file after restoring its
   `manager` file. A missing or corrupt backup stops the rollback without partial
   restoration.

3. Move the checkout back to the recorded pre-cutover head from
   `<cutover-dir>/PRE-CUTOVER-HEAD`, then run `./install.sh` from that old checkout so
   script links, skill links and generated native agents match the old code and the
   restored old settings. Check `installed-links`, `installed-flavor`, the `haring-*`
   paths and the worker agent checks again.

4. Reload OpenCode with no live runs if its agent files changed, then start fresh old
   orchestrator sessions, reopen jobs with `haring-agent --job <job-folder-name>`, and
   restart the pulse when work resumes.
