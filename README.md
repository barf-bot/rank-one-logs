# rank-one-logs

Raid log archive, WoW: Forever game knowledge, and automated performance/gear/consumables/mechanics analysis for the **Rank One** guild (`forever.warcraftlogs.com`).

Built to be driven both by humans and by **barf-bot** (Hermes Agent on Discord) using pure Python 3 stdlib (zero external runtime dependencies).

## What it answers

1. **Why are we wiping / what will kill the boss?** — Pull progression curve, **first-3-deaths wipe-trigger isolation** (separating true wipe causes from post-wipe deaths), kill pace vs WoW: Forever median kill time.
2. **Who is underperforming?** — Best-pull & overall DPS/HPS, active uptime %, boss vs add target share, comparison against raid peers AND live **WoW: Forever WCL Top-50 benchmarks** per spec, plus **raid debuff uptime** on the boss (Sunder Armor, Faerie Fire, Demoralizing Shout, Curses, Judgements, Hunter's Mark).
3. **Gear vs Pre-BiS & Enchants** — Item level, missing **standard** (cheap/mandatory) enchants vs **rep** enchants (Head/Shoulder/Legs), green/low-ilvl outliers, weapon oils/stones, and slot-by-slot comparison against curated `reference/prebis/<Spec>.json` OR live observed top-raider gear from WoW: Forever WCL kills (`reference/prebis/_observed_cache/`).
4. **Consumables** — Combines per-player WCL `Buffs` tables (catches all custom WoW: Forever elixirs like *Greater Cleric's Elixir*, *Greater Mageblood Elixir*, *Elixir of the Phalanx*, *Natural Flasks* that `CombatantInfo` omits), `CombatantInfo` pull-by-pull weapon oils/stones, and **in-combat casts** (Mana Potions, Dark/Demonic Runes, Healing Potions, Healthstones, Frenzy/Mighty Rage Potions, Protection Potions, Sappers). Checks **both** all-raid uptime AND the best pull.
5. **Avoidable Damage & Boss Mechanics** — Data-driven encounter configs (`reference/encounters/<id>-<slug>.json`) tracking avoidable abilities (`Spore Explosion`, non-tank `Rotting Breath`), tank swap stacks, dispel timing windows (`Mycosis`: separating dangerous `<2s` instant dispels inside the raid from `>8s` late dispels), and stacking penalty debuffs (`Spore-Scarred`).

## Quickstart

Inside the `barf-bot` container (where `/opt/data/.env` holds `WCL_CLIENT_ID` / `WCL_CLIENT_SECRET`), or anywhere with those two env vars exported:

```bash
# 1. Archive a Warcraft Logs report (URL or 16-char code)
python3 scripts/fetch_report.py "https://forever.warcraftlogs.com/reports/KLkwACdrxhWfGYZ1" \
  --label "Hyjal Summit - Sunday 2026-12-13"

# 2. (Once per new boss, or to refresh) Pull WoW: Forever spec DPS/HPS benchmarks + top-player gear
python3 scripts/fetch_benchmarks.py --report KLkwACdrxhWfGYZ1 --with-gear

# 3. Run full offline analysis (no API calls, no credentials needed)
python3 scripts/analyze.py KLkwACdrxhWfGYZ1 --write          # full Markdown report + save to reports/
python3 scripts/analyze.py KLkwACdrxhWfGYZ1 --discord        # compact Discord summary
python3 scripts/analyze.py KLkwACdrxhWfGYZ1 --section gear   # single section: wipes|performance|gear|consumes|mechanics
python3 scripts/analyze.py KLkwACdrxhWfGYZ1 --player "Evo"   # slot-by-slot single-player audit
```

## Repo layout

```
reference/
  consumes.json                 # WoW: Forever + Classic flasks, elixirs, food, combat pots/runes, role checklists
  enchants.json                 # Slot metadata (standard vs rep enchants) + min expected ilvl
  raid_debuffs.json             # Expected boss raid debuffs and target uptimes
  encounters/
    3344-ancient-of-decay.json  # Encounter rules (add new bosses here as you progress Hyjal)
  benchmarks/
    3344.json                   # Live Forever WCL Top-1/10/50/100 DPS/HPS + kill durations
  prebis/
    <Class>-<Spec>.json         # Optional officer-curated Pre-BiS / BiS lists (highest priority)
    _observed_cache/            # Auto-generated top Forever raider gear per spec (--with-gear)
scripts/
  wcl.py                        # Pure stdlib WCL v2 GraphQL client (forever -> vanilla.warcraftlogs.com)
  fetch_report.py               # Deep report archiver -> data/<code>/
  fetch_benchmarks.py           # Live Forever encounter DPS/HPS & gear benchmark harvester
  analyze.py                    # Offline analysis CLI (full / --discord / --player / --section / --json / --write)
  analyzers/                    # wipes.py, performance.py, gear.py, consumes.py, mechanics.py, common.py
data/<code>/                    # Archived uncompacted JSON per report
reports/                        # Generated dated Markdown raid reports
skills/rank-one-raid-analysis/  # Hermes Agent skill for barf-bot
tests/                          # Plain stdlib pytest suite
```

## Tests

```bash
python3 -m pytest -c tests/pytest.ini tests
```
