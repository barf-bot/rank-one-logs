"""Unit tests for rank-one-logs analyzers and WCL helpers (stdlib only)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import analyze  # noqa: E402
import wcl  # noqa: E402


def _write(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh)


def _build_fixture(tmpdir: str) -> str:
    """Create a realistic minimal archived report covering all 5 analyzers."""
    code = "TESTREPORT123456"
    base = os.path.join(tmpdir, code)
    _write(
        os.path.join(base, "manifest.json"),
        {
            "schema_version": 3,
            "code": code,
            "label": "Hyjal Summit - Test",
            "source_url": f"https://forever.warcraftlogs.com/reports/{code}",
            "start": "2026-12-13T19:30:00+00:00",
            "zone": "Hyjal Summit",
            "owner": "Dogx",
            "encounters": [{"id": 3344, "name": "Ancient of Decay"}],
            "boss_fight_ids": [1, 2],
            "boss_pulls": 2,
            "kills": 0,
            "wipes": 2,
            "best_pull": {"fight": 2, "encounter_id": 3344, "encounter_name": "Ancient of Decay", "kill": False, "boss_hp_left_pct": 5.0, "duration_s": 300},
        },
    )
    _write(
        os.path.join(base, "report.json"),
        {
            "code": code,
            "title": "Hyjal Summit",
            "fights": [
                {"id": 1, "name": "Ancient of Decay", "encounterID": 3344, "kill": False, "fightPercentage": 50.0, "startTime": 0, "endTime": 100000, "duration_s": 100},
                {"id": 2, "name": "Ancient of Decay", "encounterID": 3344, "kill": False, "fightPercentage": 5.0, "startTime": 200000, "endTime": 500000, "duration_s": 300},
            ],
        },
    )
    _write(
        os.path.join(base, "abilities.json"),
        [
            {"gameID": 1315458, "name": "Spore Explosion"},
            {"gameID": 1258572, "name": "Rotting Breath"},
            {"gameID": 1258971, "name": "Mycosis"},
            {"gameID": 1258753, "name": "Spore-Scarred"},
            {"gameID": 17531, "name": "Restore Mana"},
            {"gameID": 11732, "name": "Major Healthstone"},
        ],
    )
    _write(
        os.path.join(base, "players.json"),
        [
            {
                "id": 1, "name": "Tanky", "class": "Druid", "roles": ["tank"], "specs": ["Druid-Guardian"],
                "primary_role": "tank", "primary_spec": "Druid-Guardian", "item_level": 60,
                "gear": [
                    {"slot": 4, "id": 100, "name": "Good Chest", "itemLevel": 60, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+4 Stats"},
                    {"slot": 15, "id": 101, "name": "Good Mace", "itemLevel": 60, "quality": 4, "permanentEnchant": 2, "permanentEnchantName": "+15 Agi"},
                ],
            },
            {
                "id": 2, "name": "Slacker", "class": "Mage", "roles": ["dps"], "specs": ["Mage-Frost"],
                "primary_role": "dps", "primary_spec": "Mage-Frost", "item_level": 52,
                "gear": [
                    {"slot": 4, "id": 200, "name": "Green Robe", "itemLevel": 48, "quality": 2},
                    {"slot": 7, "id": 201, "name": "Blue Boots", "itemLevel": 58, "quality": 3},
                    {"slot": 8, "id": 202, "name": "Blue Bracer", "itemLevel": 58, "quality": 3},
                    {"slot": 9, "id": 203, "name": "Blue Gloves", "itemLevel": 58, "quality": 3},
                    {"slot": 14, "id": 204, "name": "Blue Cloak", "itemLevel": 58, "quality": 3},
                    {"slot": 15, "id": 205, "name": "Blue Staff", "itemLevel": 58, "quality": 3},
                ],
            },
            {
                "id": 3, "name": "Pumper", "class": "Rogue", "roles": ["dps"], "specs": ["Rogue-Subtlety"],
                "primary_role": "dps", "primary_spec": "Rogue-Subtlety", "item_level": 61,
                "gear": [
                    {"slot": 4, "id": 300, "name": "Bis Chest", "itemLevel": 62, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+4 Stats"},
                    {"slot": 7, "id": 301, "name": "Bis Boots", "itemLevel": 61, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+7 Agi"},
                    {"slot": 8, "id": 302, "name": "Bis Bracer", "itemLevel": 61, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+9 Str"},
                    {"slot": 9, "id": 303, "name": "Bis Gloves", "itemLevel": 61, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+7 Agi"},
                    {"slot": 14, "id": 304, "name": "Bis Cloak", "itemLevel": 61, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+3 Agi"},
                    {"slot": 15, "id": 305, "name": "Bis Sword", "itemLevel": 62, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "Crusader", "temporaryEnchantName": "Sharpened +8"},
                ],
            },
            {
                "id": 4, "name": "Healy", "class": "Priest", "roles": ["healer"], "specs": ["Priest-Holy"],
                "primary_role": "healer", "primary_spec": "Priest-Holy", "item_level": 60,
                "gear": [
                    {"slot": 4, "id": 400, "name": "Heal Chest", "itemLevel": 60, "quality": 3, "permanentEnchant": 1, "permanentEnchantName": "+4 Stats"},
                    {"slot": 15, "id": 401, "name": "Heal Staff", "itemLevel": 60, "quality": 3, "permanentEnchant": 1, "permanentEnchantName": "+55 Healing", "temporaryEnchantName": "Lesser Mana Oil"},
                ],
            },
        ],
    )
    _write(os.path.join(base, "tables", "damagedone.json"), {"data": {"entries": [
        {"id": 3, "name": "Pumper", "total": 280000, "activeTime": 380000, "targets": [{"name": "Ancient of Decay", "type": "Boss", "total": 280000}]},
        {"id": 2, "name": "Slacker", "total": 80000, "activeTime": 250000, "targets": [{"name": "Ancient of Decay", "type": "Boss", "total": 80000}]},
        {"id": 1, "name": "Tanky", "total": 100000, "activeTime": 390000, "targets": [{"name": "Ancient of Decay", "type": "Boss", "total": 100000}]},
    ]}})
    _write(os.path.join(base, "tables", "best_pull", "damagedone.json"), {"data": {"entries": [
        {"id": 3, "name": "Pumper", "total": 210000, "activeTime": 295000},
        {"id": 2, "name": "Slacker", "total": 60000, "activeTime": 180000},
        {"id": 1, "name": "Tanky", "total": 75000, "activeTime": 295000},
    ]}})
    _write(os.path.join(base, "tables", "healing.json"), {"data": {"entries": [
        {"id": 4, "name": "Healy", "total": 200000, "overheal": 50000, "activeTime": 380000},
    ]}})
    _write(os.path.join(base, "tables", "best_pull", "healing.json"), {"data": {"entries": [
        {"id": 4, "name": "Healy", "total": 150000, "overheal": 30000, "activeTime": 290000},
    ]}})
    _write(os.path.join(base, "tables", "healing_received.json"), {"data": {"entries": [
        {"id": 1, "name": "Tanky", "total": 130000, "overheal": 20000, "sources": [{"name": "Healy", "total": 130000}]},
        {"id": 2, "name": "Slacker", "total": 50000, "overheal": 10000, "sources": [{"name": "Healy", "total": 50000}]},
    ]}})
    _write(os.path.join(base, "tables", "player_healing.json"), {
        "4": [
            {"guid": 10965, "name": "Greater Heal", "total": 140000, "overheal": 20000, "hitCount": 80, "critCount": 10, "uses": 80},
            {"guid": 10929, "name": "Renew", "total": 60000, "overheal": 30000, "hitCount": 200, "critCount": 0, "uses": 50},
        ],
    })
    _write(os.path.join(base, "tables", "player_casts.json"), {
        "1": [{"guid": 20748, "name": "Rebirth", "total": 2}, {"guid": 22812, "name": "Barkskin", "total": 4}],
        "2": [{"guid": 11958, "name": "Ice Block", "total": 1}],
        "3": [{"guid": 1856, "name": "Vanish", "total": 3}],
        "4": [{"guid": 10965, "name": "Greater Heal", "total": 80}, {"guid": 17531, "name": "Restore Mana", "total": 4}],
    })
    _write(os.path.join(base, "tables", "deaths.json"), {"data": {"entries": [
        {
            "fight": 1, "id": 2, "name": "Slacker", "timestamp": 40000, "deathWindow": 4500, "overkill": 400,
            "killingBlow": {"guid": 1315458, "name": "Spore Explosion"},
            "damage": {"total": 6000, "abilities": [{"guid": 1315458, "name": "Spore Explosion", "total": 6000}]},
            "healing": {"total": 500, "sources": [{"name": "Healy", "total": 500}], "abilities": []},
            "events": [{"type": "damage", "hitType": 1, "ability": {"name": "Spore Explosion"}, "amount": 6000}],
        },
        {
            "fight": 2, "id": 2, "name": "Slacker", "timestamp": 250000, "deathWindow": 5000, "overkill": 200,
            "killingBlow": {"guid": 1258971, "name": "Mycosis"},
            "damage": {"total": 5000, "abilities": [{"guid": 1258971, "name": "Mycosis", "total": 5000}]},
            "healing": {"total": 0, "sources": [], "abilities": []},
            "events": [{"type": "damage", "hitType": 1, "ability": {"name": "Mycosis"}, "amount": 5000}],
        },
        {
            "fight": 2, "id": 1, "name": "Tanky", "timestamp": 260000, "deathWindow": 4000, "overkill": 500,
            "killingBlow": {"guid": 1, "name": "Melee"},
            "damage": {"total": 10000, "abilities": [{"guid": 1, "name": "Melee", "total": 10000}]},
            "healing": {"total": 1000, "sources": [{"name": "Healy", "total": 1000}], "abilities": []},
            "events": [
                {"type": "damage", "hitType": 2, "ability": {"name": "Melee"}, "amount": 5000, "mitigated": 5000, "unmitigatedAmount": 10000},
            ],
        },
    ]}})
    _write(os.path.join(base, "tables", "damagetaken.json"), {"data": {"entries": [
        {"id": 1, "name": "Tanky", "total": 200000, "abilities": [
            {"guid": 1, "name": "Melee", "total": 120000},
            {"guid": 1258572, "name": "Rotting Breath", "total": 80000},
        ]},
        {"id": 2, "name": "Slacker", "total": 60000, "abilities": [
            {"guid": 1315458, "name": "Spore Explosion", "total": 45000},
            {"guid": 1258572, "name": "Rotting Breath", "total": 15000},
        ]},
        {"id": 3, "name": "Pumper", "total": 2000, "abilities": [
            {"guid": 1315458, "name": "Spore Explosion", "total": 2000},
        ]},
    ]}})
    _write(os.path.join(base, "tables", "best_pull", "damagetaken.json"), {"data": {"entries": [
        {"id": 2, "name": "Slacker", "total": 30000, "abilities": [
            {"guid": 1315458, "name": "Spore Explosion", "total": 25000},
            {"guid": 1258572, "name": "Rotting Breath", "total": 5000},
        ]},
    ]}})
    _write(os.path.join(base, "tables", "enemy_debuffs.json"), {"data": {"auras": [
        {"guid": 9907, "name": "Faerie Fire", "totalUptime": 160000, "totalUses": 4},
    ]}})
    # Player buffs: Healy has Forever Greater Cleric's Elixir + Well Fed; Slacker ONLY has Well Fed XP Boost (must NOT count!)
    _write(os.path.join(base, "tables", "player_buffs.json"), {
        "1": [{"guid": 17626, "name": "Flask of the Titans", "totalUptime": 400000, "totalUses": 2},
              {"guid": 1249520, "name": "Well Fed", "totalUptime": 400000, "totalUses": 2}],
        "2": [{"guid": 1243969, "name": "Well Fed XP Boost", "totalUptime": 400000, "totalUses": 2}],
        "3": [{"guid": 17538, "name": "Elixir of the Mongoose", "totalUptime": 400000, "totalUses": 2},
              {"guid": 1248422, "name": "Well Fed", "totalUptime": 400000, "totalUses": 2}],
        "4": [{"guid": 1250926, "name": "Greater Cleric's Elixir", "totalUptime": 400000, "totalUses": 2},
              {"guid": 1249520, "name": "Well Fed", "totalUptime": 400000, "totalUses": 2}],
    })
    _write(os.path.join(base, "tables", "best_pull", "player_buffs.json"), {
        "1": [{"guid": 17626, "name": "Flask of the Titans", "totalUptime": 300000, "totalUses": 1},
              {"guid": 1249520, "name": "Well Fed", "totalUptime": 300000, "totalUses": 1}],
        "2": [{"guid": 1243969, "name": "Well Fed XP Boost", "totalUptime": 300000, "totalUses": 1}],
        "3": [{"guid": 17538, "name": "Elixir of the Mongoose", "totalUptime": 300000, "totalUses": 1},
              {"guid": 1248422, "name": "Well Fed", "totalUptime": 300000, "totalUses": 1}],
        "4": [{"guid": 1250926, "name": "Greater Cleric's Elixir", "totalUptime": 300000, "totalUses": 1},
              {"guid": 1249520, "name": "Well Fed", "totalUptime": 300000, "totalUses": 1}],
    })
    _write(os.path.join(base, "events", "combatant_info.json"), [
        {"fight": 1, "sourceID": 3, "gear": [{"slot": 15, "temporaryEnchantName": "Sharpened +8"}], "auras": []},
        {"fight": 2, "sourceID": 3, "gear": [{"slot": 15, "temporaryEnchantName": "Sharpened +8"}], "auras": []},
        {"fight": 1, "sourceID": 4, "gear": [{"slot": 15, "temporaryEnchantName": "Lesser Mana Oil"}], "auras": []},
        {"fight": 2, "sourceID": 4, "gear": [{"slot": 15, "temporaryEnchantName": "Lesser Mana Oil"}], "auras": []},
        {"fight": 1, "sourceID": 2, "gear": [], "auras": []},
        {"fight": 2, "sourceID": 2, "gear": [], "auras": []},
    ])
    _write(os.path.join(base, "events", "deaths.json"), [
        {"fight": 1, "timestamp": 40000, "targetID": 2, "killingAbilityGameID": 1315458},
        {"fight": 2, "timestamp": 250000, "targetID": 2, "killingAbilityGameID": 1258971},
    ])
    _write(os.path.join(base, "events", "debuffs.json"), [
        # Tank over-stack on pull 1 (3 stacks of Rotting Breath)
        {"fight": 1, "timestamp": 10000, "targetID": 1, "abilityGameID": 1258572, "type": "applydebuff"},
        {"fight": 1, "timestamp": 30000, "targetID": 1, "abilityGameID": 1258572, "type": "applydebuffstack", "stack": 3},
        # Mycosis: one fast dispel (1.0s), one ideal dispel (4.0s)
        {"fight": 2, "timestamp": 210000, "targetID": 2, "abilityGameID": 1258971, "type": "applydebuff"},
        {"fight": 2, "timestamp": 230000, "targetID": 3, "abilityGameID": 1258971, "type": "applydebuff"},
        # Spore-Scarred on Slacker
        {"fight": 2, "timestamp": 220000, "targetID": 2, "abilityGameID": 1258753, "type": "applydebuff"},
        {"fight": 2, "timestamp": 225000, "targetID": 2, "abilityGameID": 1258753, "type": "applydebuffstack", "stack": 4},
    ])
    _write(os.path.join(base, "events", "dispels.json"), [
        {"fight": 2, "timestamp": 211000, "sourceID": 4, "targetID": 2, "extraAbilityGameID": 1258971},
        {"fight": 2, "timestamp": 234000, "sourceID": 4, "targetID": 3, "extraAbilityGameID": 1258971},
    ])
    _write(os.path.join(base, "events", "consumable_casts.json"), [
        {"fight": 2, "timestamp": 260000, "sourceID": 4, "abilityGameID": 17531},
        {"fight": 2, "timestamp": 270000, "sourceID": 3, "abilityGameID": 11732},
    ])
    return code


class TestWclHelpers(unittest.TestCase):
    def test_report_code_and_site_detection(self):
        url = "https://forever.warcraftlogs.com/reports/KLkwACdrxhWfGYZ1?boss=-3&difficulty=0"
        self.assertEqual(wcl.report_code(url), "KLkwACdrxhWfGYZ1")
        self.assertEqual(wcl.detect_site(url), "forever")
        self.assertEqual(wcl.SITES["forever"], "vanilla.warcraftlogs.com")
        self.assertEqual(wcl.detect_site("https://www.warcraftlogs.com/reports/KLkwACdrxhWfGYZ1"), "retail")


class TestAnalyzers(unittest.TestCase):
    def test_full_pipeline_on_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = _build_fixture(tmp)
            out = analyze.run_all(code, data_dir=tmp)

            # 1. Wipes: Slacker died first in both pulls
            self.assertEqual(out["wipes"]["first_by_player"], [("Slacker", 2)])

            # 2. Performance: Slacker flagged, Faerie Fire flagged LOW (40% < 85%)
            dps_by_name = {r["name"]: r for r in out["performance"]["dps"]}
            self.assertTrue(len(dps_by_name["Slacker"]["flags"]) >= 1)
            self.assertEqual(dps_by_name["Pumper"]["flags"], [])
            ff = next(x for x in out["performance"]["raid_debuffs"] if x["name"] == "Faerie Fire")
            self.assertTrue(ff["low"])
            self.assertAlmostEqual(ff["uptime_pct"], 40.0)

            # 3. Gear: Slacker missing all 6 standard enchants + green chest (plus empty omitted slots); Pumper clean
            gear_by_name = {r["name"]: r for r in out["gear"]["players"]}
            self.assertEqual(len(gear_by_name["Slacker"]["missing_standard"]), 6)
            green_slots = [w for w in gear_by_name["Slacker"]["weak_items"] if w["name"] == "Green Robe"]
            self.assertEqual(len(green_slots), 1)
            self.assertEqual(gear_by_name["Pumper"]["missing_standard"], [])

            # 4. Consumes: Well Fed XP Boost MUST NOT count as food; Forever Greater Cleric's Elixir MUST count!
            cons_by_name = {r["name"]: r for r in out["consumes"]["players"]}
            self.assertEqual(cons_by_name["Slacker"]["food_uptime_pct"], 0.0)
            self.assertFalse(cons_by_name["Slacker"]["best_has_flask_or_elix"])
            self.assertIn("Greater Cleric's Elixir", cons_by_name["Healy"]["elixirs"])
            self.assertEqual(cons_by_name["Healy"]["combat_consumables"].get("mana_potion"), 1)
            self.assertEqual(cons_by_name["Pumper"]["combat_consumables"].get("healthstone"), 1)

            # 5. Mechanics: Tank NOT blamed for Rotting Breath; Slacker blamed for Spore Explosion + Breath + Spore-Scarred
            avoid_map = {s["ability"]: s for s in out["mechanics"]["avoidable"]}
            breath_names = [r["name"] for r in avoid_map["Rotting Breath"]["offenders"]]
            self.assertNotIn("Tanky", breath_names)
            self.assertIn("Slacker", breath_names)
            self.assertEqual(len(out["mechanics"]["tank_swap"]["over_stack_instances"]), 1)
            self.assertEqual(out["mechanics"]["dispel"]["too_fast_count"], 1)
            self.assertEqual(out["mechanics"]["dispel"]["good_window_count"], 1)
            self.assertEqual(out["mechanics"]["penalty_debuff"]["by_player"][0]["max_stacks"], 4)

            # 6. Deaths autopsies: Pull #1 Slacker = avoidable, Pull #2 Slacker = starved (0 heals), both close calls (<1k OK)
            self.assertEqual(out["deaths"]["category_counts"].get("avoidable"), 1)
            self.assertEqual(out["deaths"]["category_counts"].get("starved"), 2)
            self.assertEqual(out["deaths"]["zero_heal_slow_count"], 1)
            self.assertEqual(out["deaths"]["close_call_count"], 3)

            # 7. Healing & Tank Survivability: Tanky 65% coverage (<75% UNDER-HEALED!) + 1 melee crit + 50% mitigation
            tank_cov = {t["name"]: t for t in out["healing"]["tank_coverage"]}
            self.assertAlmostEqual(tank_cov["Tanky"]["coverage_pct"], 65.0)
            self.assertAlmostEqual(tank_cov["Tanky"]["melee_mit_pct"], 50.0)
            self.assertEqual(tank_cov["Tanky"]["melee_crits"], 1)
            self.assertTrue(any("UNDER-HEALED" in f for f in tank_cov["Tanky"]["flags"]))
            self.assertTrue(any("MELEE CRITS" in f for f in tank_cov["Tanky"]["flags"]))
            healy_row = next(h for h in out["healing"]["healers"] if h["name"] == "Healy")
            self.assertEqual(healy_row["triage_attempts"], 2)
            self.assertEqual(healy_row["triage_healing"], 1500)

            # 8. Wipes kill-gap math & pacing
            self.assertIsNotNone(out["wipes"]["kill_gap"])
            self.assertGreater(out["wipes"]["kill_gap"]["est_remaining_hp"], 0)
            self.assertIsNotNone(out["wipes"]["pacing"])
            self.assertEqual(out["wipes"]["pacing"]["avg_gap_s"], 100)

            # 9. Utility: cooldowns & MVPs populated
            cd_map = {c["name"]: c for c in out["utility"]["cooldowns"]}
            self.assertEqual(cd_map["Rebirth"]["total_casts"], 2)
            self.assertEqual(cd_map["Ice Block"]["total_casts"], 1)
            self.assertTrue(len(out["utility"]["awards"]) >= 2)

            # 10. Renderers produce non-empty valid output across all 8 sections
            md = analyze.render_full_markdown(out)
            disc = analyze.render_discord_summary(out)
            card = analyze.render_player_card(out, "slack")
            tank_card = analyze.render_player_card(out, "tank")
            self.assertIn("Executive Action Plan", md)
            self.assertIn("Forensic Death Autopsies", md)
            self.assertIn("Healing, Triage & Tank Survivability", md)
            self.assertIn("Raid Buffs, Cooldowns & Raid MVPs", md)
            self.assertIn("Slacker", disc)
            self.assertIn("Green Robe", card)
            self.assertIn("Tank Survivability", tank_card)


if __name__ == "__main__":
    unittest.main()
