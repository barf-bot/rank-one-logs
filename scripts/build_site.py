#!/usr/bin/env python3
"""Static GitHub Pages site generator for rank-one-logs Markdown reports.

Pure Python 3.10+ stdlib. Reads reports/*.md and emits a dark, WoW-themed
static site with collapsible sections (only Top Priorities and Raid Boss
Scorecard start expanded on raid reports), WoW class colors, WCL parse colors,
scorecard jump links, player highlighting, and sortable tables.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
import hashlib
import html
from pathlib import Path
import re
import shutil
import sys
from typing import Iterable


DEFAULT_OPEN_H2 = {"top priorities", "raid boss scorecard"}

CLASS_NAMES = (
    "warrior",
    "paladin",
    "hunter",
    "rogue",
    "priest",
    "shaman",
    "mage",
    "warlock",
    "druid",
)

ZONE_LABELS = {
    "hyjal-summit": "Hyjal Summit",
    "barrow-deeps": "Barrow Deeps",
    "audit": "Audit",
}

BOSS_H2_RE = re.compile(r"^(.+?)\s+[—–-]\s+(\d+)\s+Pulls?\s*\((.+)\)$")
LEADING_NUM_RE = re.compile(r"^\d+\.\s+")
TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?\s*$")
ORDERED_LIST_RE = re.compile(r"^\s*\d+\.\s+(.*)$")
UNORDERED_LIST_RE = re.compile(r"^\s*[-*]\s+(.*)$")
SAFE_URL_RE = re.compile(r"^(?:https?://|#|\./|\.\./)", re.IGNORECASE)
TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")
INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
INLINE_CODE_RE = re.compile(r"`([^`]+)`")
INLINE_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
INLINE_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
BARE_URL_RE = re.compile(r"(https?://[^\s<)]+)")
DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")
CODE_FROM_NAME_RE = re.compile(r"-([A-Za-z0-9]{14,18})$")
SUMMARY_STATS_RE = re.compile(
    r"\*\*(\d+)\*\*\s+pulls?\s*\(\*\*(\d+)\*\*\s+kills?\s*/\s*\*\*(\d+)\*\*\s+wipes?\)"
    r"(?:\s*·\s*\*\*(\d+)\*\*\s+encounter\(s\))?"
)
SOURCE_LINE_RE = re.compile(r"Source:\s*(https?://\S+)")
ZONE_LINE_RE = re.compile(r"Zone:\s*\*\*([^*]+)\*\*")
UPLOADER_LINE_RE = re.compile(r"Uploader:\s*([^·]+)")
EARLY_DEATH_SUMMARY_RE = re.compile(r"first 3/pull\):\s*\*\*(\d+)\*\*/(\d+)")
BEST_PULL_RE = re.compile(r"Best Pull\s*\(#(\d+)\)")
PCT_LEFT_RE = re.compile(r"(\d+(?:\.\d+)?%\s*left)", re.IGNORECASE)
KILL_DUR_RE = re.compile(r"\bKILL\b(?:\s+in\s+([0-9]+m[0-9]+s|[0-9]+s))?", re.IGNORECASE)
TOP_PRIORITY_KILL_RE = re.compile(r"\*\*KILL\*\*", re.IGNORECASE)
PARSE_INLINE_RE = re.compile(r"\((\d{1,3})%\)")
WCL_NUM_RE = re.compile(r"^(\d{1,3})(?:\s*%\s*T50|\s*\([^)]*\))?$", re.IGNORECASE)


@dataclass
class H3Section:
    title: str
    slug: str
    lines: list[str] = field(default_factory=list)


@dataclass
class H2Section:
    title: str
    display_title: str
    slug: str
    kind: str
    open_default: bool
    boss_meta: dict[str, str] = field(default_factory=dict)
    intro_lines: list[str] = field(default_factory=list)
    h3_sections: list[H3Section] = field(default_factory=list)


@dataclass
class ReportDoc:
    stem: str
    source_path: Path
    title: str
    subtitle_meta: list[str]
    date: str
    zone: str
    zone_slug: str
    wcl_code: str
    source_url: str
    uploader: str
    pulls: int
    kills: int
    wipes: int
    encounters: int
    is_raid_report: bool
    sections: list[H2Section]
    player_classes: dict[str, str]
    boss_chips: list[dict[str, str]]
    top_priority_hint: str


def slugify(text: str) -> str:
    s = LEADING_NUM_RE.sub("", text.strip()).lower()
    s = s.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "section"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def parse_table_alignments(sep_line: str) -> list[str]:
    aligns: list[str] = []
    for cell in split_table_row(sep_line):
        c = cell.strip()
        if c.startswith(":") and c.endswith(":"):
            aligns.append("center")
        elif c.endswith(":"):
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def iter_tables(lines: Iterable[str]) -> Iterable[tuple[list[str], list[str], list[list[str]]]]:
    buf = list(lines)
    i = 0
    while i < len(buf) - 1:
        if "|" in buf[i] and TABLE_SEP_RE.match(buf[i + 1]):
            headers = split_table_row(buf[i])
            aligns = parse_table_alignments(buf[i + 1])
            rows: list[list[str]] = []
            i += 2
            while i < len(buf) and buf[i].strip().startswith("|"):
                row = split_table_row(buf[i])
                if len(row) < len(headers):
                    row.extend([""] * (len(headers) - len(row)))
                rows.append(row[: len(headers)])
                i += 1
            yield headers, aligns, rows
        else:
            i += 1


def extract_class_from_spec(spec_text: str) -> str | None:
    low = spec_text.strip().lower()
    if not low:
        return None
    first = re.split(r"[\s\-/]+", low, maxsplit=1)[0]
    if first in CLASS_NAMES:
        return first
    for cls in CLASS_NAMES:
        if low.startswith(cls):
            return cls
    return None


def strip_role_suffix(name: str) -> str:
    return re.sub(r"\s*\((?:dps|tank|healer|heal)\)\s*$", "", name.strip(), flags=re.IGNORECASE)


def infer_player_classes(lines: list[str]) -> dict[str, str]:
    classes: dict[str, str] = {}
    for headers, _aligns, rows in iter_tables(lines):
        h_low = [h.strip().lower() for h in headers]
        name_idx = None
        for candidate in ("player", "tank", "healer"):
            if candidate in h_low:
                name_idx = h_low.index(candidate)
                break
        spec_idx = None
        for candidate in ("spec", "role"):
            if candidate in h_low:
                spec_idx = h_low.index(candidate)
                break
        if name_idx is None or spec_idx is None:
            continue
        for row in rows:
            name = strip_role_suffix(row[name_idx])
            cls = extract_class_from_spec(row[spec_idx])
            if name and cls and name not in classes:
                classes[name] = cls
    return classes


def wcl_parse_class(pct: int) -> str:
    if pct >= 100:
        return "wcl-gold"
    if pct >= 99:
        return "wcl-pink"
    if pct >= 95:
        return "wcl-orange"
    if pct >= 75:
        return "wcl-purple"
    if pct >= 50:
        return "wcl-blue"
    if pct >= 25:
        return "wcl-green"
    return "wcl-gray"


def parse_report_sections(body_lines: list[str]) -> tuple[list[str], list[H2Section]]:
    header_lines: list[str] = []
    sections: list[H2Section] = []
    cur_h2: H2Section | None = None
    cur_h3: H3Section | None = None
    used_slugs: set[str] = set()

    def unique_slug(base: str) -> str:
        s = slugify(base)
        if s not in used_slugs:
            used_slugs.add(s)
            return s
        n = 2
        while f"{s}-{n}" in used_slugs:
            n += 1
        out = f"{s}-{n}"
        used_slugs.add(out)
        return out

    for line in body_lines:
        if line.startswith("## ") and not line.startswith("### "):
            raw_title = line[3:].strip()
            clean_title = LEADING_NUM_RE.sub("", raw_title).strip()
            boss_m = BOSS_H2_RE.match(clean_title)
            if boss_m:
                boss_name, pull_count, detail = boss_m.group(1).strip(), boss_m.group(2), boss_m.group(3).strip()
                kind = "boss"
                display_title = boss_name
                slug = unique_slug(boss_name)
                outcome_kind = "kill" if re.search(r"\bKILL\b", detail) else "wipe"
                pct_m = PCT_LEFT_RE.search(detail)
                kill_m = KILL_DUR_RE.search(detail)
                rec_m = re.match(r"(\d+K/\d+W)", detail)
                outcome_label = ""
                if pct_m:
                    outcome_label = pct_m.group(1)
                elif kill_m:
                    outcome_label = f"KILL · {kill_m.group(1)}" if kill_m.group(1) else "KILL"
                boss_meta = {
                    "pulls": pull_count,
                    "record": rec_m.group(1) if rec_m else detail.split("·")[0].strip(),
                    "detail": detail,
                    "outcome_kind": outcome_kind,
                    "outcome_label": outcome_label,
                }
            else:
                boss_meta = {}
                display_title = clean_title
                slug = unique_slug(clean_title)
                low = clean_title.lower()
                if low == "top priorities":
                    kind = "priorities"
                elif low == "raid boss scorecard":
                    kind = "scorecard"
                elif "farm bosses" in low:
                    kind = "farm"
                elif "readiness" in low:
                    kind = "readiness"
                elif "gear" in low:
                    kind = "gear"
                elif "action table" in low:
                    kind = "actions"
                elif "mvp" in low or "cooldown" in low or "buff" in low:
                    kind = "utility"
                else:
                    kind = "generic"

            cur_h2 = H2Section(
                title=raw_title,
                display_title=display_title,
                slug=slug,
                kind=kind,
                open_default=False,
                boss_meta=boss_meta,
            )
            sections.append(cur_h2)
            cur_h3 = None
        elif line.startswith("### ") and not line.startswith("#### ") and cur_h2 is not None:
            h3_title = line[4:].strip()
            h3_slug = unique_slug(f"{cur_h2.slug}-{h3_title}")
            cur_h3 = H3Section(title=h3_title, slug=h3_slug)
            cur_h2.h3_sections.append(cur_h3)
        else:
            if cur_h3 is not None:
                cur_h3.lines.append(line)
            elif cur_h2 is not None:
                cur_h2.intro_lines.append(line)
            else:
                header_lines.append(line)

    is_raid = any(sec.display_title.lower() in DEFAULT_OPEN_H2 for sec in sections)
    for sec in sections:
        if is_raid:
            sec.open_default = sec.display_title.lower() in DEFAULT_OPEN_H2
        else:
            sec.open_default = True

    return header_lines, sections


def parse_report(md_path: Path) -> ReportDoc:
    raw = md_path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    title = md_path.stem
    body_start = 0
    for idx, line in enumerate(lines):
        if line.startswith("# "):
            title = line[2:].strip()
            body_start = idx + 1
            break

    header_lines, sections = parse_report_sections(lines[body_start:])
    header_text = "\n".join(header_lines)
    subtitle_meta = [ln.strip() for ln in header_lines if ln.strip()]

    date_m = DATE_RE.search(md_path.stem) or DATE_RE.search(title)
    date_s = date_m.group(1) if date_m else ""

    source_m = SOURCE_LINE_RE.search(header_text)
    source_url = source_m.group(1).rstrip(".,)") if source_m else ""

    code_m = CODE_FROM_NAME_RE.search(md_path.stem)
    wcl_code = code_m.group(1) if code_m else ""
    if not wcl_code and source_url:
        tail = source_url.rstrip("/").split("/")[-1]
        if re.match(r"^[A-Za-z0-9]{10,20}$", tail):
            wcl_code = tail

    is_raid = any(sec.display_title.lower() in DEFAULT_OPEN_H2 for sec in sections)

    zone_m = ZONE_LINE_RE.search(header_text)
    if zone_m:
        zone = zone_m.group(1).strip()
        zone_slug = slugify(zone)
    elif not is_raid:
        zone = "Audit"
        zone_slug = "audit"
    else:
        zone = "Raid"
        zone_slug = "raid"

    uploader_m = UPLOADER_LINE_RE.search(header_text)
    uploader = uploader_m.group(1).strip() if uploader_m else ""

    pulls = kills = wipes = encounters = 0
    stats_m = SUMMARY_STATS_RE.search(header_text)
    if stats_m:
        pulls = int(stats_m.group(1))
        kills = int(stats_m.group(2))
        wipes = int(stats_m.group(3))
        encounters = int(stats_m.group(4)) if stats_m.group(4) else 0

    boss_chips: list[dict[str, str]] = []
    top_priority_hint = ""
    for sec in sections:
        if sec.kind == "scorecard":
            for _h, _a, rows in iter_tables(sec.intro_lines):
                for row in rows:
                    if len(row) >= 3:
                        bname, res = row[0].strip(), row[2].strip()
                        boss_chips.append(
                            {
                                "name": bname,
                                "result": res,
                                "kind": "kill" if res.upper() == "KILL" else "wipe",
                            }
                        )
        elif sec.kind == "priorities" and not top_priority_hint:
            for _h, _a, rows in iter_tables(sec.intro_lines):
                if rows and len(rows[0]) >= 4:
                    boss = rows[0][2].strip()
                    finding = rows[0][3].strip()
                    top_priority_hint = f"{boss}: {finding}" if boss and boss.lower() != "all" else finding

    if encounters == 0 and boss_chips:
        encounters = len(boss_chips)

    player_classes = infer_player_classes(lines)

    return ReportDoc(
        stem=md_path.stem,
        source_path=md_path,
        title=title,
        subtitle_meta=subtitle_meta,
        date=date_s,
        zone=zone,
        zone_slug=zone_slug,
        wcl_code=wcl_code,
        source_url=source_url,
        uploader=uploader,
        pulls=pulls,
        kills=kills,
        wipes=wipes,
        encounters=encounters,
        is_raid_report=is_raid,
        sections=sections,
        player_classes=player_classes,
        boss_chips=boss_chips,
        top_priority_hint=top_priority_hint,
    )


class PlayerMatcher:
    def __init__(self, player_classes: dict[str, str]):
        self.player_classes = player_classes
        if player_classes:
            names = sorted(player_classes.keys(), key=len, reverse=True)
            pattern = "|".join(re.escape(n) for n in names)
            self._re: re.Pattern[str] | None = re.compile(rf"(?<!\w)({pattern})(?!\w)")
        else:
            self._re = None

    def find_players(self, text: str) -> set[str]:
        if not self._re:
            return set()
        return {m.group(1) for m in self._re.finditer(text)}

    def highlight_html_text(self, html_fragment: str) -> str:
        if not self._re:
            return html_fragment
        parts = TAG_SPLIT_RE.split(html_fragment)
        out: list[str] = []
        skip_depth = 0
        for part in parts:
            if part.startswith("<"):
                low = part.lower()
                if low.startswith("<code") or low.startswith("<a "):
                    skip_depth += 1
                elif low.startswith("</code>") or low.startswith("</a>"):
                    skip_depth = max(0, skip_depth - 1)
                out.append(part)
            elif skip_depth > 0:
                out.append(part)
            else:
                def _repl(m: re.Match[str]) -> str:
                    name = m.group(1)
                    cls = self.player_classes[name]
                    return f'<span class="player-name cls-{cls}" data-player="{esc(name)}">{name}</span>'

                out.append(self._re.sub(_repl, part))
        return "".join(out)


def render_inline(text: str, matcher: PlayerMatcher | None = None, highlight_players: bool = False) -> str:
    """Safely escape text and render a controlled subset of inline Markdown."""
    placeholders: dict[str, str] = {}

    def stash(html_piece: str) -> str:
        key = f"\x00PH{len(placeholders)}\x00"
        placeholders[key] = html_piece
        return key

    # Step 1: extract inline code spans on raw text so inner chars are untouched.
    def _code_repl(m: re.Match[str]) -> str:
        return stash(f"<code>{esc(m.group(1))}</code>")

    s = INLINE_CODE_RE.sub(_code_repl, text)

    # Step 2: extract explicit Markdown links [label](url).
    def _link_repl(m: re.Match[str]) -> str:
        label = esc(m.group(1))
        raw_url = m.group(2).strip()
        if SAFE_URL_RE.match(raw_url):
            ext = ' target="_blank" rel="noopener"' if raw_url.lower().startswith("http") else ""
            return stash(f'<a href="{esc(raw_url)}"{ext}>{label}</a>')
        return label

    s = INLINE_LINK_RE.sub(_link_repl, s)

    # Step 3: escape everything remaining (XSS defense).
    s = esc(s)

    # Step 4: bare URLs.
    def _bare_url_repl(m: re.Match[str]) -> str:
        url = m.group(1)
        trailing = ""
        while url and url[-1] in ".,;":
            trailing = url[-1] + trailing
            url = url[:-1]
        return f'<a href="{url}" target="_blank" rel="noopener">{url}</a>{trailing}'

    s = BARE_URL_RE.sub(_bare_url_repl, s)

    # Step 5: bold & italic.
    s = INLINE_BOLD_RE.sub(r"<strong>\1</strong>", s)
    s = INLINE_ITALIC_RE.sub(r"<em>\1</em>", s)

    # Step 6: optional player class coloring on safe text segments.
    if highlight_players and matcher is not None:
        s = matcher.highlight_html_text(s)

    # Step 7: restore stashed HTML fragments.
    for key, val in placeholders.items():
        s = s.replace(key, val)
    return s


def strip_md_bold(text: str) -> str:
    return text.replace("**", "").strip()


def render_badge(label: str, css_class: str) -> str:
    return f'<span class="pill {css_class}">{esc(label)}</span>'


def format_cell(
    raw_cell: str,
    header_low: str,
    table_kind: str,
    matcher: PlayerMatcher,
    boss_jump_targets: dict[str, str],
    has_farm_summary: bool,
) -> tuple[str, str]:
    """Return (cell_html, extra_td_class)."""
    stripped = raw_cell.strip()
    plain = strip_md_bold(stripped)
    if plain in ("", "-"):
        return '<span class="muted">-</span>', "cell-muted"

    # Scorecard boss jump links
    if table_kind == "scorecard" and header_low == "boss":
        bslug = slugify(plain)
        target = boss_jump_targets.get(bslug) or ("farm-bosses-summary" if has_farm_summary else None)
        if target:
            return (
                f'<a class="boss-jump" href="#{esc(target)}" data-jump-target="{esc(target)}">{esc(plain)}</a>',
                "cell-boss",
            )
        return esc(plain), "cell-boss"

    # Impact pills
    if header_low == "impact":
        up = plain.upper()
        if up == "KILL":
            return render_badge(up, "pill-kill"), ""
        if up == "HIGH":
            return render_badge(up, "pill-high"), ""
        if up == "MED":
            return render_badge(up, "pill-med"), ""
        if up == "LOW":
            return render_badge(up, "pill-low"), ""

    # Result / Result / Best pills
    if header_low in ("result", "result / best"):
        up = plain.upper()
        if up == "KILL":
            return render_badge("KILL", "pill-kill"), ""
        if up == "WIPE":
            return render_badge("wipe", "pill-wipe"), ""
        if "left" in plain.lower():
            return render_badge(plain, "pill-pct-left"), ""

    # Mechanic Type pills
    if header_low == "type":
        up = plain.upper()
        if "TANK ONLY" in up:
            cls = "pill-high" if "NT HIT" in up else "pill-neutral"
            return render_badge(plain, cls), ""
        if "AVOIDABLE" in up:
            return render_badge(plain, "pill-high"), ""
        if "ELEVATED" in up:
            return render_badge(plain, "pill-med"), ""
        if "SPREAD" in up:
            return render_badge(plain, "pill-spread"), ""
        if "MITIGATABLE" in up:
            return render_badge(plain, "pill-blue"), ""
        if "UNCLASSIFIED" in up:
            return render_badge(plain, "pill-neutral"), ""

    # Status pills (OK / LOW)
    if header_low == "status":
        up = plain.upper()
        if up == "OK":
            return render_badge("OK", "pill-ok"), ""
        if up == "LOW":
            return render_badge("LOW", "pill-med"), ""

    # WCL Parse / vs Top-50 coloring
    if header_low in ("parse", "parse (ilvl%)", "vs top-50"):
        m = WCL_NUM_RE.match(plain)
        if m:
            pct = int(m.group(1))
            cls = wcl_parse_class(pct)
            return f'<span class="parse-val {cls}">{esc(plain)}</span>', ""

    # Primary player/tank/healer cell
    if header_low in ("player", "tank", "healer"):
        base_name = strip_role_suffix(plain)
        cls = matcher.player_classes.get(base_name)
        if cls:
            suffix = plain[len(base_name) :]
            suffix_html = f'<span class="role-tag">{esc(suffix)}</span>' if suffix else ""
            return (
                f'<span class="player-name cls-{cls}" data-player="{esc(base_name)}">{esc(base_name)}</span>{suffix_html}',
                "cell-player",
            )
        return render_inline(stripped, matcher, highlight_players=True), "cell-player"

    # Spec column subtle class tint
    if header_low in ("spec", "role"):
        cls = extract_class_from_spec(plain)
        if cls:
            return f'<span class="spec-text cls-{cls}">{esc(plain)}</span>', ""

    # Highlight Top 3 DPS inline parse percentages
    if header_low == "top 3 dps (parse%)":
        rendered = render_inline(stripped, matcher, highlight_players=True)

        def _pct_repl(pm: re.Match[str]) -> str:
            val = int(pm.group(1))
            return f'(<span class="parse-val {wcl_parse_class(val)}">{val}%</span>)'

        return PARSE_INLINE_RE.sub(_pct_repl, rendered), ""

    # Highlight flagged readiness values / critical warning tags
    rendered = render_inline(stripped, matcher, highlight_players=True)
    extra_cls = ""
    if header_low in ("flask/elix", "food", "oil/stone", "pots/hs", "ench"):
        if plain.endswith("!") or plain == "0%" or plain == "0":
            extra_cls = "cell-warn"
        elif re.match(r"^\d+/\d+$", plain):
            num, den = plain.split("/")
            if int(num) < int(den):
                extra_cls = "cell-warn"
    elif header_low in ("root cause", "tags", "flags"):
        for kw, cls in (
            ("ZERO HEALS", "flag-bad"),
            ("ARMOR SHRED", "flag-bad"),
            ("MELEE CRITS", "flag-bad"),
            ("UNDER-HEALED", "flag-warn"),
            ("OVERWHELMED", "flag-warn"),
            ("AVOIDABLE", "flag-bad"),
            ("LOW HEALS", "flag-warn"),
        ):
            if kw in rendered:
                rendered = rendered.replace(kw, f'<span class="{cls}">{kw}</span>')
        if plain == "OK":
            rendered = render_badge("OK", "pill-ok")
    elif header_low == "healed" and plain == "0":
        rendered = '<span class="flag-bad">0</span>'
    elif header_low == "ratio" and (plain == "NEW!" or (plain.endswith("x") and _safe_float(plain[:-1]) >= 2.0)):
        extra_cls = "cell-bad"
    elif header_low == "primary bottleneck" and plain.lower() == "clean kill":
        rendered = render_badge("Clean kill", "pill-ok")

    return rendered, extra_cls


def _safe_float(text: str) -> float:
    try:
        return float(text)
    except ValueError:
        return 0.0


def render_table(
    headers: list[str],
    aligns: list[str],
    rows: list[list[str]],
    table_kind: str,
    matcher: PlayerMatcher,
    boss_jump_targets: dict[str, str],
    has_farm_summary: bool,
) -> tuple[str, set[str]]:
    h_low = [h.strip().lower() for h in headers]
    all_players: set[str] = set()
    th_html: list[str] = []
    for idx, h in enumerate(headers):
        al = aligns[idx] if idx < len(aligns) else "left"
        th_html.append(
            f'<th class="align-{al}" scope="col" data-col="{idx}" title="Click to sort">'
            f'<span class="th-label">{esc(h)}</span><span class="sort-ind" aria-hidden="true"></span></th>'
        )

    tr_html: list[str] = []
    for row in rows:
        row_players: set[str] = set()
        tds: list[str] = []
        for idx, cell in enumerate(row):
            col_name = h_low[idx] if idx < len(h_low) else ""
            al = aligns[idx] if idx < len(aligns) else "left"
            row_players.update(matcher.find_players(strip_md_bold(cell)))
            cell_html, extra_cls = format_cell(
                cell, col_name, table_kind, matcher, boss_jump_targets, has_farm_summary
            )
            cls_attr = f"align-{al} {extra_cls}".strip()
            tds.append(f'<td class="{cls_attr}">{cell_html}</td>')
        all_players.update(row_players)
        dp_attr = f' data-players="|{"|".join(sorted(row_players))}|"' if row_players else ""
        tr_html.append(f"<tr{dp_attr}>{''.join(tds)}</tr>")

    table_html = (
        '<div class="table-wrap">'
        '<table class="data-table">'
        f"<thead><tr>{''.join(th_html)}</tr></thead>"
        f"<tbody>{''.join(tr_html)}</tbody>"
        "</table></div>"
    )
    return table_html, all_players


def render_markdown_blocks(
    lines: list[str],
    matcher: PlayerMatcher,
    table_kind: str,
    boss_jump_targets: dict[str, str],
    has_farm_summary: bool,
) -> tuple[str, set[str]]:
    out: list[str] = []
    found_players: set[str] = set()
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # #### Subheading
        if line.startswith("#### "):
            heading_txt = line[5:].strip()
            found_players.update(matcher.find_players(heading_txt))
            out.append(f'<h4 class="sub-banner">{render_inline(heading_txt, matcher, highlight_players=True)}</h4>')
            i += 1
            continue

        # Pipe table
        if i + 1 < n and "|" in line and TABLE_SEP_RE.match(lines[i + 1]):
            headers = split_table_row(line)
            aligns = parse_table_alignments(lines[i + 1])
            rows: list[list[str]] = []
            i += 2
            while i < n and lines[i].strip().startswith("|"):
                r = split_table_row(lines[i])
                if len(r) < len(headers):
                    r.extend([""] * (len(headers) - len(r)))
                rows.append(r[: len(headers)])
                i += 1
            tbl_html, t_players = render_table(
                headers, aligns, rows, table_kind, matcher, boss_jump_targets, has_farm_summary
            )
            found_players.update(t_players)
            out.append(tbl_html)
            continue

        # Blockquote
        if line.startswith("> "):
            bq_lines: list[str] = []
            while i < n and lines[i].startswith("> "):
                bq_lines.append(lines[i][2:].strip())
                i += 1
            bq_text = " ".join(bq_lines)
            found_players.update(matcher.find_players(bq_text))
            out.append(f'<blockquote class="callout">{render_inline(bq_text, matcher, highlight_players=True)}</blockquote>')
            continue

        # Unordered list
        if UNORDERED_LIST_RE.match(line):
            items: list[str] = []
            while i < n:
                m = UNORDERED_LIST_RE.match(lines[i])
                if not m:
                    break
                item_txt = m.group(1).strip()
                found_players.update(matcher.find_players(item_txt))
                items.append(f"<li>{render_inline(item_txt, matcher, highlight_players=True)}</li>")
                i += 1
            out.append(f'<ul class="md-list">{"".join(items)}</ul>')
            continue

        # Ordered list
        if ORDERED_LIST_RE.match(line):
            items = []
            while i < n:
                m = ORDERED_LIST_RE.match(lines[i])
                if not m:
                    break
                item_txt = m.group(1).strip()
                found_players.update(matcher.find_players(item_txt))
                items.append(f"<li>{render_inline(item_txt, matcher, highlight_players=True)}</li>")
                i += 1
            out.append(f'<ol class="md-list md-olist">{"".join(items)}</ol>')
            continue

        # Paragraph
        p_lines: list[str] = []
        while i < n:
            cur = lines[i]
            if not cur.strip():
                break
            if (
                cur.startswith("#### ")
                or cur.startswith("> ")
                or UNORDERED_LIST_RE.match(cur)
                or ORDERED_LIST_RE.match(cur)
                or (i + 1 < n and "|" in cur and TABLE_SEP_RE.match(lines[i + 1]))
            ):
                break
            p_lines.append(cur.rstrip())
            i += 1
        p_html_parts = []
        for idx, pl in enumerate(p_lines):
            found_players.update(matcher.find_players(pl))
            p_html_parts.append(render_inline(pl.strip(), matcher, highlight_players=True))
            if idx < len(p_lines) - 1:
                p_html_parts.append("<br>" if pl.endswith("  ") else " ")
        out.append(f'<p class="md-para">{"".join(p_html_parts)}</p>')

    return "\n".join(out), found_players


def section_badges(sec: H2Section) -> list[tuple[str, str]]:
    badges: list[tuple[str, str]] = []
    if sec.kind == "boss":
        bm = sec.boss_meta
        if bm.get("record"):
            badges.append((bm["record"], "pill-neutral"))
        if bm.get("outcome_label"):
            cls = "pill-kill" if bm.get("outcome_kind") == "kill" else "pill-pct-left"
            badges.append((bm["outcome_label"], cls))
        return badges

    if sec.kind == "priorities":
        for _h, _a, rows in iter_tables(sec.intro_lines):
            badges.append((f"{len(rows)} items", "pill-gold"))
            break
    elif sec.kind == "scorecard":
        for _h, _a, rows in iter_tables(sec.intro_lines):
            kills = sum(1 for r in rows if len(r) >= 3 and r[2].strip().upper() == "KILL")
            badges.append((f"{kills}/{len(rows)} killed", "pill-kill" if kills == len(rows) and rows else "pill-neutral"))
            break
    elif sec.kind == "farm":
        for _h, _a, rows in iter_tables(sec.intro_lines):
            badges.append((f"{len(rows)} bosses", "pill-ok"))
            break
    elif sec.kind == "readiness":
        for _h, _a, rows in iter_tables(sec.intro_lines):
            badges.append((f"{len(rows)} raiders", "pill-neutral"))
            break
    elif sec.kind == "gear":
        for _h, _a, rows in iter_tables(sec.intro_lines):
            count = len(rows)
            badges.append((f"{count} flagged" if count else "All clean", "pill-med" if count else "pill-ok"))
            break
    elif sec.kind == "actions":
        for _h, _a, rows in iter_tables(sec.intro_lines):
            badges.append((f"{len(rows)} players", "pill-neutral"))
            break
    elif sec.kind == "utility":
        badges.append(("Buffs · CDs · MVPs", "pill-neutral"))
    return badges


def h3_badges(sub: H3Section) -> list[tuple[str, str]]:
    low = sub.title.lower()
    if "mechanics" in low:
        for _h, _a, rows in iter_tables(sub.lines):
            flagged = sum(
                1
                for r in rows
                if len(r) >= 2 and any(k in r[1].upper() for k in ("AVOIDABLE", "ELEVATED", "NT HIT"))
            )
            out = [(f"{len(rows)} mechanics", "pill-neutral")]
            if flagged:
                out.append((f"{flagged} flagged", "pill-high"))
            return out
    if "death" in low:
        joined = "\n".join(sub.lines)
        m = EARLY_DEATH_SUMMARY_RE.search(joined)
        if m:
            early = int(m.group(1))
            total = int(m.group(2))
            return [(f"{early}/{total} early", "pill-high" if early > 0 else "pill-ok")]
    if "performance" in low:
        m = BEST_PULL_RE.search(sub.title)
        if m:
            return [(f"Pull #{m.group(1)}", "pill-neutral")]
    if "tank survivability" in low:
        for _h, _a, rows in iter_tables(sub.lines):
            issues = sum(1 for r in rows if len(r) >= 8 and r[7].strip().upper() != "OK")
            if issues:
                return [(f"{len(rows)} tanks", "pill-neutral"), (f"{issues} alert", "pill-high")]
            return [(f"{len(rows)} tanks", "pill-ok")]
    if "healer profile" in low:
        for _h, _a, rows in iter_tables(sub.lines):
            return [(f"{len(rows)} healers", "pill-blue")]
    return []


def render_page_shell(
    page_title: str,
    body_html: str,
    css_href: str,
    js_href: str,
    body_class: str = "",
) -> str:
    cls_attr = f' class="{esc(body_class)}"' if body_class else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(page_title)}</title>
  <link rel="stylesheet" href="{esc(css_href)}">
</head>
<body{cls_attr}>
{body_html}
<footer class="site-footer">
  <div class="container footer-inner">
    <span>Rank One · WoW: Forever Raid Reports</span>
    <span class="muted">Generated from <code>reports/*.md</code> · Pure stdlib static site</span>
  </div>
</footer>
<script src="{esc(js_href)}" defer></script>
</body>
</html>
"""


def render_report_page(doc: ReportDoc, css_ver: str, js_ver: str) -> str:
    matcher = PlayerMatcher(doc.player_classes)
    boss_jump_targets = {sec.slug: sec.slug for sec in doc.sections if sec.kind == "boss"}
    has_farm_summary = any(sec.slug == "farm-bosses-summary" for sec in doc.sections)

    section_html_parts: list[str] = []
    for sec in doc.sections:
        sec_players: set[str] = set()
        intro_html, intro_players = render_markdown_blocks(
            sec.intro_lines, matcher, sec.kind, boss_jump_targets, has_farm_summary
        )
        sec_players.update(intro_players)

        h3_html_parts: list[str] = []
        for sub in sec.h3_sections:
            sub_body_html, sub_players = render_markdown_blocks(
                sub.lines, matcher, "subsection", boss_jump_targets, has_farm_summary
            )
            sec_players.update(sub_players)
            sub_badges_html = "".join(render_badge(lbl, cls) for lbl, cls in h3_badges(sub))
            sub_dp = f' data-players="|{"|".join(sorted(sub_players))}|"' if sub_players else ""
            h3_html_parts.append(
                f'<details class="sub-section" id="{esc(sub.slug)}" data-default-open="false"{sub_dp}>'
                f'<summary class="sub-summary">'
                f'<span class="chev" aria-hidden="true"></span>'
                f'<span class="sub-title">{esc(sub.title)}</span>'
                f'<span class="badge-group">{sub_badges_html}</span>'
                f"</summary>"
                f'<div class="sub-body">{sub_body_html}</div>'
                f"</details>"
            )

        sub_controls_html = ""
        if h3_html_parts:
            sub_controls_html = (
                '<div class="sub-controls">'
                '<button type="button" class="btn btn-xs" data-toggle-subs="expand">Expand subsections</button>'
                '<button type="button" class="btn btn-xs" data-toggle-subs="collapse">Collapse subsections</button>'
                "</div>"
            )

        badges_html = "".join(render_badge(lbl, cls) for lbl, cls in section_badges(sec))
        open_attr = " open" if sec.open_default else ""
        default_flag = "true" if sec.open_default else "false"
        sec_dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
        boss_sub = (
            f'<span class="section-meta">{esc(sec.boss_meta["pulls"])} pulls</span>'
            if sec.kind == "boss" and sec.boss_meta.get("pulls")
            else ""
        )

        section_html_parts.append(
            f'<details class="report-section kind-{esc(sec.kind)}" id="{esc(sec.slug)}"'
            f' data-default-open="{default_flag}"{sec_dp}{open_attr}>'
            f'<summary class="section-summary">'
            f'<span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap">'
            f'<span class="section-title">{esc(sec.display_title)}</span>'
            f"{boss_sub}"
            f"</span>"
            f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
            f'<span class="badge-group">{badges_html}</span>'
            f"</summary>"
            f'<div class="section-body">'
            f"{intro_html}"
            f"{sub_controls_html}"
            f'{"".join(h3_html_parts)}'
            f"</div>"
            f"</details>"
        )

    # Roster dropdown options
    roster_opts = ['<option value="">Highlight player…</option>']
    for name in sorted(doc.player_classes.keys(), key=lambda s: s.lower()):
        cls = doc.player_classes[name]
        roster_opts.append(f'<option value="{esc(name)}" data-cls="{cls}">{esc(name)}</option>')

    stats_pills: list[str] = []
    if doc.date:
        stats_pills.append(f'<span class="meta-chip">{esc(doc.date)}</span>')
    if doc.zone:
        stats_pills.append(f'<span class="meta-chip zone-chip zone-{esc(doc.zone_slug)}">{esc(doc.zone)}</span>')
    if doc.pulls:
        stats_pills.append(
            f'<span class="meta-chip">{doc.pulls} pulls · '
            f'<strong class="text-kill">{doc.kills}K</strong> / '
            f'<strong class="text-wipe">{doc.wipes}W</strong></span>'
        )
    if doc.encounters:
        stats_pills.append(f'<span class="meta-chip">{doc.encounters} encounters</span>')
    if doc.uploader:
        stats_pills.append(f'<span class="meta-chip">Uploader: {esc(doc.uploader)}</span>')

    wcl_btn = (
        f'<a class="btn btn-gold" href="{esc(doc.source_url)}" target="_blank" rel="noopener">View on WCL ↗</a>'
        if doc.source_url
        else ""
    )
    raw_md_url = f"https://github.com/barf-bot/rank-one-logs/blob/main/reports/{doc.stem}.md"

    player_select_html = (
        f'<label class="player-picker" title="Highlight a player across all tables">'
        f'<select id="player-select" aria-label="Highlight player">{"".join(roster_opts)}</select>'
        f"</label>"
        if doc.player_classes
        else ""
    )

    body_html = f"""
<header class="report-hero zone-{esc(doc.zone_slug)}">
  <div class="container">
    <nav class="breadcrumb">
      <a href="../index.html">← All Reports</a>
      <a class="raw-link" href="{esc(raw_md_url)}" target="_blank" rel="noopener">Raw Markdown ↗</a>
    </nav>
    <div class="hero-row">
      <div>
        <h1 class="hero-title">{esc(doc.title)}</h1>
        <div class="hero-meta">{"".join(stats_pills)}</div>
      </div>
      <div class="hero-actions">{wcl_btn}</div>
    </div>
  </div>
</header>

<div class="toolbar-sticky">
  <div class="container toolbar-inner">
    <div class="toolbar-group">
      <button type="button" class="btn btn-sm" id="btn-expand-all">Expand All</button>
      <button type="button" class="btn btn-sm" id="btn-collapse-all">Collapse All</button>
      <button type="button" class="btn btn-sm" id="btn-reset-default">Reset Default</button>
    </div>
    <div class="toolbar-group">
      {player_select_html}
    </div>
  </div>
</div>

<main class="container report-main">
  {"".join(section_html_parts)}
</main>
"""
    return render_page_shell(
        page_title=f"{doc.title} — Rank One Reports",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class=f"page-report zone-{doc.zone_slug}",
    )


def render_index_page(docs: list[ReportDoc], css_ver: str, js_ver: str) -> str:
    raids = [d for d in docs if d.is_raid_report]
    audits = [d for d in docs if not d.is_raid_report]

    # Unique zone filter buttons
    zones_seen: dict[str, str] = {}
    for d in raids:
        zones_seen[d.zone_slug] = d.zone
    filter_buttons = ['<button type="button" class="filter-pill is-active" data-zone-filter="all">All</button>']
    for zslug, zname in sorted(zones_seen.items(), key=lambda kv: kv[1]):
        filter_buttons.append(
            f'<button type="button" class="filter-pill zone-{esc(zslug)}" data-zone-filter="{esc(zslug)}">{esc(zname)}</button>'
        )
    if audits:
        filter_buttons.append('<button type="button" class="filter-pill zone-audit" data-zone-filter="audit">Audits</button>')

    raid_cards: list[str] = []
    for d in raids:
        kill_pct = (d.kills / d.pulls * 100.0) if d.pulls else 0.0
        wipe_pct = 100.0 - kill_pct if d.pulls else 0.0
        chips_html = "".join(
            f'<span class="boss-chip {esc(c["kind"])}">{esc(c["name"])} · {esc(c["result"])}</span>'
            for c in d.boss_chips[:8]
        )
        priority_html = (
            f'<div class="card-priority"><span class="priority-label">Top Focus:</span> {esc(d.top_priority_hint[:120])}</div>'
            if d.top_priority_hint
            else ""
        )
        raid_cards.append(
            f'<a class="raid-card zone-{esc(d.zone_slug)}" href="./reports/{esc(d.stem)}.html" data-zone="{esc(d.zone_slug)}">'
            f'<div class="card-head">'
            f'<span class="card-zone">{esc(d.zone)}</span>'
            f'<span class="card-date">{esc(d.date)}</span>'
            f"</div>"
            f'<h2 class="card-title">{esc(d.title.replace("Raid Analysis: ", ""))}</h2>'
            f'<div class="card-stats">'
            f"<span><strong>{d.pulls}</strong> pulls</span>"
            f'<span class="text-kill"><strong>{d.kills}</strong> kills</span>'
            f'<span class="text-wipe"><strong>{d.wipes}</strong> wipes</span>'
            f"<span><strong>{d.encounters}</strong> bosses</span>"
            f"</div>"
            f'<div class="ratio-bar" title="{d.kills} kills / {d.wipes} wipes">'
            f'<span class="ratio-kill" style="width:{kill_pct:.1f}%"></span>'
            f'<span class="ratio-wipe" style="width:{wipe_pct:.1f}%"></span>'
            f"</div>"
            f'<div class="chip-row">{chips_html}</div>'
            f"{priority_html}"
            f"</a>"
        )

    audit_items: list[str] = []
    for d in audits:
        audit_items.append(
            f'<a class="audit-row zone-audit" href="./reports/{esc(d.stem)}.html" data-zone="audit">'
            f'<span class="pill pill-med">Audit</span>'
            f'<span class="audit-title">{esc(d.title)}</span>'
            f'<span class="audit-date">{esc(d.date)}</span>'
            f"</a>"
        )

    audits_block = ""
    if audit_items:
        audits_block = f"""
<section class="index-section" data-zone-group="audit">
  <h2 class="index-heading">Player &amp; Boss Audits</h2>
  <div class="audit-list">{"".join(audit_items)}</div>
</section>
"""

    total_pulls = sum(d.pulls for d in raids)
    total_kills = sum(d.kills for d in raids)

    body_html = f"""
<header class="index-hero">
  <div class="container">
    <div class="brand-line">
      <span class="brand-crest" aria-hidden="true">⚔</span>
      <span class="brand-kicker">WoW: Forever · Guild Raid Analytics</span>
    </div>
    <h1 class="index-title">Rank One Raid Reports</h1>
    <p class="index-subtitle">
      Table-first raid breakdowns with collapsible sections, WoW class colors, WCL parse tiers, and positioning audits.
    </p>
    <div class="index-metrics">
      <span class="meta-chip"><strong>{len(raids)}</strong> raid reports</span>
      <span class="meta-chip"><strong>{total_pulls}</strong> pulls logged</span>
      <span class="meta-chip"><strong class="text-kill">{total_kills}</strong> boss kills</span>
      <span class="meta-chip"><strong>{len(audits)}</strong> focused audits</span>
    </div>
  </div>
</header>

<main class="container index-main">
  <div class="filter-bar" role="group" aria-label="Filter reports by zone">
    {"".join(filter_buttons)}
  </div>

  <section class="index-section">
    <div class="raid-grid">
      {"".join(raid_cards)}
    </div>
  </section>

  {audits_block}
</main>
"""
    return render_page_shell(
        page_title="Rank One — Raid Reports",
        body_html=body_html,
        css_href=f"./assets/style.css?v={css_ver}",
        js_href=f"./assets/app.js?v={js_ver}",
        body_class="page-index",
    )


def file_hash8(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def build_site(reports_dir: Path, out_dir: Path, assets_dir: Path) -> list[Path]:
    md_files = sorted(reports_dir.glob("*.md"))
    docs = [parse_report(p) for p in md_files]
    # Newest first, raids before audits on same date
    docs.sort(key=lambda d: (d.date, 1 if d.is_raid_report else 0, d.stem), reverse=True)

    out_reports = out_dir / "reports"
    out_assets = out_dir / "assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_reports.mkdir(parents=True, exist_ok=True)
    out_assets.mkdir(parents=True, exist_ok=True)

    # Clear stale generated HTML files in out_reports
    for old in out_reports.glob("*.html"):
        old.unlink()

    css_src = assets_dir / "style.css"
    js_src = assets_dir / "app.js"
    shutil.copy2(css_src, out_assets / "style.css")
    shutil.copy2(js_src, out_assets / "app.js")
    css_ver = file_hash8(css_src)
    js_ver = file_hash8(js_src)

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    written: list[Path] = []
    index_path = out_dir / "index.html"
    index_path.write_text(render_index_page(docs, css_ver, js_ver), encoding="utf-8")
    written.append(index_path)

    for doc in docs:
        rpath = out_reports / f"{doc.stem}.html"
        rpath.write_text(render_report_page(doc, css_ver, js_ver), encoding="utf-8")
        written.append(rpath)

    return written


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Build static GitHub Pages site from reports/*.md")
    ap.add_argument("--reports-dir", type=Path, default=repo_root / "reports", help="Directory with Markdown reports")
    ap.add_argument("--out", type=Path, default=repo_root / "_site", help="Output directory for generated HTML")
    ap.add_argument("--assets-dir", type=Path, default=repo_root / "site", help="Directory containing style.css and app.js")
    args = ap.parse_args(argv)

    written = build_site(args.reports_dir, args.out, args.assets_dir)
    print(f"Built {len(written)} HTML file(s) into {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
