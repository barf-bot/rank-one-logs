"""Tests for scripts/build_site.py (pure stdlib unittest)."""

from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_site  # noqa: E402


class DetailsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.details: list[dict[str, str | bool]] = []
        self.ids: set[str] = set()
        self.jump_targets: list[str] = []
        self.boss_marker_hrefs: list[str] = []
        self.hrefs: list[str] = []
        self.srcs: list[str] = []
        self._a_depth: int = 0
        self.has_nested_anchor: bool = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = {k: ("" if v is None else v) for k, v in attrs}
        if "id" in ad and ad["id"]:
            self.ids.add(ad["id"])
        if tag == "details":
            self.details.append(
                {
                    "id": ad.get("id", ""),
                    "class": ad.get("class", ""),
                    "open": any(k == "open" for k, _v in attrs),
                    "default_open": ad.get("data-default-open", ""),
                }
            )
        if tag == "a":
            if self._a_depth > 0:
                self.has_nested_anchor = True
            self._a_depth += 1
            if ad.get("href"):
                self.hrefs.append(ad["href"])
                if "data-jump-target" in ad:
                    self.jump_targets.append(ad["data-jump-target"])
                if "tl-boss-marker" in ad.get("class", "").split():
                    self.boss_marker_hrefs.append(ad["href"])
        if tag == "link" and ad.get("href"):
            self.hrefs.append(ad["href"])
        if tag in ("script", "img") and ad.get("src"):
            self.srcs.append(ad["src"])

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._a_depth > 0:
            self._a_depth -= 1


class TestBuildSite(unittest.TestCase):
    def test_wcl_parse_tiers(self) -> None:
        self.assertEqual(build_site.wcl_parse_class(100), "wcl-gold")
        self.assertEqual(build_site.wcl_parse_class(99), "wcl-pink")
        self.assertEqual(build_site.wcl_parse_class(95), "wcl-orange")
        self.assertEqual(build_site.wcl_parse_class(81), "wcl-purple")
        self.assertEqual(build_site.wcl_parse_class(60), "wcl-blue")
        self.assertEqual(build_site.wcl_parse_class(38), "wcl-green")
        self.assertEqual(build_site.wcl_parse_class(17), "wcl-gray")

    def test_class_inference_and_inline_coloring(self) -> None:
        sample = [
            "| Player | Spec | iLvl |",
            "|---|---|---:|",
            "| Iron Mîke | Paladin-Protection | 60 |",
            "| Bauern Milch | Priest-Holy | 61 |",
            "| Evo Godslayer | Rogue-Subtlety | 58 |",
        ]
        classes = build_site.infer_player_classes(sample)
        self.assertEqual(classes["Iron Mîke"], "paladin")
        self.assertEqual(classes["Bauern Milch"], "priest")
        self.assertEqual(classes["Evo Godslayer"], "rogue")

        matcher = build_site.PlayerMatcher(classes)
        out = build_site.render_inline("Hit on **Iron Mîke** and Bauern Milch", matcher, highlight_players=True)
        self.assertIn('class="player-name cls-paladin" data-player="Iron Mîke"', out)
        self.assertIn('class="player-name cls-priest" data-player="Bauern Milch"', out)

    def test_xss_escaping_and_unsafe_links(self) -> None:
        out = build_site.render_inline(
            '<script>alert(1)</script> [click](javascript:alert(2)) [ok](https://example.com) **bold** *it* `code`',
            None,
            highlight_players=False,
        )
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", out)
        self.assertNotIn("javascript:", out)
        self.assertIn('<a href="https://example.com" target="_blank" rel="noopener">ok</a>', out)
        self.assertIn("<strong>bold</strong>", out)
        self.assertIn("<em>it</em>", out)
        self.assertIn("<code>code</code>", out)

    def test_markdown_blocks_render_tables_lists_and_callouts(self) -> None:
        lines = [
            "> **Kill-Gap (#60):** 2.66% left",
            "",
            "| Player | Parse | Result |",
            "|---|---:|---|",
            "| Oldy Jr | 81 | KILL |",
            "",
            "- Item one",
            "- Item two",
            "",
            "1. First",
            "2. Second",
        ]
        matcher = build_site.PlayerMatcher({"Oldy Jr": "warrior"})
        html_out, players = build_site.render_markdown_blocks(lines, matcher, "scorecard", {}, False)
        self.assertIn('<blockquote class="callout">', html_out)
        self.assertIn('<table class="data-table">', html_out)
        self.assertIn("wcl-purple", html_out)
        self.assertIn("pill-kill", html_out)
        self.assertIn('<ul class="md-list">', html_out)
        self.assertIn('<ol class="md-list md-olist">', html_out)
        self.assertIn("Oldy Jr", players)

    def test_no_button_inside_summary(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            build_site.build_site(REPO_ROOT / "reports", out_dir, REPO_ROOT / "site")
            for html_file in (out_dir / "reports").glob("*.html"):
                content = html_file.read_text(encoding="utf-8")
                summaries = re.findall(r"<summary\b[^>]*>(.*?)</summary>", content, re.S)
                for s in summaries:
                    self.assertNotIn("<button", s, f"Found <button> inside <summary> in {html_file.name}")

    def test_split_fix_lines(self) -> None:
        self.assertEqual(
            build_site.split_fix_lines("Do NOT clump with Mark of the Raven — top clean kills take ~7x less Mark damage."),
            [
                ("Do NOT clump with Mark of the Raven", False),
                ("Top clean kills take ~7x less Mark damage", True),
            ],
        )
        self.assertEqual(
            build_site.split_fix_lines(
                "Avoid orb paths / soak cleanly away from low-HP raid members; check Shadow Protection."
            ),
            [
                ("Avoid orb paths / soak cleanly away from low-HP raid members", False),
                ("Check Shadow Protection", False),
            ],
        )
        self.assertEqual(
            build_site.split_fix_lines("Move out of Hurricane AoE channel promptly (top clean kills average ~23k total NT dmg)."),
            [
                ("Move out of Hurricane AoE channel promptly", False),
                ("Top clean kills average ~23k total NT dmg", True),
            ],
        )
        self.assertEqual(
            build_site.split_fix_lines("Clean up 1-2 early deaths & finish execute cleanly"),
            [
                ("Clean up 1-2 early deaths", False),
                ("Finish execute cleanly", False),
            ],
        )

    def test_role_inference_and_badges(self) -> None:
        self.assertEqual(build_site.spec_to_role("Warrior-Protection"), "tank")
        self.assertEqual(build_site.spec_to_role("Druid-Guardian"), "tank")
        self.assertEqual(build_site.spec_to_role("Priest-Holy"), "healer")
        self.assertEqual(build_site.spec_to_role("Druid-Restoration"), "healer")
        self.assertEqual(build_site.spec_to_role("Rogue-Subtlety"), "dps")
        self.assertEqual(build_site.spec_to_role("Druid-Balance"), "dps")
        self.assertIsNone(build_site.spec_to_role(""))

        for role, title in (("tank", "Tank"), ("healer", "Healer"), ("dps", "DPS")):
            badge = build_site.role_icon_html(role)
            self.assertIn(f'class="role-badge role-{role}"', badge)
            self.assertIn(f'title="{title}"', badge)
            self.assertIn(f'<img class="role-icon role-{role}" src="../assets/role-{role}.png"', badge)
        self.assertEqual(build_site.role_icon_html("unknown"), "")

        matcher = build_site.PlayerMatcher(
            {"Mr Loverlover": "druid", "Oldy Jr": "warrior", "Green Ka": "druid"},
            {"Mr Loverlover": "healer", "Oldy Jr": "dps", "Green Ka": "tank"},
        )
        # Suffix (healer) stripped when role icon is rendered
        cell_html, _cls = build_site.format_cell(
            "Mr Loverlover (healer)", "player", "subsection", matcher, {}, False
        )
        self.assertIn("role-badge role-healer", cell_html)
        self.assertNotIn("(healer)", cell_html)

        # Inline prose highlighting includes role icon before class-colored name
        inline = build_site.render_inline("MVP: **Oldy Jr**", matcher, highlight_players=True)
        self.assertIn("role-badge role-dps", inline)
        self.assertIn('class="player-name cls-warrior" data-player="Oldy Jr"', inline)

    def test_load_icon_catalog(self) -> None:
        catalog = build_site.load_icon_catalog(REPO_ROOT / "data")
        self.assertEqual(catalog.zone_ids.get("barrow deeps"), 3003)
        self.assertEqual(catalog.zone_ids.get("hyjal summit"), 3002)
        self.assertEqual(catalog.boss_ids.get("sonya darkhallow"), 3490)
        self.assertIn("bosses/3490-icon.jpg", catalog.boss_icon_html("Sonya Darkhallow"))
        self.assertIn("icons/Paladin.jpg", catalog.class_icon_html("paladin"))
        self.assertIn("icons/Druid-Balance.jpg", catalog.spec_icon_html("Druid-Balance"))
        self.assertIn("abilities/", catalog.ability_icon_html("Mark of the Raven"))
        self.assertIn("spell_nature_reincarnation.jpg", catalog.ability_icon_html("Rebirth"))

    def test_full_build_and_collapsible_defaults(self) -> None:
        reports_dir = REPO_ROOT / "reports"
        md_files = sorted(reports_dir.glob("*.md"))
        self.assertGreaterEqual(len(md_files), 5)

        with tempfile.TemporaryDirectory() as td:
            out_dir = Path(td)
            written = build_site.build_site(reports_dir, out_dir, REPO_ROOT / "site")
            self.assertEqual(len(written), len(md_files) + 1)

            self.assertTrue((out_dir / ".nojekyll").exists())
            self.assertTrue((out_dir / "assets" / "style.css").exists())
            self.assertTrue((out_dir / "assets" / "app.js").exists())
            for role in ("tank", "healer", "dps"):
                self.assertTrue((out_dir / "assets" / f"role-{role}.png").exists())

            index_html = (out_dir / "index.html").read_text(encoding="utf-8")
            self.assertIn('class="raid-list"', index_html)
            self.assertNotIn('class="raid-grid"', index_html)
            self.assertNotIn('class="card-title"', index_html)
            self.assertNotIn('class="card-priority"', index_html)
            self.assertNotIn("Top Focus:", index_html)
            self.assertNotIn("Table-first raid breakdowns", index_html)
            self.assertIn('class="timeline-bar"', index_html)
            self.assertIn('class="timeline-bosses"', index_html)
            self.assertIn('<a class="tl-boss-marker', index_html)
            self.assertIn('data-tooltip="', index_html)
            self.assertNotIn('class="chip-row"', index_html)
            self.assertNotIn('class="boss-chip', index_html)
            self.assertIn('<a class="brand-link" href="./index.html"', index_html)
            self.assertIn("tl-start", index_html)
            self.assertIn("tl-end", index_html)
            self.assertIn("data-epoch-ms=", index_html)
            self.assertIn("assets.rpglogs.com/img/warcraft/zones/", index_html)
            self.assertIn("assets.rpglogs.com/img/warcraft/bosses/", index_html)
            for card_chunk in re.findall(r'<article class="raid-card[^>]*>(.*?)</article>', index_html, re.S):
                self.assertNotIn("pulls", card_chunk.lower())
                self.assertIn('class="raid-card-link"', card_chunk)
                group_flexes = re.findall(r'class="tl-group" style="flex:([^"]+)"', card_chunk)
                slot_flexes = re.findall(r'class="tl-boss-slot [^"]+" style="flex:([^"]+)"', card_chunk)
                self.assertTrue(group_flexes, "Expected timeline boss groups in raid card")
                self.assertEqual(group_flexes, slot_flexes, "Boss icon slots must match timeline group flex widths")

            idx_parser = DetailsParser()
            idx_parser.feed(index_html)
            self.assertFalse(idx_parser.has_nested_anchor, "Landing page must not contain nested <a> elements")
            self.assertTrue(idx_parser.boss_marker_hrefs, "Expected clickable boss icon links on landing page")
            report_ids_by_href: dict[str, set[str]] = {}
            for md in md_files:
                self.assertIn(f"./reports/{md.stem}.html", index_html)
                rfile = out_dir / "reports" / f"{md.stem}.html"
                self.assertTrue(rfile.exists())

                rhtml = rfile.read_text(encoding="utf-8")
                self.assertIn('<a class="brand-link" href="../index.html"', rhtml)
                self.assertNotIn("Expand subsections", rhtml)
                self.assertNotIn("Collapse subsections", rhtml)
                self.assertNotIn("sub-controls", rhtml)
                self.assertNotIn("\x00PH", rhtml)
                self.assertNotIn("**", rhtml)

                p = DetailsParser()
                p.feed(rhtml)
                report_ids_by_href[f"./reports/{md.stem}.html"] = p.ids

                doc = build_site.parse_report(md, data_dir=REPO_ROOT / "data")
                if doc.is_raid_report:
                    self.assertIn("assets.rpglogs.com/img/warcraft/bosses/", rhtml)
                    self.assertIn("assets.rpglogs.com/img/warcraft/icons/", rhtml)
                    self.assertIn("assets.rpglogs.com/img/warcraft/abilities/", rhtml)
                    self.assertIn("role-badge role-tank", rhtml)
                    self.assertIn("role-badge role-healer", rhtml)
                    self.assertIn("role-badge role-dps", rhtml)
                    self.assertNotIn("(healer)</span>", rhtml)
                    self.assertNotIn(" (dps)</span>", rhtml)
                    self.assertNotIn(" (tank)</span>", rhtml)
                    self.assertIn('class="cell-stack"', rhtml)
                    open_h2 = [
                        d["id"]
                        for d in p.details
                        if "report-section" in str(d["class"]) and d["open"]
                    ]
                    self.assertEqual(
                        set(open_h2),
                        {"top-priorities", "raid-boss-scorecard"},
                        f"Unexpected open H2 sections in {md.name}: {open_h2}",
                    )
                    open_h3 = [
                        d["id"]
                        for d in p.details
                        if "sub-section" in str(d["class"]) and d["open"]
                    ]
                    self.assertEqual(open_h3, [], f"Expected all H3 subsections closed in {md.name}: {open_h3}")
                else:
                    # Short custom audit: sections stay collapsible and open by default
                    h2_all = [d for d in p.details if "report-section" in str(d["class"])]
                    self.assertTrue(h2_all, f"No sections found in audit {md.name}")
                    self.assertTrue(all(d["open"] for d in h2_all), f"Audit sections should start open in {md.name}")

                # Verify all scorecard jump targets exist as IDs on the same page
                for tgt in p.jump_targets:
                    self.assertIn(tgt, p.ids, f"Broken jump target #{tgt} in {md.name}")

                # Verify local asset links resolve
                for ref in p.hrefs + p.srcs:
                    if ref.startswith(("http://", "https://", "#")):
                        continue
                    rel = ref.split("?", 1)[0]
                    resolved = (rfile.parent / rel).resolve()
                    self.assertTrue(resolved.exists(), f"Missing local ref {ref} in {md.name}")

            # Verify every landing-page boss icon links to a real target ID in its report
            for bhref in idx_parser.boss_marker_hrefs:
                self.assertIn("#", bhref, f"Boss marker href missing anchor fragment: {bhref}")
                page_href, frag = bhref.split("#", 1)
                self.assertIn(page_href, report_ids_by_href, f"Unknown report href {page_href}")
                self.assertIn(frag, report_ids_by_href[page_href], f"Broken boss marker target #{frag} in {page_href}")

            # Dedicated boss vs farm boss targeting check
            self.assertIn(
                "./reports/2026-12-23-barrow-deeps-ZwGK8Ba6CNmJxYWv.html#sonya-darkhallow",
                idx_parser.boss_marker_hrefs,
            )
            self.assertIn(
                "./reports/2026-12-23-barrow-deeps-ZwGK8Ba6CNmJxYWv.html#farm-boss-chillhowl",
                idx_parser.boss_marker_hrefs,
            )
            self.assertIn(
                "./reports/2026-12-19-barrow-deeps-y8P2rhfAYznKqHMk.html#amethrax",
                idx_parser.boss_marker_hrefs,
            )


    def test_group_timeline_pulls(self) -> None:
        pulls = [
            {"id": 1, "name": "Chillhowl", "kill": True, "dur_ms": 100000, "pct": 0.01},
            {"id": 2, "name": "Anara Chillwind", "kill": False, "dur_ms": 80000, "pct": 42.5},
            {"id": 3, "name": "Anara Chillwind", "kill": True, "dur_ms": 120000, "pct": 0.02},
            {"id": 4, "name": "Sonya Darkhallow", "kill": False, "dur_ms": 200000, "pct": 21.1},
            {"id": 5, "name": "Sonya Darkhallow", "kill": False, "dur_ms": 250000, "pct": 2.66},
        ]
        groups = build_site._group_timeline_pulls(pulls)
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0]["name"], "Chillhowl")
        self.assertEqual(groups[0]["dur_ms"], 100000)
        self.assertTrue(groups[0]["is_kill"])
        self.assertEqual(groups[0]["tooltip"], "Chillhowl · KILL")

        self.assertEqual(groups[1]["name"], "Anara Chillwind")
        self.assertEqual(groups[1]["dur_ms"], 200000)
        self.assertTrue(groups[1]["is_kill"])
        self.assertEqual(groups[1]["tooltip"], "Anara Chillwind · KILL (1K/1W)")

        self.assertEqual(groups[2]["name"], "Sonya Darkhallow")
        self.assertEqual(groups[2]["dur_ms"], 450000)
        self.assertFalse(groups[2]["is_kill"])
        self.assertEqual(groups[2]["tooltip"], "Sonya Darkhallow · 2.66% left (2W)")


if __name__ == "__main__":
    unittest.main()
