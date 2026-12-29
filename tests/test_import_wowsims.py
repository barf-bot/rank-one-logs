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
        "zones": [
            {"id": 16597, "name": "Hyjal Summit", "instanceType": 2, "areaTypes": [1, 2]},
            {"id": 16871, "name": "The Barrow Deeps", "instanceType": 2, "areaTypes": [7, 8]},
        ],
        "npcs": [
            {"id": 250079, "name": "The Wild King", "zoneId": 16597},
            {"id": 259913, "name": "Umbrinoth", "zoneId": 16871},
        ],
        "encounters": [
            {
                "path": "Default/Raid Target",
                "targets": [
                    {
                        "path": "Default/Raid Target",
                        "target": {
                            "id": 31146,
                            "name": "Raid Target",
                            "level": 63,
                            "stats": [0] * 14 + [337.47] + [0] * 12 + [3731, 0, 1428900],
                            "minBaseDamage": 5085.15,
                            "damageSpread": 0.116,
                            "swingSpeed": 3,
                            "parryHaste": True,
                            "canCrush": True,
                        },
                    }
                ],
                "healingModel": {"hps": 550, "cadenceSeconds": 0.63, "inspirationUptime": 0.53},
            },
            {
                "path": "Barrow Deeps/Umbrinoth",
                "targets": [
                    {
                        "path": "Barrow Deeps/Umbrinoth",
                        "target": {
                            "id": 259913,
                            "name": "Umbrinoth",
                            "level": 63,
                            "mobType": 2,
                            "creatureFamily": 20,
                            "stats": [0] * 14 + [353.54] + [0] * 12 + [3731, 0, 2260000],
                            "minBaseDamage": 4079.35,
                            "swingSpeed": 2,
                            "parryHaste": True,
                            "canCrush": True,
                            "creatureMeleeDamageMod": 1.1,
                            "targetInputs": [{"label": "Infernal Slash soakers"}],
                        },
                    },
                    {
                        "path": "Barrow Deeps/Fel Imp",
                        "target": {
                            "id": 265793,
                            "name": "Fel Imp",
                            "level": 60,
                            "mobType": 2,
                            "stats": [0] * 27 + [3566],
                            "minBaseDamage": 213,
                            "swingSpeed": 2,
                        },
                    },
                    {
                        "path": "Barrow Deeps/Fel Imp",
                        "target": {
                            "id": 265793,
                            "name": "Fel Imp",
                            "level": 60,
                            "mobType": 2,
                            "stats": [0] * 27 + [3566],
                            "minBaseDamage": 213,
                            "swingSpeed": 2,
                        },
                    },
                ],
                "healingModel": {
                    "hps": 828,
                    "cadenceSeconds": 0.81,
                    "cadenceVariation": 2.44,
                    "absorbFrac": 0.0255,
                    "burstWindow": 6,
                    "inspirationUptime": 0.244,
                },
            },
        ],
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
                "scalingOptions": {
                    "0": {
                        "ilvl": 61,
                        "stats": {"0": 18, "18": 2},
                        "areaStats": [{"areaType": 7, "unitStats": {"stats": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 12]}}],
                    }
                },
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
                "zoneStats": [{"zoneIds": [16871, 16597], "unitStats": {"stats": [0] * 19 + [20] + [0] * 20}}],
            },
            {
                "id": 9224,
                "type": 1,
                "name": "Potion of Demon Slaying",
                "lvl": 55,
                "itemEffects": [],
                "unitStats": {"stats": []},
                "mobTypeStats": [
                    {"mobTypes": [2], "unitStats": {"stats": [0] * 14 + [180]}},
                    {"mobTypes": [2], "unitStats": {"stats": [0] * 15 + [180]}},
                ],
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
            self.assertEqual(r1["meta"]["counts"]["zones"], 2)
            self.assertEqual(r1["meta"]["counts"]["encounters"], 2)
            self.assertEqual(r1["unresolved"], [])

            zones = json.loads((ref / "wowsims" / "zones.json").read_text(encoding="utf-8"))
            self.assertEqual(zones[1]["area_type_names"], ["Haunted", "Cavernous"])
            encs = json.loads((ref / "wowsims" / "encounters.json").read_text(encoding="utf-8"))
            self.assertFalse(encs[0]["is_template"])
            self.assertEqual(encs[0]["mob_type_name"], "Demon")
            self.assertEqual(encs[0]["creature_family_name"], "Winged")
            self.assertEqual(encs[0]["adds"][0]["count"], 2)
            self.assertEqual(encs[0]["healing_model"]["hps"], 828.0)
            self.assertTrue(encs[1]["is_template"])

            items = json.loads((ref / "wowsims" / "items.json").read_text(encoding="utf-8"))
            lion = next(i for i in items if i["id"] == 12640)
            self.assertEqual(lion["area_stats"][0]["area_name"], "Haunted")
            self.assertEqual(lion["area_stats"][0]["stats"], {"ap": 12})

            cons = json.loads((ref / "wowsims" / "consumables.json").read_text(encoding="utf-8"))
            demon_pot = next(c for c in cons if c["item_id"] == 9224)
            # Duplicate mobTypes entries (ap + rap) must merge into one record
            self.assertEqual(len(demon_pot["mob_type_stats"]), 1)
            self.assertEqual(demon_pot["mob_type_stats"][0]["stats"], {"ap": 180, "rap": 180})
            flask = next(c for c in cons if c["item_id"] == 274276)
            self.assertEqual(flask["zone_stats"][0]["zone_ids"], [16597, 16871])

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

    def test_extract_buffs_debuffs_and_consumable_groups(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = _make_fake_wowsims(Path(tmp) / "ws")
            # Add consumable stacking fields to db.json
            db_path = ws / "assets" / "database" / "db.json"
            db = json.loads(db_path.read_text(encoding="utf-8"))
            db["consumables"].append({
                "id": 12451,
                "name": "Juju Power",
                "lvl": 60,
                "itemEffects": [{"buffId": 16323}],
                "unitStats": {"stats": [30] + [0] * 39},
                "countsWithElixirs": True,
            })
            db["consumables"].append({
                "id": 13452,
                "type": 11,
                "name": "Elixir of the Mongoose",
                "lvl": 46,
                "itemEffects": [{"buffId": 17538}],
                "unitStats": {"stats": [0, 25] + [0] * 38},
                "groupKey": "290/0",
                "groupName": "Critical Strike",
            })
            db_path.write_text(json.dumps(db), encoding="utf-8")

            # Add minimal Go/TS buff manifest files
            bm_dir = ws / "tools" / "database" / "buffmanifest"
            bm_dir.mkdir(parents=True)
            (bm_dir / "buffs.go").write_text(
                """package buffmanifest
var Raid = []BuffSpec{
    {
        Field: "power_word_fortitude",
        SpellID: 10938,
        Category: "StatBuff",
        ElixirCategory: "ElixirStat",
        Stats: []proto.Stat{proto.Stat_StatStamina},
    },
    {
        Field: "battle_shout",
        SpellID: 11551,
        Category: "BattleShout",
        SingleAura: true,
        Stats: []proto.Stat{proto.Stat_StatAttackPower},
    },
    {
        Field: "camp_lodestone",
        SpellID: 1230164,
        Label: "Lodestone",
        Category: "BlessingOfMight",
        Stats: []proto.Stat{proto.Stat_StatAttackPower},
    },
}
var Party = []BuffSpec{}
var Individual = []BuffSpec{
    {
        Field: "greater_blessing_of_might",
        SpellID: 25782,
        Category: "BlessingOfMight",
        Stats: []proto.Stat{proto.Stat_StatAttackPower},
    },
    {
        Field: "greater_blessing_of_salvation",
        Kind: KindFlag,
        Reason: "removed",
    },
}
var Debuffs = []BuffSpec{
    {
        Field: "faerie_fire",
        SpellID: 9907,
        Category: "MinorArmorReduction",
        Stats: []proto.Stat{proto.Stat_StatAttackPower},
    },
    {
        Field: "curse_of_recklessness",
        SpellID: 11717,
        Category: "MinorArmorReduction",
        Stats: []proto.Stat{proto.Stat_StatAttackPower},
    },
}
""",
                encoding="utf-8",
            )
            bg_dir = ws / "sim" / "core" / "buffs"
            bg_dir.mkdir(parents=True)
            (bg_dir / "buffs_auto_gen.go").write_text(
                'var powerWordFortitudeMeta = &Meta{\n\tLabel: "Power Word: Fortitude",\n}\n'
                'var greaterBlessingOfMightMeta = &Meta{\n\tLabel: "Greater Blessing of Might",\n}\n',
                encoding="utf-8",
            )
            (bg_dir / "debuffs_auto_gen.go").write_text(
                'var faerieFireMeta = &Meta{\n\tLabel: "Faerie Fire",\n}\n'
                'var curseOfRecklessnessMeta = &Meta{\n\tLabel: "Curse of Recklessness",\n}\n',
                encoding="utf-8",
            )
            ts_dir = ws / "ui" / "features" / "settings" / "model"
            ts_dir.mkdir(parents=True)
            (ts_dir / "buffs_debuffs_auto_gen.ts").write_text(
                "export const GENERATED_OVERWRITING_BUFFS: OverwritingBuff[] = [\n"
                "\t{ config: PowerWordFortitude, stats: { [Stat.StatStamina]: 70 }, },\n"
                "];\n",
                encoding="utf-8",
            )

            ref = Path(tmp) / "ref"
            r1 = import_wowsims.extract_wowsims(ws, ref)
            self.assertEqual(r1["meta"]["counts"]["buffs"], 5)
            self.assertEqual(r1["meta"]["counts"]["debuffs"], 2)

            buffs = json.loads((ref / "wowsims" / "buffs.json").read_text(encoding="utf-8"))
            self.assertIn("BlessingOfMight", buffs["exclusivity_groups"])
            self.assertEqual(
                buffs["exclusivity_groups"]["BlessingOfMight"]["fields"],
                ["camp_lodestone", "greater_blessing_of_might"],
            )
            self.assertIn("BattleShout", buffs["exclusivity_groups"])
            self.assertTrue(buffs["exclusivity_groups"]["BattleShout"]["single_aura"])
            self.assertTrue(buffs["exclusivity_groups"]["StatBuff"]["per_stat"])
            self.assertEqual(buffs["elixir_overwrites"]["sta"]["value"], 70)

            debuffs = json.loads((ref / "wowsims" / "debuffs.json").read_text(encoding="utf-8"))
            self.assertEqual(
                debuffs["exclusivity_groups"]["MinorArmorReduction"]["fields"],
                ["curse_of_recklessness", "faerie_fire"],
            )

            cons = json.loads((ref / "wowsims" / "consumables.json").read_text(encoding="utf-8"))
            juju = next(c for c in cons if c["item_id"] == 12451)
            self.assertTrue(juju["counts_with_elixirs"])
            mong = next(c for c in cons if c["item_id"] == 13452)
            self.assertEqual(mong["group_key"], "290/0")
            self.assertEqual(mong["group_name"], "Critical Strike")

            # Real repo wowsims JSON sanity invariants
            real_ws = REPO_ROOT / "reference" / "wowsims"
            if (real_ws / "buffs.json").is_file() and (real_ws / "debuffs.json").is_file():
                rb = json.loads((real_ws / "buffs.json").read_text(encoding="utf-8"))
                rd = json.loads((real_ws / "debuffs.json").read_text(encoding="utf-8"))
                self.assertIn("faerie_fire", rd["exclusivity_groups"]["MinorArmorReduction"]["fields"])
                self.assertIn("curse_of_recklessness", rd["exclusivity_groups"]["MinorArmorReduction"]["fields"])
                self.assertNotIn("battle_shout", rb["exclusivity_groups"]["BlessingOfMight"]["fields"])
                self.assertEqual(set(rb["elixir_overwrites"].keys()), {"int", "spi", "sta"})

    def test_extract_item_pseudo_stats(self) -> None:
        ps_bh = [0] * 40
        ps_bh[14] = 1
        ps_bh[25] = 1
        self.assertEqual(
            import_wowsims._extract_item_stats({"id": 13965, "pseudoStats": ps_bh}),
            {"melee_crit_pct": 1, "ranged_crit_pct": 1},
        )
        ps_eb = [0] * 40
        ps_eb[15] = 1
        self.assertEqual(
            import_wowsims._extract_item_stats({"id": 13968, "pseudoStats": ps_eb}),
            {"spell_crit_pct": 1},
        )
        real_items = REPO_ROOT / "reference" / "wowsims" / "items.json"
        if real_items.is_file():
            by_id = {int(it["id"]): it for it in json.loads(real_items.read_text(encoding="utf-8"))}
            self.assertEqual(by_id[13965]["stats"], {"melee_crit_pct": 1, "ranged_crit_pct": 1})
            self.assertEqual(by_id[13968]["stats"], {"spell_crit_pct": 1})

    def test_parse_defaults_siml_gear_and_names_table(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "defaults.siml"
            p.write_text(
                "\n".join([
                    "siml 1",
                    "spec balance_druid",
                    "gear:",
                    "  head       starsong_circlet + arcanum_of_rapidity",
                    "  finger1    brilliant_watchers_signet_ilvl65 // comment",
                    "item_swap:",
                    "  head       wrong_swap_item",
                ]),
                encoding="utf-8",
            )
            items_by_id = {
                1001: {"id": 1001, "name": "Starsong Circlet", "ilvl": 70},
                275982: {"id": 275982, "name": "Warden's Signet of Brilliance", "ilvl": 70},
                9999: {"id": 9999, "name": "Wrong Swap Item", "ilvl": 70},
            }
            items_by_slug = {"starsong_circlet": [items_by_id[1001]], "wrong_swap_item": [items_by_id[9999]]}
            ench_by_id = {2543: [{"effectId": 2543, "name": "Arcanum of Rapidity", "type": 1}]}
            ench_by_slug = {"arcanum_of_rapidity": ench_by_id[2543]}
            siml_item_names = {"brilliant_watchers_signet_ilvl65": 275982}
            slots, unres = import_wowsims._parse_defaults_siml_gear(
                p, items_by_slug, ench_by_slug, items_by_id, ench_by_id, siml_item_names, {}
            )
            self.assertEqual(unres, [])
            self.assertEqual([s["item_id"] for s in slots], [1001, 275982])
            self.assertEqual(slots[0]["enchant_id"], 2543)

        real_presets = REPO_ROOT / "reference" / "wowsims" / "presets.json"
        if real_presets.is_file():
            presets = json.loads(real_presets.read_text(encoding="utf-8"))
            bis_specs = {p["wcl_spec"] for p in presets if p.get("tier") == "bis"}
            for sp in ("Druid-Balance", "Priest-Shadow", "Shaman-Elemental", "Shaman-Enhancement"):
                self.assertIn(sp, bis_specs)


if __name__ == "__main__":
    unittest.main()
