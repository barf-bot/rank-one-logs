"""Unit tests for scripts/watch_raids.py (stdlib only)."""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import raid_db  # noqa: E402
import test_analyzers  # noqa: E402
import watch_raids  # noqa: E402


class TestWatchRaids(unittest.TestCase):
    def _meta(
        self,
        *,
        code: str = "ABC1234567890123",
        zone: str = "Barrow Deeps",
        fight_count: int = 8,
        killed_eids: list[int] | None = None,
        end_ms: int = 1_000_000,
        last_wall_s: float = 1000.0,
    ) -> dict:
        return {
            "code": code,
            "title": zone,
            "zone": zone,
            "fight_count": fight_count,
            "total_fight_count": fight_count,
            "killed_eids": killed_eids or [],
            "report_end_ms": end_ms,
            "last_fight_wall_s": last_wall_s,
        }

    def test_live_and_quiescence_transitions(self) -> None:
        exp = {"barrow deeps": {3485, 3486, 3487, 3490}}
        # 1. Active pull (<45m idle) -> stays live
        meta = self._meta(last_wall_s=1000.0)
        act, reason, st = watch_raids.evaluate_report(meta, None, now_ts=1000.0 + 10 * 60, expected_boss_ids=exp)
        self.assertEqual(act, "live")
        self.assertIn("active_or_cooling", reason)

        # 2. 50m idle, first unchanged poll -> live (needs 2 unchanged polls)
        act2, reason2, st2 = watch_raids.evaluate_report(meta, st, now_ts=1000.0 + 50 * 60, expected_boss_ids=exp)
        self.assertEqual(act2, "live")
        self.assertIn("awaiting_unchanged_polls", reason2)

        # 3. Fight count changed -> resets unchanged_polls to 0
        meta_new = self._meta(fight_count=9, end_ms=1_500_000, last_wall_s=1000.0)
        act_rst, _, st_rst = watch_raids.evaluate_report(meta_new, st2, now_ts=1000.0 + 65 * 60, expected_boss_ids=exp)
        self.assertEqual(act_rst, "live")
        self.assertEqual(st_rst["unchanged_polls"], 0)

        # 4. Two polls >=12m apart after >=45m idle -> ready (quiescence)
        act_p1, _, st_p1 = watch_raids.evaluate_report(meta_new, st_rst, now_ts=1000.0 + 80 * 60, expected_boss_ids=exp)
        self.assertEqual(act_p1, "live")
        act_p2, reason_p2, st_p2 = watch_raids.evaluate_report(meta_new, st_p1, now_ts=1000.0 + 95 * 60, expected_boss_ids=exp)
        self.assertEqual(act_p2, "ready")
        self.assertEqual(reason_p2, "quiescence")

    def test_full_clear_and_manual_override(self) -> None:
        exp = {"barrow deeps": {3485, 3490}}
        meta = self._meta(killed_eids=[3485, 3490], last_wall_s=1000.0)
        # Only 5m elapsed -> live
        act1, _, _ = watch_raids.evaluate_report(meta, None, now_ts=1000.0 + 5 * 60, expected_boss_ids=exp)
        self.assertEqual(act1, "live")
        # 12m elapsed -> ready (full_clear)
        act2, reason2, _ = watch_raids.evaluate_report(meta, None, now_ts=1000.0 + 12 * 60, expected_boss_ids=exp)
        self.assertEqual(act2, "ready")
        self.assertEqual(reason2, "full_clear")
        # Manual override ignores timers
        meta_live = self._meta(killed_eids=[], last_wall_s=1000.0)
        act3, reason3, _ = watch_raids.evaluate_report(meta_live, None, now_ts=1005.0, expected_boss_ids=exp, force=True)
        self.assertEqual(act3, "ready")
        self.assertEqual(reason3, "manual_override")

    def test_late_pull_resync_and_window_expiry(self) -> None:
        prev = {"status": "archived", "archived_ts": 5000.0, "archived_fight_count": 8, "last_fight_count": 8, "last_end_ms": 100}
        # Within 12h, +2 pulls, quiet >=15m -> resync
        meta_late = self._meta(fight_count=10, end_ms=200, last_wall_s=6000.0)
        act, reason, st = watch_raids.evaluate_report(meta_late, prev, now_ts=6000.0 + 20 * 60)
        self.assertEqual(act, "resync")
        self.assertIn("+2", reason)
        self.assertEqual(st["pending_added_pulls"], 2)

        # Within 12h, +2 pulls, still active -> stays archived for now
        act_hot, _, _ = watch_raids.evaluate_report(meta_late, prev, now_ts=6000.0 + 5 * 60)
        self.assertEqual(act_hot, "archived")

        # After 12h -> stays archived
        act_old, _, _ = watch_raids.evaluate_report(meta_late, prev, now_ts=5000.0 + 13 * 3600)
        self.assertEqual(act_old, "archived")

    def test_trash_log_ignored_after_6h(self) -> None:
        meta = self._meta(fight_count=0, last_wall_s=1000.0)
        act1, _, st = watch_raids.evaluate_report(meta, None, now_ts=1000.0)
        self.assertEqual(act1, "live")
        act2, reason2, _ = watch_raids.evaluate_report(meta, st, now_ts=1000.0 + 6 * 3600 + 10)
        self.assertEqual(act2, "ignored")
        self.assertEqual(reason2, "no_boss_pulls_6h")

    def test_format_discord_briefing_from_fixture_db(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            code = test_analyzers._build_fixture(tmp)
            db_path = os.path.join(tmp, "raids.sqlite")
            raid_db.build_db(
                data_dir=tmp,
                ref_dir=str(ROOT / "reference"),
                db_path=db_path,
                editorial_dir=os.path.join(tmp, "editorial"),
            )
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            msg = watch_raids.format_discord_briefing(conn, code)
            upd = watch_raids.format_discord_briefing(conn, code, is_update=True, added_pulls=2)
            conn.close()
            self.assertIn("Post-Raid Briefing:", msg)
            self.assertIn("https://barf-bot.github.io/rank-one-logs/reports/", msg)
            self.assertLessEqual(len(msg), 2000)
            self.assertIn("Updated with +2 late pull(s)", upd)


if __name__ == "__main__":
    unittest.main()
