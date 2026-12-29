"""Unit tests for scripts/raid_db.py (stdlib only)."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import raid_db  # noqa: E402
import test_analyzers  # noqa: E402


class TestRaidDb(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = self._tmp.name
        self.code = test_analyzers._build_fixture(self.tmpdir)
        self.db_path = os.path.join(self.tmpdir, "raids.sqlite")
        self.ref_dir = os.path.join(ROOT, "reference")

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _build(self, report_code: str | None = None) -> dict:
        return raid_db.build_db(
            data_dir=self.tmpdir,
            ref_dir=self.ref_dir,
            db_path=self.db_path,
            report_code=report_code,
            editorial_dir=os.path.join(self.tmpdir, "editorial"),
        )

    def test_build_and_incremental_upsert(self) -> None:
        info = self._build()
        self.assertEqual(info["mode"], "rebuild")
        self.assertEqual(info["reports_indexed"], 1)
        self.assertTrue(os.path.isfile(self.db_path))

        # Incremental upsert stays idempotent
        up = self._build(report_code=self.code)
        self.assertEqual(up["mode"], "upsert")
        self.assertEqual(up["reports_indexed"], 1)

        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM encounters").fetchone()[0], 1)
        self.assertGreater(conn.execute("SELECT COUNT(*) FROM report_players").fetchone()[0], 0)
        self.assertGreater(conn.execute("SELECT COUNT(*) FROM report_priorities").fetchone()[0], 0)
        self.assertGreater(conn.execute("SELECT COUNT(*) FROM player_actions").fetchone()[0], 0)
        self.assertGreater(conn.execute("SELECT COUNT(*) FROM encounter_rules").fetchone()[0], 0)
        self.assertGreater(conn.execute("SELECT COUNT(*) FROM mechanic_rules").fetchone()[0], 0)
        self.assertGreater(conn.execute("SELECT COUNT(*) FROM icons").fetchone()[0], 0)
        self.assertEqual(
            conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()[0],
            raid_db.SCHEMA_VERSION,
        )
        conn.close()

    def test_all_query_actions(self) -> None:
        self._build()
        out_raids = raid_db.run_query({"action": "raids"}, db_path=self.db_path)
        self.assertIn(self.code, out_raids)

        out_boss = raid_db.run_query({"action": "boss", "encounter": "Ancient"}, db_path=self.db_path)
        self.assertIn("Ancient of Decay", out_boss)
        self.assertIn("Pumper", out_boss)

        out_player = raid_db.run_query({"action": "player", "player": "Slacker"}, db_path=self.db_path)
        self.assertIn("Slacker", out_player)

        out_deaths = raid_db.run_query({"action": "deaths", "early_only": False}, db_path=self.db_path)
        self.assertIn("Deaths", out_deaths)

        out_mech = raid_db.run_query({"action": "mechanics", "flagged_only": False}, db_path=self.db_path)
        self.assertIn("Boss Mechanics", out_mech)

        out_gear = raid_db.run_query({"action": "gear", "player": "Slacker"}, db_path=self.db_path)
        self.assertIn("Green Robe", out_gear)

        out_gear_roster = raid_db.run_query({"action": "gear", "exceptions_only": True}, db_path=self.db_path)
        self.assertIn("Slacker", out_gear_roster)

        out_casts = raid_db.run_query({"action": "casts", "limit": 10}, db_path=self.db_path)
        self.assertIn("Ability Casts", out_casts)

        out_cmp = raid_db.run_query({"action": "compare"}, db_path=self.db_path)
        self.assertIn(self.code, out_cmp)

        out_cmp_enc = raid_db.run_query({"action": "compare", "encounter": "3344"}, db_path=self.db_path)
        self.assertIn("Ancient of Decay", out_cmp_enc)

        out_schema = raid_db.run_query({"action": "schema"}, db_path=self.db_path)
        self.assertIn("player_performance", out_schema)
        self.assertNotIn("encounter_id)", out_schema)

        out_sql = raid_db.run_query(
            {"action": "sql", "query": "SELECT player_name, ilvl FROM player_readiness ORDER BY ilvl DESC"},
            db_path=self.db_path,
        )
        self.assertIn("Pumper", out_sql)

        # Schema v2 new read actions
        out_prios = raid_db.run_query({"action": "priorities"}, db_path=self.db_path)
        self.assertIn("Top Priorities", out_prios)
        self.assertIn("Boss Scorecard", out_prios)

        out_util = raid_db.run_query({"action": "utility", "encounter": "Ancient"}, db_path=self.db_path)
        self.assertIn("Utility, Survivability & MVPs", out_util)

        out_rules = raid_db.run_query({"action": "rules", "encounter": "Sonya"}, db_path=self.db_path)
        self.assertIn("Sonya Darkhallow", out_rules)
        self.assertIn("Shadow Strike", out_rules)

        out_audits = raid_db.run_query({"action": "audits"}, db_path=self.db_path)
        self.assertIn("Structured Audits", out_audits)

        out_anns = raid_db.run_query({"action": "annotations"}, db_path=self.db_path)
        self.assertIn("Report Annotations", out_anns)

    def test_sql_readonly_enforcement(self) -> None:
        self._build()
        bad_queries = [
            "DELETE FROM reports",
            "UPDATE reports SET zone = 'x'",
            "INSERT INTO meta VALUES ('a', 'b')",
            "DROP TABLE reports",
            "PRAGMA table_info(reports)",
            "ATTACH DATABASE '/tmp/evil.db' AS evil",
            "SELECT 1; DROP TABLE reports",
            "SELECT load_extension('evil')",
            "WITH x AS (SELECT 1) DELETE FROM reports",
            "",
        ]
        for q in bad_queries:
            res = raid_db.run_query({"action": "sql", "query": q}, db_path=self.db_path)
            self.assertTrue(res.startswith("ERROR:"), f"Expected ERROR for {q!r}, got: {res!r}")

        # Verify reports table intact
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0], 1)
        conn.close()

    def test_sql_row_limit_and_truncation(self) -> None:
        self._build()
        # Generate >5 rows via recursive CTE
        res = raid_db.run_query(
            {
                "action": "sql",
                "query": "WITH RECURSIVE c(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM c WHERE n < 20) SELECT n FROM c",
                "limit": 5,
            },
            db_path=self.db_path,
        )
        self.assertIn("showing first 5 rows", res)
        self.assertLessEqual(len(res), raid_db.MAX_RESULT_CHARS)

        # Very wide result gets clamped
        wide = raid_db._clamp("x" * 12000)
        self.assertLessEqual(len(wide), raid_db.MAX_RESULT_CHARS)
        self.assertIn("truncated", wide)

    def test_missing_db_error(self) -> None:
        missing = os.path.join(self.tmpdir, "does_not_exist.sqlite")
        res = raid_db.run_query({"action": "raids"}, db_path=missing)
        self.assertIn("ERROR:", res)
        self.assertIn("raid_db.py build", res)

    def test_parse_formatting_without_bracket_pct(self) -> None:
        self.assertEqual(raid_db._fmt_parse(None, None), "-")
        self.assertEqual(raid_db._fmt_parse(20, None), "20")
        self.assertEqual(raid_db._fmt_parse(20, 45), "20(45)")

    def test_sim_query_actions_on_real_ref(self) -> None:
        ws_dir = os.path.join(ROOT, "reference", "wowsims")
        if not os.path.isdir(ws_dir):
            self.skipTest("reference/wowsims not generated")
        self._build()
        ov = raid_db.run_query({"action": "sim"}, db_path=self.db_path)
        self.assertIn("sim_items", ov)
        self.assertIn("sim_zones", ov)
        self.assertIn("sim_encounters", ov)
        self.assertIn("Warrior-Fury", ov)
        spec_out = raid_db.run_query({"action": "sim", "spec": "Warrior-Fury", "tier": "bis"}, db_path=self.db_path)
        self.assertIn("Thaloruun", spec_out)
        item_out = raid_db.run_query({"action": "sim", "item": "Thaloruun"}, db_path=self.db_path)
        self.assertIn("Valdrus Blackthorne", item_out)
        self.assertIn("str:28", item_out)
        self.assertIn("Hunter-BeastMastery(bis)", item_out)
        ench_out = raid_db.run_query({"action": "sim", "enchant": "Necklace"}, db_path=self.db_path)
        self.assertIn("Enchant Necklace - Strength", ench_out)
        cons_out = raid_db.run_query({"action": "sim", "consumable": "flask"}, db_path=self.db_path)
        self.assertIn("Flask of", cons_out)

        # Zone normalization ('Barrow Deeps' -> 'The Barrow Deeps') & boss combat profile
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        prof = raid_db.get_boss_sim_profile(conn, "Umbrinoth", "Barrow Deeps")
        self.assertEqual(prof["zone"]["name"], "The Barrow Deeps")
        self.assertEqual(prof["encounter"]["mob_type_name"], "Demon")
        self.assertEqual(prof["encounter"]["creature_family_name"], "Winged")
        self.assertTrue(any(c["name"] == "Potion of Demon Slaying" for c in prof.get("mob_consumables", [])))
        self.assertTrue(any("Flask of Natural" in c["name"] for c in prof.get("zone_consumables", [])))
        rules_out = raid_db.query_rules(conn, "Umbrinoth")
        self.assertIn("WoWSims Combat Profile", rules_out)
        self.assertIn("Demon (Winged)", rules_out)
        self.assertIn("Potion of Demon Slaying", rules_out)
        conn.close()

    def test_roster_alt_linking_discord_resolution_and_attendance(self) -> None:
        # Build a temp ref_dir with a roster.json mapping Slacker + alt + Discord ID
        ref_tmp = os.path.join(self.tmpdir, "ref")
        os.makedirs(ref_tmp, exist_ok=True)
        with open(os.path.join(ref_tmp, "roster.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "members": [{
                    "main": "Slacker",
                    "alts": ["SlackerAlt"],
                    "discord_id": "998877665544332211",
                    "discord_name": "slacker_dc",
                    "role": "dps",
                    "active": True,
                }]
            }, fh)
        raid_db.build_db(
            data_dir=self.tmpdir,
            ref_dir=ref_tmp,
            db_path=self.db_path,
            editorial_dir=os.path.join(self.tmpdir, "editorial"),
        )
        p_out = raid_db.run_query({"action": "player", "player": "<@998877665544332211>"}, db_path=self.db_path)
        self.assertIn("Slacker", p_out)
        self.assertIn("alts: SlackerAlt", p_out)

        p_alt = raid_db.run_query({"action": "player", "player": "SlackerAlt"}, db_path=self.db_path)
        self.assertIn("Player Profile: Slacker", p_alt)

        att = raid_db.run_query({"action": "attendance"}, db_path=self.db_path)
        self.assertIn("Raid Attendance", att)
        self.assertIn("Slacker", att)
        self.assertIn("1/1", att)

    def test_player_gear_diff_on_real_repo_db(self) -> None:
        real_db = os.path.join(ROOT, "data", "raids.sqlite")
        if not os.path.isfile(real_db):
            self.skipTest("data/raids.sqlite not built locally")
        out = raid_db.run_query(
            {"action": "gear", "player": "Illinari Moonshadow", "mode": "diff"},
            db_path=real_db,
        )
        self.assertIn("Gear vs. WoWSims BiS / Pre-BiS", out)
        self.assertIn("Illinari Moonshadow", out)

        # Missing preset spec (Druid-Restoration) handled gracefully
        resto_out = raid_db.run_query(
            {"action": "gear", "player": "Mr Loverlover", "mode": "diff"},
            db_path=real_db,
        )
        self.assertIn("No Preset", resto_out)

        # No duplicate ring suggestion when neither Finger 1 nor Finger 2 is preset
        bal_conn = sqlite3.connect(real_db)
        f_targets = [
            r[0] for r in bal_conn.execute(
                "SELECT target_item_id FROM player_gear_diff WHERE player_name = 'Barf Yznarf' AND slot IN ('Finger 1', 'Finger 2') AND target_item_id IS NOT NULL"
            ).fetchall()
        ]
        bal_conn.close()
        self.assertEqual(len(f_targets), len(set(f_targets)))

    def test_consume_icons_and_recommendations_in_real_repo_db(self) -> None:
        real_db = os.path.join(ROOT, "data", "raids.sqlite")
        if not os.path.isfile(real_db):
            self.skipTest("data/raids.sqlite not built locally")
        conn = sqlite3.connect(real_db)
        temp_cnt = conn.execute("SELECT COUNT(*) FROM icons WHERE icon_value = 'temp.jpg'").fetchone()[0]
        rec_cnt = conn.execute("SELECT COUNT(*) FROM consume_recommendations").fetchone()[0]
        wiz_ic = conn.execute(
            "SELECT icon_value FROM icons WHERE kind='ability' AND key_lower='wizard oil'"
        ).fetchone()
        hp_ic = conn.execute(
            "SELECT icon_value FROM icons WHERE kind='ability' AND key_lower='healing potion'"
        ).fetchone()
        conn.close()
        self.assertEqual(temp_cnt, 0)
        self.assertGreater(rec_cnt, 35)
        self.assertEqual(wiz_ic[0] if wiz_ic else None, "inv_potion_104.jpg")
        self.assertEqual(hp_ic[0] if hp_ic else None, "inv_potion_54.jpg")

        diff_out = raid_db.run_query(
            {"action": "gear", "player": "Barf Yznarf", "mode": "diff"},
            db_path=real_db,
        )
        self.assertIn("Recommended Consumables (BiS vs. Budget)", diff_out)
        self.assertIn("Greater Arcane Elixir", diff_out)
        self.assertIn("Arcane Elixir", diff_out)

        sim_out = raid_db.run_query(
            {"action": "sim", "spec": "Druid-Balance", "consumable": "budget"},
            db_path=real_db,
        )
        self.assertIn("Elixir of Nature Power", sim_out)
        self.assertIn("Arcane Elixir", sim_out)

    def test_raid_debuffs_casters_and_trash_casts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = os.path.join(tmp, "data")
            ed_dir = os.path.join(tmp, "editorial")
            os.makedirs(ed_dir, exist_ok=True)
            code = test_analyzers._build_fixture(data_dir)
            rep_dir = os.path.join(data_dir, code)
            # Add a trash fight and trash_player_casts.json
            rep_path = os.path.join(rep_dir, "report.json")
            with open(rep_path, encoding="utf-8") as fh:
                rep_json = json.load(fh)
            rep_json["fights"].append({
                "id": 99, "name": "Trash Pack", "encounterID": 0, "kill": True,
                "startTime": 300000, "endTime": 330000, "duration_s": 30,
            })
            with open(rep_path, "w", encoding="utf-8") as fh:
                json.dump(rep_json, fh)
            # Give boss casts & trash casts for Druid Faerie Fire (pid 4 in fixture?)
            with open(os.path.join(rep_dir, "players.json"), encoding="utf-8") as fh:
                players = json.load(fh)
            druid = next((p for p in players if p.get("class") == "Druid"), players[0])
            pc_path = os.path.join(rep_dir, "tables", "player_casts.json")
            with open(pc_path, encoding="utf-8") as fh:
                pc = json.load(fh)
            pc[str(druid["id"])] = [{"guid": 9907, "name": "Faerie Fire (Rank 4)", "total": 12}]
            with open(pc_path, "w", encoding="utf-8") as fh:
                json.dump(pc, fh)
            with open(os.path.join(rep_dir, "tables", "trash_player_casts.json"), "w", encoding="utf-8") as fh:
                json.dump({str(druid["id"]): [{"guid": 9907, "name": "Faerie Fire (Rank 4)", "total": 7}]}, fh)

            db_path = os.path.join(tmp, "raids.sqlite")
            raid_db.build_db(data_dir=data_dir, ref_dir=os.path.join(ROOT, "reference"), editorial_dir=ed_dir, db_path=db_path)

            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            rep_row = conn.execute("SELECT trash_pulls, has_trash_casts FROM reports WHERE code = ?", (code,)).fetchone()
            self.assertEqual(rep_row["trash_pulls"], 1)
            self.assertEqual(rep_row["has_trash_casts"], 1)
            ff_row = conn.execute(
                "SELECT * FROM raid_debuffs WHERE report_code = ? AND encounter_id = 0 AND debuff_name = 'Faerie Fire / CoR'",
                (code,),
            ).fetchone()
            self.assertIsNotNone(ff_row)
            self.assertEqual(ff_row["boss_casts_total"], 12)
            self.assertEqual(ff_row["trash_casts_total"], 7)
            caster_row = conn.execute(
                "SELECT * FROM raid_debuff_casters WHERE report_code = ? AND debuff_name = 'Faerie Fire / CoR' AND player_name = ?",
                (code, druid["name"]),
            ).fetchone()
            self.assertIsNotNone(caster_row)
            self.assertEqual(caster_row["boss_casts"], 12)
            self.assertEqual(caster_row["trash_casts"], 7)
            # Verify sim_buffs, sim_debuffs, sim_consumables exclusivity cols, and player_readiness.consume_notes exist
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM sim_buffs").fetchone()[0], 0)
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM sim_debuffs").fetchone()[0], 0)
            self.assertGreater(conn.execute("SELECT COUNT(*) FROM sim_consumables WHERE group_key != ''").fetchone()[0], 0)
            self.assertIn("consume_notes", raid_db._table_cols(conn, "player_readiness"))
            self.assertIn("slot_uptimes_json", raid_db._table_cols(conn, "player_readiness"))
            self.assertIn("buff_uptimes_json", raid_db._table_cols(conn, "player_readiness"))
            trash_ac = conn.execute(
                "SELECT casts FROM ability_casts WHERE report_code = ? AND encounter_id = -1 AND player_name = ?",
                (code, druid["name"]),
            ).fetchone()
            self.assertEqual(trash_ac["casts"], 7)
            conn.close()

            casts_out = raid_db.run_query({"action": "casts", "report": code, "encounter": "trash"}, db_path=db_path)
            self.assertIn("__TRASH__", casts_out)
            self.assertIn("Faerie Fire", casts_out)

            util_out = raid_db.run_query({"action": "utility", "report": code}, db_path=db_path)
            self.assertIn("#### Raid Debuffs & Applicators", util_out)
            self.assertIn("Trash Casts", util_out)
            self.assertIn("Faerie Fire", util_out)

    def test_validate_rules_catches_bad_wowsims_category(self):
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            ref_copy = os.path.join(tmp, "reference")
            shutil.copytree(os.path.join(ROOT, "reference"), ref_copy)
            self.assertEqual(raid_db.validate_encounter_rules(ref_dir=ref_copy), [])
            cd_path = os.path.join(ref_copy, "cooldowns.json")
            with open(cd_path, encoding="utf-8") as fh:
                cd = json.load(fh)
            cd["raid_buffs"][0]["wowsims_category"] = "NonExistentCategory"
            with open(cd_path, "w", encoding="utf-8") as fh:
                json.dump(cd, fh)
            errs = raid_db.validate_encounter_rules(ref_dir=ref_copy)
            self.assertTrue(any("NonExistentCategory" in e for e in errs))

    def test_wild_king_fault_attribution_tables_and_cli(self):
        from analyzers import common as _common
        if not os.path.isdir(os.path.join(_common.DATA_DIR, "zQW3hKHanc4m2vN6")):
            self.skipTest("Wild King report zQW3hKHanc4m2vN6 not archived locally")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = os.path.join(tmp, "raids.sqlite")
            raid_db.build_db(db_path=db_path)
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            det = conn.execute(
                "SELECT * FROM mechanics WHERE report_code='zQW3hKHanc4m2vN6' AND encounter_id=3349 AND ability_name='Detonate'"
            ).fetchone()
            cl = conn.execute(
                "SELECT * FROM mechanics WHERE report_code='zQW3hKHanc4m2vN6' AND encounter_id=3349 AND ability_name='Chain Lightning'"
            ).fetchone()
            self.assertEqual(det["attribution_mode"], "fault")
            self.assertEqual(det["fault_count_total"], 17)
            self.assertEqual(cl["attribution_mode"], "fault")
            self.assertEqual(cl["fault_count_total"], 26)
            self.assertEqual(
                conn.execute("SELECT COUNT(*) FROM mechanic_faults WHERE report_code='zQW3hKHanc4m2vN6' AND encounter_id=3349").fetchone()[0],
                43,
            )
            det_offs = {
                r["player_name"]: r
                for r in conn.execute(
                    "SELECT * FROM mechanic_offenders WHERE report_code='zQW3hKHanc4m2vN6' AND encounter_id=3349 AND ability_name='Detonate'"
                ).fetchall()
            }
            self.assertIn("times hit by ghost", det_offs["Nyuki One"]["metric_label"])
            self.assertGreater(det_offs["Nyuki One"]["best_pull_faults"], 0)
            self.assertNotIn("Oldy Jr", det_offs)
            cl_offs = {
                r["player_name"]: r
                for r in conn.execute(
                    "SELECT * FROM mechanic_offenders WHERE report_code='zQW3hKHanc4m2vN6' AND encounter_id=3349 AND ability_name='Chain Lightning'"
                ).fetchall()
            }
            self.assertIn("times near tank", cl_offs["Nahato Zz"]["metric_label"])
            self.assertGreater(cl_offs["Nahato Zz"]["best_pull_faults"], 0)
            conn.close()

            nyuki_out = raid_db.run_query(
                {"action": "mechanics", "report": "zQW3hKHanc4m2vN6", "encounter": "3349", "player": "Nyuki"},
                db_path=db_path,
            )
            self.assertIn("times hit by ghost", nyuki_out)
            self.assertIn("time near tank", nyuki_out)

    def test_structured_rules_links_validation_and_schema(self) -> None:
        # 1. Real reference/encounters/ passes validate_encounter_rules cleanly
        self.assertEqual(raid_db.validate_encounter_rules(self.ref_dir), [])

        # 2. Validation catches bad enum, missing description_source, broken target, and dispel_drops_hazard invariants
        bad_ref = os.path.join(self.tmpdir, "bad_ref")
        bad_enc_dir = os.path.join(bad_ref, "encounters")
        os.makedirs(bad_enc_dir, exist_ok=True)
        with open(os.path.join(bad_enc_dir, "9999-bad.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "encounter_id": 9999,
                "name": "Bad Boss",
                "mechanics": [
                    {
                        "name": "Bad Kind",
                        "ids": [1],
                        "classification": "strictly_avoidable",
                        "mechanic_kind": "not_a_real_kind",
                    },
                    {
                        "name": "No Desc Source",
                        "ids": [2],
                        "classification": "unavoidable_raid",
                        "description": "Verified text without source",
                    },
                    {
                        "name": "Broken Link",
                        "ids": [3],
                        "classification": "spread_or_mitigatable",
                        "mechanic_kind": "dispel_drops_hazard",
                        "triggers": [{"event": "on_expire", "target": "Nonexistent Spell", "target_kind": "spell"}],
                    },
                ],
            }, fh)
        errs = raid_db.validate_encounter_rules(bad_ref)
        joined = "\n".join(errs)
        self.assertIn("not_a_real_kind", joined)
        self.assertIn("description requires description_source", joined)
        self.assertIn("Nonexistent Spell", joined)
        self.assertIn("dispel_drops_hazard", joined)
        self.assertIn("too_fast_s > 0", joined)

        # 3. DB compiles mechanic_links + new mechanic_rules columns; query_rules & query_schema behave cleanly
        self._build()
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        um = conn.execute(
            "SELECT * FROM mechanic_rules WHERE encounter_id = 3341 AND ability_name = 'Umbral Mark'"
        ).fetchone()
        self.assertEqual(um["mechanic_kind"], "dispel_drops_hazard")
        self.assertEqual(json.loads(um["spell_ids_json"]), [1271352])
        self.assertEqual(um["description_source"], "in-game")
        self.assertIn("black hole is formed", um["description"])
        self.assertEqual(um["dispel_school"], "Magic")
        self.assertEqual(um["dispel_too_fast_s"], 2.0)
        self.assertEqual(um["dispel_too_slow_s"], 8.0)

        link_cnt = conn.execute("SELECT COUNT(*) FROM mechanic_links").fetchone()[0]
        self.assertGreaterEqual(link_cnt, 15)
        conn.close()

        anara_rules = raid_db.run_query({"action": "rules", "encounter": "Anara"}, db_path=self.db_path)
        self.assertIn("dispel_drops_hazard", anara_rules)
        self.assertIn("Magic (2-8s)", anara_rules)
        self.assertIn("Verified Spell Descriptions", anara_rules)
        self.assertIn("Causal Links", anara_rules)
        self.assertIn("Umbral Collapse", anara_rules)
        self.assertIn("Collapsing Star", anara_rules)
        self.assertIn("Lunar Expulsion", anara_rules)

        schema_out = raid_db.run_query({"action": "schema"}, db_path=self.db_path)
        self.assertLessEqual(len(schema_out), raid_db.MAX_RESULT_CHARS)
        self.assertNotIn("truncated", schema_out)
        self.assertIn("mechanic_links", schema_out)

        mrule_schema = raid_db.run_query({"action": "schema", "table": "mechanic_rules"}, db_path=self.db_path)
        self.assertIn("mechanic_kind", mrule_schema)
        self.assertIn("dispel_school", mrule_schema)
        self.assertIn("dispel_mode", mrule_schema)
        self.assertIn("description_source", mrule_schema)

    def test_dispel_tables_and_mode_validation(self):
        # 1. Invalid dispel.mode caught by validate_encounter_rules
        bad_ref = os.path.join(self._tmp.name, "bad_dispel_ref")
        os.makedirs(os.path.join(bad_ref, "encounters"), exist_ok=True)
        with open(os.path.join(bad_ref, "encounters", "9998-bad-dispel.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "schema_version": 2,
                "encounter_id": 9998,
                "name": "Bad Dispel Boss",
                "mechanics": [{
                    "name": "Bad Dot",
                    "ids": [1],
                    "classification": "spread_or_mitigatable",
                    "dispel": {"school": "Curse", "mode": "yolo_mode", "too_fast_s": 0.0, "too_slow_s": 8.0},
                }],
            }, fh)
        errs = raid_db.validate_encounter_rules(bad_ref)
        self.assertTrue(any("invalid dispel.mode" in e for e in errs), errs)

        # 2. Real DB check for dispel_summary / dispel_participants & Mycosis school fix
        real_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "raids.sqlite")
        if not os.path.exists(real_db):
            self.skipTest("data/raids.sqlite not present")
        conn = sqlite3.connect(real_db)
        conn.row_factory = sqlite3.Row
        myco = conn.execute(
            "SELECT dispel_school, dispel_mode FROM mechanic_rules WHERE encounter_id = 3344 AND ability_name = 'Mycosis'"
        ).fetchone()
        self.assertEqual(myco["dispel_school"], "Disease")
        self.assertEqual(myco["dispel_mode"], "controlled")

        sylv = conn.execute(
            "SELECT school, mode, bozo_count, praise_count FROM dispel_summary WHERE report_code = 'zQW3hKHanc4m2vN6' AND encounter_id = 3340 AND ability_name = 'Ruination'"
        ).fetchone()
        self.assertIsNotNone(sylv)
        self.assertEqual(sylv["school"], "Curse")
        self.assertEqual(sylv["mode"], "all_capable")
        self.assertGreaterEqual(sylv["bozo_count"], 1)
        self.assertGreaterEqual(sylv["praise_count"], 1)
        conn.close()

    def test_item_source_normalization_issue_19(self) -> None:
        self.assertEqual(
            raid_db._normalize_item_source(18821, ""),
            "Drop: Molten Core Bosses (Molten Core)",
        )
        self.assertEqual(
            raid_db._normalize_item_source(276786, ""),
            "Quest: Umbrinoth (The Barrow Deeps)",
        )
        self.assertEqual(
            raid_db._normalize_item_source(272591, ""),
            "PvP: Rank 14 (High Warlord)",
        )
        self.assertEqual(
            raid_db._normalize_item_source(278459, "Council of Thorns"),
            "Drop: Council of Thorns (Hyjal Summit)",
        )
        self.assertEqual(
            raid_db._normalize_item_source(280872, "Cache of the Warden"),
            "Drop: Sonya Darkhallow (The Barrow Deeps)",
        )
        self.assertEqual(
            raid_db._normalize_item_source(278971, "Del'lynar's Effects"),
            "Drop: Del'lynar Songwood (The Barrow Deeps)",
        )
        self.assertEqual(
            raid_db._normalize_item_source(12345, "Drop: Drop: Boss (Zone)"),
            "Drop: Boss (Zone)",
        )


if __name__ == "__main__":
    unittest.main()
