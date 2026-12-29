"""Unit tests for DB-driven scripts/build_site.py (stdlib only)."""
from __future__ import annotations

from html.parser import HTMLParser
import os
from pathlib import Path
import re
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

    def test_render_player_chip_prefers_spec_icon_with_fallbacks(self) -> None:
        icons = build_site.IconCatalog()
        roster = build_site.RosterLookup(
            by_name={
                "Tanky": {"class": "warrior", "role": "tank", "spec": "Warrior-Protection"},
                "ClassOnly": {"class": "mage", "role": "dps", "spec": ""},
                "RoleOnly": {"class": "", "role": "healer", "spec": ""},
            }
        )
        # Default prefers spec icon with "<Spec> <Class>" hover title
        spec_chip = build_site.render_player_chip("Tanky", roster, icons)
        self.assertIn("wow-icon-spec", spec_chip)
        self.assertIn("/icons/Warrior-Protection.jpg", spec_chip)
        self.assertIn('title="Protection Warrior"', spec_chip)
        self.assertNotIn("role-icon", spec_chip)

        # Fallback to class icon when spec is missing
        cls_chip = build_site.render_player_chip("ClassOnly", roster, icons)
        self.assertIn("wow-icon-class", cls_chip)
        self.assertIn("/icons/Mage.jpg", cls_chip)
        self.assertNotIn("wow-icon-spec", cls_chip)
        self.assertNotIn("role-icon", cls_chip)

        # Fallback to role icon when spec and class are missing
        role_chip = build_site.render_player_chip("RoleOnly", roster, icons)
        self.assertIn("role-icon role-healer", role_chip)

        # Explicit prefer_spec_icon=False preserves role icon behavior
        explicit_role = build_site.render_player_chip("Tanky", roster, icons, prefer_spec_icon=False)
        self.assertIn("role-icon role-tank", explicit_role)
        self.assertNotIn("wow-icon-spec", explicit_role)

    def test_render_spec_cell_show_icon_false(self) -> None:
        icons = build_site.IconCatalog()
        with_icon = build_site.render_spec_cell("Warrior-Protection", "Warrior", icons)
        self.assertIn("wow-icon-spec", with_icon)
        no_icon = build_site.render_spec_cell("Warrior-Protection", "Warrior", icons, show_icon=False)
        self.assertNotIn("wow-icon-spec", no_icon)
        self.assertIn('class="spec-text cls-warrior"', no_icon)
        self.assertIn("Protection", no_icon)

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

    def test_ascii_slugify_diacritics(self) -> None:
        self.assertEqual(build_site.ascii_slugify("Iron Mîke"), "iron-mike")
        self.assertEqual(build_site.ascii_slugify("Del'lynar Songwood"), "dellynar-songwood")
        self.assertEqual(build_site.ascii_slugify("Illinari Moonshadow"), "illinari-moonshadow")

    def test_format_spec_name(self) -> None:
        self.assertEqual(build_site.format_spec_name("Hunter-BeastMastery"), "Beast Mastery")
        self.assertEqual(build_site.format_spec_name("Warrior-Protection"), "Protection")
        self.assertEqual(build_site.format_spec_name("Paladin-Retribution"), "Retribution")
        self.assertEqual(build_site.format_spec_name("UnknownSpec"), "UnknownSpec")

    def test_render_pct_bar(self) -> None:
        good_bar = build_site.render_pct_bar(92.0, warn_below=80.0, bad_below=50.0, target_pct=85.0)
        self.assertIn("92%", good_bar)
        self.assertIn("bar-good", good_bar)
        self.assertIn("pct-bar-ref", good_bar)
        self.assertIn("left:85%", good_bar)
        self.assertNotIn("miss-flag", good_bar)

        miss_bar = build_site.render_pct_bar(96.0, warn_below=80.0, bad_below=50.0, miss_best=True)
        self.assertIn("96%", miss_bar)
        self.assertIn("bar-warn", miss_bar)
        self.assertIn("miss-flag", miss_bar)
        self.assertIn("Missing on best pull", miss_bar)

        bad_bar = build_site.render_pct_bar(12.0, warn_below=80.0, bad_below=50.0)
        self.assertIn("bar-bad", bad_bar)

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
            # index + 1 raid + 1 audit + players/index + players + bosses/index + bosses
            self.assertGreaterEqual(len(written), 7)
            self.assertTrue((out_dir / ".nojekyll").exists())
            self.assertTrue((out_dir / "players" / "index.html").exists())
            self.assertTrue((out_dir / "players" / "slacker.html").exists())
            self.assertTrue((out_dir / "bosses" / "index.html").exists())
            boss_pages = [p for p in (out_dir / "bosses").glob("*.html") if p.name != "index.html"]
            self.assertGreaterEqual(len(boss_pages), 1)
            for role in ("tank", "healer", "dps"):
                self.assertTrue((out_dir / "assets" / f"role-{role}.png").exists())
            self.assertTrue((out_dir / "favicon.ico").exists())
            for fname in build_site.BRAND_ASSET_FILES:
                self.assertTrue((out_dir / "assets" / fname).exists())

            # Verify index page
            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('class="brand-link brand-link-hero" href="./index.html"', index_html)
            self.assertIn("hero-brand-title", index_html)
            self.assertNotIn("brand-kicker", index_html)
            self.assertIn("./assets/rank-one-logo.png", index_html)
            self.assertIn("./assets/favicon-32.png", index_html)
            self.assertIn("./favicon.ico", index_html)
            self.assertNotIn(">⚔<", index_html)
            self.assertIn('href="./players/index.html"', index_html)
            self.assertIn('href="./bosses/index.html"', index_html)
            self.assertIn('class="raid-card ', index_html)
            self.assertIn('class="timeline-bosses"', index_html)
            self.assertIn(f'./reports/{audit_slug}.html', index_html)
            self.assertNotIn("chip-row", index_html)

            # Verify raid report page links to player career & boss progression pages
            conn = sqlite3.connect(str(db_path))
            rslug = conn.execute("SELECT slug FROM reports WHERE code = ?", (code,)).fetchone()[0]
            conn.close()
            rep_html = (out_dir / "reports" / f"{rslug}.html").read_text(encoding="utf-8")
            self.assertIn('class="brand-link" href="../index.html"', rep_html)
            self.assertNotIn("brand-kicker", rep_html)
            self.assertIn("../assets/rank-one-logo.png", rep_html)
            self.assertIn("../favicon.ico", rep_html)
            self.assertIn('href="../players/slacker.html"', rep_html)
            self.assertIn("Boss Progression &amp; Rules", rep_html)
            self.assertIn("Outer edge dispels", rep_html)
            self.assertNotIn("data-table", rep_html)
            self.assertIn("wow-icon-spec", rep_html)
            players_idx_html = (out_dir / "players" / "index.html").read_text(encoding="utf-8")
            self.assertIn("data-sort=", players_idx_html)
            for role in ("tank", "healer", "dps"):
                self.assertIn(f"../assets/role-{role}.png", players_idx_html)
            self.assertIn("raid-summary-strip", rep_html)
            self.assertNotIn("kpi-bench", rep_html)
            self.assertNotIn('class="delta-banner"', rep_html)  # first run in zone omits banner
            self.assertNotIn("mobile-cards", rep_html)
            self.assertNotIn("data-label=", rep_html)
            self.assertIn("toolbar-jumps", rep_html)
            self.assertIn('id="btn-filter-player"', rep_html)
            self.assertIn('id="player-focus-bar"', rep_html)

            parser = DetailsParser()
            parser.feed(rep_html)
            open_h2 = [d["id"] for d in parser.details if "report-section" in str(d["class"]) and d["open"]]
            self.assertEqual(open_h2, [])
            for d in parser.details:
                if "report-section" in str(d["class"]):
                    self.assertEqual(d["default_open"], "false", f"{d['id']} should default collapsed")
            self.assertNotIn('id="gear-enchant-exceptions"', rep_html)
            self.assertNotIn('id="master-raid-readiness-matrix"', rep_html)
            self.assertNotIn('id="raid-boss-scorecard"', rep_html)
            self.assertNotIn('id="farm-bosses-summary"', rep_html)
            self.assertIn('id="raid-bosses"', rep_html)
            self.assertIn('id="consumes-and-enchants"', rep_html)
            if 'id="player-action-table"' in rep_html:
                self.assertLess(rep_html.index('id="raid-bosses"'), rep_html.index('id="player-action-table"'))
                self.assertLess(rep_html.index('id="player-action-table"'), rep_html.index('id="consumes-and-enchants"'))
            self.assertIn('id="spec-filter-bar"', rep_html)
            self.assertIn("tldr-prep-bar", rep_html)
            open_h3 = [d for d in parser.details if "sub-section" in str(d["class"]) and d["open"]]
            self.assertEqual(open_h3, [])
            for s in parser.summaries:
                self.assertNotIn("<button", s)

            # Verify structured audit page links to player & boss pages
            aud_html = (out_dir / "reports" / f"{audit_slug}.html").read_text(encoding="utf-8")
            self.assertIn("audit-kpi-card", aud_html)
            self.assertIn("audit-finding-card", aud_html)
            self.assertIn("Repeated Spore Explosion hits", aud_html)
            self.assertIn("Move out of Spores", aud_html)
            self.assertIn(f"./{rslug}.html", aud_html)
            self.assertIn('href="../players/slacker.html"', aud_html)
            self.assertIn('href="../bosses/', aud_html)

            # Verify player career page (all sections collapsed by default)
            p_html = (out_dir / "players" / "slacker.html").read_text(encoding="utf-8")
            self.assertIn("Slacker", p_html)
            self.assertIn("Boss Performance Progression", p_html)
            self.assertIn("Readiness, Enchants &amp; Consumables History", p_html)
            self.assertIn(f"../reports/{audit_slug}.html", p_html)
            p_parser = DetailsParser()
            p_parser.feed(p_html)
            for d in p_parser.details:
                if "report-section" in str(d["class"]):
                    self.assertFalse(d["open"], f"player section {d['id']} should start collapsed")
                    self.assertEqual(d["default_open"], "false", f"player section {d['id']} should default collapsed")

            # Verify boss progression page
            b_html = (out_dir / "bosses" / "3344-ancient-of-decay.html").read_text(encoding="utf-8")
            self.assertIn("Ancient of Decay", b_html)
            self.assertIn("prog-svg", b_html)
            self.assertIn("Boss Rules &amp; Mechanic Cheat-Sheet", b_html)
            self.assertIn("Outer edge dispels", b_html)

            # Verify all local asset/link targets resolve cleanly across every generated page
            for html_file in written:
                p = DetailsParser()
                p.feed(html_file.read_text(encoding="utf-8"))
                for href in p.hrefs + p.img_srcs:
                    if href.startswith(("http://", "https://", "#")):
                        continue
                    clean = href.split("?", 1)[0].split("#", 1)[0]
                    target = (html_file.parent / clean).resolve()
                    self.assertTrue(target.exists(), f"{html_file.relative_to(out_dir)} broken local ref: {href}")

    def test_real_repo_db_build_parity(self) -> None:
        """Build full site from the real archived SQLite DB and verify raids, players, bosses & audits."""
        real_db = REPO_ROOT / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not built locally")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            written = build_site.build_site(real_db, out_dir, REPO_ROOT / "site")
            # index + 4 raids + 1 audit + players/index + 32 players + bosses/index + 13 bosses = 53 HTML files
            self.assertGreaterEqual(len(written), 53)

            idx = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn("Barrow Deeps", idx)
            self.assertIn("Hyjal Summit", idx)
            self.assertIn("2026-12-23-sonya-illinari-audit-ZwGK8Ba6CNmJxYWv.html", idx)
            self.assertIn("./players/index.html", idx)
            self.assertIn("./bosses/index.html", idx)

            bd = (out_dir / "reports" / "2026-12-23-barrow-deeps-ZwGK8Ba6CNmJxYWv.html").read_text(encoding="utf-8")
            self.assertIn("Sonya Darkhallow", bd)
            self.assertIn("wow-icon-spec", bd)
            self.assertNotIn("../assets/role-", bd)
            players_idx = (out_dir / "players" / "index.html").read_text(encoding="utf-8")
            self.assertIn("../assets/role-tank.png", players_idx)
            self.assertIn("../assets/role-healer.png", players_idx)
            self.assertIn("../assets/role-dps.png", players_idx)
            self.assertIn("../players/illinari-moonshadow.html", bd)
            self.assertIn("../bosses/3490-sonya-darkhallow.html", bd)
            self.assertNotIn("Raw Markdown", bd)
            self.assertIn("7 kills", bd)
            self.assertIn("8 wipes", bd)
            self.assertNotIn("7K</strong>", bd)
            self.assertNotIn("8W</strong>", bd)
            self.assertNotIn("WCL: ZwGK8Ba6CNmJxYWv", bd)
            self.assertNotIn("zone-chip", bd)
            self.assertNotIn("Verified Finding", bd)
            # Reworked Raid Report card panels & no redundant Spec column
            self.assertIn('id="top-priorities"', bd)
            self.assertIn("prio-card", bd)
            self.assertNotIn("prio-sub", bd)
            self.assertIn("prio-offenders", bd)
            self.assertIn("prio-fix", bd)
            self.assertIn('id="raid-bosses"', bd)
            self.assertIn("boss-card", bd)
            self.assertIn("boss-drawer", bd)
            self.assertNotIn("data-table", bd)
            self.assertLess(bd.index('id="raid-bosses"'), bd.index('id="player-action-table"'))
            self.assertLess(bd.index('id="player-action-table"'), bd.index('id="consumes-and-enchants"'))
            self.assertLess(bd.index('id="consumes-and-enchants"'), bd.index('id="raid-buffs-cooldowns"'))
            self.assertLess(bd.index('href="#raid-bosses"'), bd.index('href="#player-action-table"'))
            self.assertLess(bd.index('href="#player-action-table"'), bd.index('href="#consumes-and-enchants"'))
            self.assertLess(bd.index('href="#consumes-and-enchants"'), bd.index('href="#raid-buffs-cooldowns"'))
            self.assertIn('id="raid-mvps"', bd)
            self.assertIn("mvp-award-card", bd)
            self.assertIn('id="spec-filter-bar"', bd)
            self.assertIn("spec-filter-btn", bd)
            self.assertNotIn('id="raid-boss-scorecard"', bd)
            self.assertNotIn('id="farm-bosses-summary"', bd)
            self.assertNotIn(">Spec<", bd)
            bd_sonya = bd.split('id="boss-sonya-darkhallow"', 1)[1].split("</section>", 1)[0]
            for tok in ("boss-drawer-bar", "boss-pulls-strip", "boss-mech-card", "boss-meter-row", "boss-role-card", "death-card", "clump-svg"):
                self.assertIn(tok, bd_sonya)
            self.assertNotIn("data-table", bd_sonya)

            aud = (out_dir / "reports" / "2026-12-23-sonya-illinari-audit-ZwGK8Ba6CNmJxYWv.html").read_text(encoding="utf-8")
            self.assertIn("468.3", aud)
            self.assertIn("510.8", aud)
            self.assertIn("Fan of Knives", aud)
            self.assertIn("Parent Raid Report", aud)
            self.assertIn("../players/illinari-moonshadow.html", aud)
            self.assertIn("../bosses/3490-sonya-darkhallow.html", aud)

            # Player career pages (including diacritic normalization for Iron Mîke)
            self.assertTrue((out_dir / "players" / "iron-mike.html").exists())
            p_ill = (out_dir / "players" / "illinari-moonshadow.html").read_text(encoding="utf-8")
            self.assertIn("Illinari Moonshadow", p_ill)
            self.assertIn("2026-12-23-sonya-illinari-audit-ZwGK8Ba6CNmJxYWv.html", p_ill)
            self.assertIn("../bosses/3490-sonya-darkhallow.html", p_ill)

            # Boss progression & reference page (Sonya across 2 Barrow Deeps raids)
            b_sonya = (out_dir / "bosses" / "3490-sonya-darkhallow.html").read_text(encoding="utf-8")
            self.assertIn("Sonya Darkhallow", b_sonya)
            self.assertIn("Shadow Strike", b_sonya)
            self.assertIn("Mark of the Raven", b_sonya)
            self.assertIn("2026-12-19", b_sonya)
            self.assertIn("2026-12-23", b_sonya)
            self.assertIn("prog-svg", b_sonya)
            self.assertIn("ratio-bar-track", b_sonya)
            self.assertIn("svg-callout-bg", b_sonya)
            self.assertIn("data-tip=", b_sonya)
            self.assertIn("card-prog-line", idx)
            self.assertIn("raid-summary-strip", bd)
            self.assertNotIn("kpi-bench", bd)
            self.assertNotIn('id="gear-enchant-exceptions"', bd)
            self.assertNotIn("mobile-cards", bd)
            # Check death clustering on Hyjal (LaRBjCkPzcYJXM43)
            hy = (out_dir / "reports" / "2026-12-20-hyjal-summit-LaRBjCkPzcYJXM43.html").read_text(encoding="utf-8")
            self.assertIn("death-cluster-row", hy)
            self.assertNotIn("routine cooldown(s) fully used", hy)
            # Player Actions card-first layout on LaRBjCkPzcYJXM43 (clean strip + no table)
            hy20_pa = hy.split('id="player-action-table"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Player Actions", hy20_pa)
            self.assertIn("action-grid", hy20_pa)
            self.assertIn("action-card", hy20_pa)
            self.assertIn("action-gap-row", hy20_pa)
            self.assertIn("action-fix", hy20_pa)
            self.assertIn("filterable-card", hy20_pa)
            self.assertIn("data-specs=", hy20_pa)
            self.assertNotIn("data-table", hy20_pa)
            self.assertIn("action-ok-strip", hy20_pa)
            ok_slice = hy20_pa.split("action-ok-strip", 1)[1]
            for clean_p in ("Diggo Joysauce", "Joga Bonito"):
                self.assertIn(f'data-player="{clean_p}"', ok_slice)
            cards_slice = hy20_pa.split("action-ok-strip", 1)[0]
            self.assertNotIn("Keep current routine", cards_slice)
            # Barf Yznarf is now flagged on Player Actions for 0 dispels on all-capable bosses
            self.assertIn('data-player="Barf Yznarf"', cards_slice)
            self.assertIn("0 dispels (", cards_slice)

            # Delta vs. Last Raid banner removed from raid report pages
            hy1 = (out_dir / "reports" / "2026-12-13-hyjal-summit-KLkwACdrxhWfGYZ1.html").read_text(encoding="utf-8")
            bd1 = (out_dir / "reports" / "2026-12-19-barrow-deeps-y8P2rhfAYznKqHMk.html").read_text(encoding="utf-8")
            for rep_html_chk in (hy1, bd1, hy, bd):
                self.assertNotIn('class="delta-banner"', rep_html_chk)

            # Player page: Row 1 (Summary + Shoutouts + Last Actions), Row 2 (full-width Consumes),
            # always-open WoW Armory Gear & Upgrades panel, and collapsed-by-default <details> sections
            p_barf = (out_dir / "players" / "barf-yznarf.html").read_text(encoding="utf-8")
            for token in (
                "player-intro-grid has-all-3",
                "card-summary",
                "card-shoutouts",
                "card-last-actions",
                "player-consumes-section",
                "card-consumes",
                "player-armory-panel",
                "armory-col-left",
                "armory-col-right",
                "armory-weapons-row",
                "wow-icon-item",
                "Career Summary",
                "Recommended Consumables (BiS &amp; Budget)",
                "Gear &amp; Upgrades",
            ):
                self.assertIn(token, p_barf)
            self.assertNotIn("player-overview-grid", p_barf)
            self.assertNotIn("Gear &amp; Enchants", p_barf)
            self.assertNotIn("Top Upgrades", p_barf)
            self.assertNotIn("skip flask on farm", p_barf)
            self.assertIn("consume-mini-table", p_barf)
            self.assertIn("consume-row-met", p_barf)
            self.assertLess(p_barf.index("card-summary"), p_barf.index("card-shoutouts"))
            self.assertLess(p_barf.index("card-shoutouts"), p_barf.index("card-last-actions"))
            self.assertLess(p_barf.index("player-intro-grid"), p_barf.index("player-consumes-section"))
            self.assertLess(p_barf.index("player-consumes-section"), p_barf.index('id="gear-bis-diff"'))
            self.assertIn("wow-icon-item", p_ill)
            self.assertNotIn("wow-icon-item", bd)  # iLvl weak-slot gear popovers removed from Consumes & Enchants
            self.assertNotIn("kpi-bench", p_barf)
            self.assertIn("Avg Avoidable / Raid", p_barf)
            self.assertIn("Hyjal", p_barf)
            self.assertNotIn('title="Flask / Elixir uptime"', p_barf)
            self.assertNotIn('title="Food uptime"', p_barf)
            self.assertNotIn('title="Weapon Oil / Stone uptime"', p_barf)
            self.assertNotIn("Consumables →", p_barf)
            self.assertIn("Druid-Balance.jpg", p_barf)
            self.assertIn("pct-bar-track", bd)
            self.assertIn("Beast Mastery", p_ill)

            for label, html_doc in (("barrow-deeps", bd), ("barf-yznarf", p_barf)):
                dp_check = DetailsParser()
                dp_check.feed(html_doc)
                for d in dp_check.details:
                    if "report-section" in str(d["class"]):
                        self.assertFalse(d["open"], f"{label} section {d['id']} should start collapsed")
                        self.assertEqual(d["default_open"], "false", f"{label} section {d['id']} should default collapsed")

            # DPS % pill appears on calibrated DPS players, NOT on tank or healer pages
            p_left = (out_dir / "players" / "left-boost.html").read_text(encoding="utf-8")
            p_arnok = (out_dir / "players" / "arnok-uruk.html").read_text(encoding="utf-8")
            p_bauern = (out_dir / "players" / "bauern-milch.html").read_text(encoding="utf-8")
            p_lover = (out_dir / "players" / "mr-loverlover.html").read_text(encoding="utf-8")
            self.assertIn("dps-gain-pill", p_barf)
            self.assertIn("dps-gain-pill", p_ill)
            self.assertIn("dps-gain-pill", p_left)
            self.assertIn("stat-pos", p_ill)
            self.assertIn("stat-pos", p_left)
            self.assertNotIn("dps-gain-pill", p_arnok)
            self.assertNotIn("dps-gain-pill", p_bauern)
            self.assertIn("No WoWSims preset for Restoration yet.", p_lover)

            # Verify sim_stat_weights table has >= 15 calibrated DPS specs
            conn_sw = sqlite3.connect(str(real_db))
            sw_specs = conn_sw.execute("SELECT COUNT(DISTINCT wcl_spec) FROM sim_stat_weights").fetchone()[0]
            conn_sw.close()
            self.assertGreaterEqual(sw_specs, 15)

            # Verify every curated encounter has curated + baseline rulebooks & clean filtering
            conn = sqlite3.connect(str(real_db))
            cur_rows = conn.execute(
                "SELECT encounter_id, has_curated, has_baseline FROM encounter_rules"
            ).fetchall()
            self.assertEqual(len(cur_rows), 23)
            self.assertTrue(all(r[1] == 1 and r[2] == 1 for r in cur_rows))
            ravus_mechs = {
                r[0] for r in conn.execute(
                    "SELECT ability_name FROM mechanic_rules WHERE encounter_id = 3485"
                ).fetchall()
            }
            self.assertNotIn("Aimed Shot (Rank 6)", ravus_mechs)
            self.assertNotIn("Auto Shot", ravus_mechs)
            self.assertIn("Passion Nova", ravus_mechs)
            tangle_mechs = {
                r[0] for r in conn.execute(
                    "SELECT ability_name FROM mechanic_rules WHERE encounter_id = 3486"
                ).fetchall()
            }
            self.assertNotIn("Hellfire (Rank 3)", tangle_mechs)
            self.assertIn("Chain Lightning", tangle_mechs)
            conn.close()

            # Verify zero broken local links across all 53+ generated pages
            for html_file in written:
                p = DetailsParser()
                p.feed(html_file.read_text(encoding="utf-8"))
                for href in p.hrefs + p.img_srcs:
                    if href.startswith(("http://", "https://", "#")):
                        continue
                    clean = href.split("?", 1)[0].split("#", 1)[0]
                    target = (html_file.parent / clean).resolve()
                    self.assertTrue(target.exists(), f"{html_file.relative_to(out_dir)} broken local ref: {href}")

            # Phase 1A: Attendance & Role Coverage Matrix on players/index.html
            players_idx = (out_dir / "players" / "index.html").read_text(encoding="utf-8")
            self.assertIn("Attendance &amp; Role Coverage Matrix", players_idx)
            self.assertIn("Role Coverage by Raid", players_idx)

            # Report hero header: kills/wipes eyebrow above title, no header pills, no expand/collapse/reset buttons
            self.assertIn('class="hero-eyebrow"', bd)
            self.assertLess(bd.index('class="hero-eyebrow"'), bd.index('<h1 class="hero-title'))
            self.assertNotIn('class="hero-meta"', bd)
            self.assertNotIn("Uploader:", bd)
            self.assertNotIn("Prev: 2026-12-19", bd)
            self.assertNotIn('id="btn-expand-all"', bd)
            self.assertNotIn('id="btn-collapse-all"', bd)
            self.assertNotIn('id="btn-reset-default"', bd)
            self.assertNotIn('class="delta-banner"', bd)
            # Readiness tile flags <90% enchants (7/10 = 70% on ZwGK8Ba6CNmJxYWv) red
            self.assertIn("summary-chip-bad", bd)
            self.assertIn("summary-tile tone-bad", bd)

            # Phase 1C: WoW Armory Gear & Upgrades + checklist on player page, Guild Upgrade Drops on boss page
            self.assertIn("Gear &amp; Upgrades", p_ill)
            self.assertIn("btn-copy-checklist", p_ill)
            self.assertIn("Recommended Consumables (BiS &amp; Budget)", p_ill)
            self.assertIn("consume-icons", bd)
            self.assertIn("combat-consume-chip", bd)
            self.assertIn("consume-icons", p_ill)
            def _cons_card(html_doc: str) -> str:
                return html_doc.split("player-consumes-section", 1)[1].split("</section>", 1)[0]

            p_mugi = (out_dir / "players" / "mugisan-xii.html").read_text(encoding="utf-8")
            p_moon = (out_dir / "players" / "moon-magic.html").read_text(encoding="utf-8")
            c_mugi = _cons_card(p_mugi)
            for tok in ("Flask of Supreme Power", "<td></td>", "Greater Arcane Elixir", "Arcane Elixir", "Baked Salmon", "consume-row-met"):
                self.assertIn(tok, c_mugi)
            self.assertRegex(c_mugi, r"consume-slot-sep[^>]*>·</span><span class=\"consume-slot-avg [^\"]+\"[^>]*>\d+%</span>")
            self.assertNotRegex(c_mugi, r">\d+% (?:avg|raids)<")
            self.assertNotIn("(+150 SP)", c_mugi)
            self.assertIn("+150 SP", c_mugi)
            self.assertNotIn("skip flask on farm", c_mugi)

            c_ill = _cons_card(p_ill)
            for tok in ("Flask of Natural Aggression", "<td></td>", "Weapon Oil", "Combat Potion", "Mightfish Steak", "consume-row-met"):
                self.assertIn(tok, c_ill)
            self.assertRegex(c_ill, r"consume-slot-avg[^>]*>\d+%</span>")
            self.assertNotRegex(c_ill, r">\d+% (?:avg|raids)<")
            self.assertNotIn("in Forever zones", c_ill)

            c_bauern = _cons_card(p_bauern)
            for tok in ("Weapon Oil", "Flask of Distilled Wisdom", "Major Mana Potion", "consume-row-met"):
                self.assertIn(tok, c_bauern)
            self.assertRegex(c_bauern, r"consume-slot-avg[^>]*>\d+%</span>")
            # Support/Healer Armory parity (Issue #19: net-negative Pre-BiS marked Sidegrade, 0 Upgrades)
            bm_arm = p_bauern.split('id="gear-bis-diff"', 1)[1].split("</section>", 1)[0]
            self.assertIn("0 Upgrades", bm_arm)
            self.assertIn("Sidegrade", bm_arm)
            self.assertIn("Mooncloth Circlet", bm_arm)

            c_moon = _cons_card(p_moon)
            for tok in ("Combat Potion", "Survival", ">0%<", "Flask of Supreme Power", "consume-row-met"):
                self.assertIn(tok, c_moon)
            b_anara = (out_dir / "bosses" / "3341-anara-chillwind.html").read_text(encoding="utf-8")
            self.assertIn("Guild Upgrade Drops", b_anara)
            self.assertIn("wow-icon-item", b_anara)
            self.assertIn("Need", b_anara)
            self.assertNotIn(">Trinket 1<", b_anara)
            self.assertNotIn(">Spec<", b_anara)
            self.assertIn("wow-icon-spec", b_anara)

            # Raid Report card-first rework checks (Consumes & Enchants, Buffs & Cooldowns, Boss Cards)
            self.assertIn("pill-close", bd)
            self.assertIn("9 boss melee hits while armor shredded", bd)
            self.assertIn("Ench 7/10 raiders", bd)
            self.assertIn("flask drop (best pull)", bd)
            self.assertIn("no oil/stone", bd)
            self.assertIn("bar-track-empty", bd)
            ce_slice = bd.split('id="consumes-and-enchants"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Consumes &amp; Enchants", ce_slice)
            self.assertIn("prep-grid-exceptions", ce_slice)
            self.assertIn("prep-card", ce_slice)
            self.assertNotIn(">iLvl<", ce_slice)
            self.assertNotIn("Active (Alive)", ce_slice)
            self.assertNotIn(">Early D<", ce_slice)
            self.assertNotIn("Buffs · CD Exceptions", bd)
            bc_slice = bd.split('id="raid-buffs-cooldowns"', 1)[1].split("</details>", 1)[0]
            self.assertIn("buff-card", bc_slice)
            self.assertIn("buff-grid-compact", bc_slice)
            self.assertIn("buff-grid-detailed", bc_slice)  # ZwGK8Ba6CNmJxYWv has low Battle Shout (61%)
            for bname in ("Power Word: Fortitude", "Mark of the Wild", "Blessing of Might", "Battle Shout"):
                self.assertIn(bname, bc_slice)
            self.assertIn("Innervate", bc_slice)
            self.assertIn("/pull", bc_slice)
            self.assertIn("cd-card tone-neutral", bc_slice)
            self.assertIn("Battle Rezzes", bc_slice)
            for hidden_cd in ("Lay on Hands", "Tranquility", "Blessing of Protection", "Ice Block"):
                self.assertNotIn(hidden_cd, bc_slice)
            bd_pa = bd.split('id="player-action-table"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Player Actions", bd_pa)
            self.assertIn("action-grid", bd_pa)
            self.assertIn("action-card", bd_pa)
            self.assertIn("action-gap-row", bd_pa)
            self.assertIn("action-fix", bd_pa)
            self.assertIn("filterable-card", bd_pa)
            self.assertIn("data-specs=", bd_pa)
            self.assertNotIn("data-table", bd_pa)
            self.assertIn("spell_shadow_ragingscream.jpg", bd)  # Shadow Protection icon in fix text
            self.assertIn("ability_rogue_shadowstrike.jpg", bd)  # Shadow Strike icon in fix text
            self.assertIn("pull-ref-link", bd)
            self.assertIn("Cut early deaths on", bd)

            # UI review fixes: Above Pre-BiS status (no downgrade upgrades on Holy Priest) + Onyxia icon alias
            p_bauern = (out_dir / "players" / "bauern-milch.html").read_text(encoding="utf-8")
            self.assertIn("Above Pre-BiS", p_bauern)
            self.assertNotIn("65 → 50", p_bauern)
            self.assertNotIn("Budget mana pot", p_bauern)
            bosses_idx = (out_dir / "bosses" / "index.html").read_text(encoding="utf-8")
            self.assertIn("1084-icon.jpg", bosses_idx)
            self.assertNotIn("251084-icon.jpg", bosses_idx)
            self.assertIn("zone-1001.png", bosses_idx)
            self.assertIn("Upgrades", bosses_idx)

            # Phase 2: Static SVG clump mini-maps on report & boss pages
            self.assertIn("clump-svg", bd)
            self.assertIn("clump-svg", b_sonya)
            self.assertIn("svg-spread-ring", b_sonya)

            # WoWSims combat profile strip on boss pages (zone terrain, mob type/family, consumes)
            self.assertIn("boss-sim-profile", b_sonya)
            self.assertIn("Haunted", b_sonya)
            self.assertIn("Cavernous", b_sonya)
            self.assertIn("Flask of Natural", b_sonya)
            self.assertIn("wow-icon-ability", b_sonya)
            b_umb = (out_dir / "bosses" / "3488-umbrinoth.html").read_text(encoding="utf-8")
            self.assertIn("boss-sim-profile", b_umb)
            self.assertIn("Demon · Winged", b_umb)
            self.assertIn("Potion of Demon Slaying", b_umb)
            self.assertIn("inv_potion_27.jpg", b_umb)
            self.assertIn("Tank Ref:", b_umb)

            # Wowhead Forever links + power.js tooltips across pages (no competing title= on <a>)
            wh_cfg = "const whTooltips = {colorLinks: false, iconizeLinks: false, renameLinks: false};"
            wh_src = "https://wow.zamimg.com/widgets/power.js"
            wh_item_prefix = "https://www.wowhead.com/forever/item="
            for page_html in (idx, bd, p_barf, b_anara, b_umb):
                self.assertIn(wh_cfg, page_html)
                self.assertIn(wh_src, page_html)
            for page_html in (bd, p_barf, b_anara, b_umb):
                self.assertIn(wh_item_prefix, page_html)
                self.assertIn('target="_blank" rel="noopener noreferrer"', page_html)
            self.assertIn('href="https://www.wowhead.com/forever/item=13512"', p_barf)
            import re as _re
            for label, page_html in (("report", bd), ("barf", p_barf), ("anara", b_anara), ("umbrinoth", b_umb)):
                wh_tags = _re.findall(r'<a\b[^>]*href="https://www\.wowhead\.com/forever/item=[^"]*"[^>]*>', page_html)
                self.assertTrue(wh_tags, f"{label} should contain Wowhead Forever item links")
                for tag in wh_tags:
                    self.assertNotIn(" title=", tag, f"{label} Wowhead link has competing title attr: {tag}")
                    self.assertNotIn("item=0\"", tag, f"{label} has invalid item=0 link: {tag}")
            b_ony_path = out_dir / "bosses" / "251084-onyxia.html"
            if b_ony_path.exists():
                b_ony = b_ony_path.read_text(encoding="utf-8")
                self.assertIn("Dragonkin", b_ony)
                self.assertIn("Parry Haste", b_ony)

            # Top-of-report MVPs & Prep before Raid Debuffs cards (comp-aware + Wowhead spell links without title=)
            self.assertIn("debuff-overview-panel", bd)
            self.assertIn('<span class="panel-title">MVPs &amp; Prep</span>', bd)
            self.assertNotIn("MVPs &amp; Prep Summary", bd)
            mvp_match = _re.search(r'<section[^>]*id="raid-mvps"[^>]*>.*?</section>', bd, _re.S)
            self.assertIsNotNone(mvp_match)
            self.assertNotRegex(mvp_match.group(0), r"\([A-Z][a-z]+-[A-Za-z]+\)")
            self.assertIn('<span class="debuff-panel-title">Raid Debuffs</span>', bd)
            self.assertNotIn("Raid Debuffs &amp; Applicators", bd)
            self.assertLess(bd.index('id="raid-mvps"'), bd.index('id="raid-debuffs-overview"'))
            self.assertLess(bd.index('href="#raid-mvps"'), bd.index('href="#raid-debuffs-overview"'))
            self.assertIn("Sunder / Expose Armor", bd)
            self.assertIn('data-player="Firedust Asheborn"', bd)
            self.assertIn('title="Firedust Asheborn">Firedust</a>', bd)
            self.assertNotIn("Curse of the Elements", bd)  # ZwGK8Ba6CNmJxYWv has 0 Warlocks
            self.assertNotIn('class="debuff-name-text">Curse of Recklessness<', bd)  # no standalone CoR card
            self.assertIn("debuff-caster-head", bd)  # ZwGK8Ba6CNmJxYWv has backfilled trash casts
            spell_tags = _re.findall(r'<a\b[^>]*href="https://www\.wowhead\.com/forever/spell=[^"]*"[^>]*>', bd)
            self.assertTrue(spell_tags, "report should contain Wowhead Forever spell links")
            for tag in spell_tags:
                self.assertNotIn(" title=", tag, f"report Wowhead spell link has competing title attr: {tag}")

            hy_path = out_dir / "reports" / "2026-12-13-hyjal-summit-KLkwACdrxhWfGYZ1.html"
            self.assertTrue(hy_path.exists(), f"Missing expected report {hy_path}")
            hy = hy_path.read_text(encoding="utf-8")
            self.assertIn("debuff-overview-panel", hy)
            self.assertIn("Faerie Fire / CoR", hy)  # KLkwACdrxhWfGYZ1 merges Faerie Fire + CoR (EV-0256)
            self.assertIn("Curse of the Elements", hy)  # Sukuna Sama cast CoE 9x (23.9%)
            self.assertNotIn("Curse of Shadow", hy)  # unused optional curse omitted

            # Filtered debuff cards, Resto Druid exclusion, conditional casters & Sunder MT/peer discrepancy flags
            hy2_path = out_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html"
            self.assertTrue(hy2_path.exists(), f"Missing expected report {hy2_path}")
            hy2 = hy2_path.read_text(encoding="utf-8")
            self.assertNotIn("Fastest Kill", hy2)
            self.assertNotIn("Bosses Cleared", hy2)
            self.assertIn("Raid Duration", hy2)
            self.assertIn("Avoidable Damage", hy2)
            self.assertIn("raid-summary-strip tiles-4", hy2)
            self.assertIn("boss-grid-detailed", hy2)
            self.assertIn("boss-grid-compact", hy2)
            hy2_ce = hy2.split('id="consumes-and-enchants"', 1)[1].split("</details>", 1)[0]
            self.assertIn("prep-ok-strip", hy2_ce)
            hy2_bc = hy2.split('id="raid-buffs-cooldowns"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Battle Rezzes", hy2_bc)
            self.assertIn("Soulstones", hy2_bc)
            for bname in ("Power Word: Fortitude", "Mark of the Wild", "Blessing of Wisdom", "Blessing of Might", "Battle Shout"):
                self.assertIn(bname, hy2_bc)
            for bicon in (
                "spell_holy_wordfortitude.jpg",
                "spell_nature_regeneration.jpg",
                "spell_holy_sealofwisdom.jpg",
                "spell_holy_fistofjustice.jpg",
                "ability_warrior_battleshout.jpg",
            ):
                self.assertIn(bicon, hy2_bc)
            self.assertNotIn("buff-grid-detailed", hy2_bc)
            self.assertNotIn("buff-issue-row", hy2_bc)
            for hidden_cd in ("Lay on Hands", "Tranquility", "Blessing of Protection", "Ice Block"):
                self.assertNotIn(hidden_cd, hy2_bc)
            hy2_pa = hy2.split('id="player-action-table"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Player Actions", hy2_pa)
            self.assertIn("action-grid", hy2_pa)
            self.assertIn("action-card", hy2_pa)
            self.assertIn("action-gap-row", hy2_pa)
            self.assertIn("action-fix", hy2_pa)
            self.assertIn("filterable-card", hy2_pa)
            self.assertIn("data-specs=", hy2_pa)
            self.assertNotIn("data-table", hy2_pa)
            # Reworked boss drawer checks on hy2 (Wild King prog + Bandalar farm + zero tables)
            self.assertNotIn("data-table", hy2)
            self.assertLess(hy2.index('id="raid-bosses"'), hy2.index('id="player-action-table"'))
            self.assertLess(hy2.index('id="player-action-table"'), hy2.index('id="consumes-and-enchants"'))
            self.assertLess(hy2.index('id="consumes-and-enchants"'), hy2.index('id="raid-buffs-cooldowns"'))
            hy2_wk_full = hy2.split('id="boss-the-wild-king"', 1)[1].split("</section>", 1)[0]
            for tok in ("boss-drawer-bar", "boss-pulls-strip", "boss-mech-card", "boss-meter-row", "boss-role-card", "death-card", "clump-svg", "fault-log-row"):
                self.assertIn(tok, hy2_wk_full, f"Missing {tok} in Wild King drawer")
            self.assertNotIn("data-table", hy2_wk_full)
            hy2_band = hy2.split('id="boss-bandalar-summit-guardian"', 1)[1].split('id="boss-', 1)[0]
            for tok in ("boss-drawer-bar", "boss-meter-row", "boss-role-card"):
                self.assertIn(tok, hy2_band, f"Missing {tok} in Bandalar farm drawer")
            self.assertNotIn("data-table", hy2_band)
            for tok in ("6x", "near tank", "2x", "hit by ghost", "≥12 yd"):
                self.assertIn(tok, hy2_pa, f"Expected compacted label token {tok!r} in hy2 Player Actions")
            pa_cards = _re.findall(r'<article class="action-card (tone-(?:bad|warn))', hy2_pa)
            self.assertTrue(pa_cards)
            self.assertIn("tone-bad", pa_cards)
            self.assertIn("tone-warn", pa_cards)
            last_bad = max(i for i, t in enumerate(pa_cards) if t == "tone-bad")
            first_warn = min(i for i, t in enumerate(pa_cards) if t == "tone-warn")
            self.assertLess(last_bad, first_warn, "tone-bad action cards must appear before tone-warn cards")
            panel = hy2.split('id="raid-debuffs-overview"', 1)[1].split("</section>", 1)[0]
            self.assertNotIn("debuff-totals", panel)
            self.assertNotIn("debuff-cast-sub", panel)
            self.assertNotIn("debuff-panel-meta", panel)
            self.assertNotIn("debuff-target", panel)
            det_pos = panel.find("debuff-grid-detailed")
            cmp_pos = panel.find("debuff-grid-compact")
            self.assertGreater(det_pos, -1)
            self.assertGreater(cmp_pos, det_pos)
            det_slice = panel[det_pos:cmp_pos]
            cmp_slice = panel[cmp_pos:]
            for nm in ("Sunder / Expose Armor", "Faerie Fire / CoR", "Judgement of Wisdom"):
                self.assertIn(nm, det_slice, f"{nm} should be in detailed grid")
            for nm in ("Demo Shout / Roar", "Thunder Clap / Thunderfury", "Curse of the Elements"):
                self.assertIn(nm, cmp_slice, f"{nm} should be in compact grid")
            for hidden in (
                "Insect Swarm", "Judgement of Light", "Judgement of the Crusader",
                "Gift of Arthas", "Hunter&#x27;s Mark", "Fire Vulnerability",
            ):
                self.assertNotIn(hidden, panel, f"{hidden} should be hidden from debuff cards")
            for kept in (
                "Sunder / Expose Armor", "Faerie Fire / CoR", "Demo Shout / Roar",
                "Thunder Clap / Thunderfury", "Curse of the Elements",
                "Judgement of Wisdom",
            ):
                self.assertIn(kept, panel, f"{kept} should remain on debuff cards")
            cards = {}
            for art in _re.findall(r'<article class="debuff-card[^>]*>.*?</article>', panel, _re.S):
                nm_m = _re.search(r'class="debuff-name-text">([^<]+)</span>', art)
                if nm_m:
                    cards[nm_m.group(1)] = art

            # Sunder: Nahato Zz tagged MT; Firedust & Arnok flagged bad on trash; Oldy Jr clean
            sunder_card = cards["Sunder / Expose Armor"]
            self.assertIn("debuff-mt-tag", sunder_card)
            self.assertIn("Nahato Zz", sunder_card)
            s_rows = {
                _re.search(r'data-player="([^"]+)"', r).group(1): r
                for r in _re.findall(r'<div class="debuff-caster-row[^"]*">.*?</div>', sunder_card, _re.S)
            }
            self.assertIn("debuff-mt-tag", s_rows["Nahato Zz"])
            self.assertNotIn("debuff-cast-bad", s_rows["Nahato Zz"])
            self.assertNotIn("debuff-cast-warn", s_rows["Nahato Zz"])
            self.assertNotIn("debuff-cast-bad", s_rows["Oldy Jr"])
            self.assertNotIn("debuff-cast-warn", s_rows["Oldy Jr"])
            self.assertIn("debuff-cast-bad", s_rows["Firedust Asheborn"])
            self.assertIn("debuff-cast-bad", s_rows["Arnok Uruk"])

            # Faerie Fire / CoR: Guardian + Warlock + Balance shown; Resto Druids excluded
            ff_card = cards["Faerie Fire / CoR"]
            self.assertIn("Green Ka", ff_card)
            self.assertIn("Sukuna Sama", ff_card)
            self.assertIn("Barf Yznarf", ff_card)
            self.assertNotIn("Mr Loverlover", ff_card)
            self.assertNotIn("Erzdruide Ranni", ff_card)

            # Demo Shout (93%), Thunder Clap (84%), CoE (90%) hide casters when >= target
            for met_name in ("Demo Shout / Roar", "Thunder Clap / Thunderfury", "Curse of the Elements"):
                self.assertNotIn("debuff-casters", cards[met_name], f"{met_name} met target so casters should hide")

    def test_wild_king_fault_attribution_rendered_on_site(self):
        import re as _re
        from analyzers import common as _common
        if not os.path.isdir(os.path.join(_common.DATA_DIR, "zQW3hKHanc4m2vN6")):
            self.skipTest("Wild King report zQW3hKHanc4m2vN6 not archived locally")
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "raids.sqlite"
            site_dir = Path(tmp) / "_site"
            raid_db.build_db(db_path=str(db_path))
            build_site.build_site(db_path, site_dir, REPO_ROOT / "site")

            rep_html = (site_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html").read_text(encoding="utf-8")
            self.assertIn('3x <span class="fault-desc">hit by ghost</span>', rep_html)
            self.assertIn('6x <span class="fault-desc">near tank</span>', rep_html)
            self.assertIn("Mechanic Fault Log", rep_html)
            self.assertIn("Sampled 3/10 pulls", rep_html)

            # Detonate priority card must blame Nyuki One / Sukuna Sama / Barf Yznarf, NOT Oldy Jr
            det_match = _re.search(r'Detonate(?:</a>)? 2\.1x vs clean.*?</article>', rep_html, _re.S)
            self.assertIsNotNone(det_match)
            det_card = det_match.group(0)
            self.assertIn("Nyuki One", det_card)
            self.assertIn('3x <span class="fault-desc">hit by ghost</span>', det_card)
            self.assertNotIn("Oldy Jr", det_card)

            # Player career pages reflect fault attribution
            nyuki_html = (site_dir / "players" / "nyuki-one.html").read_text(encoding="utf-8")
            self.assertIn("times hit by ghost", nyuki_html)
            oldy_html = (site_dir / "players" / "oldy-jr.html").read_text(encoding="utf-8")
            self.assertNotIn("times hit by ghost", oldy_html)

    def test_boss_page_renders_structured_metadata_and_causal_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            test_analyzers._build_fixture(tmp)
            db_path = tmp_path / "raids.sqlite"
            out_dir = tmp_path / "_site"
            raid_db.build_db(
                data_dir=tmp,
                ref_dir=str(REPO_ROOT / "reference"),
                db_path=str(db_path),
                editorial_dir=str(tmp_path / "editorial"),
            )
            build_site.build_site(db_path, out_dir, REPO_ROOT / "site")

            anara_html = (out_dir / "bosses" / "3341-anara-chillwind.html").read_text(encoding="utf-8")
            self.assertIn("Dispel Hazard", anara_html)
            self.assertIn("Dispel: Magic (2-8s)", anara_html)
            self.assertIn("Controlled", anara_html)
            self.assertIn("https://www.wowhead.com/forever/spell=1271352", anara_html)
            self.assertIn("On dispel", anara_html)
            self.assertIn("Umbral Collapse", anara_html)
            self.assertIn("In-game tooltip", anara_html)
            self.assertIn("black hole is formed", anara_html)
            # No competing native title= on Wowhead spell link
            import re as _re
            m_link = _re.search(r'<a[^>]*href="https://www\.wowhead\.com/forever/spell=1271352"[^>]*>', anara_html)
            self.assertIsNotNone(m_link)
            self.assertNotIn("title=", m_link.group(0))

    def test_dispel_discipline_section_and_boss_cards_on_real_db(self):
        real_db = REPO_ROOT / "data" / "raids.sqlite"
        if not real_db.exists():
            self.skipTest("data/raids.sqlite not present")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            build_site.build_site(real_db, out_dir, REPO_ROOT / "site")
            hy2 = (out_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html").read_text(encoding="utf-8")

            # Section order: #raid-bosses < #player-action-table < #dispel-discipline < #consumes-and-enchants < #raid-buffs-cooldowns
            self.assertLess(hy2.index('id="raid-bosses"'), hy2.index('id="player-action-table"'))
            self.assertLess(hy2.index('id="player-action-table"'), hy2.index('id="dispel-discipline"'))
            self.assertLess(hy2.index('id="dispel-discipline"'), hy2.index('id="consumes-and-enchants"'))
            self.assertLess(hy2.index('id="consumes-and-enchants"'), hy2.index('id="raid-buffs-cooldowns"'))
            self.assertLess(hy2.index('href="#player-action-table"'), hy2.index('href="#dispel-discipline"'))
            self.assertLess(hy2.index('href="#dispel-discipline"'), hy2.index('href="#consumes-and-enchants"'))
            self.assertNotIn("data-table", hy2)

            # Dispel Discipline panel content
            dd = hy2.split('id="dispel-discipline"', 1)[1].split("</details>", 1)[0]
            self.assertIn("Dispel Discipline", dd)
            self.assertIn("Bozo List", dd)
            self.assertNotIn("naughty", dd.lower())
            self.assertIn("Dispel Shoutouts", dd)
            self.assertIn("dispel-overview-grid", dd)
            self.assertIn("dispel-boss-grid", dd)
            self.assertIn("All Capable", dd)
            self.assertIn("Controlled", dd)
            self.assertIn("Agnes Sunflame", dd)
            self.assertIn("Mr Loverlover", dd)
            self.assertIn("Nyuki One", dd)
            # Dispel spell links (Wowhead Forever, zero nested <a> in .dispel-tag-chip)
            self.assertIn("https://www.wowhead.com/forever/spell=1272973", dd)  # Ruination
            self.assertIn("https://www.wowhead.com/forever/spell=1271352", dd)  # Umbral Mark
            import re as _re
            for chip in _re.findall(r'<span class="dispel-tag-chip[^"]*">.*?</span>', dd, _re.S):
                self.assertEqual(len(_re.findall(r"<a\b", chip)), chip.count("</a>"), f"Unbalanced links in {chip}")

            # Boss drawer dispel cards on both farm (Sylvestris) and prog (Wild King, Anara) bosses
            sylv_drawer = hy2.split('data-boss-drawer="boss-sylvestris-dusksong"', 1)[1].split('data-boss-drawer="', 1)[0]
            sylv_disp = sylv_drawer.split('class="boss-dispel-grid', 1)[1].split('class="boss-block-label">Performance', 1)[0]
            self.assertIn("boss-dispel-card", sylv_disp)
            self.assertIn("All Capable", sylv_disp)
            self.assertIn("Bozo (0)", sylv_disp)
            self.assertIn("https://www.wowhead.com/forever/spell=1272973", sylv_disp)
            self.assertIn("Agnes Sunflame", sylv_disp)
            self.assertNotIn("Mugisan Xii", sylv_disp)  # died early (<35% alive)

            anara_drawer = hy2.split('data-boss-drawer="boss-anara-chillwind"', 1)[1].split('data-boss-drawer="', 1)[0]
            anara_disp = anara_drawer.split('class="boss-dispel-grid"', 1)[1].split('class="boss-block-label">Performance', 1)[0]
            self.assertIn("boss-dispel-card", anara_disp)
            self.assertIn("Controlled", anara_disp)
            self.assertNotIn("Bozo (0)", anara_disp)
            self.assertIn("https://www.wowhead.com/forever/spell=1271352", anara_disp)

            # Buffs & cooldowns spell links + player/boss pages check
            self.assertIn("https://www.wowhead.com/forever/spell=10958", hy2)  # Shadow Protection (Priest, not potion 17548)
            self.assertIn("https://www.wowhead.com/forever/spell=10157", hy2)  # Arcane Intellect
            self.assertIn("https://www.wowhead.com/forever/spell=29166", hy2)  # Innervate

            # Zero naughty + zero competing title= on Wowhead spell links or nested <img>
            sylv_page = (out_dir / "bosses" / "3340-sylvestris-dusksong.html").read_text(encoding="utf-8")
            self.assertIn("All Capable", sylv_page)
            player_pages = sorted((out_dir / "players").glob("*.html"))
            sample_player = next(p.read_text(encoding="utf-8") for p in player_pages if p.name != "index.html")
            for label, html_txt in (("report", hy2), ("boss", sylv_page), ("player", sample_player)):
                self.assertNotIn("naughty", html_txt.lower(), f"{label} still contains 'naughty'")
                for m_wh in _re.finditer(r'(<a\b[^>]*href="https://www\.wowhead\.com/forever/spell=[^"]*"[^>]*>)(.*?)</a>', html_txt, _re.S):
                    open_tag, inner = m_wh.group(1), m_wh.group(2)
                    self.assertNotIn(" title=", open_tag, f"{label} spell link has competing title=: {open_tag}")
                    for img_tag in _re.findall(r"<img\b[^>]*>", inner):
                        self.assertNotIn(" title=", img_tag, f"{label} img inside spell link has competing title=: {img_tag}")

    def test_gear_upgrades_accuracy_issue_19(self) -> None:
        import re
        real_db = Path(__file__).resolve().parent.parent / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not present")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            build_site.build_site(real_db, out_dir, REPO_ROOT / "site")

            # No non-DPS player has a duplicate role-gain-pill stat chip
            for p_html_path in sorted((out_dir / "players").glob("*.html")):
                if p_html_path.name == "index.html":
                    continue
                p_html = p_html_path.read_text(encoding="utf-8")
                for m in re.finditer(r'<span class="role-gain-pill">([^<]+)</span>(.*?)</div>', p_html, re.S):
                    pill = m.group(1).strip()
                    chips = [c.strip() for c in re.findall(r'<span class="stat-chip [^"]+">([^<]+)</span>', m.group(2))]
                    self.assertNotIn(pill, chips, f"Duplicate pill '{pill}' in {p_html_path.name}: {chips}")

            # Bauern Milch: net-negative Pre-BiS items are Sidegrades (0 Upgrades) in Armory panel
            bm = (out_dir / "players" / "bauern-milch.html").read_text(encoding="utf-8")
            bm_arm = bm.split('id="gear-bis-diff"', 1)[1].split("</section>", 1)[0]
            self.assertIn("0 Upgrades", bm_arm)
            self.assertIn("Sidegrade", bm_arm)
            self.assertIn("is-sidegrade", bm_arm)
            self.assertNotIn("is-upgrade", bm_arm)

            # Oldy Jr: Deathbringer + 16 Upgrades in Armory panel, no drop source text, full stat chips preserved
            oj = (out_dir / "players" / "oldy-jr.html").read_text(encoding="utf-8")
            oj_arm = oj.split('id="gear-bis-diff"', 1)[1].split("</section>", 1)[0]
            self.assertIn("Deathbringer", oj_arm)
            self.assertIn("16 Upgrades", oj_arm)
            self.assertNotIn("Drop:", oj_arm)
            self.assertNotIn("Quest:", oj_arm)
            # Full stat chips preserved in Armory Legs slot (Mortal King Legguards)
            legs_row = [r for r in oj_arm.split('<div class="armory-slot-row') if "Mortal King Legguards" in r][0]
            self.assertIn("+1.3% Exp", legs_row)
            self.assertIn("+16 Agi", legs_row)

    def test_mvp_and_top_priorities_alignment_issue_14(self) -> None:
        real_db = Path(__file__).resolve().parent.parent / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not present")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            build_site.build_site(real_db, out_dir, REPO_ROOT / "site")
            hy2 = (out_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html").read_text(encoding="utf-8")

            # Cleanest Mechanics must NOT award a player flagged for avoidable/tank_only damage (e.g. Oldy Jr Cosmic Wrath)
            mvps = hy2.split('id="raid-mvps"', 1)[1].split("</section>", 1)[0]
            clean_card = mvps.split("Cleanest Mechanics", 1)[1].split("</article>", 1)[0]
            self.assertNotIn("Oldy Jr", clean_card)

            # Top Priorities: Lunar Venting is raid-wide AoE summary (no named individuals)
            prios = hy2.split('id="top-priorities"', 1)[1].split("</section>", 1)[0]
            for card in re.findall(r'<article class="prio-card.*?</article>', prios, re.S):
                if "Lunar Venting" in card:
                    offs = card.split('class="prio-offenders"', 1)[1].split('class="prio-fix"', 1)[0]
                    self.assertIn("Raid-wide AoE", offs)
                    self.assertNotIn("data-player=", offs)
                if "early deaths starved" in card:
                    offs = card.split('class="prio-offenders"', 1)[1].split('class="prio-fix"', 1)[0]
                    self.assertIn("data-player=", offs)
                    self.assertIn("#", offs)

    def test_readiness_enchants_and_consumes_issue_15(self) -> None:
        real_db = Path(__file__).resolve().parent.parent / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not present")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            build_site.build_site(real_db, out_dir, REPO_ROOT / "site")

            # Guild Roster: no bare 6/6*, 4/6 is cell-bad, Early D / Raid normalized
            roster_html = (out_dir / "players" / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("6/6*</span>", roster_html)
            self.assertIn("Early D / Raid", roster_html)
            self.assertIn("/raid</strong>", roster_html)
            self.assertRegex(roster_html, r'class="align-right cell-bad"[^>]*>4/6<')

            # Bauern Milch: Combat Potion 100%, Survival 0% (split counts, concise % inline next to slot name)
            bm = (out_dir / "players" / "bauern-milch.html").read_text(encoding="utf-8")
            bm_cons = bm.split("player-consumes-section", 1)[1].split("</section>", 1)[0]
            cp_row = bm_cons.split("Combat Potion", 1)[1].split("</tr>", 1)[0]
            sv_row = bm_cons.split("Survival", 1)[1].split("</tr>", 1)[0]
            self.assertIn(">100%<", cp_row)
            self.assertIn(">0%<", sv_row)
            # Unified threshold: 76% oil is >= 70% target, so not listed in Shopping List
            bm_shop = bm.split('class="checklist-pre"', 1)[1].split("</pre>", 1)[0] if 'class="checklist-pre"' in bm else ""
            self.assertNotIn("Weapon Oil (76%", bm_shop)
            self.assertIn("Survival", bm_shop)

            # Oldy Jr: Combat Potion 0%, Survival 40%
            oj = (out_dir / "players" / "oldy-jr.html").read_text(encoding="utf-8")
            oj_cons = oj.split("player-consumes-section", 1)[1].split("</section>", 1)[0]
            oj_cp = oj_cons.split("Combat Potion", 1)[1].split("</tr>", 1)[0]
            oj_sv = oj_cons.split("Survival", 1)[1].split("</tr>", 1)[0]
            self.assertIn(">0%<", oj_cp)
            self.assertIn(">40%<", oj_sv)
            oj_shop = oj.split('class="checklist-pre"', 1)[1].split("</pre>", 1)[0]
            self.assertIn("Survival", oj_shop)
            oj_hist = oj.split('id="readiness-history"', 1)[1].split("</details>", 1)[0]
            self.assertIn("6/6 std", oj_hist)
            self.assertIn("miss Neck", oj_hist)

            # Raid report Rep ench: label & Elixir of the Owl typo fix
            hy2 = (out_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html").read_text(encoding="utf-8")
            self.assertIn("Rep ench:", hy2)
            self.assertNotIn("INT by Arcane Intellect", hy2)

    def test_inline_icon_auto_linker_and_dispel_labels_issue_16(self) -> None:
        icons = build_site.IconCatalog(
            boss_ids={"council of thorns": 3347},
            ability_icons={
                "thorns": "spell_nature_thorns.jpg",
                "dispel magic": "spell_holy_dispelmagic.jpg",
                "mass insect swarm": "spell_nature_insectswarm.jpg",
            },
            spell_ids_by_name={
                "mass insect swarm": 1289133,
            },
        )
        linked = build_site.inject_ability_icons_html(
            "Help dispel Magic on Council of Thorns (Mass Insect Swarm)",
            icons,
            size=14,
        )
        self.assertNotIn("spell_nature_thorns.jpg", linked)
        self.assertNotIn("spell_holy_dispelmagic.jpg", linked)
        self.assertIn("spell_nature_insectswarm.jpg", linked)

        row_html = build_site._render_action_gap_row(
            {
                "kind": "dispel",
                "ability_name": "Mass Insect Swarm",
                "text": "0 dispels on Mass Insect Swarm (Council of Thorns)",
            },
            icons,
        )
        self.assertNotIn("0 dispels ·", row_html)
        self.assertIn("Mass Insect Swarm", row_html)
        self.assertIn("0 dispels (Council of Thorns)", row_html)

    def test_layout_polish_and_trends_issue_18(self) -> None:
        real_db = Path(__file__).resolve().parent.parent / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not present")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            build_site.build_site(real_db, out_dir, REPO_ROOT / "site")

            # Home audit title strips duplicate trailing date
            home = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("audit — 2026-12-23", home)
            self.assertIn("2026-12-23", home)

            # Compact boss card chevron, single dispel grid class, Parse column hint
            hy2 = (out_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html").read_text(encoding="utf-8")
            self.assertIn("boss-compact-chev", hy2)
            self.assertIn("boss-dispel-grid is-single", hy2)
            self.assertIn("boss-meter-col-head", hy2)
            self.assertIn("★ standout", hy2)

            # Player Armory panel shows 6/6 Std · miss Neck and WoW Armory slot columns
            oj = (out_dir / "players" / "oldy-jr.html").read_text(encoding="utf-8")
            self.assertIn("player-armory-panel", oj)
            self.assertIn("6/6 Std", oj)
            self.assertNotIn("6/6 Ench", oj)

            # Boss Detail: NEW! -> NEW! trend computes raw NT/m delta (not dummy steady)
            anara = (out_dir / "bosses" / "3341-anara-chillwind.html").read_text(encoding="utf-8")
            if "NEW!" in anara:
                new_rows = [
                    tr for tr in re.findall(r"<tr[^>]*>.*?</tr>", anara, re.S)
                    if tr.count("NEW!") >= 2
                ]
                if new_rows:
                    self.assertFalse(all("→ steady" in tr for tr in new_rows), new_rows[:2])

    def test_ui_review_v2_fixes(self) -> None:
        real_db = Path(__file__).resolve().parent.parent / "data" / "raids.sqlite"
        if not real_db.is_file():
            self.skipTest("data/raids.sqlite not present")
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "_site"
            build_site.build_site(real_db, out_dir, REPO_ROOT / "site")

            # Player Career: unified gap label, per-slot Flask/Elixir uptimes (no pooled ↑), Sidegrade chips in always-open Armory
            bm = (out_dir / "players" / "bauern-milch.html").read_text(encoding="utf-8")
            bm_cons = bm.split("player-consumes-section", 1)[1].split("</section>", 1)[0]
            self.assertIn("3 latest · 1 avg gap · Holy", bm_cons)
            self.assertNotIn("pooled ↑", bm_cons)
            self.assertIn("Flask", bm_cons)
            self.assertIn("88%", bm_cons)
            self.assertIn("33%", bm_cons)
            self.assertIn("30%", bm_cons)
            bm_arm = bm.split('id="gear-bis-diff"', 1)[1].split("</section>", 1)[0]
            self.assertTrue("stat-pos" in bm_arm or "stat-neg" in bm_arm)

            barf = (out_dir / "players" / "barf-yznarf.html").read_text(encoding="utf-8")
            barf_cons = barf.split("player-consumes-section", 1)[1].split("</section>", 1)[0]
            self.assertNotIn("pooled ↑", barf_cons)
            self.assertIn("Crit Elixir", barf_cons)
            self.assertIn("0%", barf_cons)
            self.assertIn("Elixir of the Owl", barf)

            oj = (out_dir / "players" / "oldy-jr.html").read_text(encoding="utf-8")
            self.assertIn("player-armory-panel", oj)
            self.assertIn("dps-gain-sim", oj)
            self.assertIn("MISSING (opt)", oj)

            # Raid Report: accurate consumes pills, tank-aware action coaching, no Oldy combat-pot contradiction
            hy2 = (out_dir / "reports" / "2026-12-27-hyjal-summit-zQW3hKHanc4m2vN6.html").read_text(encoding="utf-8")
            ce_head = hy2.split('id="consumes-and-enchants"', 1)[1].split("</summary>", 1)[0]
            self.assertIn("5 flask gaps (1 best drop)", ce_head)
            self.assertIn("3 food gaps", ce_head)
            self.assertIn("2 oil gaps (1 none)", ce_head)

            pa = hy2.split('id="player-action-table"', 1)[1].split("</details>", 1)[0]
            self.assertIn("near co-tank", pa)
            self.assertIn("Separate tanks / keep melee clear", pa)
            self.assertNotIn("0 combat pots", pa)
            self.assertIn("action-gap-more", pa)

            # Anara drawer: +N more early, Tank pill, no slow >8s on Lunar/Umbral Fire, Sukuna died early
            anara_drw = hy2.split('id="boss-anara-chillwind"', 1)[1].split("</details>", 1)[0]
            self.assertIn("more early", anara_drw)
            self.assertIn(">Tank<", anara_drw)
            for ab_nm in ("Lunar Fire", "Umbral Fire"):
                card = [c for c in anara_drw.split('<article class="boss-dispel-card') if ab_nm in c][0]
                self.assertNotIn("slow &gt;8s", card)
            dps_grid = anara_drw.split('class="boss-meter-grid"', 1)[1].split('<div class="boss-sub-label">', 1)[0]
            suk_row = [r for r in dps_grid.split("boss-meter-row") if "Sukuna" in r][0]
            self.assertIn("died early", suk_row)

            # Dispel Discipline: LOW Barf included in Malignancy proportional bar list
            dd = hy2.split('id="dispel-discipline"', 1)[1].split("</details>", 1)[0]
            boss_grid = dd.split("dispel-boss-grid", 1)[1]
            malign = [c for c in boss_grid.split('<article class="boss-dispel-card') if "Malignancy" in c][0]
            bars = malign.split("boss-dispel-bar-list", 1)[1].split('<div class="boss-dispel-bozo"', 1)[0]
            self.assertIn("Barf", bars)

            # Boss Detail: collapsed tooltip details + items/needs badge
            b_an = (out_dir / "bosses" / "3341-anara-chillwind.html").read_text(encoding="utf-8")
            self.assertIn("mech-spell-details", b_an)
            self.assertRegex(b_an, r"\d+ items · \d+ needs")
            self.assertIn("7 items · 36 needs", b_an)
            self.assertIn("raider-absent", b_an)

            # Player Career: Row 1 (Career Summary + Shoutouts + Last Raid Action Items),
            # Row 2 (full-width single-line Consumes), Section 3 (always-open WoW Armory Gear & Upgrades),
            # no Historical Action Items table, >80% consumables greyed out (with grayscale CSS),
            # and Readiness/Enchants/Consumes History at the bottom of all sections.
            ken = (out_dir / "players" / "kenpachi-zaaraki.html").read_text(encoding="utf-8")
            self.assertIn("player-intro-grid has-all-3", ken)
            self.assertLess(ken.index("card-summary"), ken.index("card-shoutouts"))
            self.assertLess(ken.index("card-shoutouts"), ken.index("card-last-actions"))
            self.assertLess(ken.index("player-intro-grid"), ken.index("player-consumes-section"))
            self.assertLess(ken.index("player-consumes-section"), ken.index('id="gear-bis-diff"'))
            self.assertIn("card-shoutouts", ken)
            self.assertIn("card-last-actions", ken)
            self.assertIn("×4", ken)
            self.assertIn("2026-12-27 · Hyjal", ken)
            self.assertNotIn("Historical Action Items", ken)
            ken_intro = ken.split("player-intro-grid", 1)[1].split("player-consumes-section", 1)[0]
            self.assertNotIn("Hurricane", ken_intro)  # older raid action item excluded
            self.assertNotIn("<table", ken_intro)  # condensed card, no table
            ken_sec_ids = re.findall(r'<details[^>]*id="([^"]+)"', ken)
            self.assertEqual(ken_sec_ids[-1], "readiness-history")
            self.assertNotIn("gear-bis-diff", ken_sec_ids)  # Armory is always-open <section>, not collapsed <details>

            arnok = (out_dir / "players" / "arnok-uruk.html").read_text(encoding="utf-8")
            self.assertIn("player-intro-grid has-summary-actions", arnok)
            self.assertIn("card-summary", arnok)
            self.assertNotIn("card-shoutouts", arnok)
            self.assertIn("card-last-actions", arnok)
            arnok_sec_ids = re.findall(r'<details[^>]*id="([^"]+)"', arnok)
            self.assertEqual(arnok_sec_ids[-1], "readiness-history")

            barf = (out_dir / "players" / "barf-yznarf.html").read_text(encoding="utf-8")
            barf_intro = barf.split("player-intro-grid", 1)[1].split("player-consumes-section", 1)[0]
            self.assertIn("Low decurses ·", barf_intro)
            self.assertIn("Ruination", barf_intro)
            self.assertIn("Low dispels ·", barf_intro)
            self.assertIn("Malignancy", barf_intro)
            self.assertIn("8 vs 55 avg", barf_intro)
            barf_cons = barf.split("player-consumes-section", 1)[1].split("</section>", 1)[0]
            self.assertIn("Elixir of the Owl", barf_cons)
            self.assertIn("Crit Elixir", barf_cons)
            self.assertIn("+2% Crit", barf_cons)
            self.assertNotIn("overwritten by AI", barf_cons)
            self.assertNotIn("(+47 SP)", barf_cons)
            self.assertIn("+47 SP", barf_cons)
            barf_arm = barf.split('id="gear-bis-diff"', 1)[1].split("</section>", 1)[0]
            self.assertLess(barf_arm.index("armory-col-left"), barf_arm.index("armory-col-right"))
            self.assertLess(barf_arm.index("armory-col-right"), barf_arm.index("armory-weapons-row"))
            # Verify WoW Armory left/right slot order on Barf Yznarf
            barf_left = barf_arm.split("armory-col-left", 1)[1].split("armory-col-right", 1)[0]
            for a_sl, b_sl in (("Head", "Neck"), ("Neck", "Shoulder"), ("Shoulder", "Back"), ("Back", "Chest"), ("Chest", "Wrist")):
                self.assertLess(barf_left.index(f">{a_sl}<"), barf_left.index(f">{b_sl}<"))
            barf_right = barf_arm.split("armory-col-right", 1)[1].split("armory-weapons-row", 1)[0]
            for a_sl, b_sl in (("Hands", "Waist"), ("Waist", "Legs"), ("Legs", "Feet"), ("Feet", "Finger 1"), ("Finger 1", "Finger 2"), ("Finger 2", "Trinket 1"), ("Trinket 1", "Trinket 2")):
                self.assertLess(barf_right.index(f">{a_sl}<"), barf_right.index(f">{b_sl}<"))
            self.assertNotIn("Quest:", barf_arm)
            self.assertNotIn("Vendor:", barf_arm)
            # Barf Yznarf: full Phase 1 BiS targets populated (from druid/balance/defaults.siml) with real WoWSims DPS% gains
            t1_row = [r for r in barf_arm.split('<div class="armory-slot-row') if "Weakness Analyzer" in r][0]
            self.assertIn("dps-gain-sim", t1_row)
            self.assertIn("WoWSims Forever", t1_row)
            self.assertIn(">BiS<", t1_row)
            t2_row = [r for r in barf_arm.split('<div class="armory-slot-row') if "Prism of Duality" in r][0]
            self.assertIn("dps-gain-sim", t2_row)
            self.assertIn("WoWSims Forever", t2_row)
            mh_row = [r for r in barf_arm.split('<div class="armory-slot-row') if "Soulrip Staff" in r][0]
            self.assertIn("dps-gain-sim", mh_row)
            # Agnes Sunflame: Eye of the Beast (+1% spell crit) vs Weakness Analyzer (+18 SP) shows real WoWSims DPS% & -1% Crit
            agnes = (out_dir / "players" / "agnes-sunflame.html").read_text(encoding="utf-8")
            ag_t1 = [r for r in agnes.split('<div class="armory-slot-row') if "Weakness Analyzer" in r][0]
            self.assertIn("dps-gain-sim", ag_t1)
            self.assertIn("-1% Crit", ag_t1)
            # Nyuki One (melee): Blackhand's Breadth (+1% melee crit) vs Adaptive Combat Assistant shows -1% Crit & WoWSims delta,
            # while Drazhuul (2H weapon) gets a real WoWSims +DPS% pill
            nyuki = (out_dir / "players" / "nyuki-one.html").read_text(encoding="utf-8")
            ny_t1 = [r for r in nyuki.split('<div class="armory-slot-row') if "Adaptive Combat Assistant" in r][0]
            self.assertIn("WoWSims Forever", ny_t1)
            self.assertIn("-1% Crit", ny_t1)
            ny_mh = [r for r in nyuki.split('<div class="armory-slot-row') if "Drazhuul" in r][0]
            self.assertIn("dps-gain-sim", ny_mh)

            css_txt = (out_dir / "assets" / "style.css").read_text(encoding="utf-8")
            self.assertIn("filter: grayscale(1);", css_txt)


if __name__ == "__main__":
    unittest.main()
