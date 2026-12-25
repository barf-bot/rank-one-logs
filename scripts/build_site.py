#!/usr/bin/env python3
"""Static GitHub Pages site generator for rank-one-logs Markdown reports.

Pure Python 3.10+ stdlib. Reads reports/*.md (and optional data/<CODE>/ JSON
for icons and chronological raid timelines) and emits a static site with
collapsible sections (only Top Priorities and Raid Boss Scorecard start
expanded on raid reports), WoW icons, class colors, WCL parse colors,
scorecard jump links, player highlighting, and sortable tables.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import html
import json
from pathlib import Path
import re
import shutil
import sys
from typing import Iterable
from zoneinfo import ZoneInfo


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

WCL_ICON_BASE = "https://assets.rpglogs.com/img/warcraft"
BERLIN_TZ = ZoneInfo("Europe/Berlin")

FALLBACK_ABILITY_ICONS: dict[str, str] = {
    "sunder / expose armor": "ability_warrior_sunder.jpg",
    "expose armor": "ability_warrior_riposte.jpg",
    "demo shout / roar": "ability_warrior_warcry.jpg",
    "rebirth": "spell_nature_reincarnation.jpg",
    "vanish": "ability_vanish.jpg",
    "melee": "ability_meleedamage.jpg",
}

TANK_SPECS = {"protection", "guardian", "blood"}
HEALER_SPECS = {"holy", "discipline", "restoration"}
ROLE_SUFFIX_RE = re.compile(r"\s*\((dps|tank|healer|heal)\)\s*$", re.IGNORECASE)
ROLE_TITLES = {"tank": "Tank", "healer": "Healer", "dps": "DPS"}
ROLE_ICON_FILES = {
    "tank": "role-tank.png",
    "healer": "role-healer.png",
    "dps": "role-dps.png",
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
PARSE_INLINE_RE = re.compile(r"\((\d{1,3})%\)")
WCL_NUM_RE = re.compile(r"^(\d{1,3})(?:\s*%\s*T50|\s*\([^)]*\))?$", re.IGNORECASE)
SPEC_CODE_RE = re.compile(r"^[A-Z][a-z]+-[A-Z][A-Za-z]+$")
RANK_SUFFIX_RE = re.compile(r"\s*\(rank\s+\d+\)\s*$", re.IGNORECASE)
ABILITY_RATIO_RE = re.compile(r"^(.+?\s+(?:\d+(?:\.\d+)?x|NEW!)):\s*(.+)$")
HEADLINE_PAREN_RE = re.compile(r"^([^()]+?)\s+\((.+)\)$")
FIRST_DEATH_ENTRY_RE = re.compile(r"^(.+?)\s*\((.+?)\s+@([^)]+)\)$")
FATAL_CHAIN_PART_RE = re.compile(r"^(.+?)\s+([\d,]+)$")
TRAILING_MORE_RE = re.compile(r"\s+\+(\d+)$")
TRAILING_PAREN_MORE_RE = re.compile(r"\s+\(\+(\d+)\)$")
STD_ENCH_RE = re.compile(r"^(\d+/\d+)\s*\(([^)]+)\)$")
HEALED_DETAIL_RE = re.compile(r"^([\d,]+)\s*\((.+)\)$")
DEBUFF_PCT_RE = re.compile(r"^(.+?)\s+(\d+%)$")
GAP_ABILITY_RE = re.compile(r"^(.+?)\s*\(([\d,]+\s*dmg)\)$", re.IGNORECASE)
SUB_NOTE_PREFIX_RE = re.compile(
    r"^(?:top\s+|near-|only\s+expected|or\s+coe|check\s+crit|check\s+shadow|wait\s+>=)",
    re.IGNORECASE,
)


@dataclass
class IconCatalog:
    zone_ids: dict[str, int] = field(default_factory=dict)
    boss_ids: dict[str, int] = field(default_factory=dict)
    ability_icons: dict[str, str] = field(default_factory=lambda: dict(FALLBACK_ABILITY_ICONS))

    def _img(self, url: str, size: int, extra_cls: str = "") -> str:
        cls = f"wow-icon {extra_cls}".strip()
        return (
            f'<img class="{cls}" src="{esc(url)}" width="{size}" height="{size}" '
            f'alt="" loading="lazy" decoding="async">'
        )

    def zone_icon_html(self, zone_name: str, size: int = 22) -> str:
        zid = self.zone_ids.get(zone_name.strip().lower())
        if not zid:
            return ""
        return self._img(f"{WCL_ICON_BASE}/zones/zone-{zid}.png", size, "wow-icon-zone")

    def boss_icon_html(self, boss_name: str, size: int = 18) -> str:
        eid = self.boss_ids.get(boss_name.strip().lower())
        if not eid:
            return ""
        return self._img(f"{WCL_ICON_BASE}/bosses/{eid}-icon.jpg", size, "wow-icon-boss")

    def class_icon_html(self, cls_name: str, size: int = 15) -> str:
        low = cls_name.strip().lower()
        if low not in CLASS_NAMES:
            return ""
        return self._img(f"{WCL_ICON_BASE}/icons/{low.capitalize()}.jpg", size, "wow-icon-class")

    def spec_icon_html(self, spec_text: str, size: int = 15) -> str:
        s = spec_text.strip()
        if not SPEC_CODE_RE.match(s):
            return ""
        return self._img(f"{WCL_ICON_BASE}/icons/{s}.jpg", size, "wow-icon-spec")

    def lookup_ability_icon(self, name: str) -> str | None:
        raw = name.strip().lower()
        if not raw:
            return None
        if raw in self.ability_icons:
            return self.ability_icons[raw]
        base = RANK_SUFFIX_RE.sub("", raw).strip()
        if base in self.ability_icons:
            return self.ability_icons[base]
        if " (" in raw:
            prefix = raw.split(" (", 1)[0].strip()
            if prefix in self.ability_icons:
                return self.ability_icons[prefix]
        return None

    def ability_icon_html(self, name: str, size: int = 15) -> str:
        icon = self.lookup_ability_icon(name)
        if not icon:
            return ""
        return self._img(f"{WCL_ICON_BASE}/abilities/{icon}", size, "wow-icon-ability")


@dataclass
class RaidTimeline:
    start_ms: int
    end_ms: int
    start_hhmm: str
    end_hhmm: str
    pulls: list[dict[str, object]] = field(default_factory=list)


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
    player_specs: dict[str, str]
    boss_chips: list[dict[str, str]]
    top_priority_hint: str
    player_roles: dict[str, str] = field(default_factory=dict)
    timeline: RaidTimeline | None = None


def slugify(text: str) -> str:
    s = LEADING_NUM_RE.sub("", text.strip()).lower()
    s = s.replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "section"


def esc(text: str) -> str:
    return html.escape(text, quote=True)


def _format_hhmm_berlin(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=BERLIN_TZ).strftime("%H:%M")


def _format_dur_ms(dur_ms: int) -> str:
    secs = max(0, round(dur_ms / 1000.0))
    m, s = divmod(secs, 60)
    return f"{m}m{s:02d}s" if m else f"{s}s"


def _walk_collect_ability_icons(obj: object, out: dict[str, str]) -> None:
    if isinstance(obj, dict):
        name = obj.get("name")
        ic = obj.get("abilityIcon") or obj.get("icon")
        if (
            isinstance(name, str)
            and isinstance(ic, str)
            and name
            and ic
            and ".jpg" in ic
            and not ic.startswith("custom-icon-")
        ):
            low = name.strip().lower()
            out.setdefault(low, ic)
            base = RANK_SUFFIX_RE.sub("", low).strip()
            if base:
                out.setdefault(base, ic)
        for v in obj.values():
            _walk_collect_ability_icons(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _walk_collect_ability_icons(v, out)


def load_icon_catalog(data_dir: Path | None) -> IconCatalog:
    catalog = IconCatalog()
    if data_dir is None or not data_dir.exists():
        return catalog

    for child in sorted(data_dir.iterdir()):
        if not child.is_dir():
            continue
        rep_path = child / "report.json"
        if rep_path.exists():
            try:
                rep = json.loads(rep_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                rep = None
            if isinstance(rep, dict):
                z = rep.get("zone") or {}
                if isinstance(z, dict) and z.get("id") and z.get("name"):
                    catalog.zone_ids.setdefault(str(z["name"]).strip().lower(), int(z["id"]))
                for f in rep.get("fights") or []:
                    if isinstance(f, dict) and (f.get("encounterID") or 0) > 0 and f.get("name"):
                        catalog.boss_ids.setdefault(str(f["name"]).strip().lower(), int(f["encounterID"]))

        for json_path in child.rglob("*.json"):
            if "events" in json_path.relative_to(child).parts:
                continue
            try:
                payload = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            _walk_collect_ability_icons(payload, catalog.ability_icons)

    return catalog


def load_raid_timeline(data_dir: Path | None, wcl_code: str) -> RaidTimeline | None:
    if data_dir is None or not wcl_code:
        return None
    rep_path = data_dir / wcl_code / "report.json"
    if not rep_path.exists():
        return None
    try:
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(rep, dict):
        return None

    start_ms = int(rep.get("startTime") or 0)
    end_ms = int(rep.get("endTime") or 0)
    if start_ms <= 0 or end_ms <= 0:
        return None

    fights = [
        f
        for f in (rep.get("fights") or [])
        if isinstance(f, dict) and (f.get("encounterID") or 0) > 0
    ]
    fights.sort(key=lambda f: int(f.get("startTime") or 0))
    pulls: list[dict[str, object]] = []
    for f in fights:
        f_start = int(f.get("startTime") or 0)
        f_end = int(f.get("endTime") or 0)
        pulls.append(
            {
                "id": int(f.get("id") or 0),
                "name": str(f.get("name") or "Boss"),
                "kill": bool(f.get("kill")),
                "dur_ms": max(1000, f_end - f_start),
                "pct": f.get("bossPercentage"),
            }
        )

    return RaidTimeline(
        start_ms=start_ms,
        end_ms=end_ms,
        start_hhmm=_format_hhmm_berlin(start_ms),
        end_hhmm=_format_hhmm_berlin(end_ms),
        pulls=pulls,
    )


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


def role_icon_html(role: str | None, size: int = 15, asset_prefix: str = "../assets") -> str:
    """Return a round in-game WoW Tank / Healer / DPS role icon (empty textContent)."""
    key = (role or "").strip().lower()
    if key == "heal":
        key = "healer"
    fname = ROLE_ICON_FILES.get(key)
    if not fname:
        return ""
    title = ROLE_TITLES[key]
    sm_cls = " role-badge-sm" if size <= 14 else ""
    px = 16 if size <= 14 else 18
    src = f"{asset_prefix.rstrip('/')}/{fname}"
    return (
        f'<span class="role-badge role-{key}{sm_cls}" title="{title}" aria-label="{title}">'
        f'<img class="role-icon role-{key}" src="{esc(src)}" width="{px}" height="{px}" '
        f'alt="" loading="lazy" decoding="async"></span>'
    )


def strip_role_suffix(name: str) -> str:
    return ROLE_SUFFIX_RE.sub("", name.strip())


def extract_role_suffix(name: str) -> str | None:
    m = ROLE_SUFFIX_RE.search(name.strip())
    if not m:
        return None
    val = m.group(1).lower()
    return "healer" if val == "heal" else val


def spec_to_role(spec_text: str) -> str | None:
    s = spec_text.strip().lower()
    if not s:
        return None
    if "-" in s:
        spec_part = s.split("-", 1)[1].strip()
        if spec_part in TANK_SPECS:
            return "tank"
        if spec_part in HEALER_SPECS:
            return "healer"
        return "dps"
    if extract_class_from_spec(s):
        return "dps"
    return None


def infer_player_roles(lines: list[str]) -> dict[str, str]:
    roles: dict[str, str] = {}
    spec_roles: dict[str, str] = {}
    header_roles: dict[str, str] = {}
    suffix_roles: dict[str, str] = {}

    for headers, _aligns, rows in iter_tables(lines):
        h_low = [h.strip().lower() for h in headers]
        name_idx = None
        name_hdr = ""
        for candidate in ("player", "tank", "healer"):
            if candidate in h_low:
                name_idx = h_low.index(candidate)
                name_hdr = candidate
                break
        if name_idx is None:
            continue
        spec_idx = None
        for candidate in ("spec", "role"):
            if candidate in h_low:
                spec_idx = h_low.index(candidate)
                break
        for row in rows:
            raw_name = row[name_idx].strip()
            name = strip_role_suffix(raw_name)
            if not name or name == "-":
                continue
            if spec_idx is not None:
                r = spec_to_role(row[spec_idx])
                if r and name not in spec_roles:
                    spec_roles[name] = r
            if name_hdr in ("tank", "healer") and name not in header_roles:
                header_roles[name] = name_hdr
            sr = extract_role_suffix(raw_name)
            if sr and name not in suffix_roles:
                suffix_roles[name] = sr

    for src in (spec_roles, header_roles, suffix_roles):
        for name, role in src.items():
            roles.setdefault(name, role)
    return roles


def load_player_details_fallback(data_dir: Path | None, wcl_code: str) -> tuple[dict[str, str], dict[str, str]]:
    """Read class & role fallback mappings from data/<CODE>/player_details.json."""
    classes: dict[str, str] = {}
    roles: dict[str, str] = {}
    if data_dir is None or not wcl_code:
        return classes, roles
    pd_path = data_dir / wcl_code / "player_details.json"
    if not pd_path.exists():
        return classes, roles
    try:
        payload = json.loads(pd_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return classes, roles
    inner = payload.get("data", {}).get("playerDetails", {}) if isinstance(payload, dict) else {}
    if not isinstance(inner, dict):
        return classes, roles
    for bucket, role in (("tanks", "tank"), ("healers", "healer"), ("dps", "dps")):
        for entry in inner.get(bucket) or []:
            if not isinstance(entry, dict):
                continue
            name = str(entry.get("name") or "").strip()
            cls = str(entry.get("type") or "").strip().lower()
            if not name:
                continue
            if cls in CLASS_NAMES:
                classes.setdefault(name, cls)
            roles.setdefault(name, role)
    return classes, roles


def infer_player_specs(lines: list[str]) -> dict[str, str]:
    specs: dict[str, str] = {}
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
            spec_val = row[spec_idx].strip()
            if name and SPEC_CODE_RE.match(spec_val) and name not in specs:
                specs[name] = spec_val
    return specs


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


def parse_report(md_path: Path, data_dir: Path | None = None) -> ReportDoc:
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
    player_specs = infer_player_specs(lines)
    player_roles = infer_player_roles(lines)
    fb_classes, fb_roles = load_player_details_fallback(data_dir, wcl_code)
    for name, cls in fb_classes.items():
        player_classes.setdefault(name, cls)
    for name, role in fb_roles.items():
        player_roles.setdefault(name, role)
    timeline = load_raid_timeline(data_dir, wcl_code) if is_raid else None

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
        player_specs=player_specs,
        boss_chips=boss_chips,
        top_priority_hint=top_priority_hint,
        player_roles=player_roles,
        timeline=timeline,
    )


class PlayerMatcher:
    def __init__(self, player_classes: dict[str, str], player_roles: dict[str, str] | None = None):
        self.player_classes = player_classes
        self.player_roles = player_roles or {}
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
                    role_ic = role_icon_html(self.player_roles.get(name), 14)
                    return (
                        f'<span class="player-ref nowrap">{role_ic}'
                        f'<span class="player-name cls-{cls}" data-player="{esc(name)}">{name}</span></span>'
                    )

                out.append(self._re.sub(_repl, part))
        return "".join(out)


def render_inline(text: str, matcher: PlayerMatcher | None = None, highlight_players: bool = False) -> str:
    """Safely escape text and render a controlled subset of inline Markdown."""
    placeholders: dict[str, str] = {}

    def stash(html_piece: str) -> str:
        key = f"\x00PH{len(placeholders)}\x00"
        placeholders[key] = html_piece
        return key

    def _code_repl(m: re.Match[str]) -> str:
        return stash(f"<code>{esc(m.group(1))}</code>")

    s = INLINE_CODE_RE.sub(_code_repl, text)

    def _link_repl(m: re.Match[str]) -> str:
        label = esc(m.group(1))
        raw_url = m.group(2).strip()
        if SAFE_URL_RE.match(raw_url):
            ext = ' target="_blank" rel="noopener"' if raw_url.lower().startswith("http") else ""
            return stash(f'<a href="{esc(raw_url)}"{ext}>{label}</a>')
        return label

    s = INLINE_LINK_RE.sub(_link_repl, s)
    s = esc(s)

    def _bare_url_repl(m: re.Match[str]) -> str:
        url = m.group(1)
        trailing = ""
        while url and url[-1] in ".,;":
            trailing = url[-1] + trailing
            url = url[:-1]
        return f'<a href="{url}" target="_blank" rel="noopener">{url}</a>{trailing}'

    s = BARE_URL_RE.sub(_bare_url_repl, s)
    s = INLINE_BOLD_RE.sub(r"<strong>\1</strong>", s)
    s = INLINE_ITALIC_RE.sub(r"<em>\1</em>", s)

    if highlight_players and matcher is not None:
        s = matcher.highlight_html_text(s)

    for key, val in placeholders.items():
        s = s.replace(key, val)
    return s


def strip_md_bold(text: str) -> str:
    return text.replace("**", "").strip()


def render_badge(label: str, css_class: str) -> str:
    return f'<span class="pill {css_class}">{esc(label)}</span>'


def render_player_chip(
    name: str,
    matcher: PlayerMatcher,
    icons: IconCatalog,
    with_icon: bool = True,
    size: int = 14,
    role_override: str | None = None,
) -> str:
    raw = name.strip()
    clean = strip_role_suffix(raw)
    suffix_role = extract_role_suffix(raw)
    suffix = "" if suffix_role else raw[len(clean) :]
    cls = matcher.player_classes.get(clean)
    if cls:
        role = role_override or suffix_role or matcher.player_roles.get(clean)
        icon = ""
        if with_icon:
            icon = role_icon_html(role, size) if role else icons.class_icon_html(cls, size)
        suffix_html = ""
        if suffix:
            suffix_html = f'<span class="role-tag">{esc(suffix)}</span>'
        elif suffix_role and not (with_icon and role):
            suffix_html = f'<span class="role-tag">{esc(raw[len(clean):])}</span>'
        return (
            f'{icon}<span class="player-name cls-{cls}" data-player="{esc(clean)}">{esc(clean)}</span>{suffix_html}'
        )
    return render_inline(raw, matcher, highlight_players=True)


def split_top_level(text: str, sep: str) -> list[str]:
    """Split text on literal sep only when parenthesis depth is 0."""
    parts: list[str] = []
    depth = 0
    buf: list[str] = []
    i = 0
    n = len(text)
    slen = len(sep)
    while i < n:
        ch = text[i]
        if ch == "(":
            depth += 1
            buf.append(ch)
            i += 1
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
        elif depth == 0 and text.startswith(sep, i):
            part = "".join(buf).strip()
            if part:
                parts.append(part)
            buf = []
            i += slen
        else:
            buf.append(ch)
            i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _capitalize_clause(text: str) -> str:
    s = text.strip()
    if s.endswith(".") and not s.endswith("..."):
        s = s[:-1].strip()
    if not s:
        return ""
    if s[0].islower() and not s.startswith(("vs ", "or ", "iLvl", "ilvl")):
        return s[0].upper() + s[1:]
    return s


def split_fix_lines(text: str) -> list[tuple[str, bool]]:
    """Split dense Fix / Impact sentences into readable (line, is_sub_note) pairs."""
    raw = text.strip()
    if not raw or raw == "-":
        return []

    dash_parts = re.split(r"\s+[—–]\s+", raw)
    result: list[tuple[str, bool]] = []

    for d_idx, d_part in enumerate(dash_parts):
        d_is_sub = d_idx > 0 and bool(SUB_NOTE_PREFIX_RE.match(d_part.strip()))
        for semi in split_top_level(d_part, "; "):
            semi = semi.strip()
            if not semi:
                continue
            trailing_note = ""
            # Extract explanatory trailing parenthetical note
            m_paren = re.match(r"^(.+?)\s*\(([^()]+)\)\.?$", semi)
            if m_paren:
                head_txt, note_txt = m_paren.group(1).strip(), m_paren.group(2).strip()
                if SUB_NOTE_PREFIX_RE.match(note_txt):
                    semi = head_txt
                    trailing_note = note_txt

            chunks = [semi]
            if not d_is_sub and len(semi) >= 36:
                # Split on " & " or " and " when both sides are substantial clauses
                conj_split: list[str] = []
                for seg in chunks:
                    m_conj = re.split(r"\s+(?:&|and)\s+", seg, maxsplit=1)
                    if len(m_conj) == 2 and len(m_conj[0].strip()) >= 12 and len(m_conj[1].strip()) >= 12:
                        conj_split.extend([m_conj[0].strip(), m_conj[1].strip()])
                    else:
                        conj_split.append(seg)
                chunks = conj_split

                # Split long comma clauses outside parens
                comma_split: list[str] = []
                for seg in chunks:
                    if len(seg) >= 52:
                        cparts = split_top_level(seg, ", ")
                        if len(cparts) >= 2 and all(len(cp) >= 12 for cp in cparts):
                            comma_split.extend(cparts)
                            continue
                    comma_split.append(seg)
                chunks = comma_split

            for ch in chunks:
                clean = _capitalize_clause(ch)
                if clean:
                    result.append((clean, d_is_sub))
            if trailing_note:
                clean_note = _capitalize_clause(trailing_note)
                if clean_note:
                    result.append((clean_note, True))

    return result


def _stack_html(items: list[tuple[str, str]], extra_cls: str = "") -> str:
    parts: list[str] = []
    for content, lcls in items:
        cls = f"cell-line {lcls}".strip()
        parts.append(f'<div class="{cls}">{content}</div>')
    cls = f"cell-stack {extra_cls}".strip()
    return f'<div class="{cls}">{"".join(parts)}</div>'


def _highlight_flag_tokens(html_str: str) -> str:
    for kw, cls in (
        ("ZERO HEALS", "flag-bad"),
        ("ARMOR SHRED", "flag-bad"),
        ("MELEE CRITS", "flag-bad"),
        ("UNDER-HEALED", "flag-warn"),
        ("OVERWHELMED", "flag-warn"),
        ("AVOIDABLE", "flag-bad"),
        ("LOW HEALS", "flag-warn"),
        ("NO HS/POT", "flag-warn"),
        ("no HS/pot", "flag-warn"),
    ):
        if kw in html_str:
            html_str = html_str.replace(kw, f'<span class="{cls}">{kw}</span>')
    return html_str


def _render_player_list_stack(
    raw: str,
    matcher: PlayerMatcher,
    icons: IconCatalog,
    size: int = 14,
    color_parse: bool = False,
    role_override: str | None = None,
) -> str:
    trailing_more = ""
    work = raw.strip()
    more_m = TRAILING_PAREN_MORE_RE.search(work)
    if more_m:
        trailing_more = f"+{more_m.group(1)} more"
        work = work[: more_m.start()].strip()

    entries = split_top_level(work, ", ")
    items: list[tuple[str, str]] = []
    for ent in entries:
        ent_s = ent.strip()
        if not ent_s:
            continue
        matched_player = None
        for pname in sorted(matcher.player_classes.keys(), key=len, reverse=True):
            if ent_s == pname or ent_s.startswith(pname + " ") or ent_s.startswith(pname + " ("):
                matched_player = pname
                break
        if matched_player:
            cls = matcher.player_classes[matched_player]
            role = role_override or matcher.player_roles.get(matched_player)
            icon = role_icon_html(role, size) if role else icons.class_icon_html(cls, size)
            rest = ent_s[len(matched_player) :]
            rest_html = esc(rest)
            if color_parse:
                rest_html = PARSE_INLINE_RE.sub(
                    lambda pm: f'(<span class="parse-val {wcl_parse_class(int(pm.group(1)))}">{pm.group(1)}%</span>)',
                    rest_html,
                )
            content = (
                f'<span class="icon-inline nowrap">{icon}'
                f'<span class="player-name cls-{cls}" data-player="{esc(matched_player)}">'
                f"{esc(matched_player)}</span>{rest_html}</span>"
            )
            items.append((content, ""))
        else:
            rendered = render_inline(ent_s, matcher, highlight_players=True)
            if color_parse:
                rendered = PARSE_INLINE_RE.sub(
                    lambda pm: f'(<span class="parse-val {wcl_parse_class(int(pm.group(1)))}">{pm.group(1)}%</span>)',
                    rendered,
                )
            items.append((rendered, ""))

    if trailing_more:
        items.append((esc(trailing_more), "cell-sub"))

    return _stack_html(items, extra_cls="cell-stack-nowrap") if items else '<span class="muted">-</span>'


def format_cell(
    raw_cell: str,
    header_low: str,
    table_kind: str,
    matcher: PlayerMatcher,
    boss_jump_targets: dict[str, str],
    has_farm_summary: bool,
    icons: IconCatalog | None = None,
) -> tuple[str, str]:
    """Return (cell_html, extra_td_class)."""
    if icons is None:
        icons = IconCatalog()

    stripped = raw_cell.strip()
    plain = strip_md_bold(stripped)
    if plain in ("", "-"):
        return '<span class="muted">-</span>', "cell-muted"

    # Boss column (with boss icon + optional jump link on scorecard)
    if header_low == "boss":
        icon = icons.boss_icon_html(plain, 18)
        if table_kind == "scorecard":
            bslug = slugify(plain)
            target = boss_jump_targets.get(bslug) or ("farm-bosses-summary" if has_farm_summary else None)
            if target:
                inner = (
                    f'{icon}<a class="boss-jump" href="#{esc(target)}" '
                    f'data-jump-target="{esc(target)}">{esc(plain)}</a>'
                )
                return f'<span class="icon-inline">{inner}</span>', "cell-boss"
        if icon:
            return f'<span class="icon-inline">{icon}<span>{esc(plain)}</span></span>', "cell-boss"
        return esc(plain), "cell-boss"

    # Impact pills (in Top Priorities) vs Impact text (in Raid Debuff table)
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
        parts = split_fix_lines(plain)
        if len(parts) > 1 or (parts and parts[0][1]):
            items = [(render_inline(t, matcher, highlight_players=True), "cell-sub" if sub else "") for t, sub in parts]
            return _stack_html(items), ""
        return render_inline(plain, matcher, highlight_players=True), ""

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

    # Primary player/tank/healer cell with role icon (class icon fallback)
    if header_low in ("player", "tank", "healer"):
        r_ovr = header_low if header_low in ("tank", "healer") else None
        chip = render_player_chip(plain, matcher, icons, with_icon=True, size=15, role_override=r_ovr)
        return f'<span class="icon-inline nowrap">{chip}</span>', "cell-player"

    # Spec / Role column with spec icon + subtle class tint
    if header_low in ("spec", "role"):
        cls = extract_class_from_spec(plain)
        icon = icons.spec_icon_html(plain, 15)
        if cls:
            return f'<span class="icon-inline">{icon}<span class="spec-text cls-{cls}">{esc(plain)}</span></span>', ""
        return f'<span class="icon-inline">{icon}<span>{esc(plain)}</span></span>' if icon else esc(plain), ""

    # Ability / Buff / Debuff / Cooldown columns
    if header_low in ("mechanic", "raid debuff", "raid buff", "cooldown"):
        icon = icons.ability_icon_html(plain, 16)
        if icon:
            return f'<span class="icon-inline">{icon}<span>{esc(plain)}</span></span>', ""
        return esc(plain), ""

    # Primary Bottleneck
    if header_low == "primary bottleneck":
        if plain.lower() == "clean kill":
            return render_badge("Clean kill", "pill-ok"), ""
        ab_name = plain.split(" (", 1)[0].strip()
        icon = icons.ability_icon_html(ab_name, 15)
        if icon:
            return f'<span class="icon-inline">{icon}<span>{esc(plain)}</span></span>', ""
        return esc(plain), ""

    # Owner(s): 1 owner per line with class icon
    if header_low == "owner(s)":
        return _render_player_list_stack(plain, matcher, icons, size=14), ""

    # Fix / #1 Fix Next Raid: short clean sentences stacked
    if header_low in ("fix", "#1 fix next raid"):
        parts = split_fix_lines(plain)
        if parts:
            items = [
                (render_inline(t, matcher, highlight_players=True), "cell-sub" if sub else "")
                for t, sub in parts
            ]
            return _stack_html(items), ""

    # Verified Finding: structured multi-line with ability icons
    if header_low == "verified finding":
        if plain.lower().startswith("low debuffs:"):
            rest = plain.split(":", 1)[1].strip()
            items: list[tuple[str, str]] = [("<strong>Low debuffs</strong>", "")]
            for part in split_top_level(rest, ", "):
                dm = DEBUFF_PCT_RE.match(part.strip())
                if dm:
                    dname, dpct = dm.group(1).strip(), dm.group(2)
                    ic = icons.ability_icon_html(dname, 14)
                    items.append((f'{ic}<span>{esc(dname)} <span class="cell-warn">{esc(dpct)}</span></span>', "cell-sub"))
                else:
                    items.append((esc(part.strip()), "cell-sub"))
            return _stack_html(items), ""
        am = ABILITY_RATIO_RE.match(plain)
        if am:
            head, detail = am.group(1).strip(), am.group(2).strip()
            ab_name = re.sub(r"\s+(?:\d+(?:\.\d+)?x|NEW!)$", "", head).strip()
            ic = icons.ability_icon_html(ab_name, 15)
            items = [(f"{ic}<strong>{esc(head)}</strong>", "")]
            if detail:
                items.append((esc(detail), "cell-sub"))
            return _stack_html(items), ""
        hm = HEADLINE_PAREN_RE.match(plain)
        if hm:
            head, detail = hm.group(1).strip(), hm.group(2).strip()
            detail_fmt = detail.replace(", ", " · ")
            return _stack_html([(esc(head), ""), (esc(detail_fmt), "cell-sub")]), ""

    # First Deaths: 1 death per line with class + ability icons
    if header_low == "first deaths":
        items = []
        for entry in split_top_level(plain, "; "):
            fm = FIRST_DEATH_ENTRY_RE.match(entry.strip())
            if fm:
                pname, ab_name, tstamp = fm.group(1).strip(), fm.group(2).strip(), fm.group(3).strip()
                p_html = render_player_chip(pname, matcher, icons, with_icon=True, size=14)
                ab_ic = icons.ability_icon_html(ab_name, 14)
                items.append(
                    (
                        f'<span class="icon-inline nowrap">{p_html}</span>'
                        f'<span class="cell-sub inline-death nowrap">{ab_ic}{esc(ab_name)} @{esc(tstamp)}</span>',
                        "",
                    )
                )
            else:
                items.append((render_inline(entry.strip(), matcher, highlight_players=True), ""))
        return _stack_html(items, extra_cls="cell-stack-nowrap"), ""

    # Top Non-Tank Offenders / Pos
    if header_low == "top non-tank offenders / pos":
        items = []
        player_part = plain
        if " · " in plain:
            pos_note, player_part = plain.split(" · ", 1)
            items.append((esc(pos_note.strip()), "cell-pos-note"))
        for ent in split_top_level(player_part, ", "):
            ent_s = ent.strip()
            if not ent_s:
                continue
            matched_p = None
            for pname in sorted(matcher.player_classes.keys(), key=len, reverse=True):
                if ent_s.startswith(pname + " ") or ent_s == pname:
                    matched_p = pname
                    break
            if matched_p:
                cls = matcher.player_classes[matched_p]
                role = matcher.player_roles.get(matched_p)
                ic = role_icon_html(role, 14) if role else icons.class_icon_html(cls, 14)
                rest = ent_s[len(matched_p) :]
                items.append(
                    (
                        f'<span class="icon-inline nowrap">{ic}'
                        f'<span class="player-name cls-{cls}" data-player="{esc(matched_p)}">'
                        f"{esc(matched_p)}</span>{esc(rest)}</span>",
                        "",
                    )
                )
            else:
                items.append((render_inline(ent_s, matcher, highlight_players=True), ""))
        return _stack_html(items), ""

    # Fatal Chain: 1 ability hit per line with ability icon
    if header_low == "fatal chain":
        items = []
        for part in split_top_level(plain, " + "):
            pm = FATAL_CHAIN_PART_RE.match(part.strip())
            if pm:
                ab_name, dmg = pm.group(1).strip(), pm.group(2)
                ic = icons.ability_icon_html(ab_name, 14)
                items.append((f'<span class="icon-inline nowrap">{ic}<span>{esc(ab_name)} <strong>{esc(dmg)}</strong></span></span>', ""))
            else:
                items.append((esc(part.strip()), ""))
        return _stack_html(items), ""

    # Healed: total on line 1, each healer on own sub-line with class icon
    if header_low == "healed":
        if plain == "0":
            return '<span class="flag-bad">0</span>', ""
        hm = HEALED_DETAIL_RE.match(plain)
        if hm:
            total, healers_raw = hm.group(1), hm.group(2)
            items = [(f"<strong>{esc(total)}</strong>", "")]
            for ent in split_top_level(healers_raw, ", "):
                ent_s = ent.strip()
                matched_p = None
                for pname in sorted(matcher.player_classes.keys(), key=len, reverse=True):
                    if ent_s.startswith(pname + " ") or ent_s == pname:
                        matched_p = pname
                        break
                if matched_p:
                    cls = matcher.player_classes[matched_p]
                    role = matcher.player_roles.get(matched_p)
                    ic = role_icon_html(role, 13) if role else icons.class_icon_html(cls, 13)
                    rest = ent_s[len(matched_p) :]
                    items.append(
                        (
                            f'<span class="icon-inline nowrap">{ic}'
                            f'<span class="player-name cls-{cls}" data-player="{esc(matched_p)}">'
                            f"{esc(matched_p)}</span>{esc(rest)}</span>",
                            "cell-sub",
                        )
                    )
                else:
                    items.append((esc(ent_s), "cell-sub"))
            return _stack_html(items), ""

    # Context: split on " · "
    if header_low == "context":
        items = []
        for part in split_top_level(plain, " · "):
            rendered = _highlight_flag_tokens(render_inline(part.strip(), matcher, highlight_players=True))
            items.append((rendered, "cell-sub"))
        return _stack_html(items), ""

    # Root Cause / Tags / Flags / Notes
    if header_low in ("root cause", "tags", "flags", "notes"):
        if plain == "OK":
            return render_badge("OK", "pill-ok"), ""
        raw_parts: list[str] = []
        for sp in split_top_level(plain, "; "):
            raw_parts.extend(split_top_level(sp, ", "))
        items = []
        for part in raw_parts:
            sub_split = re.split(r"\s+[—–]\s+", part.strip(), maxsplit=1)
            head_html = _highlight_flag_tokens(render_inline(sub_split[0], matcher, highlight_players=True))
            items.append((head_html, ""))
            if len(sub_split) == 2 and sub_split[1].strip():
                items.append((esc(_capitalize_clause(sub_split[1])), "cell-sub"))
        return _stack_html(items), ""

    # Top 3 DPS (Parse%) and Healers (HPS)
    if header_low == "top 3 dps (parse%)":
        return _render_player_list_stack(plain, matcher, icons, size=14, color_parse=True, role_override="dps"), ""
    if header_low == "healers (hps)":
        return _render_player_list_stack(plain, matcher, icons, size=14, color_parse=False, role_override="healer"), ""

    # Raid buffs / cooldown player lists
    if header_low in ("missing (0 logged)", "low combat uptime (<65%)", "used by", "unused by (eligible)"):
        return _render_player_list_stack(plain, matcher, icons, size=14), ""

    # Weak/Green Slots
    if header_low == "weak/green slots":
        trailing_more = ""
        work = plain
        tm = TRAILING_MORE_RE.search(work)
        if tm:
            trailing_more = f"+{tm.group(1)} more"
            work = work[: tm.start()].strip()
        items = [(esc(part.strip()), "") for part in split_top_level(work, ", ") if part.strip()]
        if trailing_more:
            items.append((esc(trailing_more), "cell-sub"))
        return _stack_html(items), ""

    # Std Ench: X/Y on line 1, missing slots on sub-line
    if header_low == "std ench":
        em = STD_ENCH_RE.match(plain)
        if em:
            frac, slots = em.group(1), em.group(2)
            num, den = frac.split("/")
            frac_cls = "cell-warn" if int(num) < int(den) else ""
            return _stack_html([(f'<span class="{frac_cls}">{esc(frac)}</span>', ""), (esc(slots), "cell-sub")]), ""

    # Verified Gap: split on "; ", add ability icon if matching
    if header_low == "verified gap":
        items = []
        for part in split_top_level(plain, "; "):
            ps = part.strip()
            gm = GAP_ABILITY_RE.match(ps)
            if gm:
                ab_name = gm.group(1).strip()
                ic = icons.ability_icon_html(ab_name, 14)
                if ic:
                    items.append((f"{ic}<span>{esc(ps)}</span>", ""))
                    continue
            items.append((render_inline(ps, matcher, highlight_players=True), ""))
        return _stack_html(items), ""

    # Highlight flagged readiness values / numeric alerts
    rendered = render_inline(stripped, matcher, highlight_players=True)
    extra_cls = ""
    if header_low in ("flask/elix", "food", "oil/stone", "pots/hs", "ench"):
        if plain.endswith("!") or plain == "0%" or plain == "0":
            extra_cls = "cell-warn"
        elif re.match(r"^\d+/\d+$", plain):
            num, den = plain.split("/")
            if int(num) < int(den):
                extra_cls = "cell-warn"
    elif header_low == "ratio" and (plain == "NEW!" or (plain.endswith("x") and _safe_float(plain[:-1]) >= 2.0)):
        extra_cls = "cell-bad"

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
    icons: IconCatalog | None = None,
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
    used_row_ids: set[str] = set()
    for row in rows:
        row_players: set[str] = set()
        tds: list[str] = []
        for idx, cell in enumerate(row):
            col_name = h_low[idx] if idx < len(h_low) else ""
            al = aligns[idx] if idx < len(aligns) else "left"
            row_players.update(matcher.find_players(strip_md_bold(cell)))
            cell_html, extra_cls = format_cell(
                cell, col_name, table_kind, matcher, boss_jump_targets, has_farm_summary, icons=icons
            )
            cls_attr = f"align-{al} {extra_cls}".strip()
            tds.append(f'<td class="{cls_attr}">{cell_html}</td>')
        all_players.update(row_players)
        row_id_attr = ""
        if table_kind == "farm" and h_low and h_low[0] == "boss" and row:
            farm_slug = slugify(strip_md_bold(row[0]))
            row_id = f"farm-boss-{farm_slug}"
            if farm_slug and row_id not in used_row_ids:
                used_row_ids.add(row_id)
                row_id_attr = f' id="{esc(row_id)}"'
        dp_attr = f' data-players="|{"|".join(sorted(row_players))}|"' if row_players else ""
        tr_html.append(f"<tr{row_id_attr}{dp_attr}>{''.join(tds)}</tr>")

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
    icons: IconCatalog | None = None,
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

        if line.startswith("#### "):
            heading_txt = line[5:].strip()
            found_players.update(matcher.find_players(heading_txt))
            out.append(f'<h4 class="sub-banner">{render_inline(heading_txt, matcher, highlight_players=True)}</h4>')
            i += 1
            continue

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
                headers, aligns, rows, table_kind, matcher, boss_jump_targets, has_farm_summary, icons=icons
            )
            found_players.update(t_players)
            out.append(tbl_html)
            continue

        if line.startswith("> "):
            bq_lines: list[str] = []
            while i < n and lines[i].startswith("> "):
                bq_lines.append(lines[i][2:].strip())
                i += 1
            bq_text = " ".join(bq_lines)
            found_players.update(matcher.find_players(bq_text))
            out.append(f'<blockquote class="callout">{render_inline(bq_text, matcher, highlight_players=True)}</blockquote>')
            continue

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
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Noto+Sans+Mono:wght@400;500;600;700&display=swap">
  <link rel="stylesheet" href="{esc(css_href)}">
</head>
<body{cls_attr}>
{body_html}
<footer class="site-footer">
  <div class="container footer-inner">
    <span>Rank One</span>
  </div>
</footer>
<script src="{esc(js_href)}" defer></script>
</body>
</html>
"""


def _boss_target_map(doc: ReportDoc) -> dict[str, str]:
    """Map boss slug -> target element ID within the report page."""
    targets: dict[str, str] = {sec.slug: sec.slug for sec in doc.sections if sec.kind == "boss"}
    for sec in doc.sections:
        if sec.slug == "farm-bosses-summary":
            for headers, _aligns, rows in iter_tables(sec.intro_lines):
                if headers and headers[0].strip().lower() == "boss":
                    for row in rows:
                        if row:
                            fslug = slugify(strip_md_bold(row[0]))
                            if fslug:
                                targets.setdefault(fslug, f"farm-boss-{fslug}")
    return targets


def render_report_page(
    doc: ReportDoc,
    css_ver: str,
    js_ver: str,
    icons: IconCatalog | None = None,
) -> str:
    if icons is None:
        icons = IconCatalog()
    boss_jump_targets = _boss_target_map(doc)
    has_farm_summary = any(sec.slug == "farm-bosses-summary" for sec in doc.sections)

    section_html_parts: list[str] = []
    for sec in doc.sections:
        sec_lines = list(sec.intro_lines)
        for sub in sec.h3_sections:
            sec_lines.extend(sub.lines)
        sec_roles = dict(doc.player_roles)
        sec_roles.update(infer_player_roles(sec_lines))
        matcher = PlayerMatcher(doc.player_classes, sec_roles)

        sec_players: set[str] = set()
        intro_html, intro_players = render_markdown_blocks(
            sec.intro_lines, matcher, sec.kind, boss_jump_targets, has_farm_summary, icons=icons
        )
        sec_players.update(intro_players)

        h3_html_parts: list[str] = []
        for sub in sec.h3_sections:
            sub_body_html, sub_players = render_markdown_blocks(
                sub.lines, matcher, "subsection", boss_jump_targets, has_farm_summary, icons=icons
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

        badges_html = "".join(render_badge(lbl, cls) for lbl, cls in section_badges(sec))
        open_attr = " open" if sec.open_default else ""
        default_flag = "true" if sec.open_default else "false"
        sec_dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
        boss_icon = icons.boss_icon_html(sec.display_title, 22) if sec.kind == "boss" else ""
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
            f"{boss_icon}"
            f'<span class="section-title">{esc(sec.display_title)}</span>'
            f"{boss_sub}"
            f"</span>"
            f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
            f'<span class="badge-group">{badges_html}</span>'
            f"</summary>"
            f'<div class="section-body">'
            f"{intro_html}"
            f'{"".join(h3_html_parts)}'
            f"</div>"
            f"</details>"
        )

    roster_opts = ['<option value="">Highlight player…</option>']
    for name in sorted(doc.player_classes.keys(), key=lambda s: s.lower()):
        cls = doc.player_classes[name]
        roster_opts.append(f'<option value="{esc(name)}" data-cls="{cls}">{esc(name)}</option>')

    stats_pills: list[str] = []
    if doc.date and not doc.is_raid_report:
        stats_pills.append(f'<span class="meta-chip">{esc(doc.date)}</span>')
    if doc.zone:
        z_ic = icons.zone_icon_html(doc.zone, 15) if doc.is_raid_report else ""
        stats_pills.append(
            f'<span class="meta-chip zone-chip zone-{esc(doc.zone_slug)}">{z_ic}{esc(doc.zone)}</span>'
        )
    if doc.kills or doc.wipes:
        stats_pills.append(
            f'<span class="meta-chip">'
            f'<strong class="text-kill">{doc.kills}K</strong> / '
            f'<strong class="text-wipe">{doc.wipes}W</strong></span>'
        )
    if doc.encounters:
        b_word = "boss" if doc.encounters == 1 else "bosses"
        stats_pills.append(f'<span class="meta-chip">{doc.encounters} {b_word}</span>')
    if doc.timeline:
        stats_pills.append(
            f'<span class="meta-chip">'
            f'<time data-epoch-ms="{doc.timeline.start_ms}">{esc(doc.timeline.start_hhmm)}</time>'
            f" – "
            f'<time data-epoch-ms="{doc.timeline.end_ms}">{esc(doc.timeline.end_hhmm)}</time>'
            f"</span>"
        )
    if doc.uploader:
        stats_pills.append(f'<span class="meta-chip">Uploader: {esc(doc.uploader)}</span>')
    if doc.wcl_code:
        stats_pills.append(f'<span class="meta-chip muted">WCL: {esc(doc.wcl_code)}</span>')

    wcl_title = f' title="WCL Report {esc(doc.wcl_code)}"' if doc.wcl_code else ""
    wcl_btn = (
        f'<a class="btn btn-gold" href="{esc(doc.source_url)}" target="_blank" rel="noopener"{wcl_title}>View on WCL ↗</a>'
        if doc.source_url
        else ""
    )
    raw_md_url = f"https://github.com/barf-bot/rank-one-logs/blob/main/reports/{doc.stem}.md"

    if doc.is_raid_report:
        hero_title = f"{doc.zone} — {doc.date}" if doc.date else doc.zone
        hero_zone_icon = icons.zone_icon_html(doc.zone, 28)
    else:
        hero_title = doc.title.replace("`", "")
        hero_zone_icon = ""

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
      <div class="breadcrumb-left">
        <a class="brand-link" href="../index.html" aria-label="Rank One — Raid Reports home">
          <span class="brand-crest" aria-hidden="true">⚔</span>
          <span class="brand-kicker">Rank One</span>
        </a>
        <span class="breadcrumb-sep" aria-hidden="true">/</span>
        <a href="../index.html">All Reports</a>
      </div>
      <a class="raw-link" href="{esc(raw_md_url)}" target="_blank" rel="noopener">Raw Markdown ↗</a>
    </nav>
    <div class="hero-row">
      <div>
        <h1 class="hero-title hero-title-flex">{hero_zone_icon}<span>{esc(hero_title)}</span></h1>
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
        page_title=f"{hero_title} — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class=f"page-report zone-{doc.zone_slug}",
    )


def _group_timeline_pulls(pulls: list[dict[str, object]]) -> list[dict[str, object]]:
    """Group consecutive pulls of the same boss into contiguous timeline spans."""
    groups: list[dict[str, object]] = []
    for p in pulls:
        name = str(p["name"])
        if groups and groups[-1]["name"] == name:
            groups[-1]["pulls"].append(p)
        else:
            groups.append({"name": name, "pulls": [p]})

    for g in groups:
        g_pulls: list[dict[str, object]] = g["pulls"]
        dur_ms = sum(int(p["dur_ms"]) for p in g_pulls)
        kills = sum(1 for p in g_pulls if bool(p["kill"]))
        wipes = len(g_pulls) - kills
        is_kill = kills > 0
        pcts = [float(p["pct"]) for p in g_pulls if p.get("pct") is not None and not bool(p["kill"])]
        best_pct = min(pcts) if pcts else None
        name = str(g["name"])
        if is_kill:
            tooltip = f"{name} · KILL" if wipes == 0 else f"{name} · KILL ({kills}K/{wipes}W)"
        elif best_pct is not None:
            pct_str = f"{best_pct:.2f}".rstrip("0").rstrip(".")
            tooltip = f"{name} · {pct_str}% left ({wipes}W)"
        else:
            tooltip = f"{name} · {wipes}W"
        g["dur_ms"] = max(1, dur_ms)
        g["is_kill"] = is_kill
        g["tooltip"] = tooltip

    return groups


def _render_boss_marker_link(
    boss_name: str,
    state_cls: str,
    tip_cls: str,
    tooltip: str,
    report_href: str,
    boss_targets: dict[str, str],
    has_farm_summary: bool,
    icons: IconCatalog,
) -> str:
    bslug = slugify(boss_name)
    target = boss_targets.get(bslug) or ("farm-bosses-summary" if has_farm_summary else None)
    href = f"{report_href}#{target}" if target else report_href
    boss_ic = icons.boss_icon_html(boss_name, 24)
    if not boss_ic:
        boss_ic = f'<span class="tl-boss-fallback">{esc(boss_name[:1].upper())}</span>'
    return (
        f'<a class="tl-boss-marker {state_cls}{tip_cls}" href="{esc(href)}" '
        f'data-tooltip="{esc(tooltip)}" aria-label="{esc(tooltip)}">'
        f"{boss_ic}"
        f"</a>"
    )


def _render_timeline_parts(
    doc: ReportDoc,
    icons: IconCatalog,
    report_href: str,
) -> tuple[str, str]:
    tl = doc.timeline
    boss_targets = _boss_target_map(doc)
    has_farm_summary = any(sec.slug == "farm-bosses-summary" for sec in doc.sections)

    if tl and tl.pulls:
        groups = _group_timeline_pulls(tl.pulls)
        total_dur = sum(int(g["dur_ms"]) for g in groups) or 1
        bar_groups: list[str] = []
        boss_slots: list[str] = []
        offset_ms = 0

        for g in groups:
            g_dur = int(g["dur_ms"])
            g_name = str(g["name"])
            is_kill = bool(g["is_kill"])
            tooltip = str(g["tooltip"])
            state_cls = "is-kill" if is_kill else "is-wipe"

            segs: list[str] = []
            for p in g["pulls"]:
                p_id = int(p["id"])
                p_name = str(p["name"])
                p_kill = bool(p["kill"])
                dur_ms = int(p["dur_ms"])
                pct = p.get("pct")
                if p_kill:
                    res_txt = "KILL"
                    seg_cls = "tl-kill"
                else:
                    res_txt = f"{pct}% left" if pct is not None else "wipe"
                    seg_cls = "tl-wipe"
                title = f"#{p_id} {p_name} · {res_txt} ({_format_dur_ms(dur_ms)})"
                segs.append(
                    f'<span class="tl-seg {seg_cls}" style="flex:{dur_ms} 1 0%" title="{esc(title)}"></span>'
                )
            bar_groups.append(
                f'<div class="tl-group" style="flex:{g_dur} 1 0%">{"".join(segs)}</div>'
            )

            center_pct = (offset_ms + g_dur / 2.0) / total_dur * 100.0
            offset_ms += g_dur
            tip_cls = " tip-left" if center_pct < 10.0 else (" tip-right" if center_pct > 90.0 else "")
            marker_html = _render_boss_marker_link(
                g_name, state_cls, tip_cls, tooltip, report_href, boss_targets, has_farm_summary, icons
            )
            boss_slots.append(
                f'<div class="tl-boss-slot {state_cls}" style="flex:{g_dur} 1 0%">{marker_html}</div>'
            )

        bar_html = (
            f'<div class="timeline-bar">'
            f'<div class="timeline-segments">{"".join(bar_groups)}</div>'
            f'<time class="tl-time tl-start" data-epoch-ms="{tl.start_ms}">{esc(tl.start_hhmm)}</time>'
            f'<time class="tl-time tl-end" data-epoch-ms="{tl.end_ms}">{esc(tl.end_hhmm)}</time>'
            f"</div>"
        )
        bosses_html = f'<div class="timeline-bosses">{"".join(boss_slots)}</div>'
        return bar_html, bosses_html

    kill_pct = (doc.kills / doc.pulls * 100.0) if doc.pulls else 0.0
    wipe_pct = 100.0 - kill_pct if doc.pulls else 0.0
    fallback_slots: list[str] = []
    n_chips = len(doc.boss_chips)
    for idx, c in enumerate(doc.boss_chips):
        state_cls = "is-kill" if c["kind"] == "kill" else "is-wipe"
        tooltip = f'{c["name"]} · {c["result"]}'
        center_pct = ((idx + 0.5) / n_chips * 100.0) if n_chips else 50.0
        tip_cls = " tip-left" if center_pct < 10.0 else (" tip-right" if center_pct > 90.0 else "")
        marker_html = _render_boss_marker_link(
            c["name"], state_cls, tip_cls, tooltip, report_href, boss_targets, has_farm_summary, icons
        )
        fallback_slots.append(
            f'<div class="tl-boss-slot {state_cls}" style="flex:1 1 0%">{marker_html}</div>'
        )
    bar_html = (
        f'<div class="timeline-bar" title="{doc.kills} kills / {doc.wipes} wipes">'
        f'<div class="timeline-segments">'
        f'<span class="tl-seg tl-kill" style="flex:{kill_pct:.1f} 1 0%"></span>'
        f'<span class="tl-seg tl-wipe" style="flex:{wipe_pct:.1f} 1 0%"></span>'
        f"</div></div>"
    )
    bosses_html = f'<div class="timeline-bosses">{"".join(fallback_slots)}</div>' if fallback_slots else ""
    return bar_html, bosses_html


def render_index_page(
    docs: list[ReportDoc],
    css_ver: str,
    js_ver: str,
    icons: IconCatalog | None = None,
) -> str:
    if icons is None:
        icons = IconCatalog()
    raids = [d for d in docs if d.is_raid_report]
    audits = [d for d in docs if not d.is_raid_report]

    zones_seen: dict[str, str] = {}
    for d in raids:
        zones_seen[d.zone_slug] = d.zone
    filter_buttons = ['<button type="button" class="filter-pill is-active" data-zone-filter="all">All</button>']
    for zslug, zname in sorted(zones_seen.items(), key=lambda kv: kv[1]):
        z_ic = icons.zone_icon_html(zname, 16)
        filter_buttons.append(
            f'<button type="button" class="filter-pill zone-{esc(zslug)}" data-zone-filter="{esc(zslug)}">'
            f'{z_ic}<span>{esc(zname)}</span></button>'
        )
    if audits:
        filter_buttons.append('<button type="button" class="filter-pill zone-audit" data-zone-filter="audit">Audits</button>')

    raid_cards: list[str] = []
    for d in raids:
        k_word = "kill" if d.kills == 1 else "kills"
        w_word = "wipe" if d.wipes == 1 else "wipes"
        b_word = "boss" if d.encounters == 1 else "bosses"
        z_ic = icons.zone_icon_html(d.zone, 26)
        report_href = f"./reports/{d.stem}.html"
        bar_html, bosses_html = _render_timeline_parts(d, icons, report_href)
        raid_cards.append(
            f'<article class="raid-card zone-{esc(d.zone_slug)}" data-zone="{esc(d.zone_slug)}">'
            f'<a class="raid-card-link" href="{esc(report_href)}">'
            f'<div class="card-top">'
            f'<div class="card-identity">'
            f"{z_ic}"
            f'<span class="card-zone">{esc(d.zone)}</span>'
            f'<span class="card-date">{esc(d.date)}</span>'
            f"</div>"
            f'<div class="card-stats">'
            f'<span class="text-kill"><strong>{d.kills}</strong> {k_word}</span>'
            f'<span class="text-wipe"><strong>{d.wipes}</strong> {w_word}</span>'
            f"<span><strong>{d.encounters}</strong> {b_word}</span>"
            f"</div>"
            f"</div>"
            f"{bar_html}"
            f"</a>"
            f"{bosses_html}"
            f"</article>"
        )

    audit_items: list[str] = []
    for d in audits:
        audit_items.append(
            f'<a class="audit-row zone-audit" href="./reports/{esc(d.stem)}.html" data-zone="audit">'
            f'<span class="pill pill-med">Audit</span>'
            f'<span class="audit-title">{esc(d.title.replace("`", ""))}</span>'
            f'<span class="audit-date">{esc(d.date)}</span>'
            f"</a>"
        )

    audits_block = ""
    if audit_items:
        audits_block = f"""
<section class="index-section" data-zone-group="audit">
  <h2 class="index-heading">Audits</h2>
  <div class="audit-list">{"".join(audit_items)}</div>
</section>
"""

    total_kills = sum(d.kills for d in raids)
    raid_word = "raid" if len(raids) == 1 else "raids"
    kill_word = "kill" if total_kills == 1 else "kills"
    audit_word = "audit" if len(audits) == 1 else "audits"

    body_html = f"""
<header class="index-hero">
  <div class="container">
    <div class="brand-line">
      <a class="brand-link" href="./index.html" aria-label="Rank One — Raid Reports home">
        <span class="brand-crest" aria-hidden="true">⚔</span>
        <span class="brand-kicker">Rank One</span>
      </a>
    </div>
    <h1 class="index-title">Raid Reports</h1>
    <div class="index-metrics">
      <span class="meta-chip"><strong>{len(raids)}</strong> {raid_word}</span>
      <span class="meta-chip"><strong class="text-kill">{total_kills}</strong> {kill_word}</span>
      <span class="meta-chip"><strong>{len(audits)}</strong> {audit_word}</span>
    </div>
  </div>
</header>

<main class="container index-main">
  <div class="filter-bar" role="group" aria-label="Filter reports by zone">
    {"".join(filter_buttons)}
  </div>

  <section class="index-section">
    <div class="raid-list">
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


def build_site(
    reports_dir: Path,
    out_dir: Path,
    assets_dir: Path,
    data_dir: Path | None = None,
) -> list[Path]:
    if data_dir is None:
        candidate = reports_dir.parent / "data"
        data_dir = candidate if candidate.exists() else None

    icons = load_icon_catalog(data_dir)
    md_files = sorted(reports_dir.glob("*.md"))
    docs = [parse_report(p, data_dir=data_dir) for p in md_files]
    docs.sort(key=lambda d: (d.date, 1 if d.is_raid_report else 0, d.stem), reverse=True)

    out_reports = out_dir / "reports"
    out_assets = out_dir / "assets"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_reports.mkdir(parents=True, exist_ok=True)
    out_assets.mkdir(parents=True, exist_ok=True)

    for old in out_reports.glob("*.html"):
        old.unlink()

    css_src = assets_dir / "style.css"
    js_src = assets_dir / "app.js"
    shutil.copy2(css_src, out_assets / "style.css")
    shutil.copy2(js_src, out_assets / "app.js")
    for fname in ROLE_ICON_FILES.values():
        icon_src = assets_dir / fname
        if icon_src.exists():
            shutil.copy2(icon_src, out_assets / fname)
    css_ver = file_hash8(css_src)
    js_ver = file_hash8(js_src)

    (out_dir / ".nojekyll").write_text("", encoding="utf-8")

    written: list[Path] = []
    index_path = out_dir / "index.html"
    index_path.write_text(render_index_page(docs, css_ver, js_ver, icons=icons), encoding="utf-8")
    written.append(index_path)

    for doc in docs:
        rpath = out_reports / f"{doc.stem}.html"
        rpath.write_text(render_report_page(doc, css_ver, js_ver, icons=icons), encoding="utf-8")
        written.append(rpath)

    return written


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description="Build static GitHub Pages site from reports/*.md")
    ap.add_argument("--reports-dir", type=Path, default=repo_root / "reports", help="Directory with Markdown reports")
    ap.add_argument("--data-dir", type=Path, default=repo_root / "data", help="Directory with archived WCL JSON data")
    ap.add_argument("--out", type=Path, default=repo_root / "_site", help="Output directory for generated HTML")
    ap.add_argument("--assets-dir", type=Path, default=repo_root / "site", help="Directory containing style.css and app.js")
    args = ap.parse_args(argv)

    written = build_site(args.reports_dir, args.out, args.assets_dir, data_dir=args.data_dir)
    print(f"Built {len(written)} HTML file(s) into {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
