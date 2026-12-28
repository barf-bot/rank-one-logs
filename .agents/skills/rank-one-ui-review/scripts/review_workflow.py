"""Dynamic run_workflow script: 3-perspective UI/UX review for rank-one-logs.

Run via Antigravity's `run_workflow` tool with:
    Args = {
        "capture_dir": "/abs/path/to/capture_ui/output",
        "repo_dir": "/home/franzi/Repos/rank-one-logs",
        "focus": "optional focus area",
    }
"""

import json
from pathlib import Path

capture_dir = Path(args["capture_dir"])
default_repo = Path(WORKSPACES[0]) / "rank-one-logs" if WORKSPACES else Path(".")
if not (default_repo / ".agents").exists() and WORKSPACES:
    default_repo = Path(WORKSPACES[0])
repo_dir = Path(args.get("repo_dir") or default_repo)
focus = (args.get("focus") or "").strip()

manifest = json.loads((capture_dir / "manifest.json").read_text(encoding="utf-8"))
dom_report = json.loads((capture_dir / "dom_report.json").read_text(encoding="utf-8"))
personas_md = (
    repo_dir / ".agents/skills/rank-one-ui-review/references/personas.md"
).read_text(encoding="utf-8")
design_path = repo_dir / "docs" / "DESIGN.md"
design_md = design_path.read_text(encoding="utf-8").strip() if design_path.is_file() else ""


def _extract_section(doc: str, heading: str) -> str:
    parts = doc.split("\n## ")
    if heading == "shared":
        return parts[1].strip() if len(parts) > 1 else doc
    for part in parts[1:]:
        if part.startswith(heading):
            return "## " + part.strip()
    return ""


shared_bar = "## " + _extract_section(personas_md, "shared")
persona_specs = [
    {
        "id": "player",
        "role": "Raiding Player UI Reviewer",
        "heading": "Persona: Raiding Player",
        "shots": manifest["persona_screenshots"].get("player", []),
    },
    {
        "id": "raid_leader",
        "role": "Raid Leader / Officer UI Reviewer",
        "heading": "Persona: Raid Leader / Guild Officer",
        "shots": manifest["persona_screenshots"].get("raid_leader", []),
    },
    {
        "id": "visual_critic",
        "role": "Visual & Layout Craft Critic",
        "heading": "Persona: Visual & Layout Craft Critic",
        "shots": manifest["persona_screenshots"].get("visual_critic", []),
    },
]

FINDINGS_SCHEMA = {
    "type": "object",
    "properties": {
        "persona": {"type": "string"},
        "overall_impression": {"type": "string"},
        "what_works_well": {"type": "array", "items": {"type": "string"}},
        "findings": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["P0", "P1", "P2"]},
                    "page": {"type": "string"},
                    "viewport": {"type": "string", "enum": ["desktop", "mobile", "both"]},
                    "area": {"type": "string"},
                    "problem": {"type": "string"},
                    "user_impact": {"type": "string"},
                    "suggested_fix": {"type": "string"},
                    "evidence_screenshot": {"type": "string"},
                },
                "required": [
                    "severity",
                    "page",
                    "viewport",
                    "area",
                    "problem",
                    "user_impact",
                    "suggested_fix",
                    "evidence_screenshot",
                ],
            },
        },
    },
    "required": ["persona", "overall_impression", "what_works_well", "findings"],
}

dom_summary = dom_report.get("summary_text", "")
dom_anomalies = [
    {
        "key": c["key"],
        "viewport": c["viewport"],
        "horizontal_overflow_px": c.get("horizontal_overflow_px", 0),
        "broken_images": c.get("broken_images", []),
        "default_open_sections": c.get("default_open_sections", []),
        "card_density_warnings": c.get("card_density_warnings", []),
        "wowhead_links_count": c.get("wowhead_links_count", 0),
        "wowhead_title_collisions": c.get("wowhead_title_collisions", 0),
        "raw_text_item_hints": c.get("raw_text_item_hints", {}),
        "console_errors": c.get("console_errors", []),
        "failed_local_requests": c.get("failed_local_requests", []),
        "failed_external_requests": c.get("failed_external_requests", []),
        "hover_tooltip_visible": c.get("hover_tooltip_visible"),
    }
    for c in dom_report.get("checks", [])
]
focus_block = f"\nAdditional user focus for this review: {focus}\n" if focus else ""


def _build_persona_prompt(spec: dict) -> str:
    rubric = _extract_section(personas_md, spec["heading"])
    shots_list = "\n".join(f"- {p}" for p in spec["shots"])
    return f"""You are reviewing the rendered `barf-bot/rank-one-logs` static website strictly in read-only mode.
Do NOT edit, create, or delete any files, and do NOT run shell commands.
{focus_block}
First, call `read_file` in parallel with `ImageOptions={{"MediaResolution": "high"}}` on these screenshots so you judge the ACTUAL rendered pixels:
{shots_list}

{shared_bar}

{design_md}

{rubric}

Automated DOM telemetry summary:
{dom_summary}

Full DOM telemetry details (JSON):
{json.dumps(dom_anomalies, indent=2)}

Output discipline:
- Be brutally concrete and specific (cite exact labels, columns, screenshots, and pixel issues you actually saw).
- Cap at your top 8 highest-signal findings. Zero padding, zero generic UX clichés, zero AI fluff.
- Do NOT flag intentional conventions (all `<details.report-section>` collapsed on initial load, empty Flask cheap/budget cell, omitted `title=` on Wowhead links, mobile/phone layout issues).
- Use the exact basename or full path of the screenshot in `evidence_screenshot`.
- Return the JSON via `finish` matching the schema (`persona` = `{spec["id"]}`)."""


async def run_review(scope):
    phase("Parallel 3-Perspective Visual Review")
    reviews = await parallel(
        persona_specs,
        lambda spec: agent(
            _build_persona_prompt(spec),
            schema=FINDINGS_SCHEMA,
            role=spec["role"],
        ),
    )
    for r in reviews:
        log(f"[{r['persona']}] {len(r['findings'])} findings")

    phase("Synthesize & Map to Code")
    synth_prompt = f"""You are the UI/UX Review Synthesizer for `barf-bot/rank-one-logs` ({repo_dir}).
Do NOT modify any files. You may briefly read targeted lines in:
- {repo_dir}/site/style.css
- {repo_dir}/site/app.js
- {repo_dir}/scripts/build_site.py
- {repo_dir}/scripts/site_player_pages.py
- {repo_dir}/scripts/site_boss_pages.py
ONLY to verify exact CSS selectors / function names for P0 and P1 findings.
{focus_block}
Three independent reviewers inspected the rendered screenshots:
{json.dumps(reviews, indent=2)}

Automated DOM telemetry summary:
{dom_summary}

Produce a crisp, anti-slop Markdown review report with these exact sections:
1. `# Rank One Logs — UI/UX Review Report`
2. `## Executive Summary` (3–5 tight bullets: overall state, biggest UX bottleneck, biggest visual/icon gap, cross-persona consensus)
3. `## Prioritized Findings`
   - `### P0 — Broken / Major UX Blockers` (or `_None found._`)
   - `### P1 — High-Impact Readability & UX Wins`
   - `### P2 — Visual & Icon Polish`
   For each finding:
   - Short bold title + `[Flagged by: Player, Raid Leader, Visual Critic]` (deduplicate overlapping findings across personas and boost consensus items!)
   - Page / viewport / exact screenshot basename (e.g. `player_dps__desktop_top.png`)
   - Problem + User impact (1–2 tight sentences max)
   - Concrete fix + exact file/selector pointer
4. `## Automated DOM Checks` (compact bullet list from `dom_summary`)
5. `## What Works Well` (4–6 tight bullets, deduplicated)
6. `## Suggested Next Step` (brief note asking which items to fix now vs. file as GitHub Issues)

Keep it sharp, scannable, and zero filler. Return the Markdown string via `finish`."""

    report = await agent(
        synth_prompt,
        schema={"type": "string"},
        role="UI Review Synthesizer",
    )
    usage = tokens_used(scope)
    log(f"Total workflow tokens: {usage['total_tokens']}")
    return report


try:
    final_report = await with_budget(run_review, max_agents=6, max_seconds=420)
except BudgetExceeded as e:
    log(f"Workflow budget exceeded: {e}")
    raise

print(final_report)
