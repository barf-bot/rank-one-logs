# AGENTS.md — rank-one-logs

Instructions for AI agents (`barf-bot`, `barf-coder`, `omp`, Claude Code) working in this repository.

## Purpose

This repo archives **Rank One** guild Warcraft Logs reports (`forever.warcraftlogs.com`) and runs deterministic, offline raid analysis (wipe causes, DPS/HPS vs WoW: Forever benchmarks, gear/enchants vs Pre-BiS & observed top Forever gear, consumables, and avoidable damage/boss mechanics).

## Rules

- **Never commit or print secrets.** `WCL_CLIENT_ID` and `WCL_CLIENT_SECRET` are read at runtime from env vars or `/opt/data/.env` and never written to disk.
- **No third-party Python runtime dependencies.** Everything in `scripts/` must stay pure Python 3.10+ stdlib so it runs cleanly inside `barf-bot` and `barf-coder` containers without installing packages.
- **Forever uses WCL's `vanilla` host.** `forever.warcraftlogs.com` reports are served by `vanilla.warcraftlogs.com/api/v2/client` under `reportData { report(code: $code) { ... } }`. `scripts/wcl.py` maps `site="forever"` -> `vanilla.warcraftlogs.com`.
- **Keep tables uncompacted in `data/<code>/tables/`.** Never pass report tables through `wcl_tool.compact_table()` before saving: compacting strips per-ability breakdowns (`abilities`, `targets`, `gear`), which breaks avoidable damage and gear audits.
- **Do not judge consumes from `CombatantInfo` alone.** Classic/Forever `CombatantInfo` omits several custom elixirs and raid buffs (e.g. *Greater Cleric's Elixir*, *Greater Mageblood Elixir*, *Arcane Elixir*). Always combine `tables/player_buffs.json` + `events/combatant_info.json` + `events/consumable_casts.json`.
- **Encounter nuance matters.**
  - Separate first-3-deaths (wipe triggers) from post-wipe deaths.
  - Never penalize tanks for tank-only mechanics (`Rotting Breath` hits).
  - On *Ancient of Decay* (`3344`), instant `<2s` dispels of `Mycosis` can drop mushroom puddles inside the raid; do not treat "faster dispel = always better".
- **Run tests before committing code changes:**
  ```bash
  python3 -m pytest -c tests/pytest.ini tests
  ```

## Extending the repo

- **New boss:** Add `reference/encounters/<encounter_id>-<slug>.json` (copy `3344-ancient-of-decay.json`), then run `python3 scripts/fetch_benchmarks.py --report <code> --with-gear`.
- **New WoW: Forever consumable:** Add its spell ID/name to `reference/consumes.json`.
- **Curated Pre-BiS list:** Add `reference/prebis/<Class>-<Spec>.json` (overrides `_observed_cache/` automatically).
