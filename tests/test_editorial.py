"""Unit tests for scripts/editorial.py (schema & FK validation + persistence)."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import editorial  # noqa: E402
import raid_db  # noqa: E402
import test_analyzers  # noqa: E402


def _sample_audit(code: str, player: str = "Slacker") -> dict:
    return {
        "slug": f"2026-12-25-ancient-slacker-{code}",
        "kind": "player_audit",
        "title": "Ancient of Decay — Slacker Audit",
        "audit_date": "2026-12-25",
        "report_code": code,
        "boss_name": "Ancient of Decay",
        "player_name": player,
        "author": "barf-bot",
        "scope_summary": "All pulls on Ancient of Decay",
        "summary": "Standing in Spore Explosion caused avoidable deaths.",
        "metrics": [
            {
                "group": "Performance",
                "label": "Active DPS",
                "value": "412",
                "detail": "Below raid median",
                "benchmark": "T100: 520",
                "tone": "warn",
            }
        ],
        "findings": [
            {
                "impact": "HIGH",
                "category": "mechanics",
                "title": "Repeated Spore Explosion hits",
                "ability_name": "Spore Explosion",
                "fight_id": 1,
                "timestamp_s": 42.5,
                "evidence": ["Hit 3x across 2 pulls"],
                "recommendation": "Move out during the 5s Putrefaction cast.",
            }
        ],
        "priorities": [
            {"title": "Dodge Spore Explosion", "detail": "Watch floor markers during Putrefaction."}
        ],
    }


class TestEditorial(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmpdir = self._tmp.name
        self.code = test_analyzers._build_fixture(self.tmpdir)
        self.db_path = os.path.join(self.tmpdir, "raids.sqlite")
        self.ed_dir = os.path.join(self.tmpdir, "editorial")
        self.ref_dir = os.path.join(ROOT, "reference")
        raid_db.build_db(
            data_dir=self.tmpdir,
            ref_dir=self.ref_dir,
            db_path=self.db_path,
            editorial_dir=self.ed_dir,
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_write_validate_query_delete_audit(self) -> None:
        payload = _sample_audit(self.code)
        res = raid_db.write_audit(payload, db_path=self.db_path, editorial_dir=self.ed_dir)
        self.assertEqual(res["status"], "ok")
        self.assertTrue(os.path.isfile(res["path"]))

        # FK resolved encounter_id, player_class, player_role
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM audits WHERE slug = ?", (payload["slug"],)).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["encounter_id"], 3344)
        self.assertEqual(row["player_name"], "Slacker")
        self.assertTrue(row["player_class"])
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_metrics").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_findings").fetchone()[0], 1)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audit_priorities").fetchone()[0], 1)

        errs = editorial.validate_all_editorial(editorial_dir=self.ed_dir, conn=conn)
        self.assertEqual(errs, [])
        conn.close()

        # Query through raid_db
        q_list = raid_db.run_query({"action": "audits"}, db_path=self.db_path)
        self.assertIn(payload["slug"], q_list)
        q_one = raid_db.run_query({"action": "audits", "slug": payload["slug"]}, db_path=self.db_path)
        self.assertIn("Spore Explosion", q_one)
        self.assertIn("Dodge Spore Explosion", q_one)

        # Delete audit
        del_res = raid_db.remove_audit(payload["slug"], db_path=self.db_path, editorial_dir=self.ed_dir)
        self.assertTrue(del_res["deleted_file"])
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM audits").fetchone()[0], 0)
        conn.close()

    def test_audit_validation_rejects_bad_inputs(self) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            # Path traversal slug
            bad_slug = _sample_audit(self.code)
            bad_slug["slug"] = "../evil"
            with self.assertRaises(editorial.ValidationError):
                editorial.validate_audit(bad_slug, conn=conn)

            # Invalid kind
            bad_kind = _sample_audit(self.code)
            bad_kind["kind"] = "random_prose"
            with self.assertRaises(editorial.ValidationError):
                editorial.validate_audit(bad_kind, conn=conn)

            # Invalid impact enum
            bad_imp = _sample_audit(self.code)
            bad_imp["findings"][0]["impact"] = "MEGA"
            with self.assertRaises(editorial.ValidationError):
                editorial.validate_audit(bad_imp, conn=conn)

            # Unknown report_code FK
            bad_rep = _sample_audit("NONEXISTENT12345")
            with self.assertRaises(editorial.ValidationError):
                editorial.validate_audit(bad_rep, conn=conn)

            # Unknown player FK
            bad_player = _sample_audit(self.code, player="NobodyHere")
            with self.assertRaises(editorial.ValidationError):
                editorial.validate_audit(bad_player, conn=conn)

            # Empty findings
            no_find = _sample_audit(self.code)
            no_find["findings"] = []
            with self.assertRaises(editorial.ValidationError):
                editorial.validate_audit(no_find, conn=conn)
        finally:
            conn.close()

    def test_annotations_crud_and_validation(self) -> None:
        res = raid_db.write_annotation(
            {
                "report_code": self.code,
                "boss_name": "Ancient of Decay",
                "player_name": "Slacker",
                "tag": "coaching",
                "title": "Watch Spore Explosion timing",
                "body": "Pre-move 2s before Putrefaction finishes.",
                "author": "barf-bot",
            },
            db_path=self.db_path,
            editorial_dir=self.ed_dir,
        )
        self.assertEqual(res["status"], "ok")
        ann_id = res["id"]

        out = raid_db.run_query({"action": "annotations", "report": self.code}, db_path=self.db_path)
        self.assertIn("Watch Spore Explosion timing", out)

        # Invalid tag rejected
        with self.assertRaises(editorial.ValidationError):
            raid_db.write_annotation(
                {
                    "report_code": self.code,
                    "tag": "invalid_tag",
                    "title": "Bad",
                    "body": "Bad",
                },
                db_path=self.db_path,
                editorial_dir=self.ed_dir,
            )

        # Delete
        dres = raid_db.remove_annotation(self.code, ann_id, db_path=self.db_path, editorial_dir=self.ed_dir)
        self.assertTrue(dres["deleted"])
        conn = sqlite3.connect(self.db_path)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM report_annotations").fetchone()[0], 0)
        conn.close()


if __name__ == "__main__":
    unittest.main()
