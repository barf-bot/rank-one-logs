---
name: rank-one-raid-analysis
description: "Analyze Rank One WoW: Forever Warcraft Logs raids via the read-only raid_logs SQLite plugin (instant tables, zero JSON parsing), v4 multi-boss archiver, positioning telemetry, empirical clean-kill baselines, and sub-agent orchestration."
version: 2.2.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, raid-analysis, rank-one, sqlite, prebis, consumes, positioning]
    related_skills: [warcraftlogs-api, wowsims-cli]
---

# Rank One Raid Analysis (v4 + SQLite)

Use this skill whenever someone asks to analyze a **Rank One** raid log, review why people died, audit healers / tank survivability, check positioning / spread clumps / armor-shredded tank swaps, compare performance against WCL parses & clean kills, audit gear/enchants/consumes, compare two raids, check cast counts/CPM, or review a specific player from a `forever.warcraftlogs.com` link or archived report.

The repo is `/opt/data/repos/rank-one-logs` in `barf-bot` (`/opt/data/projects/rank-one-logs` in `barf-coder`; set `REPO` accordingly). Pure Python 3 stdlib; reads WCL credentials from `/opt/data/.env` in-process without printing them.

For rotation, buff, or gear questions, also load the `wowsims-cli` skill and inspect `/opt/data/repos/wowsims-forever` before using web search; its local SIML presets and builds are the preferred source.

Boss-specific mechanics live in `$REPO/reference/encounters/<encounter_id>-<slug>.json` (curated v2 rules) and `$REPO/reference/encounters/baselines/<encounter_id>.json` (empirical Top-Clean baselines from `discover_encounter.py`) — never hardcode bosses in this skill.

## Step 1: Query the SQLite Index FIRST (`raid_logs` tool — ALL Discord users!)

The **`raid_logs`** plugin tool reads `$REPO/data/raids.sqlite` strictly read-only (`mode=ro`, `query_only=ON`, SQLite authorizer, 2 s timeout, 8k-char cap). **It works for EVERY Discord user (exec and non-exec alike — no `exec-gate` block!).**

**HARD CONTEXT-HYGIENE RULE:**
- **ALWAYS call `raid_logs` first** for ANY question about archived raids, bosses, players, deaths, mechanics, gear, casts, or multi-raid trends. One call returns a compact Markdown table (~500 tokens, <5 ms).
- **NEVER read raw `$REPO/data/<code>/*.json` files or write `python3 -c` JSON parsers** when `raid_logs` (or `python3 $REPO/scripts/raid_db.py`) can answer it in 1 call!

Available `raid_logs` actions:
- `action="raids"` — list archived raids (codes, dates, zones, pulls, kills, wipes)
- `action="boss", encounter="Sonya" [, report="..."]` — scorecard, kill-gap HP, flagged mechanics, clumps, armor-shred hits, full roster performance
- `action="player", player="Nyuki" [, encounter="...", report="..."]` — readiness across raids + encounter-by-encounter DPS/HPS/parse/deaths/avoidable dmg
- `action="deaths" [, encounter="...", player="...", fight_id=60, early_only=true/false, category="...", limit=20]` — death autopsies with full death-window heals, fatal chain, healer mana%
- `action="mechanics" [, encounter="...", player="...", classification="...", flagged_only=true/false]` — flagged spells or per-player hit totals
- `action="gear" [, player="...", encounter="...", exceptions_only=true/false]` — roster enchant/weak-slot exceptions OR exact best-pull gear snapshot per boss
- `action="casts" [, encounter="...", player="...", ability="sunder"]` — ability cast counts & encounter-scoped CPM
- `action="compare" [, encounter="...", player="..."]` — multi-raid progression & delta
- `action="schema"` — list all SQLite tables & columns (call before writing custom SQL)
- `action="sql", query="SELECT ..."` — any single read-only `SELECT`/`WITH` query for ad-hoc cross-raid questions

CLI equivalent (for scripts / sub-agents / exec users): `python3 $REPO/scripts/raid_db.py <action> ...`

## Step 2: Archiving New Reports & Writing Full Reports (exec users only)

`terminal` and `read_file` are gated by `exec-gate` to exec users (`DISCORD_EXEC_ALLOWED_USERS`).
- **If `terminal` returns `BLOCKED: exec-gate`:** Use `raid_logs` for archived raids and the `warcraftlogs` plugin tool (`site="forever"`) for unarchived live logs, and note in 1 line that an exec user can archive a new report into `rank-one-logs` to index it into `raids.sqlite`.
- **If `terminal` works (exec user or cron):**
  1. **Archive a new report** (skip if `raid_logs action="raids"` already has it with v4):
     ```bash
     python3 $REPO/scripts/fetch_report.py "<WCL_URL_OR_CODE>" --label "<Zone> - <Date>"
     ```
     `fetch_report.py` automatically upserts the new report into `$REPO/data/raids.sqlite`. (Run `python3 $REPO/scripts/raid_db.py build` only if rebuilding from scratch after changing analyzers.)
     Pass `--all-positions` only if you specifically need positioning telemetry for 0-death farm pulls too.
  2. **Discover empirical baselines for any new boss** (missing `$REPO/reference/encounters/baselines/<eid>.json`):
     ```bash
     python3 $REPO/scripts/discover_encounter.py --report <code> --write-stub
     python3 $REPO/scripts/fetch_benchmarks.py --report <code> --with-gear
     python3 $REPO/scripts/raid_db.py build --report <code>
     ```
  3. **Write the full table-first report:**
     ```bash
     python3 $REPO/scripts/analyze.py <code> --write --discord
     ```
  4. **Encounter-matched week-over-week Markdown diff (optional):**
     ```bash
     python3 $REPO/scripts/compare.py <old_code> <new_code> [--encounter <eid>]
     ```
  5. **Save & deliver to GitHub:** Follow `references/report-archiving.md` (stage only `data/<code>/`, `reference/encounters/`, and `reports/` — `data/raids.sqlite` and `_site/` are gitignored; commit, push, verify remote ref). When committed and pushed, **always post the GitHub Pages link** (`https://barf-bot.github.io/rank-one-logs/reports/<stem>.html`, auto-rebuilt in ~15s via GitHub Actions) alongside the raw Markdown link in chat.

## Step 3: Sub-Agent Orchestration (`delegate_task`) — Keep Context Lean!

When `delegate_task` is available, use it to keep the main Discord session compact and avoid context compaction during big raids:

- **Multi-boss raid reviews (>1 progression boss or >2 interesting bosses):**
  1. Main agent ensures the report is archived & indexed (`raid_logs action="raids"`) and runs `analyze.py <code> --write`.
  2. Spawn parallel sub-agents in batches of **<= 2** (same `group` so they return together!). Assign **one boss per sub-agent**: query `raid_logs` (`action="boss"`, `deaths`, `mechanics`) and return a crisp **<=200-word table brief** (Bottleneck, Key Numbers, Offenders/Owners, #1 Fix).
  3. Main agent synthesizes the briefs + top priorities + readiness exceptions into a tight, table-first Discord message and posts the GitHub link.
- **New boss rule authoring:** Delegate inspecting `$REPO/reference/encounters/baselines/<eid>.json` + researching WoW: Forever guides (spread yards, tank swaps, dispel windows, priority adds) to a sub-agent that returns a ready-to-save v2 JSON draft.
- **Multi-player audits:** Fan out `raid_logs action="player"` + `action="gear"` (+ `wowsims-cli` lookups) across sub-agents (batches of 2).
- **General context-hygiene rule:** Delegate any multi-source research, multi-file audit, or raw WCL event dig that would dump >5k chars into main context. Do **not** delegate simple 1-call `raid_logs` lookups.

## Core interpretation rules

1. **Table-first, objective reporting:** Prefer compact Markdown tables (`<=5` cols on Discord) over prose walls. Separate verified empirical mistakes (`AVOIDABLE`, `SPREAD / POS`, `ELEVATED Nx`, `SHREDDED ARMOR`) from normal raid-wide unavoidable damage (`Deepening Shadows`, `Arcane Orb`, `Ruinous Blight`, `Blizzard`, `Moonfire`).
2. **Never judge unclassified damage as avoidable:** If neither a curated config nor an empirical baseline exists, label it *unclassified* and run `discover_encounter.py`.
3. **Never blame tanks for tank-only mechanics:** Flag only tank over-stacks, boss melee hits taken while **armor-shredded** (objective missed swap), or non-tanks hit by tank mechanics.
4. **Trust WCL's `kill` boolean:** RP endings (e.g. Del'lynar Songwood) can report `kill=true` with `fightPercentage > 0%`.
5. **Deaths & Healing:** Always cite **first-3-deaths** (wipe triggers) with full death-window `healing_total` (WCL `deaths.json` `events[]` only holds the last ~3 damage hits — never treat it as total heals!), danger timing, healer mana%, and survival consumes.
6. **Consumables:** Always use the 3-source merge (`player_buffs` + `CombatantInfo` + `consumable_casts`). Verify custom Forever items by spell ID.
7. **Player gear rule:** For player-specific gear recommendations, pass `encounter="..."` to `raid_logs action="gear"` so it uses the exact fight's `best_pull` snapshot (`combatantInfo.gear`) — never merged raid-wide slots. Known low-ilvl BiS items (`Warden Staff`, `Blackstone Ring`, `Living Shoulders`, etc.) are protected by `reference/enchants.json` and `_observed_cache/`.
8. **Damage school & debuffs:** Match mitigation advice to the spell's damage school (`references/ability-damage-types.md`). Equivalent raid debuffs (`Sunder`/`Expose Armor`, `Demo Shout`/`Roar`, `Faerie Fire`) are merged via overlapping band union, never summed.
9. **AoE debuff triggers:** Group raw `applydebuff` events per `(fight, source)` in a 100 ms burst window (`references/aoe-debuff-triggers.md`).
10. **Positioning honesty:** `positioning.py` only computes actor distances when both have fresh samples on the same `mapID` within `<=2000 ms`. Never speculate beyond logged timestamps.

## Fallback (unarchived live logs only — `warcraftlogs` tool)

When a report is not yet archived in `raids.sqlite` (and the user is not an exec user), use `warcraftlogs` (`site="forever"`):
1. `action="report"` -> fight IDs & best pull.
2. `action="table"` (`DamageDone`, `Healing`, `DamageTaken`) on `fight_ids=[best_id]`.
3. `action="query"` for `playerDetails(fightIDs:[..], includeCombatantInfo:true)` and `table(dataType:DamageTaken, fightIDs:[..], viewBy:Ability)`.
4. Stay within the 20,000-character tool cap (one pull or few fields per call).
