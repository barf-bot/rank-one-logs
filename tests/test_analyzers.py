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
import compare  # noqa: E402
import discover_encounter  # noqa: E402
import wcl  # noqa: E402
from analyzers import common as common_mod  # noqa: E402
from analyzers import consumes as consumes_mod  # noqa: E402
from analyzers import deaths as deaths_mod  # noqa: E402
from analyzers import gear as gear_mod  # noqa: E402
from analyzers import healing as healing_mod  # noqa: E402
from analyzers import mechanics as mechanics_mod  # noqa: E402
from analyzers import performance as perf_mod  # noqa: E402
from analyzers import positioning as pos_mod  # noqa: E402
from analyzers import utility as utility_mod  # noqa: E402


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
        self.assertEqual(wcl.SITES["forever"], "forever.warcraftlogs.com")
        self.assertEqual(wcl.detect_site("https://www.warcraftlogs.com/reports/KLkwACdrxhWfGYZ1"), "retail")

    def test_load_sites_prefers_hermes_plugin_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Missing plugin -> standalone defaults
            self.assertEqual(wcl._load_sites(tmp)["forever"], "forever.warcraftlogs.com")
            # Deployed plugin -> inherited verbatim
            plugin_file = os.path.join(tmp, "plugins", "warcraftlogs", "wcl_tool.py")
            os.makedirs(os.path.dirname(plugin_file), exist_ok=True)
            with open(plugin_file, "w", encoding="utf-8") as fh:
                fh.write('SITES = {"forever": "custom-forever.warcraftlogs.com", "retail": "www.warcraftlogs.com"}\n')
            loaded = wcl._load_sites(tmp)
            self.assertEqual(loaded["forever"], "custom-forever.warcraftlogs.com")
            self.assertEqual(loaded["retail"], "www.warcraftlogs.com")


class TestAnalyzers(unittest.TestCase):
    def test_full_pipeline_on_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = _build_fixture(tmp)
            out = analyze.run_all(code, data_dir=tmp)

            # 1. Wipes: Slacker died first in both pulls
            self.assertEqual(out["wipes"]["first_by_player"], [("Slacker", 2)])

            # 2. Performance: Slacker flagged, Faerie Fire / CoR flagged LOW (40% < 85%)
            dps_by_name = {r["name"]: r for r in out["performance"]["dps"]}
            self.assertTrue(len(dps_by_name["Slacker"]["flags"]) >= 1)
            self.assertEqual(dps_by_name["Pumper"]["flags"], [])
            ff = next(x for x in out["performance"]["raid_debuffs"] if x["name"] == "Faerie Fire / CoR")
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

            # 6. Deaths autopsies: Pull #1 Slacker = avoidable, Pull #2 Slacker = starved (0 heals)
            self.assertEqual(out["deaths"]["category_counts"].get("avoidable"), 1)
            self.assertEqual(out["deaths"]["category_counts"].get("starved"), 2)
            self.assertEqual(out["deaths"]["zero_heal_slow_count"], 1)
            self.assertGreaterEqual(out["deaths"]["close_call_count"], 2)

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

            # 10. Renderers produce table-first valid output
            md = analyze.render_full_markdown(out, [out])
            disc = analyze.render_discord_summary(out, [out])
            card = analyze.render_player_card(out, "slack")
            tank_card = analyze.render_player_card(out, "tank")
            self.assertIn("Top Priorities", md)
            self.assertIn("Raid Boss Scorecard", md)
            self.assertIn("Master Raid Readiness Matrix", md)
            self.assertIn("Forensic Death Autopsies", md)
            self.assertIn("Player Action Table", md)
            self.assertIn("Ancient of Decay", disc)
            self.assertIn("Green Robe", card)
            self.assertIn("Slot", tank_card)


class TestV4NewFeatures(unittest.TestCase):
    def test_discover_classification_and_dot_ticks(self):
        self.assertEqual(discover_encounter.classify_ability(95.0, 500.0, 5.0), "tank_only")
        self.assertEqual(discover_encounter.classify_ability(10.0, 800.0, 12.0), "strictly_avoidable")
        self.assertEqual(discover_encounter.classify_ability(10.0, 40000.0, 95.0), "unavoidable_raid")
        self.assertEqual(discover_encounter.classify_ability(10.0, 15000.0, 40.0), "spread_or_mitigatable")
        bl = discover_encounter._aggregate_samples(
            9999, "Test Boss",
            [{
                "code": "ABC", "fight": 1, "deaths": 0, "duration_s": 120.0,
                "tank_ids": {1}, "all_player_ids": {1, 2, 3, 4, 5},
                "dt_ab": [{"guid": 100, "name": "DoT Storm", "hitCount": 0, "tickCount": 40, "type": 32}],
                "dt_src": [
                    {"id": 2, "abilities": [{"guid": 100, "name": "DoT Storm", "total": 10000}]},
                    {"id": 3, "abilities": [{"guid": 100, "name": "DoT Storm", "total": 10000}]},
                    {"id": 4, "abilities": [{"guid": 100, "name": "DoT Storm", "total": 10000}]},
                    {"id": 5, "abilities": [{"guid": 100, "name": "DoT Storm", "total": 10000}]},
                ],
                "dd_tgt": [{"name": "Test Boss", "type": "Boss", "total": 80000}, {"name": "Big Add", "type": "NPC", "total": 20000}],
                "dispels": [], "interrupts": [],
            }],
        )
        self.assertEqual(bl["abilities"]["DoT Storm"]["hits_per_min"], 20.0)
        self.assertEqual(bl["abilities"]["DoT Storm"]["classification"], "unavoidable_raid")
        self.assertEqual(bl["priority_adds"][0]["name"], "Big Add")

    def test_positioning_clumps_freshness_shred_and_mana(self):
        bundle = {
            "players": [
                {"id": 1, "name": "Tank", "is_tank": True, "is_healer": False, "role": "tank", "spec": "Warrior-Protection"},
                {"id": 2, "name": "Healer", "is_tank": False, "is_healer": True, "role": "healer", "spec": "Priest-Holy"},
                {"id": 3, "name": "RangedA", "is_tank": False, "is_healer": False, "role": "dps", "spec": "Mage-Arcane"},
                {"id": 4, "name": "RangedB", "is_tank": False, "is_healer": False, "role": "dps", "spec": "Hunter-BeastMastery"},
            ],
            "players_by_id": {
                1: {"id": 1, "name": "Tank", "is_tank": True, "is_healer": False},
                2: {"id": 2, "name": "Healer", "is_tank": False, "is_healer": True},
                3: {"id": 3, "name": "RangedA", "is_tank": False, "is_healer": False},
                4: {"id": 4, "name": "RangedB", "is_tank": False, "is_healer": False},
            },
            "abilities_by_id": {500: "Spread Blast", 1: "Melee"},
            "boss_fights_by_id": {10: {"id": 10, "startTime": 0}},
            "encounter_cfg": {"mechanics": [{"name": "Spread Blast", "ids": [500], "classification": "spread_positioning", "spread_yards": 10}]},
            "encounter_baseline": None,
            "positioning": {
                "fights": [10],
                "boss_max_hp": 1000000,
                "boss_actor_ids": [99],
                "enemy_casts": [{"fight": 10, "sourceID": 99, "timestamp": 5000, "x": 1000, "y": 1000, "maxHitPoints": 1000000, "mapID": 0}],
                "friendly_casts": [{"fight": 10, "sourceID": 2, "timestamp": 5500, "res": [{"t": 0, "a": 400, "m": 1000}], "mapID": 0}],
                "damage_taken": [
                    # Tank normal armor baseline (3 samples of 10000) + 1 shredded hit (1000)
                    {"fight": 10, "sourceID": 99, "targetID": 1, "timestamp": 1000, "abilityGameID": 1, "amount": 500, "armor": 10000, "x": 1000, "y": 1000, "mapID": 0},
                    {"fight": 10, "sourceID": 99, "targetID": 1, "timestamp": 3000, "abilityGameID": 1, "amount": 500, "armor": 10000, "x": 1000, "y": 1000, "mapID": 0},
                    {"fight": 10, "sourceID": 99, "targetID": 1, "timestamp": 5000, "abilityGameID": 1, "amount": 500, "armor": 10000, "x": 1000, "y": 1000, "mapID": 0},
                    {"fight": 10, "sourceID": 99, "targetID": 1, "timestamp": 7000, "abilityGameID": 1, "amount": 4000, "armor": 1000, "x": 1000, "y": 1000, "mapID": 0},
                    # Two ranged clumped 2.0 yards apart hit within 100 ms
                    {"fight": 10, "sourceID": 99, "targetID": 3, "timestamp": 5000, "abilityGameID": 500, "amount": 2000, "x": 2000, "y": 2000, "mapID": 0},
                    {"fight": 10, "sourceID": 99, "targetID": 4, "timestamp": 5100, "abilityGameID": 500, "amount": 2000, "x": 2200, "y": 2000, "mapID": 0},
                    # Stale pair (gap > 2s) must NOT create a clump
                    {"fight": 10, "sourceID": 99, "targetID": 3, "timestamp": 20000, "abilityGameID": 500, "amount": 2000, "x": 2000, "y": 2000, "mapID": 0},
                ],
            },
        }
        res = pos_mod.analyze(bundle)
        self.assertTrue(res["available"])
        self.assertEqual(res["boss_max_hp"], 1000000)
        self.assertEqual(res["tank_armor_shred"][0]["shredded_hits"], 1)
        self.assertEqual(res["tank_armor_shred"][0]["shredded_dmg"], 4000)
        self.assertEqual(len(res["clump_violations"]), 1)
        self.assertAlmostEqual(res["clump_violations"][0]["min_dist_yd"], 2.0)
        snap = pos_mod.healer_mana_snapshot(res, bundle["players_by_id"], 10, 6000)
        self.assertEqual(snap[0]["mana_pct"], 40.0)
        # Freshness guard: > 2s returns None
        self.assertIsNone(res["index"].distance_between(10, 3, 4, 20000))

    def test_debuff_band_union_and_rankings_extraction(self):
        # Overlapping [0, 6000] and [4000, 10000] = 10000 ms (NOT 12000 ms naive sum!)
        self.assertEqual(perf_mod._merge_bands_ms([(0, 6000), (4000, 10000)]), 10000)
        rk = perf_mod._extract_rankings_map({
            "data": [{
                "roles": {
                    "dps": {"characters": [{"name": "Evo", "rankPercent": 77, "bracketPercent": 88, "amount": 599}]}
                }
            }]
        })
        self.assertEqual(rk["Evo"]["rank_pct"], 77)
        self.assertEqual(rk["Evo"]["bracket_pct"], 88)

    def test_gear_protects_known_low_ilvl_bis(self):
        bundle = {
            "ref_dir": os.path.join(ROOT, "reference"),
            "ref_enchants": {
                "slots": {"15": {"name": "Main Hand", "enchant_tier": "standard", "enchantable": True}},
                "min_expected_ilvl": 55,
                "known_strong_low_ilvl_items": ["Warden Staff"],
            },
            "events": {"combatant_info": []},
            "players": [{
                "id": 1, "name": "Bear", "role": "tank", "subrole": "tank", "spec": "Druid-Guardian",
                "item_level": 60,
                "gear": [{"slot": 15, "id": 943, "name": "Warden Staff", "itemLevel": 48, "quality": 4, "permanentEnchant": 1, "permanentEnchantName": "+15 Agi"}],
            }],
        }
        res = gear_mod.analyze(bundle)
        self.assertFalse(any(w["name"] == "Warden Staff" for w in res["players"][0]["weak_items"]))

    def test_aoe_burst_grouping(self):
        bursts = mechanics_mod._group_aoe_bursts([
            {"fight": 1, "sourceID": 9, "targetID": 1, "timestamp": 1000},
            {"fight": 1, "sourceID": 9, "targetID": 2, "timestamp": 1040},
            {"fight": 1, "sourceID": 9, "targetID": 3, "timestamp": 5000},
        ], burst_ms=100)
        self.assertEqual(len(bursts), 2)
        self.assertEqual(bursts[0]["targets_hit"], 2)

    def test_positioning_ignores_controller_npc_for_boss_actor_id(self):
        bundle = {
            "encounter_name": "Sonya",
            "tables": {"damagedone_targets": [{"id": 97, "name": "Sonya", "type": "Boss"}]},
            "players": [{"id": 1, "name": "Tank", "is_tank": True, "is_healer": False}],
            "players_by_id": {1: {"id": 1, "name": "Tank", "is_tank": True, "is_healer": False}},
            "abilities_by_id": {1: "Melee"},
            "boss_fights_by_id": {60: {"id": 60, "startTime": 0}},
            "encounter_cfg": None,
            "encounter_baseline": None,
            "positioning": {
                "fights": [60],
                "boss_max_hp": 1428900,
                "boss_actor_ids": [102],
                "enemy_casts": [
                    {"fight": 60, "sourceID": 102, "timestamp": 1000, "maxHitPoints": 1428900, "mapID": 0},
                    {"fight": 60, "sourceID": 97, "timestamp": 1000, "maxHitPoints": 799954, "mapID": 0},
                ],
                "friendly_casts": [],
                "damage_taken": [
                    {"fight": 60, "sourceID": 97, "targetID": 1, "timestamp": 1000, "abilityGameID": 1, "amount": 500, "armor": 10000, "mapID": 0},
                    {"fight": 60, "sourceID": 97, "targetID": 1, "timestamp": 2000, "abilityGameID": 1, "amount": 500, "armor": 10000, "mapID": 0},
                    {"fight": 60, "sourceID": 97, "targetID": 1, "timestamp": 3000, "abilityGameID": 1, "amount": 500, "armor": 10000, "mapID": 0},
                    {"fight": 60, "sourceID": 97, "targetID": 1, "timestamp": 4000, "abilityGameID": 1, "amount": 3500, "armor": 1348, "mapID": 0},
                ],
            },
        }
        res = pos_mod.analyze(bundle)
        self.assertEqual(res["boss_actor_ids"], [97])
        self.assertEqual(res["boss_max_hp"], 799954)
        self.assertEqual(res["tank_armor_shred"][0]["shredded_hits"], 1)
        self.assertEqual(res["tank_armor_shred"][0]["shredded_dmg"], 3500)

    def test_merged_rules_filters_self_dmg_and_mc_spells(self):
        cfg = {
            "ignore_ranked_player_spells": True,
            "ignore_abilities": ["Auto Shot", "Seal of Command"],
            "mechanics": [
                {"name": "Ravish", "ids": [1292465], "classification": "tank_only", "applies_to": "non_tanks"},
            ],
        }
        baseline = {
            "abilities": {
                "Ravish": {"ids": [1292465], "classification": "tank_only", "tank_dmg_per_min": 5000.0},
                "Wrack": {"ids": [1316697], "classification": "strictly_avoidable", "non_tank_dmg_per_min": 400.0},
                "Hellfire (Rank 3)": {"ids": [11684], "classification": "strictly_avoidable", "non_tank_dmg_per_min": 200.0},
                "Aimed Shot (Rank 6)": {"ids": [20904], "classification": "strictly_avoidable", "non_tank_dmg_per_min": 225.0},
                "Auto Shot": {"ids": [75], "classification": "strictly_avoidable", "non_tank_dmg_per_min": 878.0},
                "Seal of Command": {"ids": [20424], "classification": "strictly_avoidable", "non_tank_dmg_per_min": 260.0},
            }
        }
        rules = mechanics_mod._merged_rules(cfg, baseline)
        names = {r["name"] for r in rules}
        self.assertEqual(names, {"Ravish", "Wrack"})

    def test_consumes_zone_flasks_and_slaying_potions(self):
        ws_cons = [
            {
                "name": "Flask of Natural Accuracy",
                "buff_id": 1293740,
                "category": "flask",
                "zone_stats": [{"zone_ids": [16597, 16871], "stats": {"hit": 20}}],
            },
            {
                "name": "Potion of Demon Slaying",
                "buff_id": 11406,
                "category": "potion",
                "mob_type_stats": [{"mob_types": [2], "mob_type_names": ["Demon"], "stats": {"ap": 180}}],
            },
        ]
        ref_cons = {
            "categories": {
                "flask": {"ids": [1293740], "name_exact": [], "name_contains": ["flask"]},
                "food": {"ids": [], "name_exact": [], "name_contains": ["well fed"]},
            },
            "excluded_buff_names": [],
            "role_expectations": {
                "melee_dps": {"want_flask_or_elixir": ["flask"], "want_food": False, "want_weapon_enchant": False}
            },
            "combat_consumables": [],
        }

        def _bundle(sim_zone, sim_enc, buffs):
            return {
                "ref_consumes": ref_cons,
                "ref_wowsims_consumables": ws_cons,
                "sim_zone": sim_zone,
                "sim_encounter": sim_enc,
                "manifest": {"zone": (sim_zone or {}).get("name") or "", "best_pull": {"fight": 1}},
                "total_boss_ms": 100_000,
                "boss_fights": [{"id": 1, "startTime": 0, "endTime": 100_000}],
                "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 100_000}},
                "abilities_by_id": {11406: "Potion of Demon Slaying"},
                "players": [{"id": 1, "name": "Rogue", "role": "dps", "subrole": "melee_dps", "spec": "Rogue-Combat", "gear": []}],
                "tables": {"player_buffs": {"1": buffs}, "healing": []},
                "best_pull": {"player_buffs": {"1": buffs}},
                "events": {"combatant_info": [], "consumable_casts": []},
            }

        # Matching zone flask & matching Demon slaying potion -> credited
        ok = consumes_mod.analyze(_bundle(
            {"id": 16871, "name": "The Barrow Deeps"},
            {"name": "Umbrinoth", "zone_id": 16871, "mob_type": 2, "mob_type_name": "Demon"},
            [
                {"guid": 1293740, "name": "Flask of Natural Accuracy", "totalUptime": 100_000, "totalUses": 1},
                {"guid": 11406, "name": "Potion of Demon Slaying", "totalUptime": 90_000, "totalUses": 1},
            ],
        ))
        p_ok = ok["players"][0]
        self.assertEqual(p_ok["zone_flasks_active"], ["Flask of Natural Accuracy"])
        self.assertEqual(p_ok["wrong_zone_flasks"], [])
        self.assertEqual(p_ok["slaying_potions_active"], ["Potion of Demon Slaying"])
        self.assertTrue(p_ok["best_has_flask_or_elix"])
        self.assertEqual(p_ok["missing"], [])

        # Wrong zone flask & wrong mob-type slaying potion -> flagged inactive
        bad = consumes_mod.analyze(_bundle(
            {"id": 2717, "name": "Molten Core"},
            {"name": "Ragnaros", "zone_id": 2717, "mob_type": 4, "mob_type_name": "Elemental"},
            [
                {"guid": 1293740, "name": "Flask of Natural Accuracy", "totalUptime": 100_000, "totalUses": 1},
                {"guid": 11406, "name": "Potion of Demon Slaying", "totalUptime": 90_000, "totalUses": 1},
            ],
        ))
        p_bad = bad["players"][0]
        self.assertEqual(p_bad["wrong_zone_flasks"], ["Flask of Natural Accuracy"])
        self.assertEqual(p_bad["wrong_mob_slaying_potions"], ["Potion of Demon Slaying"])
        self.assertFalse(p_bad["best_has_flask_or_elix"])
        self.assertTrue(any("inactive in Molten Core" in m for m in p_bad["missing"]))
        self.assertTrue(any("inactive vs Elemental" in m for m in p_bad["missing"]))

        # Verify repo reference resolvers normalize "Barrow Deeps" -> "The Barrow Deeps"
        z = common_mod.resolve_sim_zone("Barrow Deeps", os.path.join(ROOT, "reference"))
        self.assertIsNotNone(z)
        self.assertEqual(z["id"], 16871)
        e = common_mod.resolve_sim_encounter("Umbrinoth", os.path.join(ROOT, "reference"))
        self.assertIsNotNone(e)
        self.assertTrue(e["parry_haste"])

    def test_healing_sim_encounter_tank_flags(self):
        bundle = {
            "manifest": {"best_pull": {"fight": 1}},
            "total_boss_ms": 100_000,
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 100_000}},
            "is_encounter_scoped": True,
            "players": [
                {"id": 1, "name": "MainTank", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "is_tank": True, "is_healer": False},
            ],
            "players_by_id": {
                1: {"id": 1, "name": "MainTank", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "is_tank": True, "is_healer": False},
            },
            "players_by_name": {
                "MainTank": {"id": 1, "name": "MainTank", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "is_tank": True, "is_healer": False},
            },
            "sim_encounter": {
                "name": "Umbrinoth",
                "parry_haste": True,
                "can_crush": True,
                "min_base_damage": 4079.35,
                "swing_speed": 2.0,
                "healing_model": {"hps": 828.0},
            },
            "tables": {
                "healing": [],
                "damagetaken": [{"id": 1, "total": 150_000}],
                "healing_received": [{"id": 1, "total": 120_000, "overheal": 10_000, "sources": [{"name": "Healer", "total": 120_000}]}],
                "player_casts": {},
                "casts": [],
                "player_healing": {},
                "deaths": [{
                    "name": "MainTank",
                    "fight": 1,
                    "timestamp": 10_000,
                    "deathWindow": 3000,
                    "events": [
                        {"type": "damage", "timestamp": 7000, "ability": {"name": "Melee"}, "unmitigatedAmount": 5000, "mitigated": 2000, "hitType": 15},
                        {"type": "damage", "timestamp": 8100, "ability": {"name": "Melee"}, "unmitigatedAmount": 5000, "mitigated": 2000, "hitType": 1},
                    ],
                }],
            },
            "best_pull": {"healing": [], "damagetaken": [{"id": 1, "total": 150_000}], "healing_received": []},
            "events": {"dispels": []},
        }
        res = healing_mod.analyze(bundle)
        tank = res["tank_coverage"][0]
        flags_joined = " | ".join(tank["flags"])
        self.assertEqual(tank["parry_haste_spikes"], 1)
        self.assertIn("CRUSHING BLOWS", flags_joined)
        self.assertIn("PARRY HASTE EXPOSURE", flags_joined)
        self.assertIn("HIGH TANK DTPS", flags_joined)
        self.assertIn("LOW MITIGATION VS HEAVY HITTER", flags_joined)
        md = healing_mod.render_markdown(res)
        self.assertIn("WoWSims Tank Profile (Umbrinoth)", md)

    def test_is_deep_dive_encounter_and_priority_cap(self):
        clean = {
            "bundle": {"manifest": {"wipes": 0, "kills": 1}},
            "deaths": {"early_deaths_count": 0},
            "healing": {"tank_coverage": [{"flags": []}]},
            "mechanics": {"unified": [{"flagged": False}]},
        }
        self.assertFalse(analyze.is_deep_dive_encounter(clean))

        with_tank_flag = {
            **clean,
            "healing": {"tank_coverage": [{"flags": ["UNDER-HEALED"]}]},
        }
        self.assertTrue(analyze.is_deep_dive_encounter(with_tank_flag))

        with_mech_flag = {
            **clean,
            "mechanics": {"unified": [{"flagged": True, "ratio": 4.5}]},
        }
        self.assertTrue(analyze.is_deep_dive_encounter(with_mech_flag))

        routine_pos_flag = {
            **clean,
            "mechanics": {"unified": [{"flagged": True, "ratio": 1.5}]},
        }
        self.assertFalse(analyze.is_deep_dive_encounter(routine_pos_flag))

        # Top priorities drop individual prep rows and cap at 5 raid-wide causes
        enc_outs = [
            {
                "bundle": {"manifest": {"wipes": 2, "zone": "Hyjal"}, "encounter_id": 100 + i, "encounter_name": f"Boss {i}"},
                "deaths": {"early_deaths_count": 4, "zero_heal_slow_count": 2, "no_consume_slow_count": 1, "category_counts": {"starved": 4}},
                "wipes": {"kill_gap": {"fight": 1, "hp_left_pct": 2.0, "est_remaining_hp": 10000, "seconds_short": 5}},
                "mechanics": {"tank_swap": None, "unified": []},
                "healing": {"tank_coverage": []},
            }
            for i in range(6)
        ]
        root_out = {
            "consumes": {"players": [{"name": "Slacker", "best_has_flask_or_elix": False}]},
            "gear": {"players": [{"name": "Slacker", "missing_standard": ["a", "b", "c", "d"]}]},
            "performance": {"raid_debuffs": []},
        }
        prios = analyze.build_priority_rows(root_out, enc_outs)
        self.assertLessEqual(len(prios), 5)
        self.assertFalse(any(p["finding_type"] in ("missing_consumes", "missing_enchants") for p in prios))

    def test_consume_recommendations_and_temp_enchant_names(self):
        with open(os.path.join(ROOT, "reference", "consumes.json"), encoding="utf-8") as fh:
            ref_cons = json.load(fh)
        txt, icon = consumes_mod.format_consume_recommendation(
            "NO flask/elixirs all raid", "caster_dps", "Mage-Arcane", ref_cons
        )
        self.assertIn("Greater Arcane Elixir", txt)
        self.assertIn("Arcane Elixir", txt)
        self.assertIn("budget:", txt)
        self.assertEqual(icon, "Greater Arcane Elixir")

        # Spec override for Balance Druid secondary elixir + Crit Elixir (Elixir of the Owl)
        recs = consumes_mod.resolve_consume_recommendations(ref_cons, "caster_dps", "Druid-Balance")
        sec = next(r for r in recs if r["slot_key"] == "elixir_secondary")
        self.assertEqual(sec["bis_name"], "Elixir of Nature Power")
        self.assertEqual(sec["cheap_name"], "Arcane Elixir")
        crit = next(r for r in recs if r["slot_key"] == "elixir_crit")
        self.assertEqual(crit["bis_name"], "Elixir of the Owl")

        # Temp enchant ID 2626 resolves to Lesser Wizard Oil (not Temp#2626)
        bundle = {
            "ref_consumes": ref_cons,
            "total_boss_ms": 60000,
            "boss_fights": [{"id": 1, "startTime": 0, "endTime": 60000}],
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 60000}},
            "manifest": {"best_pull": {"fight": 1}},
            "tables": {"player_buffs": {}, "healing": []},
            "best_pull": {"player_buffs": {}},
            "events": {
                "combatant_info": [{
                    "sourceID": 1, "fight": 1,
                    "gear": [{"slot": 15, "temporaryEnchant": 2626}],
                    "auras": [],
                }],
                "consumable_casts": [],
            },
            "abilities_by_id": {},
            "players": [{"id": 1, "name": "Caster", "role": "dps", "subrole": "caster_dps", "spec": "Mage-Arcane"}],
        }
        res = consumes_mod.analyze(bundle)
        self.assertEqual(res["players"][0]["weapon_enchants"], ["Lesser Wizard Oil"])

    def test_consume_per_slot_and_buff_uptimes(self):
        with open(os.path.join(ROOT, "reference", "consumes.json"), encoding="utf-8") as fh:
            ref_cons = json.load(fh)
        with open(os.path.join(ROOT, "reference", "wowsims", "consumables.json"), encoding="utf-8") as fh:
            ref_ws_cons = json.load(fh)

        bundle = {
            "ref_consumes": ref_cons,
            "ref_wowsims_consumables": ref_ws_cons,
            "total_boss_ms": 100000,
            "boss_fights": [{"id": 1, "startTime": 0, "endTime": 100000}],
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 100000}},
            "manifest": {"best_pull": {"fight": 1}},
            "tables": {
                "player_buffs": {
                    # Balance Druid: Flask 96%, Arcane Elixir 30% (must NOT credit elixir_secondary!),
                    # no Nature Power, no Owl/2% crit
                    "1": [
                        {"guid": 17628, "name": "Supreme Power", "totalUptime": 96000, "totalUses": 10},
                        {"guid": 11390, "name": "Arcane Elixir", "totalUptime": 30000, "totalUses": 4},
                        {"guid": 1250948, "name": "Greater Mageblood Elixir", "totalUptime": 50000, "totalUses": 6},
                    ],
                    # Ele Shaman: switches Flasks (35% + 65% = 100%) and 2% crit elixirs (45% Mongoose + 40% Owl = 85%)
                    "2": [
                        {"guid": 17628, "name": "Supreme Power", "totalUptime": 35000, "totalUses": 5},
                        {"guid": 17627, "name": "Distilled Wisdom", "totalUptime": 65000, "totalUses": 7},
                        {"guid": 17539, "name": "Greater Arcane Elixir", "totalUptime": 50000, "totalUses": 6},
                        {"guid": 11390, "name": "Arcane Elixir", "totalUptime": 20000, "totalUses": 2},
                        {"guid": 1250972, "name": "Elixir of Nature Power", "totalUptime": 80000, "totalUses": 9},
                        {"guid": 17538, "name": "Elixir of the Mongoose", "totalUptime": 45000, "totalUses": 5},
                        {"guid": 1250940, "name": "Elixir of the Owl", "totalUptime": 40000, "totalUses": 4},
                    ],
                },
                "healing": [],
            },
            "best_pull": {"player_buffs": {}},
            "events": {"combatant_info": [], "consumable_casts": []},
            "abilities_by_id": {},
            "players": [
                {"id": 1, "name": "Boomy", "role": "dps", "subrole": "caster_dps", "spec": "Druid-Balance"},
                {"id": 2, "name": "Ele", "role": "dps", "subrole": "caster_dps", "spec": "Shaman-Elemental"},
            ],
        }
        res = consumes_mod.analyze(bundle)
        by_name = {p["name"]: p for p in res["players"]}

        boomy = by_name["Boomy"]
        self.assertEqual(boomy["slot_uptimes"], {
            "flask": 96.0,
            "elixir_primary": 30.0,
            "elixir_secondary": 0.0,
            "elixir_crit": 0.0,
        })
        self.assertTrue(any(b["name"] == "Supreme Power" and b["uptime_pct"] == 96.0 for b in boomy["buff_uptimes"]))

        ele = by_name["Ele"]
        self.assertEqual(ele["slot_uptimes"], {
            "flask": 100.0,
            "elixir_primary": 70.0,
            "elixir_secondary": 80.0,
            "elixir_crit": 85.0,
        })

    def test_raid_debuffs_comp_aware_and_trash_casters(self):
        ref_debuffs = {
            "debuffs": [
                {
                    "name": "Sunder / Expose Armor",
                    "category": "armor",
                    "icon_spell_id": 11597,
                    "ids": [11597],
                    "match_names": ["Sunder Armor", "Expose Armor"],
                    "cast_match_names": ["Sunder Armor", "Expose Armor"],
                    "required_classes": ["Warrior"],
                    "show_zero_for_classes": ["Warrior"],
                    "target_uptime_pct": 85,
                    "impact": "Armor shred",
                },
                {
                    "name": "Curse of Recklessness",
                    "category": "curse",
                    "icon_spell_id": 11717,
                    "ids": [11717],
                    "match_names": ["Curse of Recklessness"],
                    "cast_match_names": ["Curse of Recklessness"],
                    "required_classes": ["Warlock"],
                    "show_zero_for_classes": ["Warlock"],
                    "exclusive_group": "warlock_curse",
                    "group_class": "Warlock",
                    "target_uptime_pct": 80,
                    "impact": "Physical shred",
                },
                {
                    "name": "Curse of the Elements",
                    "category": "curse",
                    "icon_spell_id": 11722,
                    "ids": [11722],
                    "match_names": ["Curse of the Elements"],
                    "cast_match_names": ["Curse of the Elements"],
                    "required_classes": ["Warlock"],
                    "show_zero_for_classes": ["Warlock"],
                    "exclusive_group": "warlock_curse",
                    "group_class": "Warlock",
                    "optional_if_other_curse": True,
                    "target_uptime_pct": 80,
                    "impact": "Caster amp",
                },
                {
                    "name": "Judgement of Wisdom",
                    "category": "raid_utility",
                    "icon_spell_id": 20355,
                    "ids": [20355],
                    "match_names": ["Judgement of Wisdom"],
                    "required_classes": ["Paladin"],
                    "exclusive_group": "paladin_judgement",
                    "group_class": "Paladin",
                    "target_uptime_pct": 80,
                    "impact": "Mana sustain",
                },
                {
                    "name": "Judgement of the Crusader",
                    "category": "raid_utility",
                    "icon_spell_id": 20303,
                    "ids": [20303],
                    "match_names": ["Judgement of the Crusader"],
                    "required_classes": ["Paladin"],
                    "exclusive_group": "paladin_judgement",
                    "group_class": "Paladin",
                    "target_uptime_pct": 75,
                    "impact": "Holy amp",
                },
            ]
        }

        def _make_bundle(players, boss_casts, trash_casts=None, enemy_debuffs=None):
            has_trash = trash_casts is not None
            return {
                "players": players,
                "players_by_id": {p["id"]: p for p in players},
                "total_boss_ms": 120000,
                "boss_fights": [
                    {"id": 1, "startTime": 0, "endTime": 60000},
                    {"id": 2, "startTime": 100000, "endTime": 160000},
                ],
                "boss_fights_by_id": {
                    1: {"id": 1, "startTime": 0, "endTime": 60000},
                    2: {"id": 2, "startTime": 100000, "endTime": 160000},
                },
                "meaningful_trash_fights": [{"id": 10, "startTime": 60000, "endTime": 90000}],
                "total_trash_ms": 30000,
                "has_trash_data": has_trash,
                "manifest": {"best_pull": {"fight": 1}},
                "tables": {
                    "damagedone": [],
                    "healing": [],
                    "player_casts": boss_casts,
                    "casts": [],
                    "enemy_debuffs": enemy_debuffs or [],
                    "trash_player_casts": trash_casts or {},
                    "trash_enemy_debuffs": [],
                },
                "best_pull": {"damagedone": [], "healing": []},
                "events": {"deaths": [], "dispels": []},
                "rankings": {},
                "benchmark": {},
                "encounter_baseline": {},
                "ref_raid_debuffs": ref_debuffs,
                "is_encounter_scoped": False,
            }

        # Case 1: 0 Warlocks, 2 Warriors (one casts 0 sunders), trash archived
        players_no_lock = [
            {"id": 1, "name": "TankWar", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "subrole": "tank", "is_tank": True, "is_healer": False},
            {"id": 2, "name": "LazyWar", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps", "subrole": "melee_dps", "is_tank": False, "is_healer": False},
        ]
        res1 = perf_mod.analyze(_make_bundle(
            players_no_lock,
            boss_casts={"1": [{"guid": 11597, "name": "Sunder Armor (Rank 5)", "total": 20}]},
            trash_casts={"1": [{"guid": 11597, "name": "Sunder Armor (Rank 5)", "total": 5}]},
            enemy_debuffs=[{"guid": 11597, "name": "Sunder Armor (Rank 5)", "totalUses": 20, "bands": [{"startTime": 0, "endTime": 60000}, {"startTime": 100000, "endTime": 154000}]}],
        ))
        names1 = [d["name"] for d in res1["raid_debuffs"]]
        self.assertIn("Sunder / Expose Armor", names1)
        self.assertNotIn("Curse of Recklessness", names1)
        self.assertNotIn("Curse of the Elements", names1)
        sunder = next(d for d in res1["raid_debuffs"] if d["name"] == "Sunder / Expose Armor")
        self.assertAlmostEqual(sunder["uptime_pct"], 95.0)
        self.assertFalse(sunder["low"])
        self.assertEqual(sunder["boss_casts_total"], 20)
        self.assertEqual(sunder["boss_casts_per_pull"], 10.0)
        self.assertEqual(sunder["trash_casts_total"], 5)
        self.assertEqual(sunder["trash_casts_per_pull"], 5.0)
        casters_by_n = {c["name"]: c for c in sunder["casters"]}
        self.assertIn("LazyWar", casters_by_n)
        self.assertEqual(casters_by_n["LazyWar"]["boss_casts"], 0)
        self.assertEqual(casters_by_n["LazyWar"]["trash_casts"], 0)
        self.assertEqual(casters_by_n["TankWar"]["trash_casts"], 5)

        # Case 2: No trash data -> trash fields stay None (not 0)
        res2 = perf_mod.analyze(_make_bundle(
            players_no_lock,
            boss_casts={"1": [{"guid": 11597, "name": "Sunder Armor (Rank 5)", "total": 10}]},
            trash_casts=None,
        ))
        sunder2 = next(d for d in res2["raid_debuffs"] if d["name"] == "Sunder / Expose Armor")
        self.assertIsNone(sunder2["trash_casts_total"])
        self.assertIsNone(sunder2["trash_casts_per_pull"])
        self.assertIsNone(sunder2["casters"][0]["trash_casts"])

        # Case 3: 1 Warlock + 1 Paladin -> single curse & single judgement kept without flagging unused sibling
        players_solo = [
            {"id": 3, "name": "SoloLock", "class": "Warlock", "spec": "Warlock-Affliction", "role": "dps", "subrole": "caster_dps", "is_tank": False, "is_healer": False},
            {"id": 4, "name": "SoloPala", "class": "Paladin", "spec": "Paladin-Protection", "role": "tank", "subrole": "tank", "is_tank": True, "is_healer": False},
        ]
        res3 = perf_mod.analyze(_make_bundle(
            players_solo,
            boss_casts={"3": [{"guid": 11717, "name": "Curse of Recklessness (Rank 4)", "total": 12}]},
            enemy_debuffs=[
                {"guid": 11717, "name": "Curse of Recklessness (Rank 4)", "totalUses": 12, "bands": [{"startTime": 0, "endTime": 60000}, {"startTime": 100000, "endTime": 150000}]},
                {"guid": 20303, "name": "Judgement of the Crusader (Rank 6)", "totalUses": 15, "bands": [{"startTime": 0, "endTime": 60000}, {"startTime": 100000, "endTime": 155000}]},
            ],
        ))
        names3 = [d["name"] for d in res3["raid_debuffs"]]
        self.assertIn("Curse of Recklessness", names3)
        self.assertNotIn("Curse of the Elements", names3)
        self.assertIn("Judgement of the Crusader", names3)
        self.assertNotIn("Judgement of Wisdom", names3)


class TestMechanicFaultAttribution(unittest.TestCase):
    def _base_bundle(self, dt_evs, ec_evs=None, debuffs=None, dispels=None, pos_fights=None, total_fights=None):
        players = [
            {"id": 1, "name": "TankA", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "subrole": "tank", "is_tank": True, "is_healer": False},
            {"id": 2, "name": "TankB", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "subrole": "tank", "is_tank": True, "is_healer": False},
            {"id": 3, "name": "MeleeVictim", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps", "subrole": "melee_dps", "is_tank": False, "is_healer": False},
            {"id": 4, "name": "KiteFail", "class": "Paladin", "spec": "Paladin-Retribution", "role": "dps", "subrole": "melee_dps", "is_tank": False, "is_healer": False},
            {"id": 5, "name": "RangedFar", "class": "Mage", "spec": "Mage-Frost", "role": "dps", "subrole": "caster_dps", "is_tank": False, "is_healer": False},
        ]
        fids = total_fights or [10]
        boss_fights = [{"id": fid, "startTime": 1000, "endTime": 61000, "kill": fid == fids[-1]} for fid in fids]
        return {
            "manifest": {"code": "TEST", "zone": "Hyjal Summit", "kills": 1, "wipes": len(fids) - 1},
            "encounter_id": 3349,
            "encounter_name": "The Wild King",
            "best_fight_id": fids[-1],
            "boss_fights": boss_fights,
            "boss_fights_by_id": {f["id"]: f for f in boss_fights},
            "total_boss_ms": 60000 * len(fids),
            "players": players,
            "players_by_id": {p["id"]: p for p in players},
            "abilities_by_id": {1: "Melee", 1269508: "Detonate", 1269904: "Chain Lightning"},
            "encounter_cfg": None,
            "encounter_baseline": None,
            "tables": {
                "damagetaken": [],
                "damagedone_targets": [{"id": 153, "name": "Wild Spirit", "type": "NPC"}],
                "interrupts": [],
            },
            "best_pull": {"damagetaken": []},
            "events": {"debuffs": debuffs or [], "dispels": dispels or [], "deaths": []},
            "positioning": {
                "fights": pos_fights or [fids[-1]],
                "damage_taken": dt_evs,
                "enemy_casts": ec_evs or [],
                "friendly_casts": [],
            },
        }

    def test_trigger_unit_melee_and_fallback(self):
        from analyzers import faults as faults_mod
        from analyzers import positioning as pos_mod

        rule = {
            "name": "Detonate",
            "ids": {1269508},
            "fault_rule": {
                "type": "trigger_unit_melee",
                "trigger_npc_name": "Wild Spirit",
                "fixate_spell_id": 1327369,
                "window_ms": 500,
                "include_tanks": True,
                "metric_unit": "ghost_hits",
                "label_singular": "time hit by ghost",
                "label_plural": "times hit by ghost",
            },
        }
        dt_evs = [
            # Burst 1: KiteFail dodges Wild Spirit melee (amount=0) -> Detonate hits MeleeVictim + KiteFail
            {"fight": 10, "timestamp": 10000, "sourceID": 153, "targetID": 4, "abilityGameID": 1, "amount": 0, "hitType": 7},
            {"fight": 10, "timestamp": 10030, "sourceID": 153, "targetID": 3, "abilityGameID": 1269508, "amount": 3500},
            {"fight": 10, "timestamp": 10030, "sourceID": 153, "targetID": 4, "abilityGameID": 1269508, "amount": 3500},
            # Burst 2: no melee event, fallback to Fixate removedebuff on KiteFail
            {"fight": 10, "timestamp": 20000, "sourceID": 153, "targetID": 3, "abilityGameID": 1269508, "amount": 3400},
            # Unpaired lethal melee swing on TankA (no Detonate logged)
            {"fight": 10, "timestamp": 30000, "sourceID": 153, "targetID": 1, "abilityGameID": 1, "amount": 2800},
        ]
        debuffs = [
            {"fight": 10, "timestamp": 10030, "sourceID": 153, "sourceInstance": 1, "targetID": 4, "abilityGameID": 1327369, "type": "removedebuff"},
            {"fight": 10, "timestamp": 20010, "sourceID": 153, "sourceInstance": 2, "targetID": 4, "abilityGameID": 1327369, "type": "removedebuff"},
        ]
        bundle = self._base_bundle(dt_evs, debuffs=debuffs)
        pos_res = pos_mod.analyze(bundle)
        res = faults_mod.attribute_mechanic_faults(bundle, pos_res, rule)
        self.assertTrue(res["available"])
        self.assertEqual(res["total_faults"], 3)
        by_name = {r["name"]: r for r in res["by_player"]}
        self.assertEqual(by_name["KiteFail"]["fault_count"], 2)
        self.assertEqual(by_name["KiteFail"]["best_pull_faults"], 2)
        self.assertEqual(by_name["KiteFail"]["metric_label"], "2 times hit by ghost")
        self.assertEqual(by_name["TankA"]["fault_count"], 1)
        self.assertEqual(by_name["TankA"]["metric_label"], "1 time hit by ghost")
        self.assertNotIn("MeleeVictim", by_name)

        # Missing positioning -> unavailable (graceful fallback)
        bundle_no_pos = self._base_bundle([])
        bundle_no_pos["positioning"] = {}
        res_no_pos = faults_mod.attribute_mechanic_faults(bundle_no_pos, {"available": False}, rule)
        self.assertFalse(res_no_pos["available"])

    def test_chain_jump_attribution(self):
        from analyzers import faults as faults_mod
        from analyzers import positioning as pos_mod

        rule = {
            "name": "Chain Lightning",
            "ids": {1269904},
            "fault_rule": {
                "type": "chain_jump",
                "include_tanks": True,
                "metric_unit": "near_tank",
                "label_singular": "time near tank",
                "label_plural": "times near tank",
            },
        }
        ec_evs = [
            # Cast 1 on TankA -> jumps to TankB (resisted 0 dmg, 3 yd away!) -> RangedFar (15 yd, huge dmg)
            {"fight": 10, "timestamp": 10000, "type": "cast", "sourceID": 149, "targetID": 1, "abilityGameID": 1269904},
            # Cast 2 on external totem (150) -> lowest positive unmitigated is KiteFail
            {"fight": 10, "timestamp": 20000, "type": "cast", "sourceID": 149, "targetID": 150, "abilityGameID": 1269904},
            # Cast 3 single-target hit on TankA -> 0 faults
            {"fight": 10, "timestamp": 30000, "type": "cast", "sourceID": 149, "targetID": 1, "abilityGameID": 1269904},
        ]
        dt_evs = [
            {"fight": 10, "timestamp": 10020, "sourceID": 149, "targetID": 1, "abilityGameID": 1269904, "amount": 2200, "unmitigatedAmount": 3400, "x": 0, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 10020, "sourceID": 149, "targetID": 2, "abilityGameID": 1269904, "amount": 0, "unmitigatedAmount": 0, "x": 300, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 10020, "sourceID": 149, "targetID": 5, "abilityGameID": 1269904, "amount": 9000, "unmitigatedAmount": 12000, "x": 1500, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 20020, "sourceID": 149, "targetID": 4, "abilityGameID": 1269904, "amount": 3200, "unmitigatedAmount": 4200, "x": 100, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 20020, "sourceID": 149, "targetID": 5, "abilityGameID": 1269904, "amount": 7500, "unmitigatedAmount": 9000, "x": 1200, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 30020, "sourceID": 149, "targetID": 1, "abilityGameID": 1269904, "amount": 2100, "unmitigatedAmount": 3300, "x": 0, "y": 0, "mapID": 0},
        ]
        bundle = self._base_bundle(dt_evs, ec_evs=ec_evs)
        pos_res = pos_mod.analyze(bundle)
        res = faults_mod.attribute_mechanic_faults(bundle, pos_res, rule)
        self.assertTrue(res["available"])
        self.assertEqual(res["total_faults"], 2)
        by_name = {r["name"]: r for r in res["by_player"]}
        self.assertEqual(by_name["TankB"]["fault_count"], 1)
        self.assertEqual(by_name["TankB"]["avg_distance_yd"], 3.0)
        self.assertEqual(by_name["KiteFail"]["fault_count"], 1)
        self.assertNotIn("TankA", by_name)
        self.assertNotIn("RangedFar", by_name)

    def test_chain_jump_multi_id_and_exclude_tanks(self):
        from analyzers import faults as faults_mod
        from analyzers import positioning as pos_mod

        rule = {
            "name": "Emerald Lightning",
            "ids": {1270262, 1296416},
            "fault_rule": {
                "type": "chain_jump",
                "include_tanks": False,
                "metric_unit": "chain_jumps",
                "label_singular": "time chained lightning",
                "label_plural": "times chained lightning",
            },
        }
        # Secondary spell ID logs targetID=-1 at 0ms while primary logs real player target at -1ms
        ec_evs = [
            {"fight": 10, "timestamp": 10000, "type": "cast", "sourceID": 146, "targetID": -1, "abilityGameID": 1296416},
            {"fight": 10, "timestamp": 9999, "type": "cast", "sourceID": 146, "targetID": 5, "abilityGameID": 1270262},
        ]
        dt_evs = [
            {"fight": 10, "timestamp": 10000, "sourceID": 146, "targetID": 5, "abilityGameID": 1270262, "amount": 1800, "unmitigatedAmount": 1800, "x": 0, "y": 0, "mapID": 0},
            # TankA is closer (1 yd) but excluded via include_tanks=False
            {"fight": 10, "timestamp": 10000, "sourceID": 146, "targetID": 1, "abilityGameID": 1270262, "amount": 2200, "unmitigatedAmount": 2200, "x": 100, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 10000, "sourceID": 146, "targetID": 4, "abilityGameID": 1270262, "amount": 2600, "unmitigatedAmount": 2600, "x": 300, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 10000, "sourceID": 146, "targetID": 3, "abilityGameID": 1270262, "amount": 3800, "unmitigatedAmount": 3800, "x": 900, "y": 0, "mapID": 0},
        ]
        bundle = self._base_bundle(dt_evs, ec_evs=ec_evs)
        pos_res = pos_mod.analyze(bundle)
        res = faults_mod.attribute_mechanic_faults(bundle, pos_res, rule)
        self.assertTrue(res["available"])
        self.assertEqual(res["total_faults"], 1)
        ev = res["events"][0]
        self.assertEqual(ev["player_name"], "KiteFail")
        self.assertEqual(ev["primary_target"], "RangedFar")
        self.assertEqual(ev["evidence"], "cast_target+distance")
        self.assertEqual(ev["distance_yd"], 3.0)

    def test_debuff_splash_carrier_and_source_modes(self):
        from analyzers import faults as faults_mod
        from analyzers import positioning as pos_mod

        # Mode A: carrier_from_source=True (e.g. Kathris Fractured Soul)
        rule_src = {
            "name": "Fractured Soul",
            "ids": {1269557},
            "fault_rule": {
                "type": "debuff_splash",
                "blame": "carrier",
                "carrier_from_source": True,
                "include_tanks": True,
                "metric_unit": "raid_splashes",
                "label_singular": "time splashed raid",
                "label_plural": "times splashed raid",
            },
        }
        dt_src = [
            # Clean solo self-hit by RangedFar -> 0 faults
            {"fight": 10, "timestamp": 10000, "sourceID": 5, "targetID": 5, "abilityGameID": 1269557, "amount": 2000, "x": 5000, "y": 0, "mapID": 0},
            # KiteFail splashes MeleeVictim + RangedFar -> 1 fault, ally-only dmg
            {"fight": 10, "timestamp": 10000, "sourceID": 4, "targetID": 4, "abilityGameID": 1269557, "amount": 2000, "x": 0, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 10000, "sourceID": 4, "targetID": 3, "abilityGameID": 1269557, "amount": 2100, "x": 400, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 10000, "sourceID": 4, "targetID": 5, "abilityGameID": 1269557, "amount": 1900, "x": 700, "y": 0, "mapID": 0},
        ]
        b_src = self._base_bundle(dt_src)
        res_src = faults_mod.attribute_mechanic_faults(b_src, pos_mod.analyze(b_src), rule_src)
        self.assertTrue(res_src["available"])
        self.assertEqual(res_src["total_faults"], 1)
        by_name = {r["name"]: r for r in res_src["by_player"]}
        self.assertEqual(by_name["KiteFail"]["fault_count"], 1)
        self.assertEqual(by_name["KiteFail"]["raid_dmg_caused"], 4000)
        self.assertEqual(by_name["KiteFail"]["victims_total"], 2)
        self.assertEqual(by_name["KiteFail"]["avg_distance_yd"], 4.0)
        self.assertNotIn("RangedFar", by_name)
        self.assertNotIn("MeleeVictim", by_name)

        # Mode B: debuff_ids + match_source=True (simultaneous dual-boss expirations)
        rule_deb = {
            "name": "Out With a Bang",
            "ids": {1292406, 1292407, 1292397},
            "fault_rule": {
                "type": "debuff_splash",
                "blame": "carrier",
                "debuff_ids": [1292397, 1292407],
                "damage_ids": [1292406],
                "match_source": True,
                "debuff_name": "Out With a Bang",
                "include_tanks": True,
                "metric_unit": "raid_splashes",
                "label_singular": "time splashed raid",
                "label_plural": "times splashed raid",
            },
        }
        debuffs = [
            {"fight": 10, "timestamp": 15000, "sourceID": 94, "targetID": 5, "abilityGameID": 1292407, "type": "applydebuff"},
            {"fight": 10, "timestamp": 20000, "sourceID": 94, "targetID": 5, "abilityGameID": 1292407, "type": "removedebuff"},
            {"fight": 10, "timestamp": 15000, "sourceID": 95, "targetID": 4, "abilityGameID": 1292397, "type": "applydebuff"},
            {"fight": 10, "timestamp": 20000, "sourceID": 95, "targetID": 4, "abilityGameID": 1292397, "type": "removedebuff"},
        ]
        dt_deb = [
            # Boss 94 solo hit on RangedFar -> clean (0 faults)
            {"fight": 10, "timestamp": 20000, "sourceID": 94, "targetID": 5, "abilityGameID": 1292406, "amount": 1800, "x": 5000, "y": 0, "mapID": 0},
            # Boss 95 hit on KiteFail + MeleeVictim -> 1 fault on KiteFail
            {"fight": 10, "timestamp": 20000, "sourceID": 95, "targetID": 4, "abilityGameID": 1292406, "amount": 1800, "x": 0, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 20000, "sourceID": 95, "targetID": 3, "abilityGameID": 1292406, "amount": 1800, "x": 500, "y": 0, "mapID": 0},
        ]
        b_deb = self._base_bundle(dt_deb, debuffs=debuffs)
        res_deb = faults_mod.attribute_mechanic_faults(b_deb, pos_mod.analyze(b_deb), rule_deb)
        self.assertTrue(res_deb["available"])
        self.assertEqual(res_deb["total_faults"], 1)
        self.assertEqual(res_deb["events"][0]["player_name"], "KiteFail")
        self.assertEqual(res_deb["events"][0]["raid_dmg_caused"], 1800)
        self.assertEqual(res_deb["events"][0]["victims"], ["MeleeVictim"])

    def test_debuff_splash_dispeller_or_carrier(self):
        from analyzers import faults as faults_mod
        from analyzers import positioning as pos_mod

        rule = {
            "name": "Lunar Expulsion",
            "ids": {1270830},
            "fault_rule": {
                "type": "debuff_splash",
                "blame": "dispeller_or_carrier",
                "debuff_ids": [1270650],
                "damage_ids": [1270830],
                "debuff_name": "Lunar Fire",
                "include_tanks": True,
                "metric_unit": "raid_blasts",
                "label_singular": "time blew up raid",
                "label_plural": "times blew up raid",
            },
        }
        debuffs = [
            # 1) Clean solo dispel on TankA -> 0 faults
            {"fight": 10, "timestamp": 10000, "sourceID": 39, "targetID": 1, "abilityGameID": 1270650, "type": "applydebuff"},
            {"fight": 10, "timestamp": 14000, "sourceID": 39, "targetID": 1, "abilityGameID": 1270650, "type": "removedebuff"},
            # 2) Dispel in raid on TankA by RangedFar -> blames RangedFar
            {"fight": 10, "timestamp": 20000, "sourceID": 39, "targetID": 1, "abilityGameID": 1270650, "type": "applydebuff"},
            {"fight": 10, "timestamp": 23500, "sourceID": 39, "targetID": 1, "abilityGameID": 1270650, "type": "removedebuff"},
            # 3) Expired untouched on TankB inside raid -> blames TankB
            {"fight": 10, "timestamp": 30000, "sourceID": 39, "targetID": 2, "abilityGameID": 1270650, "type": "applydebuff"},
            {"fight": 10, "timestamp": 45000, "sourceID": 39, "targetID": 2, "abilityGameID": 1270650, "type": "removedebuff"},
        ]
        dispels = [
            {"fight": 10, "timestamp": 14000, "sourceID": 3, "targetID": 1, "extraAbilityGameID": 1270650},
            {"fight": 10, "timestamp": 23500, "sourceID": 5, "targetID": 1, "extraAbilityGameID": 1270650},
        ]
        dt_evs = [
            # Clean solo
            {"fight": 10, "timestamp": 14010, "sourceID": 39, "targetID": 1, "abilityGameID": 1270830, "amount": 2500, "x": 0, "y": 0, "mapID": 0},
            # Dispel in raid
            {"fight": 10, "timestamp": 23510, "sourceID": 39, "targetID": 1, "abilityGameID": 1270830, "amount": 2500, "x": 0, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 23510, "sourceID": 39, "targetID": 3, "abilityGameID": 1270830, "amount": 3000, "x": 200, "y": 0, "mapID": 0},
            # Expired in raid
            {"fight": 10, "timestamp": 45010, "sourceID": 39, "targetID": 2, "abilityGameID": 1270830, "amount": 2500, "x": 0, "y": 0, "mapID": 0},
            {"fight": 10, "timestamp": 45010, "sourceID": 39, "targetID": 4, "abilityGameID": 1270830, "amount": 2800, "x": 600, "y": 0, "mapID": 0},
        ]
        b = self._base_bundle(dt_evs, debuffs=debuffs, dispels=dispels)
        res = faults_mod.attribute_mechanic_faults(b, pos_mod.analyze(b), rule)
        self.assertTrue(res["available"])
        self.assertEqual(res["total_faults"], 2)
        ev_dis, ev_exp = res["events"]
        self.assertEqual(ev_dis["player_name"], "RangedFar")
        self.assertEqual(ev_dis["evidence"], "dispel_in_raid")
        self.assertEqual(ev_dis["primary_target"], "TankA")
        self.assertIn("3.5s", ev_dis["detail"])
        self.assertEqual(ev_exp["player_name"], "TankB")
        self.assertEqual(ev_exp["evidence"], "expired_in_raid")
        self.assertEqual(ev_exp["primary_target"], "TankB")
        self.assertIn("15.0s", ev_exp["detail"])

    def test_real_archive_fault_attribution(self):
        data_root = os.path.join(ROOT, "data")
        if not os.path.isdir(data_root):
            self.skipTest("data/ archive not present")

        # 1) 3341 Anara Chillwind (LaRBjCkPzcYJXM43): 4 faults (Bauern Milch x2 dispels, Green Ka x1, Arnok Uruk x1)
        if os.path.isdir(os.path.join(data_root, "LaRBjCkPzcYJXM43", "encounters", "3341")):
            b = common_mod.load_encounter_bundle("LaRBjCkPzcYJXM43", 3341)
            mech = mechanics_mod.analyze(b, pos_mod.analyze(b))
            le = next(r for r in mech["unified"] if r["ability"] == "Lunar Expulsion")
            self.assertEqual(le["attribution_mode"], "fault")
            self.assertEqual(le["fault_count_total"], 4)
            by_name = {o["name"]: o["fault_count"] for o in le["offenders"]}
            self.assertEqual(by_name.get("Bauern Milch"), 2)
            self.assertEqual(by_name.get("Green Ka"), 1)
            self.assertEqual(by_name.get("Arnok Uruk"), 1)
            self.assertNotIn("Iron Mîke", by_name)
            self.assertIsNotNone(mech["dispel"])
            self.assertEqual(mech["dispel"]["ability"], "Lunar / Umbral Mark")
            self.assertGreaterEqual(mech["dispel"]["dispels"], 44)
            self.assertGreater(mech["dispel"]["too_slow_count"], 0)

        # 2) 3341 Anara Chillwind (zQW3hKHanc4m2vN6): 0 faults and NOT flagged
        if os.path.isdir(os.path.join(data_root, "zQW3hKHanc4m2vN6", "encounters", "3341")):
            b = common_mod.load_encounter_bundle("zQW3hKHanc4m2vN6", 3341)
            mech = mechanics_mod.analyze(b, pos_mod.analyze(b))
            le = next(r for r in mech["unified"] if r["ability"] == "Lunar Expulsion")
            self.assertEqual(le["attribution_mode"], "fault")
            self.assertEqual(le["fault_count_total"], 0)
            self.assertFalse(le["flagged"])

        # 3) 3348 Nythus (zQW3hKHanc4m2vN6): 5 Emerald Lightning chain faults; Qwerty Bane = 0
        if os.path.isdir(os.path.join(data_root, "zQW3hKHanc4m2vN6", "encounters", "3348")):
            b = common_mod.load_encounter_bundle("zQW3hKHanc4m2vN6", 3348)
            mech = mechanics_mod.analyze(b, pos_mod.analyze(b))
            el = next(r for r in mech["unified"] if r["ability"] == "Emerald Lightning")
            self.assertEqual(el["attribution_mode"], "fault")
            self.assertEqual(el["fault_count_total"], 5)
            by_name = {o["name"]: o["fault_count"] for o in el["offenders"]}
            self.assertNotIn("Qwerty Bane", by_name)

        # 4) 3346 Kathris (zQW3hKHanc4m2vN6): Fractured Soul blames Evo/Qwerty/Kenpachi, not Mugisan/Arthas
        if os.path.isdir(os.path.join(data_root, "zQW3hKHanc4m2vN6", "encounters", "3346")):
            b = common_mod.load_encounter_bundle("zQW3hKHanc4m2vN6", 3346)
            mech = mechanics_mod.analyze(b, pos_mod.analyze(b))
            fs = next(r for r in mech["unified"] if r["ability"] == "Fractured Soul")
            self.assertEqual(fs["attribution_mode"], "fault")
            self.assertGreater(fs["fault_count_total"], 0)
            by_name = {o["name"]: o["fault_count"] for o in fs["offenders"]}
            self.assertIn("Evo Godslayer", by_name)
            self.assertIn("Qwerty Bane", by_name)
            self.assertIn("Kenpachi Zaaraki", by_name)
            self.assertNotIn("Mugisan Xii", by_name)
            self.assertNotIn("Arthas Lichtschwur", by_name)

        # 5) 3485 Ravus and Darlissa (ZwGK8Ba6CNmJxYWv): Out With a Bang blames Bauern Milch x2
        if os.path.isdir(os.path.join(data_root, "ZwGK8Ba6CNmJxYWv", "encounters", "3485")):
            b = common_mod.load_encounter_bundle("ZwGK8Ba6CNmJxYWv", 3485)
            mech = mechanics_mod.analyze(b, pos_mod.analyze(b))
            owb = next(r for r in mech["unified"] if r["ability"] == "Out With a Bang")
            self.assertEqual(owb["attribution_mode"], "fault")
            self.assertEqual(owb["fault_count_total"], 2)
            by_name = {o["name"]: o["fault_count"] for o in owb["offenders"]}
            self.assertEqual(by_name, {"Bauern Milch": 2})

    def test_multi_dispel_per_mechanic_rules(self):
        bundle = {
            "encounter_id": 9999,
            "encounter_name": "Dual Dispel Boss",
            "encounter_cfg": {
                "name": "Dual Dispel Boss",
                "mechanics": [
                    {
                        "name": "Alpha Mark",
                        "ids": [101],
                        "classification": "spread_positioning",
                        "mechanic_kind": "dispel_drops_hazard",
                        "dispel": {
                            "school": "Magic",
                            "too_fast_s": 2.0,
                            "too_slow_s": 8.0,
                            "on_dispel": "Drops Alpha hazard",
                        },
                    },
                    {
                        "name": "Beta Curse",
                        "ids": [202],
                        "classification": "spread_or_mitigatable",
                        "mechanic_kind": "raid_dot",
                        "dispel": {
                            "school": "Curse",
                            "too_fast_s": 0.0,
                            "too_slow_s": 10.0,
                            "on_dispel": "Prevents MC",
                        },
                    },
                ],
            },
            "encounter_baseline": None,
            "players_by_id": {
                1: {"id": 1, "name": "Healer", "role": "healer", "spec": "Priest-Holy", "is_tank": False},
                2: {"id": 2, "name": "Mage", "role": "dps", "spec": "Mage-Frost", "is_tank": False},
            },
            "boss_fights": [{"id": 1}],
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 60000}},
            "total_boss_ms": 60000,
            "tables": {"damagetaken": [], "interrupts": []},
            "best_pull": {"damagetaken": []},
            "add_switches": {},
            "events": {
                "debuffs": [
                    {"fight": 1, "timestamp": 10000, "targetID": 2, "abilityGameID": 101, "type": "applydebuff"},
                    {"fight": 1, "timestamp": 20000, "targetID": 2, "abilityGameID": 101, "type": "applydebuff"},
                    {"fight": 1, "timestamp": 15000, "targetID": 1, "abilityGameID": 202, "type": "applydebuff"},
                ],
                "dispels": [
                    {"fight": 1, "timestamp": 11000, "sourceID": 1, "targetID": 2, "extraAbilityGameID": 101},
                    {"fight": 1, "timestamp": 24000, "sourceID": 1, "targetID": 2, "extraAbilityGameID": 101},
                    {"fight": 1, "timestamp": 17000, "sourceID": 2, "targetID": 1, "extraAbilityGameID": 202},
                ],
                "deaths": [],
            },
        }
        res = mechanics_mod.analyze(bundle)
        self.assertEqual(len(res["dispels"]), 2)
        by_ab = {d["ability"]: d for d in res["dispels"]}
        self.assertEqual(by_ab["Alpha Mark"]["school"], "Magic")
        self.assertEqual(by_ab["Alpha Mark"]["too_fast_count"], 1)
        self.assertEqual(by_ab["Alpha Mark"]["good_window_count"], 1)
        self.assertEqual(by_ab["Beta Curse"]["school"], "Curse")
        self.assertEqual(by_ab["Beta Curse"]["dispels"], 1)
        self.assertEqual(res["dispel"]["ability"], "Alpha Mark")
        md = mechanics_mod.render_markdown(res)
        self.assertIn("Dispel Discipline: Alpha Mark [Magic]", md)
        self.assertIn("Dispel Discipline: Beta Curse [Curse]", md)

        # Real archive: 3341 Anara exposes separate per-mechanic dispel entries + legacy fallback
        data_root = os.path.join(ROOT, "data")
        if os.path.isdir(os.path.join(data_root, "LaRBjCkPzcYJXM43", "encounters", "3341")):
            b = common_mod.load_encounter_bundle("LaRBjCkPzcYJXM43", 3341)
            mech = mechanics_mod.analyze(b, pos_mod.analyze(b))
            names = {d["ability"] for d in mech["dispels"]}
            self.assertTrue({"Lunar Mark", "Umbral Mark", "Lunar Fire", "Umbral Fire"}.issubset(names))
            self.assertEqual(mech["dispel"]["ability"], "Lunar / Umbral Mark")

    def test_probe_causal_links_unfiltered(self):
        import discover_encounter as disc_mod

        # Synthetic: +0ms enemy_cast spawn AND +2000ms delayed damage_taken tick, plus random noise
        bundle = {
            "encounter_cfg": {
                "mechanics": [
                    {
                        "name": "Void Mark",
                        "ids": [5001],
                        "triggers": [{"event": "on_dispel", "target": "Void Hole", "target_kind": "hazard"}],
                    },
                    {"name": "Void Hole", "ids": [5002]},
                ]
            },
            "encounter_baseline": None,
            "players_by_id": {1: {"id": 1, "name": "A"}, 2: {"id": 2, "name": "B"}},
            "tables": {"damagetaken": [], "dispels": []},
            "positioning": {
                "enemy_casts": [
                    {"fight": 1, "timestamp": 10000, "abilityGameID": 5002, "type": "cast"},
                    {"fight": 1, "timestamp": 20010, "abilityGameID": 5002, "type": "cast"},
                    {"fight": 1, "timestamp": 30005, "abilityGameID": 5002, "type": "cast"},
                    # Random noise with wildly varying deltas (IQR > 600)
                    {"fight": 1, "timestamp": 10500, "abilityGameID": 9999, "type": "cast"},
                    {"fight": 1, "timestamp": 24000, "abilityGameID": 9999, "type": "cast"},
                ],
                "damage_taken": [
                    {"fight": 1, "timestamp": 12000, "abilityGameID": 5002, "targetID": 1},
                    {"fight": 1, "timestamp": 22050, "abilityGameID": 5002, "targetID": 2},
                    {"fight": 1, "timestamp": 32020, "abilityGameID": 5002, "targetID": 1},
                ],
            },
            "events": {
                "dispels": [
                    {"fight": 1, "timestamp": 10000, "targetID": 1, "extraAbilityGameID": 5001},
                    {"fight": 1, "timestamp": 20000, "targetID": 2, "extraAbilityGameID": 5001},
                    {"fight": 1, "timestamp": 30000, "targetID": 1, "extraAbilityGameID": 5001},
                ],
                "debuffs": [],
            },
        }
        links = disc_mod.probe_causal_links(bundle)
        keys = {(lk["trigger_event"], lk["source_name"], lk["channel"], lk["target_name"]) for lk in links}
        self.assertIn(("on_dispel", "Void Mark", "enemy_cast", "Void Hole"), keys)
        self.assertIn(("on_dispel", "Void Mark", "damage_taken", "Void Hole"), keys)
        self.assertFalse(any(lk["target_id"] == 9999 for lk in links))
        cast_lk = next(lk for lk in links if lk["channel"] == "enemy_cast")
        self.assertTrue(cast_lk["in_config"])

        # Real archive check: LaRBjCkPzcYJXM43 3341 detects Anara Marks + Expulsions
        if os.path.isdir(os.path.join(ROOT, "data", "LaRBjCkPzcYJXM43", "encounters", "3341")):
            b = common_mod.load_encounter_bundle("LaRBjCkPzcYJXM43", 3341)
            real_links = disc_mod.probe_causal_links(b)
            pairs = {(lk["trigger_event"], lk["source_name"], lk["target_name"]) for lk in real_links}
            self.assertIn(("on_dispel", "Lunar Mark", "Collapsing Star"), pairs)
            self.assertIn(("on_dispel", "Umbral Mark", "Umbral Collapse"), pairs)
            self.assertIn(("on_dispel", "Lunar Fire", "Lunar Expulsion"), pairs)
            self.assertIn(("on_dispel", "Umbral Fire", "Umbral Expulsion"), pairs)

    def test_player_action_table_fault_labels_kinds_and_fast_dispels(self):
        import analyze as analyze_mod

        root_out = {
            "bundle": {
                "players": [
                    {"name": "Kiter", "class": "Mage", "spec": "Mage-Frost", "role": "dps"},
                    {"name": "Raider", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps"},
                    {"name": "Dispeller", "class": "Priest", "spec": "Priest-Holy", "role": "healer"},
                ],
                "ref_consumes": {},
            },
            "consumes": {"players": []},
            "gear": {"players": []},
            "performance": {"dps": [], "tanks": [], "healers": []},
        }
        enc_out = {
            "bundle": {"manifest": {"wipes": 2}},
            "wipes": {"early_by_player": []},
            "mechanics": {
                "tank_swap": {},
                "unified": [
                    {
                        "ability": "Detonate",
                        "flagged": True,
                        "attribution_mode": "fault",
                        "fault_type": "trigger_unit_melee",
                        "mechanic_kind": "fixate_add",
                        "classification": "spread_or_mitigatable",
                        "spread_yards": None,
                        "offenders": [
                            {
                                "name": "Kiter",
                                "fault_count": 3,
                                "raid_dmg_caused": 28000,
                                "total": 28000,
                                "metric_label": "3 times hit by ghost",
                            }
                        ],
                    },
                    {
                        "ability": "Lunar Venting",
                        "flagged": True,
                        "attribution_mode": "damage_taken",
                        "fault_type": "",
                        "mechanic_kind": "raid_aoe",
                        "classification": "unavoidable_raid",
                        "offenders": [{"name": "Raider", "total": 25000}],
                    },
                    {
                        "ability": "Lunar Rage",
                        "flagged": True,
                        "attribution_mode": "damage_taken",
                        "fault_type": "",
                        "mechanic_kind": "boss_aura",
                        "classification": "spread_or_mitigatable",
                        "offenders": [{"name": "Raider", "total": 20000}],
                    },
                    {
                        "ability": "Umbral Mark",
                        "flagged": True,
                        "attribution_mode": "damage_taken",
                        "fault_type": "",
                        "mechanic_kind": "dispel_drops_hazard",
                        "classification": "spread_or_mitigatable",
                        "offenders": [{"name": "Raider", "total": 15000}],
                    },
                ],
                "dispels": [
                    {
                        "ability": "Umbral Mark",
                        "too_fast_s": 2.0,
                        "fast_dispellers": [("Dispeller", 2), ("Raider", 1)],
                    }
                ],
                "dispel": None,
            },
        }
        rows = {r["player_name"]: r for r in analyze_mod.build_player_action_rows(root_out, [enc_out])}
        self.assertEqual(rows["Kiter"]["gaps"][0]["text"], "Detonate (3 times hit by ghost)")
        self.assertEqual(rows["Kiter"]["fix"], "Kite chasing add to prevent Detonate")
        self.assertEqual(rows["Raider"]["gaps"][0]["kind"], "clean")
        self.assertEqual(rows["Dispeller"]["gaps"][0]["kind"], "dispel")
        self.assertEqual(rows["Dispeller"]["gaps"][0]["text"], "Fast dispel on Umbral Mark (2x <2s)")
        self.assertEqual(rows["Dispeller"]["fix"], "Wait >=2s before dispelling Umbral Mark")

        # Real archive verification
        data_root = os.path.join(ROOT, "data")
        if os.path.isdir(os.path.join(data_root, "zQW3hKHanc4m2vN6")):
            r_out, e_outs = analyze_mod.run_multi("zQW3hKHanc4m2vN6")
            pa = {r["player_name"]: r for r in analyze_mod.build_player_action_rows(r_out, e_outs)}
            self.assertIn("times hit by ghost", pa["Nyuki One"]["gaps"][0]["text"])
            self.assertIn("times near tank", pa["Nahato Zz"]["gaps"][0]["text"])
            self.assertFalse(any("Umbral Mark (" in g["text"] for g in pa["Arthas Lichtschwur"]["gaps"]))
            self.assertFalse(any("Lunar Rage" in g["text"] for g in pa["Agnes Sunflame"]["gaps"]))
        if os.path.isdir(os.path.join(data_root, "LaRBjCkPzcYJXM43")):
            r_out, e_outs = analyze_mod.run_multi("LaRBjCkPzcYJXM43")
            pa = {r["player_name"]: r for r in analyze_mod.build_player_action_rows(r_out, e_outs)}
            self.assertIn("times blew up raid", pa["Bauern Milch"]["gaps"][0]["text"])
            self.assertEqual(pa["Bauern Milch"]["fix"], "Move clear of raid before dispelling Lunar Expulsion")
            self.assertFalse(any("Lunar Venting" in g["text"] for g in pa["Iron Mîke"]["gaps"]))


class UtilityRaidBuffsTests(unittest.TestCase):
    def _ref_cd(self) -> dict:
        with open(os.path.join(ROOT, "reference", "cooldowns.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def _run(
        self,
        players: list[dict],
        pbuffs: dict,
        total_boss_ms: int = 100000,
        ci: list | None = None,
        deaths: list | None = None,
        ws_buffs: dict | None = None,
    ) -> dict[str, dict]:
        bundle = {
            "players": players,
            "players_by_id": {p["id"]: p for p in players},
            "total_boss_ms": total_boss_ms,
            "boss_fights": [{"id": 1, "startTime": 0, "endTime": total_boss_ms}],
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": total_boss_ms}},
            "ref_cooldowns": self._ref_cd(),
            "ref_wowsims_buffs": ws_buffs if ws_buffs is not None else common_mod.load_wowsims_buffs(),
            "tables": {"player_buffs": pbuffs, "player_casts": {}, "casts": []},
            "events": {"combatant_info": ci or [], "deaths": deaths or []},
        }
        res = utility_mod.analyze(bundle)
        return {rb["name"]: rb for rb in res["raid_buffs"]}

    def test_ranked_matching_potion_exclusion_and_aspect_kind(self):
        players = [
            {"id": 1, "name": "Pri", "class": "Priest", "spec": "Priest-Holy", "role": "healer", "subrole": "healer"},
            {"id": 2, "name": "Dru", "class": "Druid", "spec": "Druid-Restoration", "role": "healer", "subrole": "healer"},
            {"id": 3, "name": "Mag", "class": "Mage", "spec": "Mage-Arcane", "role": "dps", "subrole": "caster_dps"},
            {"id": 4, "name": "Pal", "class": "Paladin", "spec": "Paladin-Holy", "role": "healer", "subrole": "healer"},
            {"id": 5, "name": "War", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps", "subrole": "melee_dps"},
            {"id": 6, "name": "Hun", "class": "Hunter", "spec": "Hunter-BeastMastery", "role": "dps", "subrole": "ranged_physical"},
            {"id": 7, "name": "Rog", "class": "Rogue", "spec": "Rogue-Combat", "role": "dps", "subrole": "melee_dps"},
        ]
        def aura(name: str, gid: int, up: int = 90000, uses: int = 2) -> dict:
            return {"name": name, "guid": gid, "totalUptime": up, "totalUses": uses}

        pbuffs = {}
        for p in players:
            lst = [
                aura("Prayer of Fortitude (Rank 2)", 21564),
                aura("Gift of the Wild (Rank 2)", 21850),
                aura("Aspect of the Wild (Rank 2)", 20190, up=30000, uses=5),
                aura("Shadow Protection", 17548, up=15000, uses=1),  # Greater Shadow Protection Potion
            ]
            if p["class"] not in ("Warrior", "Rogue"):
                lst.append(aura("Arcane Intellect (Rank 5)", 10157))
                lst.append(aura("Divine Spirit (Rank 4)", 27841))
                lst.append(aura("Greater Blessing of Wisdom (Rank 1)", 25894))
            else:
                lst.append(aura("Greater Blessing of Might (Rank 1)", 25782))
            if p["class"] == "Hunter":
                lst.append(aura("Greater Blessing of Might (Rank 1)", 25782))
            if p["class"] == "Warrior":
                lst.append(aura("Battle Shout (Rank 6)", 11551, up=85000, uses=6))
            pbuffs[str(p["id"])] = lst

        out = self._run(players, pbuffs)
        for nm in ("Power Word: Fortitude", "Mark of the Wild", "Arcane Intellect", "Divine Spirit", "Blessing of Wisdom", "Blessing of Might"):
            self.assertIn(nm, out)
            self.assertEqual(out[nm]["coverage_pct"], 100.0, nm)
            self.assertEqual(out[nm]["missing"], [], nm)
            self.assertEqual(out[nm]["low"], [], nm)
        self.assertNotIn("Shadow Protection", out)  # potion guid=17548 excluded
        self.assertNotIn("Blessing of Might / Battle Shout", out)
        # Rogue has 0 Battle Shout uses -> inferred NOT in Warrior's party -> only Warrior checked!
        self.assertEqual(out["Battle Shout"]["eligible"], 1)
        self.assertEqual(out["Battle Shout"]["missing"], [])
        self.assertEqual(out["Battle Shout"]["low"], [])
        self.assertEqual(out["Aspect of the Wild"]["kind"], "long_buff")
        self.assertEqual(out["Aspect of the Wild"]["low"], [])

        # Rogue with only 1 stray Battle Shout when Warrior has 6 uses -> still excluded from Warrior group
        pbuffs["7"].append(aura("Battle Shout (Rank 6)", 11551, up=5000, uses=1))
        out_stray = self._run(players, pbuffs)
        self.assertEqual(out_stray["Battle Shout"]["eligible"], 1)

        # Alive-time denominator: Warrior dies at 50s with 40s Battle Shout -> 80% alive uptime (NOT 40%)
        pbuffs["5"] = [
            aura("Prayer of Fortitude (Rank 2)", 21564),
            aura("Gift of the Wild (Rank 2)", 21850),
            aura("Greater Blessing of Might (Rank 1)", 25782),
            aura("Battle Shout (Rank 6)", 11551, up=40000, uses=6),
        ]
        out_alive = self._run(players, pbuffs, deaths=[{"fight": 1, "targetID": 5, "timestamp": 50000}])
        self.assertEqual(out_alive["Battle Shout"]["low"], [])
        self.assertAlmostEqual(out_alive["Battle Shout"]["avg_uptime_pct"], 80.0)

        # Shadow Resistance Aura (from wowsims resistance_groups) counts as Shadow Protection
        pbuffs["1"].append(aura("Shadow Resistance Aura (Rank 3)", 19896, up=50000, uses=1))
        # Camp First Aid Kit counts as Fortitude (NOT Arcane Intellect!)
        pbuffs["3"] = [a for a in pbuffs["3"] if "Fortitude" not in a["name"]] + [aura("First Aid Kit", 1230124, up=50000, uses=1)]
        out2 = self._run(players, pbuffs)
        self.assertIn("Shadow Protection", out2)
        self.assertEqual(out2["Shadow Protection"]["covered"], 1)
        self.assertEqual(out2["Power Word: Fortitude"]["missing"], [])
        self.assertEqual(out2["Arcane Intellect"]["coverage_pct"], 100.0)

    def test_paladin_blessing_capacity_1_2_3_paladins(self):
        def aura(name: str, gid: int) -> dict:
            return {"name": name, "guid": gid, "totalUptime": 90000, "totalUses": 1}

        # 1 Paladin: Rogue=Might, Tank=Kings, Priest=Wisdom -> 100% no false misses; Mage=none -> flagged missing
        players_1 = [
            {"id": 1, "name": "Pal1", "class": "Paladin", "spec": "Paladin-Protection", "role": "tank", "subrole": "tank"},
            {"id": 2, "name": "Rog", "class": "Rogue", "spec": "Rogue-Combat", "role": "dps", "subrole": "melee_dps"},
            {"id": 3, "name": "Pri", "class": "Priest", "spec": "Priest-Holy", "role": "healer", "subrole": "healer"},
            {"id": 4, "name": "Mag", "class": "Mage", "spec": "Mage-Frost", "role": "dps", "subrole": "caster_dps"},
        ]
        pbuffs_1 = {
            "1": [aura("Blessing of Kings", 20217)],
            "2": [aura("Blessing of Might (Rank 6)", 19838)],
            "3": [aura("Blessing of Wisdom (Rank 5)", 19854)],
            "4": [],
        }
        out1 = self._run(players_1, pbuffs_1)
        self.assertEqual(out1["Blessing of Kings"]["missing"], ["Mag"])
        self.assertEqual(out1["Blessing of Wisdom"]["missing"], ["Mag"])
        self.assertEqual(out1["Blessing of Might"]["missing"], [])
        self.assertEqual(out1["Blessing of Might"]["coverage_pct"], 100.0)

        # 2 Paladins: Hunter has Kings + Wisdom (full -> NOT missing Might even if Warrior is present, because they stack!)
        players_2 = [
            {"id": 1, "name": "Pal1", "class": "Paladin", "spec": "Paladin-Holy", "role": "healer", "subrole": "healer"},
            {"id": 2, "name": "Pal2", "class": "Paladin", "spec": "Paladin-Retribution", "role": "dps", "subrole": "melee_dps"},
            {"id": 3, "name": "Hun", "class": "Hunter", "spec": "Hunter-BeastMastery", "role": "dps", "subrole": "ranged_physical"},
            {"id": 6, "name": "Rog", "class": "Rogue", "spec": "Rogue-Combat", "role": "dps", "subrole": "melee_dps"},
            {"id": 4, "name": "War", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps", "subrole": "melee_dps"},
        ]
        pbuffs_2 = {
            "1": [aura("Greater Blessing of Kings", 25898), aura("Greater Blessing of Wisdom (Rank 1)", 25894)],
            "2": [aura("Greater Blessing of Kings", 25898), aura("Greater Blessing of Wisdom (Rank 1)", 25894)],
            "3": [aura("Greater Blessing of Kings", 25898), aura("Greater Blessing of Wisdom (Rank 1)", 25894)],
            "6": [aura("Greater Blessing of Kings", 25898), aura("Greater Blessing of Might (Rank 1)", 25782)],
            "4": [aura("Greater Blessing of Kings", 25898), aura("Battle Shout (Rank 6)", 11551)],
        }
        out2 = self._run(players_2, pbuffs_2)
        self.assertEqual(out2["Blessing of Might"]["missing"], ["War"])

        # 3 Paladins: Hunter with only Kings + Wisdom IS flagged missing Might
        players_3 = players_2 + [
            {"id": 5, "name": "Pal3", "class": "Paladin", "spec": "Paladin-Protection", "role": "tank", "subrole": "tank"},
        ]
        pbuffs_3 = dict(pbuffs_2)
        pbuffs_3["5"] = [aura("Greater Blessing of Kings", 25898)]
        out3 = self._run(players_3, pbuffs_3)
        self.assertIn("Hun", out3["Blessing of Might"]["missing"])

    def test_real_archive_raid_buffs(self):
        data_root = os.path.join(ROOT, "data")
        if not os.path.isdir(data_root):
            self.skipTest("data/ archive not present")
        if os.path.isdir(os.path.join(data_root, "zQW3hKHanc4m2vN6")):
            b = common_mod.load_report_bundle("zQW3hKHanc4m2vN6")
            rbs = {rb["name"]: rb for rb in utility_mod.analyze(b)["raid_buffs"]}
            for nm in (
                "Power Word: Fortitude",
                "Mark of the Wild",
                "Arcane Intellect",
                "Divine Spirit",
                "Blessing of Kings",
                "Blessing of Wisdom",
                "Blessing of Might",
                "Battle Shout",
            ):
                self.assertIn(nm, rbs)
                self.assertEqual(rbs[nm]["coverage_pct"], 100.0, nm)
                self.assertEqual(rbs[nm]["missing"], [], nm)
                self.assertEqual(rbs[nm]["low"], [], nm)
            self.assertNotIn("Blessing of Might / Battle Shout", rbs)
        if os.path.isdir(os.path.join(data_root, "ZwGK8Ba6CNmJxYWv")):
            b = common_mod.load_report_bundle("ZwGK8Ba6CNmJxYWv")
            rbs = {rb["name"]: rb for rb in utility_mod.analyze(b)["raid_buffs"]}
            for nm in ("Blessing of Kings", "Blessing of Wisdom", "Blessing of Might"):
                self.assertIn(nm, rbs)
                self.assertEqual(rbs[nm]["coverage_pct"], 100.0, nm)
                self.assertEqual(rbs[nm]["missing"], [], nm)
                self.assertEqual(rbs[nm]["low"], [], nm)
            self.assertIn("Battle Shout", rbs)
            self.assertNotIn("Blessing of Might / Battle Shout", rbs)

    def test_debuff_wowsims_category_merging(self):
        from analyzers import performance as perf_mod
        players = [
            {"id": 1, "name": "War", "class": "Warrior", "spec": "Warrior-Protection", "role": "tank", "subrole": "tank", "is_tank": True, "is_healer": False},
            {"id": 2, "name": "Dru", "class": "Druid", "spec": "Druid-Balance", "role": "dps", "subrole": "caster_dps", "is_tank": False, "is_healer": False},
            {"id": 3, "name": "Pal", "class": "Paladin", "spec": "Paladin-Retribution", "role": "dps", "subrole": "melee_dps", "is_tank": False, "is_healer": False},
        ]
        bundle = {
            "players": players,
            "players_by_id": {p["id"]: p for p in players},
            "total_boss_ms": 100000,
            "boss_fights": [{"id": 1, "startTime": 0, "endTime": 100000}],
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 100000}},
            "manifest": {"best_pull": {"fight": 1}},
            "ref_raid_debuffs": common_mod.load_json(os.path.join(ROOT, "reference", "raid_debuffs.json")),
            "ref_wowsims_debuffs": common_mod.load_wowsims_debuffs(),
            "tables": {
                "damagedone": [],
                "healing": [],
                "enemy_debuffs": [
                    {"guid": 9907, "name": "Faerie Fire (Rank 4)", "totalUses": 5, "bands": [{"startTime": 0, "endTime": 50000}]},
                    {"guid": 11717, "name": "Curse of Recklessness (Rank 4)", "totalUses": 3, "bands": [{"startTime": 40000, "endTime": 90000}]},
                    {"guid": 440667, "name": "Vindication", "totalUses": 10, "bands": [{"startTime": 0, "endTime": 80000}]},
                    {"guid": 3043, "name": "Scorpid Sting", "totalUses": 4, "bands": [{"startTime": 10000, "endTime": 90000}]},
                ],
                "player_casts": {},
                "casts": [],
            },
            "best_pull": {"damagedone": [], "healing": []},
            "events": {"deaths": [], "dispels": []},
            "rankings": {},
            "benchmark": {},
        }
        rds = {r["name"]: r for r in perf_mod.analyze(bundle)["raid_debuffs"]}
        self.assertAlmostEqual(rds["Faerie Fire / CoR"]["uptime_pct"], 90.0)
        self.assertAlmostEqual(rds["Demo Shout / Roar"]["uptime_pct"], 80.0)
        self.assertAlmostEqual(rds["Insect Swarm / Scorpid Sting"]["uptime_pct"], 80.0)

    def test_consumes_score_neutral_stacking_notes(self):
        from analyzers import consumes as cons_mod
        players = [
            {"id": 1, "name": "Mag", "class": "Mage", "spec": "Mage-Arcane", "role": "dps", "subrole": "caster_dps", "gear": []},
            {"id": 2, "name": "Rog", "class": "Rogue", "spec": "Rogue-Combat", "role": "dps", "subrole": "melee_dps", "gear": []},
        ]
        ws_cons = [
            {"item_id": 277493, "name": "Scroll of Cat Familiar", "category": "scroll", "buff_id": 1302303, "stats": {"int": 12}, "group_key": "Familiar", "group_name": "Familiar", "stacks_with_elixirs": True},
            {"item_id": 10309, "name": "Scroll of Intellect IV", "category": "scroll", "buff_id": 12176, "stats": {"int": 16}, "group_key": "scroll 29/3", "group_name": "Intellect"},
            {"item_id": 250354, "name": "Elixir of the Owl", "category": "elixir", "buff_id": 1250940, "stats": {"int": 25}, "group_key": "290/0", "group_name": "Critical Strike"},
            {"item_id": 13452, "name": "Elixir of the Mongoose", "category": "elixir", "buff_id": 17538, "stats": {"agi": 25}, "group_key": "290/0", "group_name": "Critical Strike"},
            {"item_id": 250351, "name": "Elixir of the Grizzly", "category": "elixir", "buff_id": 1250986, "stats": {"str": 25}, "group_key": "290/0", "group_name": "Critical Strike"},
        ]
        ws_buffs = {
            "elixir_overwrites": {"int": {"field": "arcane_intellect", "label": "Arcane Intellect", "value": 31}},
        }
        auras_mag = [
            {"guid": 10157, "name": "Arcane Intellect (Rank 5)", "totalUptime": 100000, "totalUses": 1},
            {"guid": 12176, "name": "Scroll of Intellect IV", "totalUptime": 90000, "totalUses": 1},
            {"guid": 1302303, "name": "Scroll of Cat Familiar", "totalUptime": 90000, "totalUses": 1},
            {"guid": 1250940, "name": "Elixir of the Owl", "totalUptime": 90000, "totalUses": 1},
            {"guid": 19710, "name": "Well Fed", "totalUptime": 90000, "totalUses": 1},
        ]
        auras_rog = [
            {"guid": 17538, "name": "Elixir of the Mongoose", "totalUptime": 90000, "totalUses": 1},
            {"guid": 1250986, "name": "Elixir of the Grizzly", "totalUptime": 90000, "totalUses": 1},
            {"guid": 19710, "name": "Well Fed", "totalUptime": 90000, "totalUses": 1},
        ]
        bundle = {
            "players": players,
            "total_boss_ms": 100000,
            "boss_fights": [{"id": 1, "startTime": 0, "endTime": 100000}],
            "boss_fights_by_id": {1: {"id": 1, "startTime": 0, "endTime": 100000}},
            "manifest": {"best_pull": {"fight": 1}},
            "ref_consumes": common_mod.load_consumes_reference(),
            "ref_wowsims_consumables": ws_cons,
            "ref_wowsims_buffs": ws_buffs,
            "tables": {"player_buffs": {"1": auras_mag, "2": auras_rog}, "healing": []},
            "best_pull": {"player_buffs": {"1": auras_mag, "2": auras_rog}},
            "events": {"combatant_info": [], "consumable_casts": []},
            "abilities_by_id": {},
        }
        res = cons_mod.analyze(bundle)
        by_n = {r["name"]: r for r in res["players"]}
        # Scroll of Intellect IV flagged; Scroll of Cat Familiar exempted; Owl keeps crit note!
        mag_notes = "; ".join(by_n["Mag"]["stacking_notes"])
        self.assertIn("Scroll of Intellect IV overwritten by Arcane Intellect", mag_notes)
        self.assertNotIn("Cat Familiar", mag_notes)
        self.assertIn("Elixir of the Owl (INT overwritten by Arcane Intellect; keeps crit)", mag_notes)
        # Non-stacking crit elixirs flagged on Rogue
        rog_notes = "; ".join(by_n["Rog"]["stacking_notes"])
        self.assertIn("Non-stacking Critical Strike: Elixir of the Grizzly + Elixir of the Mongoose", rog_notes)
        # Score-neutral: missing lists contain no stacking notes
        self.assertFalse(any("overwritten" in m or "Non-stacking" in m for m in by_n["Mag"]["missing"]))
        self.assertFalse(any("overwritten" in m or "Non-stacking" in m for m in by_n["Rog"]["missing"]))

    def test_dispel_modes_all_capable_vs_controlled(self):
        from analyzers import mechanics as mech_mod
        players = [
            {"id": 1, "name": "MageA", "class": "Mage", "spec": "Mage-Fire", "role": "dps"},
            {"id": 2, "name": "MageDead", "class": "Mage", "spec": "Mage-Arcane", "role": "dps"},
            {"id": 3, "name": "DruidResto", "class": "Druid", "spec": "Druid-Restoration", "role": "healer"},
            {"id": 4, "name": "DruidTank", "class": "Druid", "spec": "Druid-Guardian", "role": "tank"},
            {"id": 5, "name": "DruidSlacker", "class": "Druid", "spec": "Druid-Balance", "role": "dps"},
            {"id": 6, "name": "WarriorDps", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps"},
        ]
        by_id = {p["id"]: p for p in players}
        alive = {1: 100.0, 2: 15.0, 3: 100.0, 4: 100.0, 5: 100.0, 6: 100.0}
        debuffs = [{"fight": 1, "abilityGameID": 9001, "targetID": 6, "type": "applydebuff", "timestamp": i * 10000} for i in range(1, 21)]
        dispels = [
            {"fight": 1, "sourceID": 3, "targetID": 6, "extraAbilityGameID": 9001, "timestamp": i * 10000 + 3000}
            for i in range(1, 15)
        ] + [
            {"fight": 1, "sourceID": 5, "targetID": 6, "extraAbilityGameID": 9001, "timestamp": 163000},
        ]
        # 1) all_capable: flags MageA (0 dispels) as bozo, DruidSlacker (1 vs 5 avg) NOT low since fs<10,
        # excludes MageDead (15% alive) & DruidTank (tank), praises DruidResto (14 dispels).
        res_all = mech_mod._evaluate_dispel_rule(
            "Test Curse", {9001}, 0.0, 10.0, "", "Curse", "",
            debuffs, dispels, [], by_id,
            mode="all_capable", players=players, alive_pct_by_pid=alive,
        )
        self.assertEqual(res_all["mode"], "all_capable")
        bozo_names = [e["player_name"] for e in res_all["bozo_list"]]
        praise_names = [e["player_name"] for e in res_all["praise_list"]]
        self.assertEqual(bozo_names, ["MageA"])
        self.assertEqual(praise_names, ["DruidResto"])
        part_names = {e["player_name"] for e in res_all["participants"]}
        self.assertNotIn("MageDead", part_names)
        self.assertNotIn("DruidTank", part_names)

        # 2) controlled: never flags 0-dispellers; flags fast dispellers & praises clean dispellers
        dispels_ctrl = [
            {"fight": 1, "sourceID": 3, "targetID": 6, "extraAbilityGameID": 9001, "timestamp": 10000 + 500},   # 0.5s fast
            {"fight": 1, "sourceID": 3, "targetID": 6, "extraAbilityGameID": 9001, "timestamp": 20000 + 500},   # 0.5s fast
        ] + [
            {"fight": 1, "sourceID": 5, "targetID": 6, "extraAbilityGameID": 9001, "timestamp": i * 10000 + 3000}
            for i in range(3, 8)  # 5 clean dispels
        ]
        res_ctrl = mech_mod._evaluate_dispel_rule(
            "Controlled Bomb", {9001}, 2.0, 8.0, "", "Curse", "",
            debuffs, dispels_ctrl, [], by_id,
            mode="controlled", players=players, alive_pct_by_pid=alive,
        )
        self.assertEqual(res_ctrl["mode"], "controlled")
        self.assertEqual([e["player_name"] for e in res_ctrl["bozo_list"]], ["DruidResto"])
        self.assertEqual([e["player_name"] for e in res_ctrl["praise_list"]], ["DruidSlacker"])
        self.assertNotIn("MageA", {e["player_name"] for e in res_ctrl["participants"]})

        # 3) Real archive sanity: Mycosis is Disease (Druids never flagged)
        aod_cfg = common_mod.load_encounter_config(3344)
        myco = next(m for m in aod_cfg["mechanics"] if m["name"] == "Mycosis")
        self.assertEqual(myco["dispel"]["school"], "Disease")
        self.assertEqual(myco["dispel"]["mode"], "controlled")

    def test_player_action_table_all_capable_dispel_gaps(self):
        root_out = {
            "bundle": {"players": [{"name": "Slacker", "class": "Mage", "spec": "Mage-Fire", "role": "dps"}]},
            "consumes": {"players": []},
            "gear": {"players": []},
            "performance": {"dps": [], "tanks": [], "healers": []},
        }
        enc_outs = [
            {
                "bundle": {"encounter_name": "Sylvestris Dusksong", "manifest": {"wipes": 0}},
                "wipes": {"early_by_player": []},
                "mechanics": {
                    "tank_swap": None,
                    "unified": [],
                    "dispels": [{
                        "ability": "Ruination",
                        "school": "Curse",
                        "mode": "all_capable",
                        "applications": 30,
                        "fair_share": 7.0,
                        "too_fast_s": 0.0,
                        "fast_dispellers": [],
                        "bozo_list": [{"player_name": "Slacker", "dispels": 0, "status": "bozo"}],
                        "low_list": [],
                    }],
                    "dispel": None,
                },
            }
        ]
        rows = {r["player_name"]: r for r in analyze.build_player_action_rows(root_out, enc_outs)}
        self.assertEqual(rows["Slacker"]["gaps"][0]["kind"], "dispel")
        self.assertEqual(rows["Slacker"]["gaps"][0]["text"], "0 dispels on Ruination (Sylvestris Dusksong)")
        self.assertEqual(rows["Slacker"]["fix"], "Help decurse (Ruination) on Sylvestris Dusksong")

    def test_utility_aggregates_enc_mech_avoidable_issue_14(self):
        from analyzers import utility as util_mod

        bundle = {
            "players": [
                {"id": 1, "name": "Oldy Jr", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps", "subrole": "melee_dps"},
                {"id": 2, "name": "Clean Mage", "class": "Mage", "spec": "Mage-Fire", "role": "dps", "subrole": "caster_dps"},
            ],
            "players_by_id": {
                1: {"id": 1, "name": "Oldy Jr", "class": "Warrior", "spec": "Warrior-Fury", "role": "dps", "subrole": "melee_dps"},
                2: {"id": 2, "name": "Clean Mage", "class": "Mage", "spec": "Mage-Fire", "role": "dps", "subrole": "caster_dps"},
            },
            "boss_fights": [{"id": 1, "startTime": 0, "endTime": 60000}],
            "total_boss_ms": 60000,
            "tables": {"player_buffs": {}, "player_casts": {}, "casts": []},
            "events": {},
            "ref_cooldowns": {},
            "ref_wowsims_buffs": {},
        }
        enc_mechs = [
            {
                "unified": [
                    {
                        "ability": "Cosmic Wrath",
                        "classification": "tank_only",
                        "mechanic_kind": "targeted_hit",
                        "flagged": True,
                        "attribution_mode": "damage_taken",
                        "offenders": [{"name": "Oldy Jr", "total": 11717}],
                    },
                    {
                        "ability": "Lunar Venting",
                        "classification": "unavoidable_raid",
                        "mechanic_kind": "raid_aoe",
                        "flagged": True,
                        "attribution_mode": "damage_taken",
                        "offenders": [{"name": "Clean Mage", "total": 50000}],
                    },
                ]
            }
        ]
        res = util_mod.analyze(bundle, enc_mech_results=enc_mechs)
        by_name = {r["name"]: r for r in res["mvp_rankings"]}
        self.assertEqual(by_name["Oldy Jr"]["avoidable_dmg"], 11717)
        self.assertEqual(by_name["Clean Mage"]["avoidable_dmg"], 0)
        clean_award = next(a for a in res["awards"] if a["award"] == "Cleanest Mechanics")
        self.assertEqual(clean_award["player"], "Clean Mage")

    def test_boss_bottleneck_flattens_nested_parens_issue_18(self):
        eout = {
            "bundle": {"manifest": {"wipes": 0, "best_pull": {"kill": True}}},
            "deaths": {"early_deaths_count": 1, "category_counts": {}},
            "mechanics": {
                "tank_swap": {},
                "unified": [
                    {
                        "flagged": True,
                        "ability": "Chilling Blade",
                        "label": "TANK ONLY (NT HIT)",
                        "ratio": None,
                        "ratio_is_inf": False,
                    }
                ],
            },
        }
        bn, ab = analyze.boss_bottleneck_detail(eout)
        self.assertEqual(bn, "Chilling Blade · Tank only (NT hit)")
        self.assertEqual(ab, "Chilling Blade")


if __name__ == "__main__":
    unittest.main()
