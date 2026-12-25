# AGENTS.md — rank-one-logs

Instructions for AI agents (`barf-bot`, `barf-coder`, `omp`, Claude Code) working in this repository.

## Purpose

This repo archives **Rank One** guild Warcraft Logs reports (`forever.warcraftlogs.com`) in **schema v4** (multi-boss-native + positioning telemetry + WCL rankings + add-switch timing) and runs deterministic, offline, table-first raid analysis grounded in empirical Top-Clean WCL kill baselines.

## Rules

- **Never commit or print secrets.** `WCL_CLIENT_ID` and `WCL_CLIENT_SECRET` are read at runtime from env vars or `/opt/data/.env` (`RANK_ONE_LOGS_ENV`) and never written to disk.
- **No third-party Python runtime dependencies.** Everything in `scripts/` must stay pure Python 3.10+ stdlib.
- **Forever uses WCL's `vanilla` host.** `scripts/wcl.py` maps `site="forever"` -> `vanilla.warcraftlogs.com`.
- **Keep tables uncompacted in `data/<code>/`.** Never run `wcl_tool.compact_table()` before saving.
- **Two-layer objective boss rules.** Never guess what is "avoidable":
  1. Auto-discovered empirical baselines live in `reference/encounters/baselines/<encounter_id>.json` (`scripts/discover_encounter.py`).
  2. Curated v2 configs live in `reference/encounters/<encounter_id>-<slug>.json` (spread yards, tank-swap armor-shred checks, dispel windows, priority adds, `how_to_fix`).
- **Positioning honesty:** `scripts/analyzers/positioning.py` uses `100 WCL units = 1.0 yard` and requires fresh same-`mapID` samples within `<=2000 ms`.
- **WCL quirks to remember:**
  - `tables/deaths.json` `events[]` only holds the last ~3 damage hits (no heals!) — always use `d["healing"]["total"]`.
  - `DamageTaken` `viewBy: Ability` reports `hitCount: 0` on DoT-only spells — always use `(hitCount or 0) + (tickCount or 0)`.
  - Equivalent raid debuffs (`Sunder`/`Expose Armor`, `Demo Shout`/`Roar`, `Faerie Fire`) merge via overlapping band union (`performance.py`).
  - Always trust WCL's `kill` boolean (not `fightPercentage`, which can be >0% on RP finishes like Del'lynar).
  - Do not judge consumes from `CombatantInfo` alone — merge `player_buffs` + `CombatantInfo` + `consumable_casts`.
- **SQLite query index (`scripts/raid_db.py`):** Derived index at `data/raids.sqlite` (gitignored, auto-updated by `fetch_report.py`). Prefer `raid_logs` (Hermes plugin) or `scripts/raid_db.py` for ad-hoc lookups instead of parsing raw `data/<code>/*.json` files.
- **Run tests before committing:**
  ```bash
  python3 -m unittest discover -s tests -v
  ```

## Extending the repo

- **New boss:** `python3 scripts/discover_encounter.py --report <code> --write-stub`, then refine `reference/encounters/<id>-<slug>.json` and run `python3 scripts/fetch_benchmarks.py --report <code> --with-gear`.
- **New WoW: Forever consumable:** Add spell ID/name to `reference/consumes.json`.
- **Low-ilvl BiS item:** Add to `known_strong_low_ilvl_items` in `reference/enchants.json` or add curated `reference/prebis/<Class>-<Spec>.json`.
