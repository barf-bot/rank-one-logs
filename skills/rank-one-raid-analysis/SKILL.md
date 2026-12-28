---
name: rank-one-raid-analysis
description: "Analyze Rank One WoW: Forever Warcraft Logs raids via the DB-first SQLite architecture: read-only raid_logs tool (17 actions incl. roster attendance, WoWSims gear diff & ref data, zero JSON parsing), schema-validated raid_logs_write tool for structured audits & coaching annotations, v4 multi-boss archiver, empirical clean-kill baselines, live Wipe Doctor playbook, and sub-agent orchestration."
version: 3.3.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, raid-analysis, rank-one, sqlite, prebis, consumes, positioning]
    related_skills: [rank-one-encounter-authoring, warcraftlogs-api, wowsims-cli]
---

# Rank One Raid Analysis (v4 + SQLite Schema v2 — DB-First)

Use this skill whenever someone asks to analyze a **Rank One** raid log, review why people died, audit healers / tank survivability, check positioning / spread clumps / armor-shredded tank swaps, compare performance against WCL parses & clean kills, audit gear/enchants/consumes, compare two raids, check cast counts/CPM, or publish a player/boss audit or coaching annotation.

The repo is `/opt/data/repos/rank-one-logs` in `barf-bot` (`/opt/data/projects/rank-one-logs` in `barf-coder`; set `REPO` accordingly). Pure Python 3 stdlib; reads WCL credentials from `/opt/data/.env` in-process without printing them.

**DB-FIRST SOURCE OF TRUTH:** `data/raids.sqlite` (Schema v2, deterministically compiled from `data/` + `reference/` + `editorial/`) is the single canonical source of truth for the GitHub Pages website and Discord queries. **NEVER hand-write `reports/*.md` files.**

For rotation, buff, or gear questions, also load the `wowsims-cli` skill and inspect `/opt/data/repos/wowsims-forever` before using web search; its local SIML presets and builds are the preferred source.

Boss-specific mechanics live in `$REPO/reference/encounters/<encounter_id>-<slug>.json` (curated v2 rules) and `$REPO/reference/encounters/baselines/<encounter_id>.json` (empirical Top-Clean baselines), and are indexed into SQLite (`encounter_rules`, `mechanic_rules`) — query `raid_logs action="rules"` instead of hardcoding boss logic.

## Step 1: Query the SQLite Index FIRST (`raid_logs` tool — ALL Discord users!)

The **`raid_logs`** plugin tool reads `$REPO/data/raids.sqlite` strictly read-only (`mode=ro`, `query_only=ON`, SQLite authorizer, 2 s timeout, 8k-char cap). **It works for EVERY Discord user (exec and non-exec alike — no `exec-gate` block!).**

**HARD CONTEXT-HYGIENE RULE:**
- **ALWAYS call `raid_logs` first** for ANY question about archived raids, priorities, bosses, players, deaths, mechanics, gear, casts, utility, boss rules, audits, or multi-raid trends. One call returns a compact Markdown table (~500 tokens, <5 ms).
- **NEVER read raw `$REPO/data/<code>/*.json` files or write `python3 -c` JSON parsers** when `raid_logs` can answer it in 1 call!

Available `raid_logs` actions:
- `action="raids"` — list archived raids (codes, dates, zones, pulls, kills, wipes)
- `action="priorities" [, report="..."]` — Top Priorities + Raid Boss Scorecard for a raid
- `action="boss", encounter="Sonya" [, report="..."]` — scorecard, kill-gap HP, flagged mechanics, clumps, armor-shred hits, full roster performance
- `action="player", player="Nyuki" [, encounter="...", report="..."]` — readiness across raids + encounter-by-encounter DPS/HPS/parse/deaths/avoidable dmg
- `action="deaths" [, encounter="...", player="...", fight_id=60, early_only=true/false, category="...", limit=20]` — death autopsies with full death-window heals, fatal chain, healer mana%
- `action="mechanics" [, encounter="...", player="...", classification="...", flagged_only=true/false]` — flagged spells or per-player hit totals
- `action="gear" [, player="...", encounter="...", exceptions_only=true/false, mode="diff"]` — roster enchant/weak-slot exceptions, exact best-pull gear snapshot per boss, OR `mode="diff"` for automatic WoWSims BiS / Pre-BiS upgrade diff, drop sources & recommended enchants/consumables
- `action="attendance" [, zone="...", player="..."]` — consolidated raid attendance, current streak & role coverage (resolves Mains ↔ Alts via `reference/roster.json`)
- `action="casts" [, encounter="...", player="...", ability="sunder"]` — ability cast counts & encounter-scoped CPM (pass `encounter="trash"` for trash pulls, `encounter_id = -1` / `__TRASH__`; default is boss pulls combined, `encounter_id = 0` / `__RAID__`)
- `action="utility" [, report="...", encounter="..."]` — comp-aware Raid Debuffs & Applicators (boss uptime + per-player boss & trash casts/pull for Sunder, Faerie Fire, Demo Shout/Roar, Thunder Clap, Warlock Curses, Judgements, Hunter's Mark, etc.), tank survivability, raid buff coverage, major cooldown usage, and Raid MVPs
- `action="rules" [, encounter="..."]` — curated boss rules, spread yards, tank-swap rules, empirical Top-Clean baselines, and analysis notes
- `action="sim" [, spec="...", item="...", enchant="...", consumable="...", tier="bis|prebis", limit=25]` — WoWSims Forever BiS/Pre-BiS presets, items, enchants, and consumables (open to all Discord users)
- `action="audits" [, slug="...", report="...", player="..."]` — list structured audits or read one full audit (metrics, findings, priorities)
- `action="annotations" [, report="...", encounter="...", player="..."]` — list coaching/tactical annotations attached to a raid/boss/player
- `action="compare" [, encounter="...", player="..."]` — multi-raid progression & delta
- `action="schema"` — list all SQLite tables & columns (call before writing custom SQL)
- `action="sql", query="SELECT ..."` — any single read-only `SELECT`/`WITH` query for ad-hoc cross-raid questions (`raid_debuffs` with `encounter_id = 0` and `raid_debuff_casters` store raid-wide debuff uptimes and per-player boss/trash casts directly)

**Discord-ID & Alt auto-resolution:** Passing a player's Discord mention/ID (`<@123...>` or `123...`), `discord_name`, main name, or alt name to `player`, `gear`, or `attendance` automatically resolves linked characters via `reference/roster.json`. For item-compare questions (*"is Item X better than what I wore?"*), use `wowsims_compare` when enabled.

CLI equivalent (for scripts / sub-agents / exec users): `python3 $REPO/scripts/raid_db.py <action> ...`

## Step 2: Publishing Structured Audits & Annotations (`raid_logs_write` — exec users only)

When an exec user asks to publish a **deep-dive player/boss/healer/tank audit** or attach a **tactical/coaching annotation** to a raid report:
- **Use `raid_logs_write`** (exec-gated via `exec-gate`) — NEVER write freeform `reports/*.md`!
  - `action="upsert_audit"` — validates enums (`kind`, `tone`, `impact`, `category`), slug format, and database foreign keys (`report_code`, `encounter_id`/`boss_name`, `player_name`), writes canonical JSON to `$REPO/editorial/audits/<slug>.json`, and immediately upserts into `data/raids.sqlite`.
  - `action="add_annotation"` — validates `tag` (`summary|tactics|coaching|callout|note`) and DB foreign keys, saves to `$REPO/editorial/annotations/<report_code>.json`, and immediately upserts into `data/raids.sqlite` so the callout renders right on the raid/boss page.
  - `action="delete_audit"` / `action="delete_annotation"` — cleanly removes an editorial entry from both JSON and SQLite.
- CLI fallback (if running in terminal): `python3 $REPO/scripts/raid_db.py write-audit --file -` or `add-annotation ...`.
- After writing, commit & push `editorial/` (see `references/report-archiving.md`) — GitHub Actions automatically rebuilds `raids.sqlite`, validates editorial files, and deploys the static page at `https://barf-bot.github.io/rank-one-logs/reports/<slug>.html` in ~15s!

## Step 3: Archiving New Raid Reports (exec users only)

`terminal`, `read_file`, and `raid_logs_write` are gated by `exec-gate` to exec users (`DISCORD_EXEC_ALLOWED_USERS`).
- **If gated / blocked:** Use `raid_logs` for archived raids and the `warcraftlogs` plugin tool (`site="forever"`) for unarchived live logs, and note in 1 line that an exec user can archive a new report into `rank-one-logs`.
- **If `terminal` works (exec user or cron):**
  1. **Archive a new report** (skip if `raid_logs action="raids"` already has it):
     ```bash
     python3 $REPO/scripts/fetch_report.py "<WCL_URL_OR_CODE>" --label "<Zone> - <Date>"
     ```
     `fetch_report.py` automatically upserts the new report into `$REPO/data/raids.sqlite`.
  2. **Discover empirical baselines & author rulebooks for any new boss** (if missing or `has_curated=0` in `raid_logs action="rules"`). For full curated Schema v2 boss rulebooks (new bosses or new raids), load `rank-one-encounter-authoring` (`$REPO/skills/rank-one-encounter-authoring/SKILL.md`):
     ```bash
     python3 $REPO/scripts/discover_encounter.py --report <code> --write-stub
     python3 $REPO/scripts/fetch_benchmarks.py --report <code> --with-gear
     python3 $REPO/scripts/raid_db.py build --report <code>
     ```
  3. **Optional Discord summary / raid annotation:**
     - Run `python3 $REPO/scripts/analyze.py <code> --discord` for a tight Discord table summary.
     - Optionally call `raid_logs_write(action="add_annotation", ...)` to pin an executive takeaway or boss strat callout onto the web report.
  4. **Commit & deliver to GitHub:** Follow `references/report-archiving.md` (stage only `data/<code>/`, `reference/encounters/`, and `editorial/` — `data/raids.sqlite` and `_site/` are gitignored, and `reports/*.md` is no longer committed). Push and post the GitHub Pages link (`https://barf-bot.github.io/rank-one-logs/reports/<date>-<zone-slug>-<code>.html`).

## Step 4: Sub-Agent Orchestration (`delegate_task`) — Keep Context Lean!

When `delegate_task` is available, use it to keep the main Discord session compact:
- **Multi-boss raid reviews (>1 progression boss or >2 interesting bosses):**
  1. Main agent ensures the report is archived & indexed (`raid_logs action="raids"`) and checks `raid_logs action="priorities"`.
  2. Spawn parallel sub-agents in batches of **<= 2** (same `group`). Assign **one boss per sub-agent**: query `raid_logs` (`boss`, `deaths`, `mechanics`, `rules`) and return a crisp **<=200-word table brief**.
  3. Main agent synthesizes the briefs into a tight Discord message (and optionally attaches a coaching annotation via `raid_logs_write`).
- **Multi-player audits:** Fan out `raid_logs action="player"` + `gear` (+ `wowsims-cli`), then publish each deep-dive audit via `raid_logs_write(action="upsert_audit", ...)`.

## Core interpretation rules

1. **Table-first, objective reporting:** Prefer compact Markdown tables (`<=5` cols on Discord) over prose walls. Separate verified empirical mistakes (`AVOIDABLE`, `SPREAD / POS`, `ELEVATED Nx`, `SHREDDED ARMOR`) from normal raid-wide unavoidable damage.
2. **Never judge unclassified damage as avoidable:** Check `raid_logs action="rules"` first; if neither a curated config nor empirical baseline exists, label it *unclassified* and run `discover_encounter.py`.
3. **Never blame tanks for tank-only mechanics:** Flag only tank over-stacks, boss melee hits taken while **armor-shredded** (objective missed swap), or non-tanks hit by tank mechanics.
4. **Trust WCL's `kill` boolean:** RP endings (e.g. Del'lynar Songwood) can report `kill=true` with `fightPercentage > 0%`.
5. **Deaths & Healing:** Always cite **first-3-deaths** (wipe triggers) with full death-window `healing_total`, danger timing, healer mana%, and survival consumes.
6. **Consumables:** Always use the 3-source merge (`player_buffs` + `CombatantInfo` + `consumable_casts`). Verify custom Forever items by spell ID. Whenever recommending consumables to a player, always list both the BiS/progression item AND the cheap/budget alternative from `consume_recommendations` (e.g. *Greater Arcane Elixir (+35 SP) — budget: Arcane Elixir (+20 SP)*).
7. **Player gear rule:** Pass `encounter="..."` to `raid_logs action="gear"` so it uses the exact fight's `best_pull` snapshot.
8. **Damage school & debuffs:** Match mitigation advice to the spell's damage school (`references/ability-damage-types.md`). Equivalent raid debuffs are merged via overlapping band union, never summed.
9. **AoE debuff triggers:** Group raw `applydebuff` events per `(fight, source)` in a 100 ms burst window (`references/aoe-debuff-triggers.md`).
10. **Positioning honesty:** `positioning.py` only computes actor distances when both have fresh samples on the same `mapID` within `<=2000 ms`.

## Step 5: Live Mid-Raid "Wipe Doctor" (Unarchived Logs — ALL Discord Users!)

When someone asks between pulls *"why did we just wipe on Sonya?"* or *"check last pull"* on a live (unarchived) log — **no `exec-gate` needed**:

1. **Remember the active live log code** from the current channel/session so raiders only paste the WCL link once per raid night.
2. **3-call live wipe triage:**
   - **Call 1:** `warcraftlogs(action="report", site="forever", code="<code>")` → identify the latest wipe `fight_id`, boss `name`, `duration_s`, and `fightPercentage`.
   - **Call 2 (parallel):** `raid_logs(action="rules", encounter="<boss>")` → know which abilities are `strictly_avoidable`, `spread_positioning`, `tank_swap_debuff`, or `unavoidable_raid` (never guess!).
   - **Call 3 (parallel):** `warcraftlogs(action="table", site="forever", code="<code>", data_type="Deaths", fight_ids=[<last_id>])` AND `warcraftlogs(action="query", site="forever", query=...)` for `DamageTaken` (`viewBy: Ability`) + `Dispels` on `[<last_id>]` (stay under 20k chars).
3. **Output template (strictly <=10 lines on Discord):**
   - **Pull:** `<Boss>` Pull `#<id>` — `<HP%>%` left in `<dur>s`
   - **Wipe Trigger:** 1-sentence root cause
   - **First 3 Deaths:** `<Player> @<t>s` — fatal ability (`<heal_total>` healed)
   - **Rulebook Violations:** only verified `strictly_avoidable` / `spread_positioning` / tank-swap hits (say *none* if clean)
   - **1 Fix for Next Pull:** single concrete adjustment

## Fallback (unarchived live logs only — `warcraftlogs` tool)

When a report is not yet archived in `raids.sqlite` (and the user is not an exec user), use `warcraftlogs` (`site="forever"`):
1. `action="report"` -> fight IDs & best pull.
2. `action="table"` (`DamageDone`, `Healing`, `DamageTaken`) on `fight_ids=[best_id]`.
3. `action="query"` for `playerDetails(fightIDs:[..], includeCombatantInfo:true)` and `table(dataType:DamageTaken, fightIDs:[..], viewBy:Ability)`.
4. Stay within the 20,000-character tool cap.
