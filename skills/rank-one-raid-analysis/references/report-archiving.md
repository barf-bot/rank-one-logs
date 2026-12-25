# Raid report archive delivery

Use after archiving a Rank One raid log or saving a structured editorial audit/annotation in `barf-bot/rank-one-logs`.

Set `REPO` to the existing checkout: `/opt/data/repos/rank-one-logs` in barf-bot or `/opt/data/projects/rank-one-logs` in barf-coder. Use that directory for every command and file path below.

1. Run `python3 $REPO/scripts/raid_db.py validate-editorial` to confirm all editorial JSON files pass schema and foreign-key validation.
2. Inspect `git -C $REPO status --short`. Separate generated `data/<code>/`, `reference/encounters/`, and `editorial/` paths from unrelated working-tree changes. (`data/raids.sqlite` and `_site/` are gitignored; do not commit `reports/*.md`.)
3. Stage only the generated archive/editorial paths, commit them, and push to the configured remote. Do not sweep unrelated edits into the commit.
4. Verify delivery with `git -C $REPO ls-remote origin refs/heads/main`; GitHub Actions automatically runs `raid_db.py build`, `validate-editorial`, and `build_site.py` to publish GitHub Pages (~15s).
5. If authentication prevents the push, report the exact local paths and the authentication blocker. Do not describe the artifacts as saved remotely until the remote read confirms them.
6. Run git mutations with an explicit repository working directory (`git -C $REPO ...`) so the terminal skill-lock guard evaluates the repo rather than the profile root.
