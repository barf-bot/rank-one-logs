---
name: rank-one-encounter-authoring
description: "Create and enrich Schema v2 boss rulebooks (reference/encounters/<encounter_id>-<slug>.json) and empirical Top-Clean baselines for WoW: Forever raids (Hyjal Summit, Barrow Deeps, Onyxia's Lair, and future tiers). Covers WCL encounter ID discovery, baseline sampling, exact spell ID/school verification, guide reconciliation, spread/tank-swap/dispel/add configuration, self-damage & mind-control filtering, DB compilation, and delivery."
version: 1.0.0
author: NoTaubsi
license: MIT
metadata:
  hermes:
    tags: [warcraftlogs, wow, forever, encounters, rulebooks, baselines, rank-one]
    related_skills: [rank-one-raid-analysis, warcraftlogs-api]
---

# Rank One Encounter Rulebook Authoring (Schema v2)

Use this skill whenever:
- A new **WoW: Forever** raid tier or boss releases (e.g., remaining Hyjal Summit bosses, Barrow Deeps secret boss *Umbrinoth*, Onyxia's Lair, Tier 2+ raids).
- Rank One pulls a boss that is missing from `raid_logs action="rules"` or shows `has_curated=0`.
- A raid report surfaces `UNCLASSIFIED` high-damage abilities, false-positive avoidable flags, or Mind Control / self-damage spell clutter.
- You are auditing existing curated boss rulebooks against empirical Top-Clean baselines.

Set `REPO` to the existing checkout: `/opt/data/repos/rank-one-logs` in `barf-bot` (`/opt/data/projects/rank-one-logs` in `barf-coder`). All scripts are pure Python 3.10+ stdlib and read WCL credentials from `/opt/data/.env` in-process without printing secrets.

> **Hard rule:** **NEVER invent, guess, or copy a spell ID from Classic/Retail memory.** WoW: Forever uses custom spell IDs (`125xxxx`–`133xxxx`). Every `ids[]` entry, damage school, and baseline metric must be verified directly from WCL (`reference/encounters/baselines/<eid>.json`, archived `data/<code>/`, or live `warcraftlogs` `site="forever"` queries).

---

## Step 1 — Audit Current Coverage

Check which encounters are missing baselines, missing curated rulebooks, or still have `source='baseline'`-only mechanics:

```bash
# Quick check via raid_logs tool:
# raid_logs(action="rules")

# Detailed SQLite coverage audit:
python3 - <<'PY'
import sqlite3, os
db = os.path.join(os.environ.get("REPO", "/opt/data/repos/rank-one-logs"), "data/raids.sqlite")
conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
conn.row_factory = sqlite3.Row
for r in conn.execute("SELECT encounter_id, name, zone, has_curated, has_baseline, tank_swap_ability FROM encounter_rules ORDER BY zone, encounter_id"):
    bl_only = conn.execute("SELECT COUNT(*) FROM mechanic_rules WHERE encounter_id=? AND source='baseline'", (r["encounter_id"],)).fetchone()[0]
    if not r["has_curated"] or not r["has_baseline"] or bl_only:
        print(f"{r['zone']:15s} {r['encounter_id']} {r['name']:28s} curated={r['has_curated']} base={r['has_baseline']} bl_only={bl_only} swap={r['tank_swap_ability'] or '-'}")
PY
```

---

## Step 2 — Discover WCL Encounter IDs (Works Even Before Rank One Pulls the Boss)

Use the `warcraftlogs` plugin tool (`site="forever"`, `action="query"`) to list every zone and encounter ID:

```graphql
query {
  worldData {
    zones {
      id
      name
      encounters {
        id
        name
      }
    }
  }
}
```

Record the exact integer `encounter_id`, exact boss `name`, and `zone` name (e.g., `"Hyjal Summit"`, `"Barrow Deeps"`, `"Onyxia's Lair"`). Cross-check against existing files in `$REPO/reference/encounters/` so you do not duplicate an encounter.

---

## Step 3 — Capture Empirical Top-Clean Baselines

Run `discover_encounter.py` to pull top 0-death execution-ranked kills from `forever.warcraftlogs.com` and generate `$REPO/reference/encounters/baselines/<eid>.json`:

```bash
# By explicit encounter IDs (works even before Rank One archives a report):
python3 $REPO/scripts/discover_encounter.py --encounter <eid1,eid2,...> --samples 6 --write-stub

# Or for all bosses inside an archived Rank One report:
python3 $REPO/scripts/discover_encounter.py --report <code> --samples 6 --write-stub
```

- `--write-stub` writes a starter `$REPO/reference/encounters/<eid>-<slug>.json` ONLY if it does not already exist (safe to re-run when refreshing baselines).
- Confirm each baseline JSON has: `sample_count` (ideally 4–6), `median_kill_duration_s`, `abilities` (with `ids`, `school`, `classification`, `tank_share_pct`, `non_tank_dmg_per_min`, `non_tank_dmg_per_pull`, `non_tank_players_hit_pct`), `priority_adds`, `dispelled_abilities`, `interrupted_abilities`, and `sample_reports`.
- **Note:** If a brand-new raid boss has 0–2 public kills on WCL yet, note the low `sample_count` in `analysis_notes` and re-run `discover_encounter.py` once more clean kills exist.

---

## Step 4 — Verify Exact Spell IDs, Schools, Debuffs, Dispels, Interrupts & Adds

Inspect **both** the baseline JSON and real log telemetry before writing any rule:

### 4a. If Rank One already archived the boss (`$REPO/data/<code>/encounters/<eid>/`):
```bash
python3 - <<'PY'
import glob, json, os, sys, collections
REPO = os.environ.get("REPO", "/opt/data/repos/rank-one-logs")
EID = int(sys.argv[1])
sys.path.insert(0, os.path.join(REPO, "scripts"))
from analyzers import common

# Build global ID -> (name, type) map from archived abilities.json
ab_map = {}
for p in glob.glob(os.path.join(REPO, "data/*/abilities.json")):
    raw = json.load(open(p))
    for k, v in raw.items():
        if str(k).isdigit():
            ab_map[int(k)] = (v.get("name"), v.get("type")) if isinstance(v, dict) else (v, None)

for mpath in sorted(glob.glob(os.path.join(REPO, "data/*/manifest.json"))):
    code = os.path.basename(os.path.dirname(mpath))
    m = json.load(open(mpath))
    if not any(e["id"] == EID for e in m.get("encounters", [])):
        continue
    b = common.load_encounter_bundle(code, EID)
    print(f"\n=== Report {code} ({m.get('label')}) ===")
    dt, db, tgts = collections.Counter(), collections.Counter(), collections.Counter()
    dt_id = {}
    for pe in b["tables"].get("damagetaken") or []:
        for a in pe.get("abilities") or []:
            nm = a.get("name") or "?"
            if nm != "Melee":
                dt[nm] += int(a.get("total") or 0)
                if a.get("guid"):
                    dt_id[nm] = a["guid"]
    for t in b["tables"].get("damagedone_targets") or []:
        tgts[t.get("name") or "?"] += int(t.get("total") or 0)
    for ev in b["events"].get("debuffs") or []:
        if ev.get("type") in ("applydebuff", "applydebuffstack"):
            aid = ev.get("abilityGameID")
            db[(ab_map.get(aid, (str(aid), None))[0], aid)] += 1
    print("  DT abilities:", [(k, dt_id.get(k), v) for k, v in dt.most_common(15)])
    print("  Targets:", tgts.most_common(10))
    print("  Debuffs:", db.most_common(15))
    print("  Dispels:", [(a.get("name"), a.get("total")) for d in (b["tables"].get("dispels") or []) for a in (d.get("abilities") or [])])
    print("  Interrupts:", [(a.get("name"), a.get("total")) for i in (b["tables"].get("interrupts") or []) for a in (i.get("abilities") or [])])
PY <ENCOUNTER_ID>
```

### 4b. If Rank One has NOT pulled/archived the boss yet:
Use the `sample_reports` array inside `$REPO/reference/encounters/baselines/<eid>.json` and query WCL directly via `warcraftlogs` (`site="forever"`, `action="query"`):

```graphql
query($c: String!, $f: [Int]) {
  reportData {
    report(code: $c) {
      masterData { abilities { gameID name type } }
      debuffs: events(fightIDs: $f, dataType: Debuffs, limit: 200) { data }
      casts: table(fightIDs: $f, dataType: Casts, hostilityType: Enemies)
      targets: table(fightIDs: $f, dataType: DamageDone, hostilityType: Friendlies, viewBy: Target)
      dispels: table(fightIDs: $f, dataType: Dispels, hostilityType: Friendlies)
      interrupts: table(fightIDs: $f, dataType: Interrupts, hostilityType: Friendlies)
    }
  }
}
```

### WoW Damage-School Bitmask Mapping (for `school` field)
| WCL `type` | `school` string |
|---:|---|
| `1` | `"Physical"` |
| `2` | `"Holy"` |
| `4` | `"Fire"` |
| `8` | `"Nature"` |
| `16` | `"Frost"` |
| `32` | `"Shadow"` |
| `64` | `"Arcane"` |
| Combined bitmask (e.g., `72` = 64+8) | Use primary/hybrid name or dominant spell school |

---

## Step 5 — Cross-Reference WoW: Forever Boss Guides

Search community/official WoW: Forever guides (web search) for the boss's **tactical intent**:
- Player-to-player spread requirements (exact yardage for chains, splash, dispels) vs ground puddles to step out of.
- Tank-swap triggers, armor-shred debuffs, and max safe stacks.
- Dispel timing windows (e.g., "run out first, then dispel" — prevents instant killer dispels).
- Priority add spawn triggers and kill order (e.g., totems, co-boss even-HP checks, webbed raiders).
- Phase thresholds, stack-reset mechanics, soft/hard enrages, and mind-control / charm abilities.

**Reconciliation rule:** When a guide disagrees with empirical WCL telemetry, **empirical WCL data wins** on spell IDs, damage schools, tank share, and unavoidable hit rates; guides inform positioning intent, add order, and `how_to_fix` coaching advice.

---

## Step 6 — Author the Schema v2 Rulebook

Write `$REPO/reference/encounters/<encounter_id>-<slug>.json` (lowercase ASCII hyphenated slug; apostrophes stripped, e.g., `Del'lynar Songwood` → `3487-dellynar-songwood.json`).

### Complete Schema v2 Reference
```json
{
  "schema_version": 2,
  "encounter_id": 3490,
  "name": "Sonya Darkhallow",
  "zone": "Barrow Deeps",
  "raid_size": 10,
  "target_kill_duration_s": 235,
  "ignore_ranked_player_spells": false,
  "ignore_abilities": [],
  "summary": "1-3 crisp sentences describing boss theme, key wipe mechanics, swaps, spreads, and add priorities.",
  "mechanics": [
    {
      "name": "Fan of Knives",
      "ids": [1292396],
      "classification": "spread_positioning",
      "applies_to": "non_tanks",
      "spread_yards": 13,
      "boss_distance_check": true,
      "armor_shred_check": false,
      "school": "Physical",
      "how_to_fix": "Ranged and healers spread >=13 yd apart so knife sweeps don't cleave multiple players."
    }
  ],
  "priority_adds": [
    {
      "name": "Avatar of Vengeance",
      "avg_dmg_share_pct": 22.9,
      "notes": "Spawns ~20% HP; hard DPS swap immediately."
    }
  ],
  "tank_swap_debuff": {
    "name": "Shadow Strike",
    "id": 1292387,
    "max_safe_stacks": 1,
    "armor_shred_check": true,
    "explanation": "Strips ~90-95% of tank armor for 14s. Any boss melee hits while shredded indicate a missed/late tank swap."
  },
  "dispel_mechanic": {
    "name": "Mycosis",
    "id": 1258971,
    "too_fast_s": 2.0,
    "too_slow_s": 8.0,
    "explanation": "Run to outer edge before cleansing; instant dispels splash the raid."
  },
  "stacking_penalty_debuff": {
    "name": "Spore-Scarred",
    "id": 1258753,
    "explanation": "Stacking penalty from taking avoidable spore mechanics."
  },
  "analysis_notes": [
    "Key caveats, RP endings, intentional stack mechanics, or baseline notes."
  ]
}
```

### Classification Decision Matrix
| Classification | When to use | Triggered in reports when |
|---|---|---|
| `tank_only` | `tank_share_pct >= 88%` and negligible non-tank damage in clean kills, OR explicit tank frontal/strike. Set `applies_to: "non_tanks"`. | Non-tanks take `>= 1,000` dmg (`TANK ONLY (NT HIT)`). Never blames tanks! |
| `strictly_avoidable` | Near-zero damage & `<25%` hit rate in top clean kills (ground puddles, avoidable waves, unforced hits). | Relevant dmg `>= 1,000` (`AVOIDABLE`). |
| `spread_positioning` | Verified player-to-player splash/chain/cleave/dispel-burst mechanic where spacing prevents extra raid damage. **Requires `spread_yards`.** | Non-tank dmg `>= 2,000` or ratio `>= 1.4x` (`SPREAD / POS`). |
| `spread_or_mitigatable` | Moderate damage in clean kills (`25–70%` hit rate) or burst that positioning/defensives/interrupts reduce. | Ratio `>= 1.75x` (`ELEVATED`), new damage, or clump detected. |
| `unavoidable_raid` | Hits `>= 70%` of non-tanks consistently even in top 0-death kills (raid-wide AoE/auras). | Ratio `>= 1.65x` (`ELEVATED`). |

### Field Rules & When to Set Special Flags
- **`spread_yards`**: Set **ONLY** for player-to-player spread, chain, cleave, or run-out-before-dispel mechanics (e.g., Fan of Knives `13`, Mark of the Raven `8`, Multi-Shot `8`, Chain Lightning `5`, Snowlder Toss `5`, Lunar/Umbral Mark `8`). **Do NOT** set `spread_yards` on pure ground-puddle dodges or unavoidable raid-wide pulse AoE.
- **`spread_positioning` vs `spread_or_mitigatable` + `spread_yards`**: `spread_positioning` flags whenever total non-tank damage is `>= 2,000` regardless of baseline. For splash/chain mechanics that still deal significant normal damage in top clean kills (`nt_dpm >= 2,000`, e.g., *Ricochet*, *Storm Leap*, *Fireball*, *Heaven's Wrath*, *Fel Kindling*), use `"classification": "spread_or_mitigatable"` WITH `"spread_yards": <N>` — `positioning.py` still flags every `<N yd` clump and `mechanics.py` still flags `>= 1.75x` damage without false-alarming clean kills.
- **`dispel_mechanic.too_fast_s`**: Set `too_fast_s: 2.0` ONLY for run-out-before-dispel mechanics (e.g., *Mycosis*, *Arcane Bloom*, *Mark of Chaos*, *Entangling Roots*). For immediate-dispel mechanics (*Ruination*, *Tortured Mind*, *Malignancy*), explicitly set `"too_fast_s": 0.0` (omitting it defaults to `2.0` in `mechanics.py` and wrongly flags fast healers as instant dispellers).
- **`boss_distance_check: true`**: Only when positioning relative to the boss itself matters (e.g., Fan of Knives).
- **`armor_shred_check: true`**: Only on debuffs verified to slash tank armor (verify tank `armor` drop in `positioning.json` before enabling!).
- **`target_kill_duration_s`**: Round `median_kill_duration_s` from `baselines/<eid>.json` to the nearest integer.
- **Cover every non-ignored baseline ability** in `mechanics[]` so zero entries remain `source='baseline'`-only (without `how_to_fix`).

### Common Pitfalls Checklist
- **Mind Control / Charm fights** (e.g., Ravus & Darlissa): Charmed raiders cast player spells (`Starfire (Rank 6)`, `Aimed Shot (Rank 6)`, `Auto Shot`, `Seal of Command`, etc.) that show up in `DamageTaken` baselines. Set `"ignore_ranked_player_spells": true` and list unranked auto/proc names in `"ignore_abilities": [...]`.
- **Self-damage**: Warlock `Hellfire (Rank 3)`, `Dark Rune`, `Demonic Rune`, `Goblin Sapper Charge` are automatically filtered by `_is_self_dmg()` in `scripts/analyzers/mechanics.py` — do NOT add them to `mechanics[]`.
- **DoT `hitCount=0` quirk**: WCL reports DoTs with `hitCount=0` and damage in `tickCount`. Always check `debuffs` events and `damagetaken` totals, not just `hitCount`.
- **Intentional stacking buffs/DoTs** (e.g., *Power Overwhelming* on Well of Sorrow): Classify as `unavoidable_raid` if >70% of non-tanks intentionally take it in top clean kills, and document the stack-clear mechanic in `analysis_notes`.
- **RP kill endings** (e.g., Del'lynar Songwood): WCL can report `kill=true` with `fightPercentage > 0%`. Trust `kill=true` and note it in `analysis_notes`.
- **Multi-ID spells**: Include both cast/damage IDs and debuff IDs when WCL splits them (e.g., *Overflowing Mana* `[1297905, 1297904]`, *Freezing Trap* `[1294353, 1294444]`).
- **Pre-pull / unarchived boss note**: `raid_db.py` and `build_site.py` automatically render Boss Progression & Reference pages from `encounter_rules` even before Rank One pulls the boss, so pre-authoring an upcoming raid works cleanly!

---

## Step 7 — Compile, Validate & Smoke-Test

Run the full verification pipeline:

```bash
python3 $REPO/scripts/raid_db.py build
python3 $REPO/scripts/raid_db.py validate-editorial
python3 $REPO/scripts/build_site.py
python3 -m unittest discover -s $REPO/tests -v
```

Confirm:
1. All unit tests pass (0 failures/errors).
2. `raid_db.py validate-editorial` reports 0 errors.
3. `raid_logs action="rules", encounter="<boss>"` shows `has_curated=1`, `has_baseline=1`, exact spell IDs, and zero `source='baseline'`-only or Mind Control/Hellfire junk rows.
4. If the boss is already archived, run `raid_logs action="boss", encounter="<boss>"` (or `python3 $REPO/scripts/analyze.py <code>`) and sanity-check that avoidable flags, tank swaps, and spread clumps make tactical sense with no bogus `UNCLASSIFIED` spam.

---

## Delegation pitfall

When delegating multi-boss authoring, require each child to finish with actual file writes and a concise summary. A child can return a tool-call-only summary without writing any JSON; verify `git status --short` and baseline coverage before running the verification pipeline, and continue the child with an explicit “stop researching and write the files now” instruction when needed.

## Step 8 — Commit & Deliver

Follow `rank-one-raid-analysis/references/report-archiving.md`:
1. Inspect `git -C $REPO status --short`.
2. Stage **only** `reference/encounters/` (plus any intentional analyzer/test edits; never `data/raids.sqlite`, `_site/`, or unrelated files).
3. Commit with a clear message (e.g., `Add curated Schema v2 rulebooks for <zone> bosses`) and push to `origin/main`.
4. Verify with `git -C $REPO ls-remote origin refs/heads/main`. GitHub Actions automatically rebuilds `raids.sqlite`, validates editorial JSON, and publishes the updated Boss Compendium & rule pages to GitHub Pages.
