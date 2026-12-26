---
name: rank-one-ui-review
description: >-
  Visually inspect the rendered rank-one-logs static site with headless Playwright
  screenshots and DOM telemetry, then run a parallel 3-perspective UI/UX review
  (Raiding Player, Raid Leader/Officer, Visual & Layout Craft Critic) producing a
  prioritized P0/P1/P2 report mapped to exact source files. Use after meaningful
  UI/CSS/JS/template changes or whenever the user asks for a UI/UX review.
---

# Rank One UI/UX Review

Visually audit the rendered `barf-bot/rank-one-logs` static site from three
independent perspectives using real browser screenshots and DOM telemetry.

> **Design guardrails (encoded in [personas.md](./references/personas.md)):**
> - **Anti-slop / signal over noise:** Flag AI filler prose, redundant restated
>   metrics, unnecessary notes in empty cells, and format sprawl (inventing 5
>   different card/badge widgets for tiny bits of information). Surface the most
>   important facts first; hide deep detail behind collapsed `<details>`.
> - **Official WoW icon-first language:** Prefer recognizable official WoW icons
>   (WCL `assets.rpglogs.com/img/warcraft/abilities/<icon>.jpg`, `IconCatalog`,
>   class/spec/role/gear/consume/spell icons) so raiders feel at home and scan
>   fast. Flag raw-text items, consumes, spells, or specs where icons belong.

## Steps

### 1. Rebuild `_site/` (unless reviewing an already-built `_site/`)

```bash
cd /home/franzi/Repos/rank-one-logs
python3 scripts/raid_db.py build && python3 scripts/build_site.py --db data/raids.sqlite --out _site
```

### 2. Capture screenshots & DOM telemetry

Write captures to a scratch directory (never inside the repo):

```bash
uv run --with playwright python3 .agents/skills/rank-one-ui-review/scripts/capture_ui.py \
  --site _site --db data/raids.sqlite --out <scratch_dir>/ui-review
```

Optional flags:
- `--pages home,raid_report,player_dps,player_support,boss_detail,players_index,bosses_index` — review a subset of pages.
- `--quick` — desktop only on the core 4 pages (`home`, `raid_report`, `player_dps`, `boss_detail`).
- `--no-hover` — skip the Wowhead `power.js` hover tooltip capture.

Verify `<scratch_dir>/ui-review/manifest.json`, `dom_report.json`, and PNGs were created.
(First-time setup on a new machine: `uv run --with playwright playwright install chromium`.)

### 3. Run the 3-perspective parallel review workflow

Call `run_workflow` with:
- `ScriptPath`: `/home/franzi/Repos/rank-one-logs/.agents/skills/rank-one-ui-review/scripts/review_workflow.py`
- `Description`: `3-perspective Rank One UI/UX review`
- `Args`:
  ```json
  {
    "capture_dir": "<scratch_dir>/ui-review",
    "repo_dir": "/home/franzi/Repos/rank-one-logs",
    "focus": "<optional focus area, e.g. player summary cards>"
  }
  ```

The workflow spawns 3 isolated reviewer agents in parallel (`Raiding Player`,
`Raid Leader / Guild Officer`, `Visual & Layout Craft Critic`) that inspect the
actual high-res screenshots with `read_file` plus `dom_report.json`, then a
synthesizer agent deduplicates, ranks **P0 / P1 / P2**, and maps findings to
exact source files and CSS selectors.

### 4. Present a report-first artifact

- Copy the key referenced PNGs from `<scratch_dir>/ui-review/` into the
  conversation artifact directory before embedding them.
- Write `ui_review_report.md` in the artifact directory (`UserFacing: true`,
  `RequestFeedback: false`) containing the synthesized **Executive Summary**,
  **P0 / P1 / P2 Findings**, **Automated DOM Checks**, and **What Works Well**.
- Summarize the top P0/P1 findings concisely in chat and ask the user which
  items to: **(a)** fix right now, **(b)** file as GitHub Issues (`gh issue create`),
  or **(c)** skip.
