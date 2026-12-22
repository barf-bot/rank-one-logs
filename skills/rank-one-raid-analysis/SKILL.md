---
name: rank-one-raid-analysis
description: "Analyze Rank One WoW: Forever Warcraft Logs raids: wipe causes, death autopsies, healing & tank survivability, underperformers, gear/enchants vs Pre-BiS, consumables, avoidable damage, cooldowns, and raid MVPs."
version: 1.4.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, raid-analysis, rank-one, prebis, consumes]
    related_skills: [warcraftlogs-api]
---

# Rank One Raid Analysis

Use this skill whenever someone asks to analyze a **Rank One** raid log, ask why people died, audit healers / healing / tank survivability, check who is underperforming, audit gear/enchants vs Pre-BiS, check consumables, inspect avoidable damage, check raid buffs/cooldowns, compare two raids, or review a specific player's performance from a `forever.warcraftlogs.com` link or archived report.

The repo is the existing rank-one-logs checkout (pure Python stdlib; reads WCL credentials from `/opt/data/.env` in-process without printing them). In barf-bot it is `/opt/data/repos/rank-one-logs`; in barf-coder it is `/opt/data/projects/rank-one-logs`. Set `REPO` to that directory and use it for every path below; file-tool callers must substitute the resolved absolute path.

Boss-specific mechanics do **not** live in this skill — they live per encounter in `$REPO/reference/encounters/<encounter_id>-<slug>.json` and are printed automatically by `analyze.py`. Never hardcode individual bosses into this skill.

## Step 1: Check whether you can run the repo scripts

`terminal` and `read_file` are gated by `exec-gate` to exec users (`DISCORD_EXEC_ALLOWED_USERS`).

- **If `terminal` works (exec user or cron):** Use the repo pipeline below — it is far deeper, faster, and more accurate than raw GraphQL tool calls.
- **If `terminal` returns `BLOCKED: exec-gate` (non-exec friend asking in chat):**
  Do NOT stop with an error. Fall back to the `warcraftlogs` plugin tool (`site="forever"`), which is open to everyone, using the **Fallback (non-exec users)** section below, and note in 1 line that an exec user can archive the full report into `rank-one-logs` for full gear/Pre-BiS and pull-by-pull consume history.

## Step 2: Archive & analyze (exec-user pipeline)

0. **Resolve the report when the user names only a day** ("Sunday's raid") and gives no WCL link: list `$REPO/data/*/manifest.json` and match `label` / `start` to the named date, then read the matching manifest. Do not ask which report — labels are written at archive time. If several match, prefer the newest `fetched_at` and say which one you used.
1. **Archive a new report** (skip if `$REPO/data/<code>/manifest.json` already exists with `"schema_version": 3`):
   ```bash
   python3 $REPO/scripts/fetch_report.py "<WCL_URL_OR_CODE>" --label "<Zone> - <Date>"
   ```
2. **Ensure WoW: Forever benchmarks exist** for the encounter(s) in `manifest.json` (`reference/benchmarks/<encounter_id>.json`):
   If missing (or when refreshing Forever Pre-BiS / top-raider gear caches):
   ```bash
   python3 $REPO/scripts/fetch_benchmarks.py --report <code> --with-gear
   ```
3. **Run the exact view the user asked for** (offline, instant, zero API calls):
   - Full Discord-ready raid review + save Markdown report:
     ```bash
     python3 $REPO/scripts/analyze.py <code> --discord --write
     ```
   - Specific topic (`wipes`, `performance`, `gear`, `consumes`, `mechanics`, `deaths`, `healing`, `utility`, `summary`):
     ```bash
     python3 $REPO/scripts/analyze.py <code> --section <section>
     ```
   - Single-player deep dive (performance, healing/tank survivability, cooldowns, consumes, death autopsies, slot-by-slot gear & enchants):
     ```bash
     python3 $REPO/scripts/analyze.py <code> --player "<name>"
     ```
   - Compare two archived raids week-over-week:
     ```bash
     python3 $REPO/scripts/compare.py <old_code> <new_code>
     ```

   4. **Deliver the generated archive and report to the repository.** When saving is part of the task, follow `references/report-archiving.md`: stage only the generated `data/<code>/` and Markdown report paths, commit and push them, and verify the remote ref. Local untracked files are not a GitHub save; if push authentication is unavailable, report the local paths and blocker explicitly.

   When one question spans several topics ("why did the tanks die and what were the healers doing?"), batch the relevant independent `--section` calls into a single parallel tool call, then synthesize across them — never answer a multi-topic question from one section.

## General interpretation rules (all bosses)

1. **Follow the encounter config's notes:** Always respect the `Encounter-specific interpretation notes` emitted by `analyze.py --section mechanics` (loaded from `reference/encounters/<encounter_id>-*.json`). If a boss has no config yet, inspect `data/<code>/tables/damagetaken.json` and `tables/debuffs.json` (or search WoW: Forever guides) before judging mechanics.
**Multi-boss report pitfall:** `fetch_report.py` archives every boss pull, while `analyze.py` uses the first encounter's config/benchmark for the whole bundle. When `manifest.json` lists multiple encounters, never present combined DPS/HPS, death, or mechanic numbers as a single-boss review. Query tables with the relevant `fightIDs`, use the matching encounter benchmark/config, and label each encounter separately; check add phases with per-fight damage tables before calling them wipe causes. For personal parse reviews, also query `DamageDone` with `viewBy: Source` for the player and `viewBy: Target` for the whole fight; compare boss versus NPC damage across all sources before attributing a low parse to threat or rotation, because an immunity or add phase can make a raid-wide targeting pattern look personal.

**AoE debuff-trigger pitfall:** When counting who caused repeated AoE debuffs, group raw `applydebuff` events by fight and source, sort each group by timestamp, and split it when consecutive events exceed the chosen burst window (start with 100 ms). Counting every target's apply event measures players hit, not traps triggered; keep simultaneous events from different sources separate. See `references/aoe-debuff-triggers.md` for the reusable grouping and validation recipe.

**Equivalent-debuff pitfall:** When multiple auras provide the same boss debuff slot (for example Demoralizing Shout and Demoralizing Roar), do not report one aura's uptime as total raid coverage or add their percentages. Merge all aura bands into a union because shared intervals would otherwise be counted twice, keep friendly raid buffs such as Battle Shout distinct from enemy debuffs, and show the naive sum, subtracted overlap, and resulting union when explaining combined coverage.

**Phase-scoped uptime pitfall:** When a boss has intermissions or other unreachable phases, apply the same interval filter to both the covered time and the total fight time. Merge the aura bands first, then clip them to the included phases and remove the excluded intermissions from both the covered-time numerator and fight-time denominator; dividing full-pull uptime by full fight time answers a different question.

2. **Wipe triggers vs post-wipe deaths & healing gaps:** Always cite **first-3-deaths per pull**, never raw total deaths. Use `--section deaths` and `--section healing` to separate **avoidable-triggered deaths** from **healing gaps (died >=3s with 0 or <25% healed)**, **one-shots**, **under-healed tanks**, and **un-crit-capped tanks taking melee crits**.
3. **Respect roles & hybrid flexes:** Never blame tanks/off-tanks for tank mechanics (frontal cones, melee, tank slams); only flag tank-swap over-stacks or *non-tanks* taking frontal hits. Note when a hybrid DPS switched to healing/dispelling on the best pull, and balance healer HPS against their dispel workload and triage saves.
4. **Separate gear gaps from execution gaps:** Call out low item level or missing enchants separately from low active uptime or standing in avoidable damage.
5. **Consumables accuracy:** Never judge consumes from `CombatantInfo` alone (it drops several WoW: Forever elixirs and raid buffs). `analyze.py` merges `player_buffs`, `CombatantInfo`, and `consumable_casts` and excludes `Well Fed XP Boost`. Distinguish **missing all raid** vs **dropped on late pulls** vs **zero combat potions/runes/healthstones**.
6. **Tone for guild Discord:** Constructive, factual, prioritized ("what gets us the kill next raid"), with exact numbers and player names when asked. Keep Discord replies concise and scannable.
7. **Best-pull numbers are one sample:** When `Best DPS/HPS` is far below the average, check the best pull's death timestamps and the spec actually worn (`tables/best_pull/player_details.json` `icon`) before calling it a rotation problem — an early death or a tank in DPS gear is not an underperformer.
8. **Match mitigation advice to the damage school:** Before recommending a counter to a killing blow, look up the exact GUID's school in `data/<code>/abilities.json` or directly in the death-window data (`tables/damagetaken.json` / `tables/deaths.json`); see `references/ability-damage-types.md` for codes and the lookup recipe. Physical deaths are answered by armor, Demoralizing Shout and armor-shred curses; Nature/Fire/etc. by school resists and cooldowns. Check the relevant raid-debuff uptime from `--section summary` against its benchmark before blaming healers — a missing physical debuff inflates every physical hit on the tanks.
9. **Verify Forever consumable taxonomy by ID:** Do not classify custom items by name alone. Diamond Flask is a trinket, Greater Stoneshield is a potion, Frigid Power is a class ability, and Mistletoe is alcohol; add observed custom elixirs, foods, and potions to `reference/consumes.json`, then regenerate the report so the audit includes them.

## Adding new bosses, consumes, or Pre-BiS lists

- **New boss:** Add `$REPO/reference/encounters/<encounter_id>-<slug>.json` (see `reference/encounters/README.md`) — do not add boss rules to this skill.
- **New custom Forever consumable:** Add its spell ID and name to `$REPO/reference/consumes.json`.
- **Officer-curated Pre-BiS list:** Add `$REPO/reference/prebis/<Class>-<Spec>.json` (takes priority over `_observed_cache/`).

## Fallback (non-exec users — `warcraftlogs` plugin tool only)

When `terminal` is blocked by `exec-gate`, use `warcraftlogs` (`site="forever"`):
1. `action="report"` to get boss fight IDs and identify the best pull (lowest `fightPercentage` or kill).
2. `action="table"` with `data_type="DamageDone"`, `data_type="Healing"`, `data_type="DamageTaken"` on the best pull (`fight_ids=[best_id]`).
3. `action="query"` for gear/enchants (`reportData { report(code: $c) { playerDetails(fightIDs:[..], includeCombatantInfo:true) } }`) and avoidable abilities (`table(dataType:DamageTaken, fightIDs:[..], viewBy:Ability)`).
4. Respect the 20,000-character tool cap: query one pull or a few fields at a time.
