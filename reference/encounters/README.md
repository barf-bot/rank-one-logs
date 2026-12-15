# Encounter Mechanics Configs

Each file `<encounter_id>-<slug>.json` describes boss-specific mechanics for
`scripts/analyzers/mechanics.py` so the analyzer distinguishes:

- **Avoidable damage** (`applies_to`: `"all"` or `"non_tanks"`)
- **Tank-swap debuffs** (`max_safe_stacks`)
- **Dispel mechanics** (including whether instant dispels are dangerous, like Ancient of Decay's Mycosis)
- **Stacking penalty debuffs** (like Spore-Scarred)

When analyzing a boss without a config file here, `mechanics.py` falls back to
generic avoidable-damage heuristics (flagging top non-melee damage taken abilities
on non-tanks) and prints the encounter ID so a config can be added.

## Adding a new boss

1. Check `data/<code>/manifest.json` for `encounterID` and `data/<code>/tables/damagetaken.json` + `tables/debuffs.json` for exact spell IDs.
2. Copy `3344-ancient-of-decay.json` to `<encounter_id>-<boss-slug>.json` and update the spell IDs and thresholds.
3. Re-run `python3 scripts/analyze.py <code>`.
