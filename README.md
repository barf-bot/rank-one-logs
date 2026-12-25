# rank-one-logs

Multi-boss-native, positioning-aware, empirically benchmarked, table-first Warcraft Logs v2 raid analytics for **Rank One** (`forever.warcraftlogs.com`). Pure Python 3.10+ stdlib (zero external runtime dependencies).

## What changed in v4

1. **Multi-Boss Native Archiving (`schema_version: 4`):** Each encounter gets an isolated slice under `data/<code>/encounters/<encounter_id>/` (tables, best-pull gear/roles/buffs, WCL `rankings.json`, `events/positioning.json` for wipe/death bosses, and `events/add_switches.json` for priority adds >=5% raid damage).
2. **Empirical Objective Boss Rules (`scripts/discover_encounter.py`):** Pulls top 0-death `fightRankings(metric: execution)` kills from WCL to classify every ability (`tank_only`, `strictly_avoidable`, `unavoidable_raid`, `spread_or_mitigatable`) normalized per minute. No more flagging unavoidable raid damage like *Deepening Shadows* or *Arcane Orb* as "avoidable".
3. **Positioning & Telemetry (`scripts/analyzers/positioning.py`):** Uses WCL v2 `includeResources: true` (`x`, `y`, `armor`, `classResources`, `mapID`) with a strict `<=2000 ms` freshness guard to detect spread/clump violations in yards, armor-shredded tank melee hits (objective missed tank swaps), exact `boss_max_hp` for kill-gap math, and healer mana% at early deaths.
4. **Table-First Reports (`scripts/analyze.py`):** Top Priorities table, Raid Boss Scorecard, Progression Boss Deep Dives, Farm Bosses Summary, Master Raid Readiness Matrix, Gear Exceptions (protecting known low-ilvl BiS/Top-Forever items), compact Utility/MVP tables, and a Player Action Table.
5. **Encounter-Matched Comparison (`scripts/compare.py`):** Compares shared encounters side-by-side (`--encounter <id>` or auto-matched) instead of mixing different bosses.

## Quickstart

```bash
# 1. Archive a report (v4 multi-boss + positioning + rankings + add switches)
python3 scripts/fetch_report.py "https://forever.warcraftlogs.com/reports/ZwGK8Ba6CNmJxYWv" \
  --label "Barrow Deeps - 2026-12-23"

# 2. Discover empirical Top-Clean baselines for new bosses
python3 scripts/discover_encounter.py --report ZwGK8Ba6CNmJxYWv --write-stub

# 3. Refresh WoW: Forever DPS/HPS benchmarks + top-raider gear cache
python3 scripts/fetch_benchmarks.py --report ZwGK8Ba6CNmJxYWv --with-gear

# 4. Run offline table-first analysis (zero API calls)
python3 scripts/analyze.py ZwGK8Ba6CNmJxYWv --write              # full report -> reports/
python3 scripts/analyze.py ZwGK8Ba6CNmJxYWv --discord            # compact Discord tables
python3 scripts/analyze.py ZwGK8Ba6CNmJxYWv --list-encounters    # list bosses in archive
python3 scripts/analyze.py ZwGK8Ba6CNmJxYWv --encounter 3490     # single-boss deep dive
python3 scripts/analyze.py ZwGK8Ba6CNmJxYWv --encounter Sonya --player Illinari
python3 scripts/compare.py y8P2rhfAYznKqHMk ZwGK8Ba6CNmJxYWv --encounter 3490
```

## Layout

```
reference/
  encounters/
    baselines/<id>.json       # Empirical Top-Clean baselines (discover_encounter.py)
    <id>-<slug>.json          # Curated Schema v2 rules (spread yards, swaps, adds)
  benchmarks/<id>.json        # Spec DPS/HPS benchmarks (fetch_benchmarks.py)
  prebis/                     # Curated Pre-BiS & _observed_cache/
  consumes.json               # WoW: Forever consumables taxonomy
  enchants.json               # Slots + known_strong_low_ilvl_items allowlist
  raid_debuffs.json           # Equivalent raid-debuff groups (band-union merged)
  cooldowns.json              # Raid buffs & major class cooldowns
scripts/
  wcl.py                      # Pure stdlib WCL v2 client (rankings, fightRankings, includeResources)
  fetch_report.py             # v4 multi-boss + positioning + add-switch archiver
  discover_encounter.py       # Empirical clean-kill baseline discovery
  fetch_benchmarks.py         # Spec DPS/HPS & observed top gear harvester
  analyze.py                  # Table-first report generator (--encounter, --discord, --write)
  compare.py                  # Encounter-matched week-over-week delta
  analyzers/                  # positioning, mechanics, deaths, performance, gear, consumes, healing, wipes, utility, common
data/<code>/                  # Archived v4 report JSON + encounters/<id>/
reports/                      # Generated dated Markdown raid reports
skills/rank-one-raid-analysis/# Hermes Agent skill (with delegate_task orchestration)
tests/                        # Pure stdlib unittest suite
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```
