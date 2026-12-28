"""Stdlib unit tests for the rank-one-ui-review skill package (no Playwright needed)."""

from __future__ import annotations

import ast
import importlib.util
import inspect
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = REPO_ROOT / ".agents" / "skills" / "rank-one-ui-review"


def _load_capture_module():
    path = SKILL_DIR / "scripts" / "capture_ui.py"
    spec = importlib.util.spec_from_file_location("rank_one_capture_ui", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class TestUiReviewSkill(unittest.TestCase):
    def test_skill_markdown_frontmatter(self) -> None:
        skill_md = SKILL_DIR / "SKILL.md"
        self.assertTrue(skill_md.is_file(), "SKILL.md missing")
        text = skill_md.read_text(encoding="utf-8")
        self.assertTrue(text.startswith("---\n"), "SKILL.md must start with YAML frontmatter")
        end = text.find("\n---\n", 4)
        self.assertGreater(end, 4, "SKILL.md frontmatter closing --- missing")
        fm = text[4:end]
        self.assertIn("name: rank-one-ui-review", fm)
        self.assertIn("description:", fm)
        self.assertIn("capture_ui.py", text)
        self.assertIn("review_workflow.py", text)

    def test_personas_rubric_contents(self) -> None:
        personas = (SKILL_DIR / "references" / "personas.md").read_text(encoding="utf-8")
        for marker in (
            "## Persona: Raiding Player",
            "## Persona: Raid Leader / Guild Officer",
            "## Persona: Visual & Layout Craft Critic",
            "Anti-Slop",
            "Official WoW Icon-First",
            "Flask Cheap/Budget cell is intentionally empty",
        ):
            self.assertIn(marker, personas)

    def test_agents_md_soft_rule(self) -> None:
        agents = (REPO_ROOT / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn("/rank-one-ui-review", agents)
        self.assertIn("soft rule", agents.lower())
        self.assertIn("docs/DESIGN.md", agents)

    def test_design_doc_exists_and_is_wired(self) -> None:
        design_path = REPO_ROOT / "docs" / "DESIGN.md"
        self.assertTrue(design_path.is_file(), "docs/DESIGN.md missing")
        design = design_path.read_text(encoding="utf-8")
        for marker in (
            "Signal Over Noise",
            "Card Geometry & Row Separation",
            "Exception-only breakdowns",
            "Peer-fair discrepancy flagging",
            "Intentional Site Conventions",
            "Delta vs. Last Raid",
            "Fastest Kill",
            "Desktop-first",
        ):
            self.assertIn(marker, design)
        wf_src = (SKILL_DIR / "scripts" / "review_workflow.py").read_text(encoding="utf-8")
        self.assertIn("DESIGN.md", wf_src)
        personas = (SKILL_DIR / "references" / "personas.md").read_text(encoding="utf-8")
        self.assertIn("docs/DESIGN.md", personas)
        self.assertIn("Desktop-first", personas)
        skill_md = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("docs/DESIGN.md", skill_md)

    def test_scripts_parse_cleanly(self) -> None:
        capture_src = (SKILL_DIR / "scripts" / "capture_ui.py").read_text(encoding="utf-8")
        ast.parse(capture_src)
        wf_path = SKILL_DIR / "scripts" / "review_workflow.py"
        wf_src = wf_path.read_text(encoding="utf-8")
        compile(wf_src, str(wf_path), "exec", flags=ast.PyCF_ALLOW_TOP_LEVEL_AWAIT)

    def test_capture_helpers_without_playwright(self) -> None:
        mod = _load_capture_module()
        sig = inspect.signature(mod.capture_site)
        self.assertIn("include_mobile", sig.parameters)
        self.assertIs(sig.parameters["include_mobile"].default, False)
        self.assertEqual(mod.ascii_slugify("Iron Mîke"), "iron-mike")
        self.assertEqual(mod.ascii_slugify("Del'lynar Songwood"), "dellynar-songwood")

        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp)
            (site / "reports").mkdir()
            (site / "players").mkdir()
            (site / "bosses").mkdir()
            (site / "index.html").write_text("<h1>home</h1>", encoding="utf-8")
            (site / "players" / "index.html").write_text("<h1>players</h1>", encoding="utf-8")
            (site / "bosses" / "index.html").write_text("<h1>bosses</h1>", encoding="utf-8")
            (site / "reports" / "2026-12-13-hyjal.html").write_text("r1", encoding="utf-8")
            (site / "reports" / "2026-12-23-barrow.html").write_text("r2", encoding="utf-8")
            (site / "reports" / "2026-12-23-sonya-audit-abc.html").write_text("a1", encoding="utf-8")
            (site / "players" / "barf-yznarf.html").write_text("p1", encoding="utf-8")
            (site / "bosses" / "1-small.html").write_text("x", encoding="utf-8")
            (site / "bosses" / "2-rich.html").write_text("x" * 200, encoding="utf-8")

            pages = mod.select_pages(site)
            by_key = {p["key"]: p["rel_path"] for p in pages}
            self.assertEqual(by_key["home"], "index.html")
            self.assertEqual(by_key["raid_report"], "reports/2026-12-23-barrow.html")
            self.assertEqual(by_key["player_dps"], "players/barf-yznarf.html")
            self.assertEqual(by_key["boss_detail"], "bosses/2-rich.html")

            filtered = mod.select_pages(site, only=["home", "boss_detail"])
            self.assertEqual([p["key"] for p in filtered], ["home", "boss_detail"])

        summary = mod.format_dom_summary(
            {
                "checks": [
                    {
                        "key": "home",
                        "viewport": "desktop",
                        "kind": "index",
                        "horizontal_overflow_px": 0,
                        "broken_images": [],
                        "default_open_sections": [],
                        "card_density_warnings": [],
                        "wowhead_title_collisions": 0,
                        "console_errors": [],
                    },
                    {
                        "key": "player_dps",
                        "viewport": "mobile",
                        "kind": "player",
                        "horizontal_overflow_px": 18,
                        "broken_images": [{"src": "bad.png"}],
                        "default_open_sections": ["boss-performance"],
                        "card_density_warnings": [{"selector": ".card"}],
                        "wowhead_title_collisions": 2,
                        "console_errors": ["err"],
                    },
                ]
            }
        )
        self.assertIn("home [desktop]: OK", summary)
        self.assertIn("overflow=18px", summary)
        self.assertIn("broken_images=1", summary)
        self.assertIn("wowhead_title_collisions=2", summary)

        capture_src = (SKILL_DIR / "scripts" / "capture_ui.py").read_text(encoding="utf-8")
        self.assertIn('("#dispel-discipline", "dispel_discipline")', capture_src)
        self.assertIn(".toolbar-sticky { position: static !important; }", capture_src)
        self.assertIn("window.scrollY", capture_src)


if __name__ == "__main__":
    unittest.main()
