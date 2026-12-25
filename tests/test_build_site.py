"""Unit tests for DB-driven scripts/build_site.py (stdlib only)."""
from __future__ import annotations

from html.parser import HTMLParser
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "tests"))

import build_site  # noqa: E402
import raid_db  # noqa: E402
import test_analyzers  # noqa: E402


class DetailsParser(HTMLParser):
    """Capture <details>, <summary>, local hrefs, img srcs, and element IDs."""

    def __init__(self) -> None:
        super().__init__()
        self.details: list[dict[str, object]] = []
        self.hrefs: list[str] = []
        self.img_srcs: list[str] = []
        self.ids: set[str] = set()
        self.summaries: list[str] = []
        self._in_summary = False
        self._cur_summary: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = dict(attrs)
        if ad.get("id"):
            self.ids.add(str(ad["id"]))
        if tag == "details":
            self.details.append(
                {
                    "id": ad.get("id") or "",
                    "class": ad.get("class") or "",
                    "open": "open" in ad,
                    "default_open": ad.get("data-default-open") or "",
                }
            )
        elif tag == "summary":
            self._in_summary = True
            self._cur_summary = []
        elif tag == "a" and ad.get("href"):
            self.hrefs.append(str(ad["href"]))
        elif tag == "link" and ad.get("href"):
            self.hrefs.append(str(ad["href"]))
        elif tag == "script" and ad.get("src"):
            self.hrefs.append(str(ad["src"]))
        elif tag == "img" and ad.get("src"):
            self.img_srcs.append(str(ad["src"]))
        elif self._in_summary:
            self._cur_summary.append(f"<{tag}>")

    def handle_endtag(self, tag: str) -> None:
        if tag == "summary":
            self._in_summary = False
            self.summaries.append("".join(self._cur_summary))

    def handle_data(self, data: str) -> None:
        if self._in_summary:
            self._cur_summary.append(data)


class TestBuildSite(unittest.TestCase):
    def test_role_icon_html(self) -> None:
        for role in ("tank", "healer", "dps"):
            badge = build_site.role_icon_html(role)
            self.assertIn(f"role-{role}", badge)
            self.assertIn(f'<img class="role-icon role-{role}"', badge)
            self.assertIn(f'src="../assets/role-{role}.png"', badge)
            self.assertNotIn("wow-icon", badge)
        self.assertEqual(build_site.role_icon_html(""), "")

    def test_group_timeline_pulls(self) -> None:
        pulls = [
            {"id": 1, "encounter_id": 100, "name": "Chillhowl", "kill": True, "dur_ms": 120_000, "pct": 0},
            {"id": 2, "encounter_id": 200, "name": "Sonya Darkhallow", "kill": False, "dur_ms": 200_000, "pct": 21.5},
            {"id": 3, "encounter_id": 200, "name": "Sonya Darkhallow", "kill": False, "dur_ms": 300_000, "pct": 2.66},
        ]
        groups = build_site._group_timeline_pulls(pulls)
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0]["name"], "Chillhowl")
        self.assertTrue(groups[0]["is_kill"])
        self.assertEqual(groups[0]["tooltip"], "Chillhowl · KILL")
        self.assertEqual(groups[1]["name"], "Sonya Darkhallow")
        self.assertFalse(groups[1]["is_kill"])
        self.assertEqual(groups[1]["dur_ms"], 500_000)
        self.assertEqual(groups[1]["tooltip"], "Sonya Darkhallow · 2.66% left (2W)")

    def test_wcl_parse_tiers(self) -> None:
        self.assertEqual(build_site.wcl_parse_class(100), "wcl-gold")
        self.assertEqual(build_site.wcl_parse_class(99), "wcl-pink")
        self.assertEqual(build_site.wcl_parse_class(96), "wcl-orange")
        self.assertEqual(build_site.wcl_parse_class(80), "wcl-purple")
        self.assertEqual(build_site.wcl_parse_class(55), "wcl-blue")
        self.assertEqual(build_site.wcl_parse_class(30), "wcl-green")
        self.assertEqual(build_site.wcl_parse_class(12), "wcl-gray")

    def test_full_build_from_fixture_db_with_audit_and_annotation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            code = test_analyzers._build_fixture(tmp)
            db_path = tmp_path / "raids.sqlite"
            ed_dir = tmp_path / "editorial"
            out_dir = tmp_path / "_site"

            raid_db.build_db(
                data_dir=tmp,
                ref_dir=str(REPO_ROOT / "reference"),
                db_path=str(db_path),
                editorial_dir=str(ed_dir),
            )
            # Add a validated structured audit + boss annotation
            audit_slug = f"2026-12-25-ancient-slacker-{code}"
            raid_db.write_audit(
                {
                    "slug": audit_slug,
                    "kind": "player_audit",
                    "title": "Ancient of Decay — Slacker Audit",
                    "audit_date": "2026-12-25",
                    "report_code": code,
                    "boss_name": "Ancient of Decay",
                    "player_name": "Slacker",
                    "summary": "Avoid Spore Explosion to survive cleanly.",
                    "metrics": [{"group": "Perf", "label": "DPS", "value": "350", "tone": "warn"}],
                    "findings": [
                        {
                            "impact": "HIGH",
                            "category": "mechanics",
                            "title": "Repeated Spore Explosion hits",
                            "ability_name": "Spore Explosion",
                            "fight_id": 1,
                            "timestamp_s": 40.0,
                            "evidence": ["Hit 3x across pulls"],
                            "recommendation": "Move out before detonation.",
                        }
                    ],
                    "priorities": [{"title": "Move out of Spores", "detail": "Pre-move on cast."}],
                },
                db_path=str(db_path),
                editorial_dir=str(ed_dir),
            )
            raid_db.write_annotation(
                {
                    "report_code": code,
                    "boss_name": "Ancient of Decay",
                    "tag": "tactics",
                    "title": "Outer edge dispels",
                    "body": "Run out before cleansing Mycosis.",
                    "author": "barf-bot",
                },
                db_path=str(db_path),
                editorial_dir=str(ed_dir),
            )

            written = build_site.build_site(db_path, out_dir, REPO_ROOT / "site")
            self.assertEqual(len(written), 3)  # index + 1 raid + 1 audit
            self.assertTrue((out_dir / ".nojekyll").exists())
            for role in ("tank", "healer", "dps"):
                self.assertTrue((out_dir / "assets" / f"role-{role}.png").exists())

            # Verify index page
            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('class="brand-link" href="./index.html"', index_html)
            self.assertIn('class="raid-card ', index_html)
            self.assertIn('class="timeline-bosses"', index_html)
            self.assertIn(f'./reports/{audit_slug}.html', index_html)
            self.assertNotIn("chip-row", index_html)

            # Verify raid report page
            conn = sqlite3.connect(str(db_path))
            rslug = conn.execute("SELECT slug FROM reports WHERE code = ?", (code,)).fetchone()[0]
            conn.close()
            rep_html = (out_dir / "reports" / f"{rslug}.html").read_text(encoding="utf-8")
            self.assertIn('class="brand-link" href="../index.html"', rep_html)
            self.assertIn("Outer edge dispels", rep_html)
            self.assertIn("data-sort=", rep_html)
            self.assertIn("../assets/role-", rep_html)

            parser = DetailsParser()
            parser.feed(rep_html)
            open_h2 = [d["id"] for d in parser.details if "report-section" in str(d["class"]) and d["open"]]
            self.assertEqual(set(open_h2), {"top-priorities", "raid-boss-scorecard"})
            open_h3 = [d for d in parser.details if "sub-section" in str(d["class"]) and d["open"]]
            self.assertEqual(open_h3, [])
            for s in parser.summaries:
                self.assertNotIn("<button", s)

            # Verify structured audit page
            aud_html = (out_dir / "reports" / f"{audit_slug}.html").read_text(encoding="utf-8")
            self.assertIn("audit-kpi-card", aud_html)
            self.assertIn("audit-finding-card", aud_html)
            self.assertIn("Repeated Spore Explosion hits", aud_html)
            self.assertIn("Move out of Spores", aud_html)
            self.assertIn(f"./{rslug}.html", aud_html)

            # Verify all local asset/link targets resolve cleanly
            for html_file in written:
                p = DetailsParser()
                p.feed(html_file.read_text(encoding="utf-8"))
                for href in p.hrefs + p.img_srcs:
                    if href.startswith(("http://", "https://", "#")):
                        continue
                    clean = href.split("?", 1)[0].split("#", 1)[0]
                    target = (html_file.parent / clean).resolve()
                    self.assertTrue(target.exists(), f"{html_file.name} broken local ref: {href}")

    def test_real_repo_db_build_parity(self) -> None:
        """Build full site from the real archived SQLite DB and verify all 4 raids + 1 audit."""
        real_db = REPO_ROOT / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not built locally")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            written = build_site.build_site(real_db, out_dir, REPO_ROOT / "site")
            # index + 4 raids + 1 migrated Illinari audit = 6 HTML files
            self.assertEqual(len(written), 6)

            idx = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn("Barrow Deeps", idx)
            self.assertIn("Hyjal Summit", idx)
            self.assertIn("2026-12-23-sonya-illinari-audit-ZwGK8Ba6CNmJxYWv.html", idx)

            bd = (out_dir / "reports" / "2026-12-23-barrow-deeps-ZwGK8Ba6CNmJxYWv.html").read_text(encoding="utf-8")
            self.assertIn("Sonya Darkhallow", bd)
            self.assertIn("../assets/role-tank.png", bd)
            self.assertIn("../assets/role-healer.png", bd)
            self.assertIn("../assets/role-dps.png", bd)
            self.assertNotIn("Raw Markdown", bd)

            aud = (out_dir / "reports" / "2026-12-23-sonya-illinari-audit-ZwGK8Ba6CNmJxYWv.html").read_text(encoding="utf-8")
            self.assertIn("468.3", aud)
            self.assertIn("510.8", aud)
            self.assertIn("Fan of Knives", aud)
            self.assertIn("Parent Raid Report", aud)


if __name__ == "__main__":
    unittest.main()
