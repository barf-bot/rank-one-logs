"""Unit tests for scripts/sim_gear_upgrades.py and watch_raids auto-sim hook (stdlib only)."""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import sim_gear_upgrades as sgu  # noqa: E402
import watch_raids  # noqa: E402


class TestSimGearUpgrades(unittest.TestCase):
    def test_neutralize_encounter_strips_conditional_bonuses(self) -> None:
        enc = {
            "duration": 180,
            "zoneId": 16597,
            "areaTypes": ["AreaTypeForestGrassland", "AreaTypeMountainous"],
            "targets": [{"id": 31146, "mobType": "MobTypeBeast", "creatureFamily": "CreatureFamilyOrc"}],
        }
        neutral = sgu.neutralize_encounter(enc)
        self.assertEqual(neutral["zoneId"], 0)
        self.assertEqual(neutral["areaTypes"], [])
        self.assertEqual(neutral["targets"][0]["mobType"], "MobTypeUnknown")
        self.assertEqual(neutral["targets"][0]["creatureFamily"], "CreatureFamilyUnknown")
        # Original dict is not mutated
        self.assertEqual(enc["zoneId"], 16597)
        self.assertEqual(enc["targets"][0]["mobType"], "MobTypeBeast")

    def test_compute_gear_hash_sensitivity(self) -> None:
        base = [{"id": 100 + i, "enchant": 10 + i} for i in range(17)]
        h1 = sgu.compute_gear_hash("v1.0.163", 1500, "Druid-Balance", base)
        h2 = sgu.compute_gear_hash("v1.0.163", 1500, "Druid-Balance", base)
        self.assertEqual(h1, h2)
        self.assertEqual(len(h1), 16)

        diff_ver = sgu.compute_gear_hash("v1.0.164", 1500, "Druid-Balance", base)
        diff_it = sgu.compute_gear_hash("v1.0.163", 2000, "Druid-Balance", base)
        diff_spec = sgu.compute_gear_hash("v1.0.163", 1500, "Mage-Fire", base)
        changed_eq = [dict(x) for x in base]
        changed_eq[12]["id"] = 99999
        diff_eq = sgu.compute_gear_hash("v1.0.163", 1500, "Druid-Balance", changed_eq)

        self.assertNotEqual(h1, diff_ver)
        self.assertNotEqual(h1, diff_it)
        self.assertNotEqual(h1, diff_spec)
        self.assertNotEqual(h1, diff_eq)

    def test_build_candidate_equipment_1h_to_2h_and_duplicate_guard(self) -> None:
        base = [{} for _ in range(17)]
        base[10] = {"id": 500}  # Finger 1
        base[11] = {"id": 501}  # Finger 2
        base[14] = {"id": 1000, "enchant": 8217}  # 1H MH with 1H enchant
        base[15] = {"id": 1001}  # Off Hand

        hand_types = {1000: 1, 2000: 4, 3000: 1}
        preset_ench = {("Mage-Arcane", 2000): 7662}
        valid_ench = {8217, 7662}

        # 1H+OH -> 2H clears Off Hand and swaps enchant to 2H preset enchant
        res = sgu.build_candidate_equipment(
            base, "Main Hand", 2000, hand_types, preset_ench, valid_ench, "Mage-Arcane"
        )
        self.assertIsNotNone(res)
        cand, ench_id, clears_oh = res
        self.assertTrue(clears_oh)
        self.assertEqual(cand[14], {"id": 2000, "enchant": 7662})
        self.assertEqual(cand[15], {})
        self.assertEqual(ench_id, 7662)

        # Same handType (1H -> 1H) keeps player's equipped enchant and Off Hand
        res2 = sgu.build_candidate_equipment(
            base, "Main Hand", 3000, hand_types, preset_ench, valid_ench, "Mage-Arcane"
        )
        self.assertIsNotNone(res2)
        cand2, ench_id2, clears_oh2 = res2
        self.assertFalse(clears_oh2)
        self.assertEqual(cand2[14], {"id": 3000, "enchant": 8217})
        self.assertEqual(cand2[15], {"id": 1001})
        self.assertEqual(ench_id2, 8217)

        # Guard against duplicate ring in paired slot
        dup = sgu.build_candidate_equipment(
            base, "Finger 2", 500, hand_types, preset_ench, valid_ench, "Mage-Arcane"
        )
        self.assertIsNone(dup)

    def test_load_report_player_enchants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            rep_dir = data_dir / "ABC123"
            rep_dir.mkdir()
            (rep_dir / "player_details.json").write_text(
                json.dumps({
                    "dps": [
                        {
                            "name": "Barf Yznarf",
                            "combatantInfo": {
                                "gear": [
                                    {"slot": 0, "id": 226773, "permanentEnchant": 2543},
                                    {"slot": 12, "id": 13965},
                                ]
                            },
                        }
                    ]
                }),
                encoding="utf-8",
            )
            ench = sgu.load_report_player_enchants(data_dir, "ABC123")
            self.assertEqual(ench, {"Barf Yznarf": {0: 2543}})

    def test_run_roster_sims_caching_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_p = Path(tmp)
            db_path = tmp_p / "raids.sqlite"
            out_path = tmp_p / "player_gear_sims.json"
            ws_dir = tmp_p / "ws"
            (ws_dir / "assets" / "database").mkdir(parents=True)
            (ws_dir / "assets" / "database" / "db.json").write_text(
                json.dumps({
                    "items": [
                        {"id": 13965, "handType": 0},
                        {"id": 272438, "handType": 0},
                        {"id": 270276, "handType": 0},
                        {"id": 13968, "handType": 0},
                    ]
                }),
                encoding="utf-8",
            )

            conn = sqlite3.connect(str(db_path))
            conn.executescript(
                """
                CREATE TABLE player_readiness (player_name TEXT, raid_date TEXT, role TEXT);
                CREATE TABLE sim_enchants (effect_id INTEGER);
                CREATE TABLE sim_presets (wcl_spec TEXT, item_id INTEGER, enchant_id INTEGER);
                CREATE TABLE player_gear_diff (
                    player_name TEXT, report_code TEXT, raid_date TEXT, spec TEXT,
                    slot TEXT, wcl_slot INTEGER, equipped_item_id INTEGER,
                    target_item_id INTEGER, status TEXT
                );
                INSERT INTO player_readiness VALUES ('Barf Yznarf', '2026-12-27', 'dps');
                INSERT INTO player_readiness VALUES ('Tank Guy', '2026-12-27', 'tank');
                INSERT INTO player_gear_diff VALUES
                    ('Barf Yznarf', 'R1', '2026-12-27', 'Druid-Balance', 'Trinket 1', 12, 13965, 272438, 'Upgrade Available'),
                    ('Barf Yznarf', 'R1', '2026-12-27', 'Druid-Balance', 'Trinket 2', 13, 270276, 13968, 'Upgrade Available'),
                    ('Tank Guy', 'R1', '2026-12-27', 'Warrior-Protection', 'Trinket 1', 12, 13965, 272438, 'Upgrade Available');
                """
            )
            conn.commit()
            conn.close()

            sim_calls: list[str] = []

            def _fake_run_sim(_cli, _ws, iss, _bonus, _iters, _tmp, tag):
                sim_calls.append(tag)
                items = iss["player"]["equipment"]["items"]
                t1 = int((items[12] or {}).get("id") or 0)
                t2 = int((items[13] or {}).get("id") or 0)
                dps = 850.0
                if t1 == 272438:
                    dps += 11.0
                if t2 == 13968:
                    dps -= 9.0
                return dps

            with (
                mock.patch.object(sgu, "detect_wowsims_version", return_value="v1.0.163"),
                mock.patch.object(sgu.csw, "_load_spec_sim_settings", return_value={"player": {}}),
                mock.patch.object(sgu.csw, "_run_sim", side_effect=_fake_run_sim),
            ):
                # Cold run: only DPS player is simmed (Tank Guy skipped)
                s1 = sgu.run_roster_sims(db_path, out_path, str(ws_dir), "/bin/true", iterations=1500)
                self.assertEqual(s1["players_simmed"], 1)
                self.assertEqual(s1["slots_simmed"], 2)
                self.assertEqual(len(sim_calls), 3)  # base + 2 slots

                data = json.loads(out_path.read_text(encoding="utf-8"))
                self.assertIn("Barf Yznarf", data["players"])
                self.assertNotIn("Tank Guy", data["players"])
                self.assertAlmostEqual(data["players"]["Barf Yznarf"]["slots"]["Trinket 1"]["delta_dps"], 11.0)
                self.assertAlmostEqual(data["players"]["Barf Yznarf"]["slots"]["Trinket 2"]["delta_dps"], -9.0)

                # Warm run: 0 sim calls, full cache hit
                sim_calls.clear()
                s2 = sgu.run_roster_sims(db_path, out_path, str(ws_dir), "/bin/true", iterations=1500)
                self.assertEqual(s2["players_simmed"], 0)
                self.assertEqual(s2["players_cached"], 1)
                self.assertEqual(s2["slots_cached"], 2)
                self.assertEqual(sim_calls, [])

                # Changing equipped item invalidates cache and re-sims
                conn = sqlite3.connect(str(db_path))
                conn.execute("UPDATE player_gear_diff SET equipped_item_id = 272438 WHERE slot = 'Trinket 1'")
                conn.commit()
                conn.close()
                s3 = sgu.run_roster_sims(db_path, out_path, str(ws_dir), "/bin/true", iterations=1500)
                self.assertEqual(s3["players_simmed"], 1)
                self.assertGreater(len(sim_calls), 0)

    def test_watch_raids_archive_pipeline_runs_auto_sim_and_stages_cache(self) -> None:
        calls: list[list[str]] = []

        def _fake_run(cmd, **kwargs):
            calls.append(list(cmd))
            m = mock.MagicMock()
            m.returncode = 0
            return m

        with (
            mock.patch.object(watch_raids.subprocess, "run", side_effect=_fake_run),
            mock.patch.object(Path, "stat") as m_stat,
        ):
            # Simulate mtime changing when sim_gear_upgrades.py writes cache
            s_before = mock.MagicMock(st_mtime=100.0)
            s_after = mock.MagicMock(st_mtime=200.0)
            m_stat.side_effect = [s_before, s_after]
            watch_raids._run_archive_pipeline("TESTCODE12345678", git_push=True)

        flat_cmds = [" ".join(c) for c in calls]
        self.assertTrue(any("sim_gear_upgrades.py --skip-if-missing" in c for c in flat_cmds))
        # raid_db.py build ran twice (initial + post-sim ingest)
        self.assertEqual(sum("raid_db.py build" in c for c in flat_cmds), 2)
        git_adds = [c for c in calls if len(c) >= 4 and c[0] == "git" and c[3] == "add"]
        self.assertEqual(len(git_adds), 1)
        self.assertIn("reference/wowsims/player_gear_sims.json", git_adds[0])


if __name__ == "__main__":
    unittest.main()
