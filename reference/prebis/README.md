# Pre-BiS & Observed Forever Gear Reference

Because **WoW: Forever** adds custom dungeons, Barrow Deeps gear, Hyjal gear, and reworked
class specs (e.g. Subtlety Rogue, Prot Paladin, Guardian Druid, Enhancement Shaman),
vanilla 2005 Pre-BiS lists are often wrong or incomplete.

`scripts/analyzers/gear.py` uses a **two-layer comparison**:

1. **Curated Pre-BiS / BiS lists (highest priority):**
   Place a file at `reference/prebis/<Class>-<Spec>.json` (e.g. `Warrior-Fury.json`) with:
   ```json
   {
     "spec": "Warrior-Fury",
     "source": "ForeverDB / Guild Officer List (2026-12)",
     "slots": {
       "0": {
         "bis": [{"id": 12640, "name": "Lionheart Helm"}],
         "prebis": [{"id": 20521, "name": "Fury Visor"}]
       }
     }
   }
   ```
   Slot numbers match `reference/enchants.json` (`0`=Head, `1`=Neck, `2`=Shoulder, `4`=Chest,
   `5`=Waist, `6`=Legs, `7`=Feet, `8`=Wrist, `9`=Hands, `10/11`=Rings, `12/13`=Trinkets,
   `14`=Back, `15`=Main Hand, `16`=Off Hand, `17`=Ranged).

2. **Observed Forever Top-Raider Gear (`_observed_cache/<Class>-<Spec>.json`):**
   Generated automatically by:
   ```bash
   python3 scripts/fetch_benchmarks.py --report <code> --with-gear
   ```
   Inspects top-ranked WoW: Forever kills for every spec in your raid and records the
   most equipped items, item levels, and enchants per slot. Even without hand-written
   Pre-BiS lists, `gear.py` immediately compares each raider's gear and enchants against
   what top Forever raiders of the exact same spec are wearing!
