---
name: rank-one-raid-analysis
description: "Analyze Rank One WoW: Forever Warcraft Logs raids: wipe causes, death autopsies, healing & tank survivability, underperformers, gear/enchants vs Pre-BiS, consumables, avoidable damage, cooldowns, and raid MVPs."
version: 1.2.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, raid-analysis, rank-one, prebis, consumes]
    related_skills: [warcraftlogs-api]
---

# Rank One Raid Analysis

Use this skill whenever someone asks to analyze a **Rank One** raid log, ask why people died, audit healers / healing / tank survivability, check who is underperforming, audit gear/enchants vs Pre-BiS, check consumables, inspect avoidable damage, check raid buffs/cooldowns, compare two raids, or review a specific player's performance from a `forever.warcraftlogs.com` link or archived report.

The repo lives at `/opt/data/repos/rank-one-logs` (pure Python stdlib; reads WCL credentials from `/opt/data/.env` in-process without printing them).

Boss-specific mechanics do **not** live in this skill — they live per encounter in `/opt/data/repos/rank-one-logs/reference/encounters/<encounter_id>-<slug>.json` and are printed automatically by `analyze.py`. Never hardcode individual bosses into this skill.

## Step 1: Check whether you can run the repo scripts

`terminal` and `read_file` are gated by `exec-gate` to exec users (`DISCORD_EXEC_ALLOWED_USERS`).

- **If `terminal` works (exec user or cron):** Use the repo pipeline below — it is far deeper, faster, and more accurate than raw GraphQL tool calls.
- **If `terminal` returns `BLOCKED: exec-gate` (non-exec friend asking in chat):**
  Do NOT stop with an error. Fall back to the `warcraftlogs` plugin tool (`site="forever"`), which is open to everyone, using the **Fallback (non-exec users)** section below, and note in 1 line that an exec user can archive the full report into `rank-one-logs` for full gear/Pre-BiS and pull-by-pull consume history.

## Step 2: Archive & analyze (exec-user pipeline)

1. **Archive a new report** (skip if `/opt/data/repos/rank-one-logs/data/<code>/manifest.json` already exists with `"schema_version": 3`):
   ```bash
   python3 /opt/data/repos/rank-one-logs/scripts/fetch_report.py "<WCL_URL_OR_CODE>" --label "<Zone> - <Date>"
   ```
2. **Ensure WoW: Forever benchmarks exist** for the encounter(s) in `manifest.json` (`reference/benchmarks/<encounter_id>.json`):
   If missing (or when refreshing Forever Pre-BiS / top-raider gear caches):
   ```bash
   python3 /opt/data/repos/rank-one-logs/scripts/fetch_benchmarks.py --report <code> --with-gear
   ```
3. **Run the exact view the user asked for** (offline, instant, zero API calls):
   - Full Discord-ready raid review + save Markdown report:
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/analyze.py <code> --discord --write
     ```
   - Specific topic (`wipes`, `performance`, `gear`, `consumes`, `mechanics`, `deaths`, `healing`, `utility`, `summary`):
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/analyze.py <code> --section <section>
     ```
   - Single-player deep dive (performance, healing/tank survivability, cooldowns, consumes, death autopsies, slot-by-slot gear & enchants):
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/analyze.py <code> --player "<name>"
     ```
   - Compare two archived raids week-over-week:
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/compare.py <old_code> <new_code>
     ```

## General interpretation rules (all bosses)

1. **Follow the encounter config's notes:** Always respect the `Encounter-specific interpretation notes` emitted by `analyze.py --section mechanics` (loaded from `reference/encounters/<encounter_id>-*.json`). If a boss has no config yet, inspect `data/<code>/tables/damagetaken.json` and `tables/debuffs.json` (or search WoW: Forever guides) before judging mechanics.
2. **Wipe triggers vs post-wipe deaths & healing gaps:** Always cite **first-3-deaths per pull**, never raw total deaths. Use `--section deaths` and `--section healing` to separate **avoidable-triggered deaths** from **healing gaps (died >=3s with 0 or <25% healed)**, **one-shots**, **under-healed tanks**, and **un-crit-capped tanks taking melee crits**.
3. **Respect roles & hybrid flexes:** Never blame tanks/off-tanks for tank mechanics (frontal cones, melee, tank slams); only flag tank-swap over-stacks or *non-tanks* taking frontal hits. Note when a hybrid DPS switched to healing/dispelling on the best pull, and balance healer HPS against their dispel workload and triage saves.
4. **Separate gear gaps from execution gaps:** Call out low item level or missing enchants separately from low active uptime or standing in avoidable damage.
5. **Consumables accuracy:** Never judge consumes from `CombatantInfo` alone (it drops several WoW: Forever elixirs and raid buffs). `analyze.py` merges `player_buffs`, `CombatantInfo`, and `consumable_casts` and excludes `Well Fed XP Boost`. Distinguish **missing all raid** vs **dropped on late pulls** vs **zero combat potions/runes/healthstones**.
6. **Tone for guild Discord:** Constructive, factual, prioritized ("what gets us the kill next raid"), with exact numbers and player names when asked. Keep Discord replies concise and scannable.

## Adding new bosses, consumes, or Pre-BiS lists

- **New boss:** Add `/opt/data/repos/rank-one-logs/reference/encounters/<encounter_id>-<slug>.json` (see `reference/encounters/README.md`) — do not add boss rules to this skill.
- **New custom Forever consumable:** Add its spell ID and name to `/opt/data/repos/rank-one-logs/reference/consumes.json`.
- **Officer-curated Pre-BiS list:** Add `/opt/data/repos/rank-one-logs/reference/prebis/<Class>-<Spec>.json` (takes priority over `_observed_cache/`).

## Fallback (non-exec users — `warcraftlogs` plugin tool only)

When `terminal` is blocked by `exec-gate`, use `warcraftlogs` (`site="forever"`):
1. `action="report"` to get boss fight IDs and identify the best pull (lowest `fightPercentage` or kill).
2. `action="table"` with `data_type="DamageDone"`, `data_type="Healing"`, `data_type="DamageTaken"` on the best pull (`fight_ids=[best_id]`).
3. `action="query"` for gear/enchants (`reportData { report(code: $c) { playerDetails(fightIDs:[..], includeCombatantInfo:true) } }`) and avoidable abilities (`table(dataType:DamageTaken, fightIDs:[..], viewBy:Ability)`).
4. Respect the 20,000-character tool cap: query one pull or a few fields at a time.
