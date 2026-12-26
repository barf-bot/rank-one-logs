# AGENTS.md — rank-one-logs

Instructions for AI agents (`barf-bot`, `barf-coder`, `omp`, Claude Code) working in this repository.

## Purpose

This repo archives **Rank One** guild Warcraft Logs reports (`forever.warcraftlogs.com`) in **schema v4** (multi-boss-native + positioning telemetry + WCL rankings + add-switch timing) and compiles all raid facts, boss/mechanic rules, deterministic report priorities, and schema-validated editorial audits/annotations into **SQLite (`data/raids.sqlite`, Schema v2)** — the single canonical source of truth for the static GitHub Pages website and `barf-bot`'s `raid_logs` plugin.

## Rules

- **Never commit or print secrets.** `WCL_CLIENT_ID` and `WCL_CLIENT_SECRET` are read at runtime from env vars or `/opt/data/.env` (`RANK_ONE_LOGS_ENV`) and never written to disk.
- **No third-party Python runtime dependencies.** Everything in `scripts/` must stay pure Python 3.10+ stdlib.
- **Database-first source of truth:**
  - `data/raids.sqlite` (Schema v2, gitignored) is rebuilt deterministically in ~1.5s by `python3 scripts/raid_db.py build` from `data/` + `reference/` + `editorial/`.
  - `scripts/build_site.py` reads **exclusively** from `data/raids.sqlite` (zero Markdown parsing, zero `data/` globbing).
  - **Do not commit `reports/*.md`.** Use `scripts/analyze.py <code> --discord` for on-demand CLI/Discord output, and use `scripts/editorial.py` / `scripts/raid_db.py write-audit` / `add-annotation` (or `raid_logs_write` in `barf-bot`) for schema-validated audits and coaching annotations under `editorial/`.
- **Forever uses WCL's `vanilla` host.** `scripts/wcl.py` maps `site="forever"` -> `vanilla.warcraftlogs.com`.
- **Keep tables uncompacted in `data/<code>/`.** Never run `wcl_tool.compact_table()` before saving.
- **Two-layer objective boss rules.** Never guess what is "avoidable":
  1. Auto-discovered empirical baselines live in `reference/encounters/baselines/<encounter_id>.json` (`scripts/discover_encounter.py`).
  2. Curated v2 configs live in `reference/encounters/<encounter_id>-<slug>.json` (spread yards, tank-swap armor-shred checks, dispel windows, priority adds, `how_to_fix`).
  3. Both layers are indexed into `encounter_rules` and `mechanic_rules` in `data/raids.sqlite`.
- **Positioning honesty:** `scripts/analyzers/positioning.py` uses `100 WCL units = 1.0 yard` and requires fresh same-`mapID` samples within `<=2000 ms`.
- **WCL quirks to remember:**
  - `tables/deaths.json` `events[]` only holds the last ~3 damage hits (no heals!) — always use `d["healing"]["total"]`.
  - `DamageTaken` `viewBy: Ability` reports `hitCount: 0` on DoT-only spells — always use `(hitCount or 0) + (tickCount or 0)`.
  - Equivalent raid debuffs (`Sunder`/`Expose Armor`, `Demo Shout`/`Roar`, `Faerie Fire`) merge via overlapping band union (`performance.py`).
  - Always trust WCL's `kill` boolean (not `fightPercentage`, which can be >0% on RP finishes like Del'lynar).
  - Do not judge consumes from `CombatantInfo` alone — merge `player_buffs` + `CombatantInfo` + `consumable_casts`.
- **Run tests & editorial validation before committing:**
  ```bash
  python3 -m unittest discover -s tests -v
  python3 scripts/raid_db.py build && python3 scripts/raid_db.py validate-editorial
  ```
- **UI / UX Design & Review (soft rule):**
  - Keep UI compact, scannable, and concrete — avoid AI filler prose, redundant notes in empty cells (e.g., Flask cheap/budget cell stays empty), or inventing multiple card/widget formats for small metrics. Prefer **official WoW icons** (`IconCatalog` / WCL icon CDN) wherever items, consumes, specs, roles, or spells appear, linked to Wowhead Forever with `power.js` tooltips and no competing `title=` attributes.
  - Whenever a change meaningfully alters layout, cards, tables, navigation, or styling (`site/style.css`, `site/app.js`, `scripts/build_site.py`, `scripts/site_player_pages.py`, `scripts/site_boss_pages.py`), proactively suggest running `/rank-one-ui-review` (immediately or in a dedicated follow-up session) to inspect rendered screenshots from Player, Raid Leader/Officer, and Visual Craft perspectives. Keep this non-blocking — skip for small data/copy/bugfix edits or if the user prefers to skip.

## GitHub Issues workflow

- Use GitHub Issues (`barf-bot/rank-one-logs`) as the persistent backlog for planned features, refactors, and non-trivial follow-ups instead of leaving them only in chat.
- Before starting a slice, read the issue (`gh issue view <n>`) and keep each session/change scoped to one issue.
- Link work to the issue in commits/PRs: prefer a short branch + PR with `Closes #<n>` for multi-file changes so GitHub keeps a clean diff/history UI, or reference `Closes #<n>` in the commit message when landing small fixes directly on `main`.
- When done and verified (tests, `raid_db.py build`, `validate-editorial`, and `build_site.py` where applicable), ensure the issue is closed with a brief comment noting the commit/PR and verification results.
- File newly discovered follow-ups as new issues (`gh issue create`) rather than piling them onto an unrelated change.

## Extending the repo

- **New boss:** `python3 scripts/discover_encounter.py --report <code> --write-stub`, then refine `reference/encounters/<id>-<slug>.json` and run `python3 scripts/fetch_benchmarks.py --report <code> --with-gear`.
- **New audit / raid coaching note:** Use `raid_logs_write` (in `barf-bot`) or `python3 scripts/raid_db.py write-audit` / `add-annotation` so entries are validated and saved under `editorial/`.
- **New WoW: Forever consumable:** Add spell ID/name to `reference/consumes.json`.
- **Low-ilvl BiS item:** Add to `known_strong_low_ilvl_items` in `reference/enchants.json` or add curated `reference/prebis/<Class>-<Spec>.json`.
