---
name: rank-one-raid-analysis
description: "Analyze Rank One WoW: Forever Warcraft Logs raids (v4 multi-boss, positioning, empirical clean-kill baselines, table-first reports) with sub-agent orchestration."
version: 2.0.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, raid-analysis, rank-one, prebis, consumes, positioning]
    related_skills: [warcraftlogs-api, wowsims-cli]
---

# Rank One Raid Analysis (v4)

Use this skill whenever someone asks to analyze a **Rank One** raid log, review why people died, audit healers / tank survivability, check positioning / spread clumps / armor-shredded tank swaps, compare performance against WCL parses & clean kills, audit gear/enchants/consumes, compare two raids, or review a specific player from a `forever.warcraftlogs.com` link or archived report.

The repo is `/opt/data/repos/rank-one-logs` in `barf-bot` (`/opt/data/projects/rank-one-logs` in `barf-coder`; set `REPO` accordingly). Pure Python 3 stdlib; reads WCL credentials from `/opt/data/.env` in-process without printing them.

For rotation, buff, or gear questions, also load the `wowsims-cli` skill and inspect `/opt/data/repos/wowsims-forever` before using web search; its local SIML presets and builds are the preferred source.

Boss-specific mechanics live in `$REPO/reference/encounters/<encounter_id>-<slug>.json` (curated v2 rules) and `$REPO/reference/encounters/baselines/<encounter_id>.json` (empirical Top-Clean baselines from `discover_encounter.py`) — never hardcode bosses in this skill.

## Step 1: Check execution access

`terminal` and `read_file` are gated by `exec-gate` to exec users (`DISCORD_EXEC_ALLOWED_USERS`).
- **If `terminal` works (exec user or cron):** Follow the v4 pipeline below.
- **If `terminal` returns `BLOCKED: exec-gate`:** Fall back to the `warcraftlogs` plugin tool (`site="forever"`) using the Fallback section at the bottom, and note in 1 line that an exec user can archive the full report into `rank-one-logs` for positioning, parse%, and Pre-BiS audits.

## Step 2: v4 Multi-Boss Pipeline (exec users)

0. **Resolve a day-only request** ("Sunday's raid") by checking `$REPO/data/*/manifest.json` `label` / `start`. Prefer newest `fetched_at` if several match.
1. **Archive a new report** (skip if `manifest.json` already has `"schema_version": 4`):
   ```bash
   python3 $REPO/scripts/fetch_report.py "<WCL_URL_OR_CODE>" --label "<Zone> - <Date>"
   ```
   Pass `--all-positions` only if you specifically need positioning telemetry for 0-death farm pulls too.
2. **Discover empirical baselines for any new boss** (missing `$REPO/reference/encounters/baselines/<eid>.json`):
   ```bash
   python3 $REPO/scripts/discover_encounter.py --report <code> --write-stub
   ```
   And refresh spec benchmarks/gear caches if missing:
   ```bash
   python3 $REPO/scripts/fetch_benchmarks.py --report <code> --with-gear
   ```
3. **List encounters & write the full table-first report:**
   ```bash
   python3 $REPO/scripts/analyze.py <code> --list-encounters
   python3 $REPO/scripts/analyze.py <code> --write --discord
   ```
4. **Targeted views (offline, instant, zero API calls):**
   - Single-boss deep dive (positioning clumps, armor-shred swap proof, priority-add switch delays, death autopsies, WCL parse/iLvl%):
     ```bash
     python3 $REPO/scripts/analyze.py <code> --encounter <eid_or_name>
     ```
   - Single-player audit scoped to one encounter (uses exact best-pull `combatantInfo.gear`!):
     ```bash
     python3 $REPO/scripts/analyze.py <code> --encounter <eid_or_name> --player "<name>"
     ```
   - Encounter-matched week-over-week comparison:
     ```bash
     python3 $REPO/scripts/compare.py <old_code> <new_code> [--encounter <eid>]
     ```
5. **Save & deliver to GitHub:** Follow `references/report-archiving.md` (stage only `data/<code>/`, `reference/encounters/`, and `reports/`; commit, push, verify remote ref). When committed and pushed, **always post the GitHub link** to the saved Markdown report in chat.

## Step 3: Sub-Agent Orchestration (`delegate_task`) — Keep Context Lean!

When `delegate_task` is available, use it to keep the main Discord session compact and avoid context compaction during big raids:

- **Multi-boss raid reviews (>1 progression boss or >2 interesting bosses):**
  1. Main agent archives the report and runs `analyze.py <code> --list-encounters` + `analyze.py <code> --write`.
  2. Spawn parallel sub-agents in batches of **<= 2** (same `group` so they return together!). Assign **one boss per sub-agent**: run `python3 $REPO/scripts/analyze.py <code> --encounter <eid>` and return a crisp **<=200-word table brief** (Bottleneck, Key Numbers, Offenders/Owners, #1 Fix).
  3. Main agent synthesizes the briefs + top priorities + readiness exceptions into a tight, table-first Discord message and posts the GitHub link.
- **New boss rule authoring:** Delegate inspecting `$REPO/reference/encounters/baselines/<eid>.json` + researching WoW: Forever guides (spread yards, tank swaps, dispel windows, priority adds) to a sub-agent that returns a ready-to-save v2 JSON draft.
- **Multi-player audits:** Fan out `analyze.py <code> --encounter <eid> --player "<name>"` (+ `wowsims-cli` lookups) across sub-agents (batches of 2).
- **General context-hygiene rule:** Delegate any multi-source research, multi-file audit, or raw WCL event dig that would dump >5k chars into main context. Do **not** delegate simple 1-call lookups.

## Core interpretation rules

1. **Table-first, objective reporting:** Prefer compact Markdown tables (`<=5` cols on Discord) over prose walls. Separate verified empirical mistakes (`AVOIDABLE`, `SPREAD / POS`, `ELEVATED Nx`, `SHREDDED ARMOR`) from normal raid-wide unavoidable damage (`Deepening Shadows`, `Arcane Orb`, `Ruinous Blight`, `Blizzard`, `Moonfire`).
2. **Never judge unclassified damage as avoidable:** If neither a curated config nor an empirical baseline exists, label it *unclassified* and run `discover_encounter.py`.
3. **Never blame tanks for tank-only mechanics:** Flag only tank over-stacks, boss melee hits taken while **armor-shredded** (objective missed swap), or non-tanks hit by tank mechanics.
4. **Trust WCL's `kill` boolean:** RP endings (e.g. Del'lynar Songwood) can report `kill=true` with `fightPercentage > 0%`.
5. **Deaths & Healing:** Always cite **first-3-deaths** (wipe triggers) with full death-window `healing.total` (WCL `deaths.json` `events[]` only holds the last ~3 damage hits — never treat it as total heals!), danger timing, healer mana%, and survival consumes.
6. **Consumables:** Always use `analyze.py`'s 3-source merge (`player_buffs` + `CombatantInfo` + `consumable_casts`). Verify custom Forever items by spell ID.
7. **Player gear rule:** For player-specific gear recommendations, use the exact fight's `best_pull/player_details.json` (`combatantInfo.gear`) — never merged raid-wide slots. Known low-ilvl BiS items (`Warden Staff`, `Blackstone Ring`, `Living Shoulders`, etc.) are protected by `reference/enchants.json` and `_observed_cache/`.
8. **Damage school & debuffs:** Match mitigation advice to the spell's damage school (`references/ability-damage-types.md`). Equivalent raid debuffs (`Sunder`/`Expose Armor`, `Demo Shout`/`Roar`, `Faerie Fire`) are merged via overlapping band union, never summed (`performance.py`).
9. **AoE debuff triggers:** Group raw `applydebuff` events per `(fight, source)` in a 100 ms burst window (`references/aoe-debuff-triggers.md`).
10. **Positioning honesty:** `positioning.py` only computes actor distances when both have fresh samples on the same `mapID` within `<=2000 ms`. Never speculate beyond logged timestamps.

## Fallback (non-exec users — `warcraftlogs` tool only)

When `terminal` is blocked by `exec-gate`, use `warcraftlogs` (`site="forever"`):
1. `action="report"` -> fight IDs & best pull.
2. `action="table"` (`DamageDone`, `Healing`, `DamageTaken`) on `fight_ids=[best_id]`.
3. `action="query"` for `playerDetails(fightIDs:[..], includeCombatantInfo:true)` and `table(dataType:DamageTaken, fightIDs:[..], viewBy:Ability)`.
4. Stay within the 20,000-character tool cap (one pull or few fields per call).
