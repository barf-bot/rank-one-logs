# Rank One Logs + `barf-bot` Roadmap

Phased implementation plan connecting the existing SQLite index (`data/raids.sqlite`, Schema v2), imported WoWSims Forever data (all 26 specs), positioning telemetry, static GitHub Pages site, and `barf-bot` (in `../frzi-strix`). Keeps `scripts/build_site.py` strictly SQLite-only and keeps `barf-bot` safely read-only for non-exec Discord members.

---

## Phase 1 — Roster Identity, WoWSims Gear Diff & Week-over-Week Deltas

*Pure `rank-one-logs` work — highest immediate ROI, zero bot restarts needed.*

### 1A. Attendance, Roster & Alt Linking (`reference/roster.json`)
- **Goal:** Map Mains ↔ Alts ↔ Discord User IDs so attendance is accurate across 10m/20m raids and raiders can ask `barf-bot` *"how did I do?"* without typing character names.
- **Files:**
  - New `reference/roster.json` — optional curated mapping (unlisted characters still work seamlessly as standalone entries):
    ```json
    {
      "members": [
        {
          "main": "Nyuki",
          "alts": ["AltName"],
          "discord_id": "123456789012345678",
          "discord_name": "nyuki",
          "role": "Healer",
          "active": true
        }
      ]
    }
    ```
  - `scripts/raid_db.py` — add `roster_members` & `roster_aliases` tables (or `main_name` / `discord_id` lookup) compiled from `reference/roster.json`, plus a small CLI helper (`raid_db.py attendance`) and `raid_logs(action="attendance")` / Discord-ID auto-resolution in `../frzi-strix/hermes/plugins/rank-one-logs/db_query.py`.
  - `scripts/site_player_pages.py` — add an **Attendance & Role Coverage Matrix** section on `players/index.html` (raids attended by zone, streak, linked alt badges) and cross-links between main/alt player pages.

### 1B. Week-over-Week Delta Chips on Web Reports
- **Goal:** Instantly show whether the guild is getting cleaner vs. the previous archived run of the same zone.
- **Files:**
  - `scripts/build_site.py` & `site/style.css`:
    - Query the immediately preceding `reports` row with the same `zone` (`raid_date < current.raid_date`).
    - Render subtle delta pills on the Raid Report header & Boss Scorecard rows: wipe delta (`-4 wipes`), best HP% delta (`28% → 12%`), kill duration delta (`-18s`), avoidable damage delta (`-34%`), and missing enchants delta.
    - Gracefully hide chips on the first archived run of a zone.

### 1C. Automatic Gear vs. WoWSims BiS / Pre-BiS Diff (+ Roster Drop Needs)
- **Goal:** Join the **5,300 `player_gear` rows** with the **already-imported** `sim_presets`, `sim_items`, `sim_enchants`, and `sim_consumables` tables (all 26 specs).
- **Files:**
  - `scripts/raid_db.py` — add a derived view/table (e.g. `player_gear_diff`) computed during `build` from each player's latest gear snapshot joined against `sim_presets` (`bis` & `prebis`) by `(spec, slot)`:
    - Status per slot: `BiS`, `Pre-BiS`, `Upgrade Available` (with target item name, ilvl, and `sim_items.source` drop location), plus **Recommended Enchant** (`sim_enchants`) and **Missing Spec Consumables** (`sim_consumables`).
    - Handle dual slots cleanly (`Finger 1/2`, `Trinket 1/2`, 2H vs MH+OH).
  - `scripts/site_player_pages.py` — new collapsible **"Gear vs. WoWSims BiS / Pre-BiS"** section on every player profile with status badges, exact drop sources, and a copyable enchant/consume shopping list.
  - `scripts/site_boss_pages.py` — optional **"Guild Upgrade Drops"** pill/subtable matching `sim_items.source` against the boss name so raid leads & players see who still needs loot from that boss.
  - `../frzi-strix/hermes/plugins/rank-one-logs/db_query.py` — expose via `raid_logs(action="gear", player="...", mode="diff")` so raiders can ask `@barf-bot what should I upgrade or enchant?` directly in Discord.

---

## Phase 2 — Visual Positioning / Clump Mini-Maps (Static SVG)

*Pure `rank-one-logs`, zero JS charting dependencies, strictly SQLite-driven.*

- **Goal:** Render a crisp static SVG spatial map for the worst spread/clump violations (e.g., *Fan of Knives* `<13 yd`, *Spore Explosion* `<8 yd`) showing exact player & boss dots and the violation radius.
- **Files:**
  - `scripts/analyzers/positioning.py` — when building each clump event (already enforcing `<=2000 ms` freshness & same `mapID`), attach a compact `actors` snapshot (`[{name, class, role, x, y, is_hit, dmg, is_boss}]`) in yards relative to centroid/boss.
  - `scripts/raid_db.py` — add `actors_json TEXT` column to `clump_events` so `build_site.py` never reads raw JSON.
  - `scripts/build_site.py` & `scripts/site_boss_pages.py` — pure-stdlib SVG renderer (`render_clump_map_svg()`):
    - Class-colored player dots, skull/diamond boss marker, dashed red `target_spread_yd` ring around clumped actors, connecting lines with yard labels on offending pairs, and hover tooltips via the existing `initSvgTooltips()` in `site/app.js`.
    - Render top 1–3 worst clumps per progression boss (collapsed or inside the Positioning subsection so pages stay clean).

---

## Phase 3 — Self-Service Discord Coaching (`barf-bot` in `../frzi-strix`)

### 3A. Live Mid-Raid "Wipe Doctor" Workflow
- **Goal:** Between pulls on a live (unarchived) log, a raid lead or raider asks `@barf-bot why did we just wipe on Sonya?` and gets a 5-second diagnosis combining live WCL telemetry + curated boss rulebooks.
- **How it works (no `exec-gate` required — works for all Discord users):**
  - Uses existing read-only `warcraftlogs` plugin (`site="forever"`) to fetch the latest fight ID (`action="report"`), `Deaths` + `DamageTaken` + `Dispels`/`Interrupts` (`action="table"` / `action="query"`).
  - Cross-references `raid_logs(action="rules", encounter="<boss>")` so it immediately knows which spells are `strictly_avoidable`, `spread_positioning`, `tank_swap_debuff`, or `dispel_mechanic` — zero guessing.
  - Optional pinned **"active live log code"** helper (in bot memory or session) so users only paste the WCL link once at the start of raid night, then just ask *"check last pull"*.
- **Files:**
  - `skills/rank-one-raid-analysis/SKILL.md` (synced to `barf-bot` skills) — add a focused playbook defining the 3-call live wipe-triage template (max 10 lines on Discord: Wipe Trigger → First 3 Deaths w/ heals → Rulebook Violations → 1 Fix for Next Pull).

### 3B. Self-Service "Item Compare / Quick Sim" Plugin (`wowsims`)
- **Goal:** Let *any* Discord member ask `@barf-bot is [Item A] better than what I wore on Sonya?` without exposing `terminal` / `exec-gate`.
- **Security & Architecture (mirrors `rank-one-logs` plugin design):**
  - New Hermes plugin: `../frzi-strix/hermes/plugins/wowsims/` (`__init__.py`, `sim_runner.py`, `plugin.yaml`, `tests/`).
  - Enabled in `../frzi-strix/hermes/config-friends.yaml` (`plugins.enabled`), **not** in `exec-gate`'s `PROTECTED_TOOLS`.
  - **Strict sandboxing & safety:**
    - Invokes the container's cached `wowsimcli` binary via `subprocess.run([bin_path, ...], shell=False)` with **zero arbitrary flags or paths** from user input.
    - All inputs are validated against `data/raids.sqlite` (`sim_items`, `sim_enchants`, `sim_presets`, `player_gear`) — only known integer item/enchant IDs and valid spec slugs are serialized into a temporary `.siml`/JSON input.
    - Hard caps: fixed fast iteration count (e.g. `1000–2000` iterations), `timeout=25s`, concurrency lock (1 sim at a time so `MemoryMax=4G` stays safe), and clean temp-dir cleanup.
  - **Actions:**
    - `compare_item(player, slot, candidate_item [, candidate_enchant, encounter, fight_duration_s])` — hydrates the player's exact logged gear from `player_gear` (falling back to spec `sim_presets` for any missing metadata/rotation/talents), runs baseline vs. candidate, and returns a crisp DPS/HPS delta + stat diff table.
    - `stat_weights(player | spec)` — returns quick EP weights for a player's current gear.
- **Pitfalls to verify first:** Check exact `wowsimcli` CLI arguments, runtime per 1,000 iterations inside `barf-bot`, and which specs (especially healer/tank specs) `wowsimcli` supports cleanly vs. returning a clear *"stat-diff only (healer spec)"* fallback.

---

## Phase 4 — Auto-Ingest + Post-Raid Discord Briefing (With Safe "Raid Finished" Detection)

*Bridges `rank-one-logs` and `../frzi-strix`.*

- **Goal:** Automatically archive finished Rank One logs, rebuild & push GitHub Pages, and post a Post-Raid Briefing in Discord — **never firing prematurely on a live log posted mid-raid**.

### Raid-Finished Detection State Machine
A small watcher script (modeled on `../frzi-strix/hermes/scripts/discord-news-watcher.py`) maintains a local JSON state file (`reports[code] = {status, last_fight_count, last_fight_end_ms, unchanged_polls, archived_fight_count, discord_message_id}`) and polls WCL guild reports every **15 minutes** (e.g., `Rank One` on `forever.warcraftlogs.com`):

1. **Detecting "In Progress" (`status = "live"`):**
   - A new report appears, OR `fight_count` / `report.endTime` changed since the last poll, OR `now - last_fight_wall_end < 45 min`.
   - Action: **Do nothing yet** (optionally record the live report code so Wipe Doctor knows tonight's active log automatically).
2. **Detecting "Finished" (`status = "ready"` → archive & post):**
   Trigger **only** when one of these holds:
   - **Full Clear:** Every expected boss in the zone has `kill == true` AND `>= 10 min` have elapsed since the last fight ended; **OR**
   - **Quiescence (Normal raid end):** `now - last_fight_wall_end >= 45 min` **AND** `fight_count` and `report.endTime` have been unchanged for **2 consecutive polls** (at least 15 min apart) **AND** report has `>= 1` boss pull; **OR**
   - **Manual Override:** An exec user explicitly runs `fetch_report.py` or asks `barf-bot` to archive now.
3. **Late-Pull Re-Sync Safety Net (`status = "archived"`):**
   - For 12 hours after archiving, if a later poll sees `fight_count > archived_fight_count` (e.g., guild took a long break or killed Onyxia on the same log), it cleanly re-runs `fetch_report.py` (idempotent overwrite), rebuilds SQLite, pushes Pages, and posts a short *"Updated with +N late pulls"* reply instead of duplicating the full briefing.

### Post-Raid Briefing Output
Once finalized:
1. Run `fetch_report.py <code> --label "<Zone> - <Date>"` → `discover_encounter.py` (only if an unseen encounter ID appears) → `raid_db.py build` → `raid_db.py validate-editorial` → commit & push `data/<code>/`.
2. Post a compact Discord briefing (in a configured raid-recap channel, with a thread for follow-up Q&A):
   - Kills / Wipes + **Week-over-Week Delta**
   - **Top 3 Priorities** (`report_priorities`)
   - **Boss Scorecard** (compact table)
   - **MVPs & Cleanest Raiders** (`mvp_awards`)
   - Direct link to the live GitHub Pages report (`https://barf-bot.github.io/rank-one-logs/reports/<slug>.html`).

---

## Backlog (Explicitly Deferred for Later)

- **Pre-Raid "1 Hour Before Pull" Checklist:** Once Phase 1A (`reference/roster.json`), Phase 4 (auto-ingest), and officer `report_annotations` are in regular use, add a scheduled pre-raid reminder pulling last week's wipe fixes, repeat enchant/consume reminders, and pinned annotations.

---

## Suggested Order to Execute

1. **Start with Phase 1 (1A + 1B + 1C)** — fast, self-contained in `rank-one-logs`, immediately visible on the live website.
2. **Phase 2 (Positioning SVG Mini-Maps)** — high visual impact, still pure `rank-one-logs`.
3. **Phase 3 (Wipe Doctor + `wowsims` Discord Plugin)** — unlocks live raid-night & self-service player utility in `barf-bot`.
4. **Phase 4 (Auto-Ingest Watcher + Post-Raid Briefing)** — ties everything together hands-free.
