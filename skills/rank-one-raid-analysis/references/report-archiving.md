# Raid report archive delivery

Use after generating a Rank One report when the user expects the artifacts to be saved in `barf-bot/rank-one-logs`.

Set `REPO` to the existing checkout: `/opt/data/repos/rank-one-logs` in barf-bot or `/opt/data/projects/rank-one-logs` in barf-coder. Use that directory for every command and file path below.

1. Inspect `git -C $REPO status --short`. Separate generated `data/<code>/` files and the Markdown report from unrelated working-tree changes.
2. Stage only the generated report/archive paths, commit them, and push to the configured remote. Do not sweep unrelated edits into the archive commit.
3. Verify delivery with `git -C $REPO ls-remote origin refs/heads/main`; when API access is available, also read the remote contents paths.
4. If authentication prevents the push, report the exact local paths and the authentication blocker. Do not describe the artifacts as saved remotely until the remote read confirms them.
5. After any manual cleanup, re-stage the file and run `git diff --cached --check`; generated Markdown can otherwise fail with `new blank line at EOF`. Run git mutations with an explicit repository working directory so the terminal skill-lock guard evaluates the repo rather than the profile root.
