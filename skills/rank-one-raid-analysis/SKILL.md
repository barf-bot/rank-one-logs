---
name: rank-one-raid-analysis
description: "Analyze Rank One WoW: Forever Warcraft Logs raids: wipe causes, underperformers, gear/enchants vs Pre-BiS, consumables, and avoidable damage."
version: 1.0.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, raid-analysis, rank-one, prebis, consumes]
    related_skills: [warcraftlogs-api]
---

# Rank One Raid Analysis

Use this skill whenever someone asks to analyze a **Rank One** raid log, check who is underperforming, audit gear/enchants vs Pre-BiS, check consumables, inspect avoidable damage, or review a specific player's performance from a `forever.warcraftlogs.com` link or archived report.

The repo lives at `/opt/data/repos/rank-one-logs` (pure Python stdlib; reads WCL credentials from `/opt/data/.env` in-process without printing them).

## Step 1: Check whether you can run the repo scripts

`terminal` and `read_file` are gated by `exec-gate` to exec users (`DISCORD_EXEC_ALLOWED_USERS`).

- **If `terminal` works (exec user or cron):** Use the repo pipeline below — it is far deeper, faster, and more accurate than raw GraphQL tool calls.
- **If `terminal` returns `BLOCKED: exec-gate` (non-exec friend asking in chat):**
  Do NOT stop with an error! Fall back smoothly to the `warcraftlogs` plugin tool (`site="forever"` or `site="vanilla"`), which is open to everyone, using the GraphQL tips in the **Fallback (non-exec users)** section below, and note in 1 line that an exec user can archive the full report into `rank-one-logs` for deeper gear/Pre-BiS & pull-by-pull consume history.

## Step 2: Archive & analyze (exec-user pipeline)

1. **Archive a new report** (skip if `/opt/data/repos/rank-one-logs/data/<code>/manifest.json` already exists with `"schema_version": 2`):
   ```bash
   python3 /opt/data/repos/rank-one-logs/scripts/fetch_report.py "<WCL_URL_OR_CODE>" --label "<Zone> - <Date>"
   ```
2. **Ensure WoW: Forever benchmarks exist** for the boss(es) in `manifest.json` (`reference/benchmarks/<encounter_id>.json`):
   If missing (or if the user asks to refresh Forever Pre-BiS / top-raider gear benchmarks):
   ```bash
   python3 /opt/data/repos/rank-one-logs/scripts/fetch_benchmarks.py --report <code> --with-gear
   ```
3. **Run the exact view the user asked for** (all offline, instant, zero API calls):
   - Full raid review for Discord:
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/analyze.py <code> --discord --write
     ```
   - Specific topic (`wipes`, `performance`, `gear`, `consumes`, `mechanics`):
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/analyze.py <code> --section <section>
     ```
   - Single player deep-dive (gear slot-by-slot, enchants, consumes, avoidable dmg, DPS/HPS):
     ```bash
     python3 /opt/data/repos/rank-one-logs/scripts/analyze.py <code> --player "<name>"
     ```
   - Full report text is also saved to `/opt/data/repos/rank-one-logs/reports/<date>-<zone>-<code>.md` when `--write` is passed.

## Interpretation rules (never violate these!)

1. **Wipe triggers vs post-wipe deaths:** Always cite **first-3-deaths per pull**, NOT raw total deaths (people die after a wipe is called).
2. **Never blame tanks for tank mechanics:** Tanks taking `Rotting Breath` or `Melee` is their job; only flag tank over-stacks (`>2` stacks of Rotting Breath) or *non-tanks* getting hit by frontal cones.
3. **Ancient of Decay (`3344`) Mycosis nuance:** Dispelling `Mycosis` drops a permanent mushroom puddle under the player's feet. Instant dispels (`<2s`) can drop puddles inside the raid (BAD); slow dispels (`>8s`) kill the player (BAD). Never claim "faster dispels are always better" on this boss!
4. **Separate gear gaps from execution gaps:** If a player has low ilvl (e.g. ilvl 49 vs raid 60) or missing enchants, say so explicitly — don't lump a strong undergeared player together with an enchanted/geared player doing low DPS or standing in `Spore Explosion`.
5. **Consumables accuracy:** Never judge consumes from `CombatantInfo` alone (it drops Forever elixirs like *Greater Cleric's Elixir*, *Greater Mageblood Elixir*, *Arcane Elixir*). `analyze.py` already merges `player_buffs`, `CombatantInfo`, and `consumable_casts` — trust its output and distinguish **all-raid missing** vs **dropped on late pulls** vs **zero combat potions/healthstones**.
6. **Exclude `Well Fed XP Boost`:** That is an XP buff, not raid food.
7. **Tone for guild Discord:** Be constructive, factual, and prioritized ("what actually gets us the kill next raid"), with exact numbers and player names when asked. Keep Discord replies readable (short bullet sections, no 4000-character raw table dumps unless asked).

## Extending knowledge when the guild progresses

- **New boss in Hyjal Summit (or another raid):** Create `/opt/data/repos/rank-one-logs/reference/encounters/<encounter_id>-<slug>.json` using `3344-ancient-of-decay.json` as template (get `encounterID` and spell IDs from `data/<code>/manifest.json` and `tables/damagetaken.json`).
- **New custom Forever elixir/flask/potion:** Add its spell ID and name to `/opt/data/repos/rank-one-logs/reference/consumes.json`.
- **Officer-curated Pre-BiS list:** Add `/opt/data/repos/rank-one-logs/reference/prebis/<Class>-<Spec>.json` (takes priority over `_observed_cache/`).

## Fallback (non-exec users — `warcraftlogs` plugin tool only)

When `terminal` is blocked by `exec-gate`, use `warcraftlogs` (`site="forever"` or `site="vanilla"`):
1. `action="report"` to get boss fight IDs and find the best pull (lowest `fightPercentage` or kill).
2. `action="table"` with `data_type="DamageDone"`, `data_type="Healing"`, `data_type="DamageTaken"` on the best pull (`fight_ids=[best_id]`).
3. `action="query"` for gear/enchants (`playerDetails(fightIDs:[best_id], includeCombatantInfo:true)`) and avoidable abilities (`table(dataType:DamageTaken, fightIDs:[best_id], viewBy:Ability)`).
4. Remember the 20,000-character response cap on the plugin tool: query one pull or a few fields at a time.
