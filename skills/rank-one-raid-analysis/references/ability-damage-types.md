# WCL ability damage types (WoW: Forever reports)

## Look up a spell's school

Archived reports store the ability map in `data/<code>/abilities.json` — a JSON array of `{"gameID", "name", "type"}` objects, where `type` is the damage-school code as a string:

```python
import json
abilities = json.load(open("data/<code>/abilities.json"))
for a in abilities:
    if a["name"] == "<Ability Name>":
        print(a["gameID"], a["type"])
```

School codes:

| Code | School |
|---:|---|
| 1 | Physical |
| 2 | Arcane |
| 4 | Fire |
| 8 | Nature |
| 16 | Frost |
| 32 | Shadow |
| 64 | Holy |

## Cross-check against known abilities in the same log

Do not rely on the code table alone — confirm it with anchors you already know from the same report. In a Hyjal report, `Melee` is type 1 (Physical) while `Rotting Breath` and `Spore Explosion` are type 8 (Nature), matching the encounter notes. One grep across `abilities.json` catches a mislabeled or custom Forever spell.

`tables/damagetaken.json` repeats `guid`, `name` and `type` on every ability entry, so the school is available directly in death-window data without opening `abilities.json`.

## Pitfall: one spell name, several GUIDs, different schools

A spell can have separate ability IDs for its components. Mycosis appears twice: the direct application is type 1 (Physical), the periodic ticks are type 8 (Nature). Look up the **exact GUID in the death window** from `tables/damagetaken.json` / `tables/deaths.json`, not just the name, before answering "is X physical or nature?" or recommending a counter.
