"""Unit tests for scripts/import_wowsims.py and consume auto-enrichment (stdlib only)."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import import_wowsims  # noqa: E402
from analyzers import common  # noqa: E402


def _make_fake_wowsims(root: Path) -> Path:
    db_dir = root / "assets" / "database"
    db_dir.mkdir(parents=True)
    db = {
        "zones": [{"id": 16597, "name": "Hyjal Summit"}],
        "npcs": [{"id": 250079, "name": "The Wild King", "zoneId": 16597}],
        "items": [
            {
                "id": 278488,
                "name": "Thaloruun, Crown of the Wild King",
                "type": 1,
                "quality": 4,
                "phase": 1,
                "sources": [{"drop": {"npcId": 250079, "zoneId": 16597}}],
                "scalingOptions": {"0": {"ilvl": 75, "stats": {"0": 28, "1": 20}}},
            },
            {
                "id": 279498,
                "name": "Locket of Forbidden Love",
                "type": 2,
                "quality": 4,
                "phase": 1,
                "scalingOptions": {"0": {"ilvl": 75, "stats": {"17": 10}}},
            },
            {
                "id": 12640,
                "name": "Lionheart Helm",
                "type": 1,
                "quality": 4,
                "phase": 1,
                "sources": [{"crafted": {}}],
                "scalingOptions": {"0": {"ilvl": 61, "stats": {"0": 18, "18": 2}}},
            },
            {
                "id": 9999,
                "name": "Starter Rag",
                "type": 5,
                "quality": 1,
                "phase": 1,
                "scalingOptions": {"0": {"ilvl": 5, "stats": {}}},
            },
        ],
        "enchants": [
            {
                "effectId": 856,
                "spellId": 13372,
                "name": "Enchant Bracer - Strength",
                "type": 6,
                "quality": 1,
                "phase": 1,
                "unitStats": {"stats": [5] + [0] * 39},
            },
            {
                "effectId": 856,
                "spellId": 13372,
                "name": "Enchant Necklace - Strength",
                "type": 2,
                "quality": 2,
                "phase": 1,
                "unitStats": {"stats": [5] + [0] * 39},
            },
            {
                "effectId": 2543,
                "spellId": 22841,
                "name": "Arcanum of Rapidity",
                "type": 1,
                "extraTypes": [9],
                "quality": 2,
                "phase": 1,
                "unitStats": {"stats": [0] * 19 + [1] + [0] * 20},
            },
        ],
        "consumables": [
            {
                "id": 274276,
                "type": 2,
                "name": "Flask of Natural Swiftness",
                "lvl": 55,
                "itemEffects": [{"buffId": 1293743}],
                "unitStats": {"stats": [0] * 19 + [15] + [0] * 20},
            },
            {
                "id": 250354,
                "type": 11,
                "name": "Elixir of Intellect",
                "lvl": 45,
                "itemEffects": [{"buffId": 1250989}],
                "unitStats": {"stats": [0, 0, 0, 25] + [0] * 36},
            },
            {
                "id": 1243969,
                "type": 3,
                "name": "Well Fed XP Boost",
                "lvl": 1,
                "itemEffects": [{"buffId": 1243969}],
                "unitStats": {"stats": []},
            },
        ],
    }
    (db_dir / "db.json").write_text(json.dumps(db), encoding="utf-8")

    # .gear.json preset (Warrior Fury BiS)
    w_dir = root / "ui" / "specs" / "warrior" / "dps" / "gear_sets"
    w_dir.mkdir(parents=True)
    (w_dir / "bis_fury.gear.json").write_text(
        json.dumps({
            "items": [
                {"id": 278488, "enchant": 2543},  # Head -> WCL slot 0
                {"id": 279498, "enchant": 856},   # Neck -> WCL slot 1 (must pick Necklace enchant!)
            ]
        }),
        encoding="utf-8",
    )
    # .gear.siml preset (Warrior Fury Pre-BiS)
    (w_dir / "prebis_fury.gear.siml").write_text(
        "siml 1\n# Comment line\nhead lionheart_helm + arcanum_of_rapidity\n",
        encoding="utf-8",
    )
    return root


class TestImportWowsims(unittest.TestCase):
    def test_extract_slot_mapping_enchants_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = _make_fake_wowsims(Path(tmp) / "ws")
            ref = Path(tmp) / "ref"
            r1 = import_wowsims.extract_wowsims(ws, ref)
            self.assertTrue(r1["changed"])
            self.assertEqual(r1["meta"]["counts"]["items"], 3)  # Starter Rag excluded
            self.assertEqual(r1["meta"]["counts"]["enchants"], 3)  # Shared effectId 856 kept for both slots!
            self.assertEqual(r1["meta"]["counts"]["presets"], 2)
            self.assertEqual(r1["unresolved"], [])

            wf = json.loads((ref / "prebis" / "Warrior-Fury.json").read_text(encoding="utf-8"))
            self.assertEqual(wf["slots"]["0"]["bis"][0]["id"], 278488)
            self.assertEqual(wf["slots"]["0"]["prebis"][0]["id"], 12640)
            # Shared effectId 856 resolved to Neck enchant for slot 1 (not Bracer!)
            self.assertEqual(wf["slots"]["1"]["enchants"][0]["name"], "Enchant Necklace - Strength")

            # Second run must be a deterministic no-op
            r2 = import_wowsims.extract_wowsims(ws, ref)
            self.assertFalse(r2["changed"])
            self.assertEqual(r2["changed_files"], [])

            # Hand-curated override must NOT be overwritten
            curated = ref / "prebis" / "Warrior-Fury.json"
            curated.write_text(json.dumps({"spec": "Warrior-Fury", "source": "Guild Officers", "slots": {}}), encoding="utf-8")
            r3 = import_wowsims.extract_wowsims(ws, ref)
            self.assertIn("Warrior-Fury", r3["skipped_curated"])
            self.assertEqual(json.loads(curated.read_text())["source"], "Guild Officers")

    def test_consumes_auto_enrichment_preserves_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = _make_fake_wowsims(Path(tmp) / "ws")
            ref = Path(tmp) / "ref"
            ref.mkdir(parents=True)
            (ref / "consumes.json").write_text(
                json.dumps({
                    "excluded_buff_names": ["Well Fed XP Boost"],
                    "categories": {
                        "flask": {"ids": [17626], "name_exact": []},
                        "food": {"ids": [], "name_exact": []},
                        "elixir_caster": {"ids": [], "name_exact": []},
                        "elixir_physical": {"ids": [], "name_exact": []},
                        "elixir_defensive": {"ids": [], "name_exact": []},
                    },
                }),
                encoding="utf-8",
            )
            import_wowsims.extract_wowsims(ws, ref)
            merged = common.load_consumes_reference(str(ref))
            self.assertIn(1293743, merged["categories"]["flask"]["ids"])
            self.assertIn(1250989, merged["categories"]["elixir_caster"]["ids"])
            self.assertNotIn(1243969, merged["categories"]["food"]["ids"])

    def test_slot_mappings_match_wcl(self) -> None:
        self.assertEqual(import_wowsims.WOWSIMS_SLOT_TO_WCL_SLOT[3], 14)   # Back
        self.assertEqual(import_wowsims.WOWSIMS_SLOT_TO_WCL_SLOT[5], 8)    # Wrist
        self.assertEqual(import_wowsims.WOWSIMS_SLOT_TO_WCL_SLOT[14], 15)  # Main Hand
        self.assertEqual(import_wowsims.WOWSIMS_SLOT_TO_WCL_SLOT[16], 17)  # Ranged
        self.assertEqual(import_wowsims.siml_slug("Del'lynar's Horn of Veho"), "dellynars_horn_of_veho")


if __name__ == "__main__":
    unittest.main()
