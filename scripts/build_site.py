#!/usr/bin/env python3
"""Database-first static GitHub Pages site generator for Rank One raid reports.

Pure Python 3.10+ stdlib. Reads exclusively from `data/raids.sqlite` (Schema v2)
— zero Markdown parsing, zero regex scraping, zero raw JSON globbing — and emits:
  - index.html (chronological raid timelines, zone filters, structured audits)
  - reports/<raid-slug>.html (collapsible raid reports, coaching annotations, WoW icons)
  - reports/<audit-slug>.html (structured KPI cards, findings, next-raid priorities)

Usage:
  python3 scripts/build_site.py [--db data/raids.sqlite] [--out _site]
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
import sqlite3
import sys
from typing import Any
import unicodedata
from zoneinfo import ZoneInfo

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

WCL_ICON_BASE = "https://assets.rpglogs.com/img/warcraft"
WOWHEAD_FOREVER_ITEM_URL = "https://www.wowhead.com/forever/item={item_id}"
WOWHEAD_FOREVER_SPELL_URL = "https://www.wowhead.com/forever/spell={spell_id}"
CONSUME_NAME_ALIASES: dict[str, str] = {
    "elixir of firepower": "elixir of fire power",
    "fire power": "elixir of fire power",
    "frost power": "elixir of frost power",
    "shadow power": "elixir of shadow power",
    "supreme power": "flask of supreme power",
    "distilled wisdom": "flask of distilled wisdom",
    "greater agility": "elixir of greater agility",
    "greater strength": "elixir of greater strength",
}
BERLIN_TZ = ZoneInfo("Europe/Berlin")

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

ROLE_TITLES = {"tank": "Tank", "healer": "Healer", "dps": "DPS"}
ROLE_ICON_FILES = {
    "tank": "role-tank.png",
    "healer": "role-healer.png",
    "dps": "role-dps.png",
}
COMBAT_CONSUME_LABELS = {
    "mana_potion": "Mana Potion",
    "healing_potion": "Healing Potion",
    "healthstone": "Healthstone",
    "rune": "Dark / Demonic Rune",
    "dps_potion": "DPS / Frenzy Potion",
    "slaying_potion": "Slaying Potion",
    "protection_potion": "Protection Potion",
    "explosive": "Sapper / Explosive",
}

BRAND_LOGO_FILE = "rank-one-logo.png"
BRAND_ASSET_FILES = (
    BRAND_LOGO_FILE,
    "favicon-32.png",
    "favicon-64.png",
    "apple-touch-icon.png",
)

AUDIT_KIND_LABELS = {
    "player_audit": "Player Audit",
    "boss_audit": "Boss Audit",
    "raid_review": "Raid Review",
    "healer_audit": "Healer Audit",
    "tank_audit": "Tank Audit",
    "gear_audit": "Gear Audit",
}

ANNOTATION_TAG_LABELS = {
    "summary": "Summary",
    "tactics": "Tactics",
    "coaching": "Coaching",
    "callout": "Callout",
    "note": "Note",
}

RANK_SUFFIX_RE = re.compile(r"\s*\(rank\s+\d+\)\s*$", re.IGNORECASE)
SPEC_CODE_RE = re.compile(r"^[A-Z][a-z]+-[A-Z][A-Za-z]+$")


def esc(text: Any) -> str:
    return html.escape("" if text is None else str(text), quote=True)


def wowhead_item_url(item_id: int | None) -> str | None:
    if item_id is None:
        return None
    try:
        iid = int(item_id)
    except (TypeError, ValueError):
        return None
    if iid <= 0:
        return None
    return WOWHEAD_FOREVER_ITEM_URL.format(item_id=iid)


def render_wowhead_item_link(
    inner_html: str,
    item_id: int | None,
    *,
    cls: str = "item-link",
    aria_label: str = "",
    fallback_tag: str = "span",
    fallback_title: str = "",
) -> str:
    c_attr = f' class="{esc(cls)}"' if cls else ""
    url = wowhead_item_url(item_id)
    if url:
        a_attr = f' aria-label="{esc(aria_label)}"' if aria_label else ""
        return (
            f'<a{c_attr} href="{esc(url)}" target="_blank" '
            f'rel="noopener noreferrer"{a_attr}>{inner_html}</a>'
        )
    if fallback_tag:
        t_attr = f' title="{esc(fallback_title)}"' if fallback_title else ""
        return f"<{fallback_tag}{c_attr}{t_attr}>{inner_html}</{fallback_tag}>"
    return inner_html


def wowhead_spell_url(spell_id: int | None) -> str | None:
    if spell_id is None:
        return None
    try:
        sid = int(spell_id)
    except (TypeError, ValueError):
        return None
    if sid <= 0:
        return None
    return WOWHEAD_FOREVER_SPELL_URL.format(spell_id=sid)


def render_wowhead_spell_link(
    inner_html: str,
    spell_id: int | None,
    *,
    cls: str = "spell-link",
    aria_label: str = "",
    fallback_tag: str = "span",
    fallback_title: str = "",
) -> str:
    c_attr = f' class="{esc(cls)}"' if cls else ""
    url = wowhead_spell_url(spell_id)
    if url:
        a_attr = f' aria-label="{esc(aria_label)}"' if aria_label else ""
        return (
            f'<a{c_attr} href="{esc(url)}" target="_blank" '
            f'rel="noopener noreferrer"{a_attr}>{inner_html}</a>'
        )
    if fallback_tag:
        t_attr = f' title="{esc(fallback_title)}"' if fallback_title else ""
        return f"<{fallback_tag}{c_attr}{t_attr}>{inner_html}</{fallback_tag}>"
    return inner_html


def slugify(text: str) -> str:
    s = (text or "").strip().lower().replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "section"


def ascii_slugify(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return slugify(norm)


def build_player_slugs(conn: sqlite3.Connection) -> dict[str, str]:
    """Deterministic ASCII slug map for every player in report_players / player_readiness / audits."""
    rows = conn.execute(
        """SELECT DISTINCT player_name FROM (
             SELECT player_name FROM report_players
             UNION SELECT player_name FROM player_readiness
             UNION SELECT player_name FROM audits WHERE player_name IS NOT NULL AND player_name != ''
           ) WHERE player_name IS NOT NULL AND TRIM(player_name) != ''
           ORDER BY LOWER(player_name), player_name"""
    ).fetchall()
    slugs: dict[str, str] = {}
    used: set[str] = set()
    for r in rows:
        name = str(r[0])
        base = ascii_slugify(name)
        cand = base
        n = 2
        while cand in used:
            cand = f"{base}-{n}"
            n += 1
        used.add(cand)
        slugs[name] = cand
    return slugs


def build_boss_slugs(conn: sqlite3.Connection) -> dict[int, str]:
    """Deterministic <encounter_id>-<slug> map for all encounters and encounter_rules."""
    names: dict[int, str] = {}
    for r in conn.execute("SELECT encounter_id, name FROM encounter_rules").fetchall():
        if r["encounter_id"] is not None:
            names[int(r["encounter_id"])] = r["name"] or f"encounter-{r['encounter_id']}"
    for r in conn.execute(
        "SELECT encounter_id, encounter_name FROM encounters ORDER BY raid_date ASC"
    ).fetchall():
        if r["encounter_id"] is not None and r["encounter_name"]:
            names[int(r["encounter_id"])] = r["encounter_name"]
    return {eid: f"{eid}-{ascii_slugify(nm)}" for eid, nm in sorted(names.items())}


def build_global_roster(
    conn: sqlite3.Connection,
    player_slugs: dict[str, str],
    player_href_prefix: str = "../players",
) -> RosterLookup:
    """Latest known class/spec/role for every player across all archived raids."""
    by_name: dict[str, dict[str, str]] = {}
    for r in conn.execute(
        """SELECT rp.player_name, rp.class, rp.spec, rp.role
           FROM report_players rp
           JOIN reports rep ON rep.code = rp.report_code
           ORDER BY rep.raid_date DESC, COALESCE(rep.start_ms, 0) DESC"""
    ).fetchall():
        pn = r["player_name"]
        if pn not in by_name:
            by_name[pn] = {
                "class": (r["class"] or "").lower(),
                "spec": r["spec"] or "",
                "role": (r["role"] or "").lower(),
            }
    return RosterLookup(
        by_name=by_name,
        player_slugs=player_slugs,
        player_href_prefix=player_href_prefix,
    )


def _site_asset_ver(fname: str) -> str:
    p = REPO_ROOT / "site" / fname
    return file_hash8(p) if p.is_file() else ""


BOSS_ICON_ID_ALIASES: dict[int, int] = {
    251084: 1084,  # Onyxia (WoW: Forever encounter ID -> WCL icon ID)
}

ZONE_ID_FALLBACKS: dict[str, int] = {
    "onyxia's lair": 1001,
}


_NON_LINKABLE_SPELL_NAMES = frozenset({"melee", "attack", "falling", "environment", "unknown"})


def render_ability_link(
    name: str,
    icons: "IconCatalog",
    *,
    encounter_id: int | None = None,
    spell_id: int | None = None,
    icon_size: int = 16,
    label_html: str | None = None,
    cls: str = "spell-link icon-inline",
    eager: bool = False,
    fallback_tag: str = "span",
    fallback_title: str = "",
) -> str:
    """Render an ability icon + label wrapped in a Wowhead Forever spell link when resolved."""
    sid = icons.lookup_spell_id(name, encounter_id=encounter_id, spell_id=spell_id)
    ic = icons.ability_icon_html(name, icon_size, eager=eager, title=None) if icon_size > 0 else ""
    inner = f"{ic}{label_html if label_html is not None else esc(name)}"
    return render_wowhead_spell_link(
        inner,
        sid,
        cls=cls,
        aria_label=name,
        fallback_tag=fallback_tag,
        fallback_title=fallback_title,
    )


def inject_ability_icons_html(
    text: str,
    icons: "IconCatalog",
    size: int = 14,
    *,
    encounter_id: int | None = None,
) -> str:
    """Escape plain prose and attach inline WoW icons (+ Wowhead spell links) to known ability names (>=6 chars)."""
    raw = str(text or "")
    if not raw or not icons.ability_icons:
        return esc(raw)
    # Cache compiled matcher on the IconCatalog instance
    matcher = getattr(icons, "_prose_ability_re", None)
    if matcher is None:
        names = [
            k for k in icons.ability_icons.keys()
            if len(k) >= 6 and re.match(r"^[a-z0-9][a-z0-9 '\-:]+\Z", k)
        ]
        # Skip overly generic words
        skip = {
            "attack", "charge", "cleave", "enrage", "strike", "shield", "damage",
            "healing", "shadow", "frost", "arcane", "nature", "execute",
            "dispel", "cleanse", "abolish",
        }
        names = sorted((n for n in names if n not in skip), key=len, reverse=True)
        if names:
            pat = r"(?<![A-Za-z0-9])(" + "|".join(re.escape(n) for n in names) + r")(?![A-Za-z0-9])"
            matcher = re.compile(pat, re.IGNORECASE)
        else:
            matcher = False
        setattr(icons, "_prose_ability_re", matcher)
    if not matcher:
        return esc(raw)
    boss_re = getattr(icons, "_prose_boss_re", None)
    if boss_re is None:
        bnames = sorted(
            (k for k in icons.boss_ids.keys() if " " in k and len(k) >= 6),
            key=len,
            reverse=True,
        )
        if bnames:
            boss_re = re.compile(
                r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(n) for n in bnames) + r")(?![A-Za-z0-9])",
                re.IGNORECASE,
            )
        else:
            boss_re = False
        setattr(icons, "_prose_boss_re", boss_re)
    protected_spans = [bm.span() for bm in boss_re.finditer(raw)] if boss_re else []
    seen: set[str] = set()
    out: list[str] = []
    pos = 0
    for m in matcher.finditer(raw):
        matched = m.group(1)
        if not matched or not matched[0].isupper():
            continue
        ms, me = m.span(1)
        if any(ms < pe and me > ps for ps, pe in protected_spans):
            continue
        key = matched.lower()
        if key in seen:
            continue
        if " " not in key and raw[:ms].lower().endswith("of "):
            continue
        ic = icons.ability_icon_html(key, size, title=None)
        if not ic:
            continue
        seen.add(key)
        out.append(esc(raw[pos:ms]))
        sid = icons.lookup_spell_id(key, encounter_id=encounter_id)
        out.append(
            render_wowhead_spell_link(
                f"{ic}{esc(matched)}",
                sid,
                cls="icon-inline prose-ability-ref spell-link",
                aria_label=matched,
                fallback_tag="span",
            )
        )
        pos = me
        if len(seen) >= 4:
            break
    out.append(esc(raw[pos:]))
    return "".join(out)


def render_site_nav(
    active: str,
    root_prefix: str,
    trail: list[tuple[str, str]] | None = None,
    title: str | None = None,
) -> str:
    """Consistent top navigation bar across Raids, Players, and Bosses pages."""
    rp = root_prefix.rstrip("/")
    idx_href = f"{rp}/index.html" if rp else "./index.html"
    players_href = f"{rp}/players/index.html" if rp else "./players/index.html"
    bosses_href = f"{rp}/bosses/index.html" if rp else "./bosses/index.html"

    trail_html = ""
    if trail:
        bits = []
        for lbl, href in trail:
            bits.append(f'<span class="breadcrumb-sep" aria-hidden="true">/</span><a href="{esc(href)}">{esc(lbl)}</a>')
        trail_html = "".join(bits)

    tabs = [
        ("raids", "Raids", idx_href),
        ("players", "Players", players_href),
        ("bosses", "Bosses", bosses_href),
    ]
    links_html = "".join(
        f'<a class="site-nav-link{" is-active" if key == active else ""}" href="{esc(href)}">{esc(lbl)}</a>'
        for key, lbl, href in tabs
    )
    logo_ver = _site_asset_ver(BRAND_LOGO_FILE)
    lqs = f"?v={logo_ver}" if logo_ver else ""
    logo_src = (f"{rp}/assets/{BRAND_LOGO_FILE}" if rp else f"./assets/{BRAND_LOGO_FILE}") + lqs
    if title is not None:
        return (
            '<nav class="site-nav site-nav-hero" aria-label="Primary navigation">'
            '<div class="hero-brand-title">'
            f'<a class="brand-link brand-link-hero" href="{esc(idx_href)}" aria-label="Rank One — Raid Reports home">'
            f'<img class="brand-crest brand-crest-hero" src="{esc(logo_src)}" width="54" height="44" alt="Rank One" decoding="async">'
            "</a>"
            f'<h1 class="index-title">{esc(title)}</h1>'
            "</div>"
            f'<div class="site-nav-links">{links_html}</div>'
            "</nav>"
        )
    return (
        '<nav class="site-nav" aria-label="Primary navigation">'
        '<div class="breadcrumb-left">'
        f'<a class="brand-link" href="{esc(idx_href)}" aria-label="Rank One — Raid Reports home">'
        f'<img class="brand-crest" src="{esc(logo_src)}" width="42" height="34" alt="Rank One" decoding="async">'
        "</a>"
        f"{trail_html}"
        "</div>"
        f'<div class="site-nav-links">{links_html}</div>'
        "</nav>"
    )


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def fmt_num(val: Any) -> str:
    if val is None:
        return "-"
    try:
        return f"{round(float(val)):,}"
    except (TypeError, ValueError):
        return str(val)


def _fmt_compact_num(val: float | int | None) -> str:
    if val is None:
        return "-"
    try:
        v = float(val)
    except (TypeError, ValueError):
        return str(val)
    av = abs(v)
    if av >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if av >= 100_000:
        return f"{round(v / 1_000)}k"
    if av >= 1_000:
        return f"{v / 1_000:.1f}k"
    return f"{round(v)}"


def fmt_dur_s(secs: Any) -> str:
    if secs is None:
        return "-"
    s_tot = max(0, round(float(secs)))
    m, s = divmod(s_tot, 60)
    return f"{m}m{s:02d}s" if m else f"{s}s"


def fmt_dur_ms(dur_ms: int) -> str:
    return fmt_dur_s(dur_ms / 1000.0)


def fmt_hhmm_berlin(epoch_ms: int) -> str:
    return datetime.fromtimestamp(epoch_ms / 1000.0, tz=BERLIN_TZ).strftime("%H:%M")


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


def role_icon_html(role: str | None, size: int = 15, asset_prefix: str = "../assets", eager: bool = False) -> str:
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
    load = "eager" if eager else "lazy"
    return (
        f'<span class="role-badge role-{key}{sm_cls}" title="{title}" aria-label="{title}">'
        f'<img class="role-icon role-{key}" src="{esc(src)}" width="{px}" height="{px}" '
        f'alt="" loading="{load}" decoding="async"></span>'
    )


def render_badge(label: str, css_class: str) -> str:
    return f'<span class="pill {css_class}">{esc(label)}</span>'


def _render_delta_chip(label: str, tone: str = "flat", title: str = "") -> str:
    t = tone if tone in ("good", "bad", "flat") else "flat"
    t_attr = f' title="{esc(title)}"' if title else ""
    return f'<span class="delta-chip delta-{t}"{t_attr}>{esc(label)}</span>'


def _find_previous_zone_report(
    conn: sqlite3.Connection,
    rep: sqlite3.Row,
) -> sqlite3.Row | None:
    """Return immediately preceding archived report in the same zone (if any)."""
    zone = rep["zone"] or ""
    if not zone:
        return None
    rdate = rep["raid_date"] or ""
    start_ms = int(rep["start_ms"] or 0)
    code = rep["code"]
    return conn.execute(
        """SELECT * FROM reports
           WHERE zone = ? AND code != ?
             AND (raid_date < ? OR (raid_date = ? AND COALESCE(start_ms, 0) < ?))
           ORDER BY raid_date DESC, COALESCE(start_ms, 0) DESC, code DESC
           LIMIT 1""",
        (zone, code, rdate, rdate, start_ms),
    ).fetchone()


def render_clump_map_svg(clump_row: sqlite3.Row) -> str:
    """Pure-stdlib inline SVG scatter plot for one clump/spread violation snapshot."""
    cols = clump_row.keys() if hasattr(clump_row, "keys") else ()
    raw_actors = clump_row["actors_json"] if "actors_json" in cols else None
    actors = _loads(raw_actors, [])
    if not actors:
        return ""
    hit_actors = [a for a in actors if a.get("is_hit") and not a.get("is_boss")]
    if not hit_actors:
        return ""

    target_yd = float(clump_row["target_spread_yd"] or 8.0)
    # Determine bounding box around hit actors + spread ring + nearby raiders/boss
    max_r = max(target_yd * 1.4, 12.0)
    xs = [float(a.get("x") or 0.0) for a in actors]
    ys = [float(a.get("y") or 0.0) for a in actors]
    # Keep view centered near centroid (0,0) and clamp extreme outliers
    span_x = max([abs(x) for x in xs if abs(x) <= 35.0] + [max_r])
    span_y = max([abs(y) for y in ys if abs(y) <= 35.0] + [max_r])
    half_span = max(span_x, span_y, max_r) + 2.5

    w, h = 340.0, 260.0
    pad = 18.0
    scale = min((w - 2 * pad) / (2 * half_span), (h - 2 * pad) / (2 * half_span))
    cx_px, cy_px = w / 2.0, h / 2.0

    def to_px(x_yd: float, y_yd: float) -> tuple[float, float]:
        return cx_px + x_yd * scale, cy_px - y_yd * scale

    parts: list[str] = [
        f'<svg class="clump-svg" viewBox="0 0 {int(w)} {int(h)}" role="img" '
        f'aria-label="Positioning clump snapshot for {esc(clump_row["ability_name"])}">'
    ]
    # Subtle crosshair grid
    parts.append(f'<line class="svg-grid" x1="{pad:.0f}" y1="{cy_px:.1f}" x2="{w - pad:.0f}" y2="{cy_px:.1f}" />')
    parts.append(f'<line class="svg-grid" x1="{cx_px:.1f}" y1="{pad:.0f}" x2="{cx_px:.1f}" y2="{h - pad:.0f}" />')

    # Dashed spread-violation ring around hit-players centroid (0, 0)
    ring_r = target_yd * scale
    parts.append(f'<circle class="svg-spread-ring" cx="{cx_px:.1f}" cy="{cy_px:.1f}" r="{ring_r:.1f}" />')

    # Connecting dashed lines between close hit pairs
    by_name = {str(a.get("name")): a for a in actors if not a.get("is_boss")}
    pairs_raw = str(clump_row["close_pairs"] or "")
    for m in re.finditer(r"([^,]+?)-([^,(]+?)\s*\(([\d.]+)yd\)", pairs_raw):
        a_nm, b_nm, d_s = m.group(1).strip(), m.group(2).strip(), m.group(3)
        aa, ab = by_name.get(a_nm), by_name.get(b_nm)
        if not aa or not ab:
            continue
        x1, y1 = to_px(float(aa.get("x") or 0), float(aa.get("y") or 0))
        x2, y2 = to_px(float(ab.get("x") or 0), float(ab.get("y") or 0))
        parts.append(f'<line class="svg-clump-line" x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" />')
        mx, my = (x1 + x2) / 2.0, (y1 + y2) / 2.0
        parts.append(f'<text class="svg-clump-dist-lbl" x="{mx:.1f}" y="{my - 3:.1f}" text-anchor="middle">{esc(d_s)}y</text>')

    # Unhit raiders first (muted background context)
    for a in actors:
        if a.get("is_boss") or a.get("is_hit"):
            continue
        ax, ay = float(a.get("x") or 0.0), float(a.get("y") or 0.0)
        if abs(ax) > half_span or abs(ay) > half_span:
            continue
        px, py = to_px(ax, ay)
        cls_low = str(a.get("class") or "").lower()
        fill_cls = f"svg-cls-{cls_low}" if cls_low in CLASS_NAMES else "svg-cls-default"
        tip = f"{a.get('name')} ({a.get('class') or a.get('role') or 'raider'}) · safe"
        parts.append(
            f'<circle class="svg-actor-dot is-unhit {fill_cls}" cx="{px:.1f}" cy="{py:.1f}" r="3.5" '
            f'data-tip="{esc(tip)}"><title>{esc(tip)}</title></circle>'
        )

    # Hit raiders (prominent with white stroke + short label for up to 6 actors)
    show_labels = len(hit_actors) <= 6
    for a in hit_actors:
        px, py = to_px(float(a.get("x") or 0.0), float(a.get("y") or 0.0))
        cls_low = str(a.get("class") or "").lower()
        fill_cls = f"svg-cls-{cls_low}" if cls_low in CLASS_NAMES else "svg-cls-default"
        dmg = int(a.get("dmg") or 0)
        tip = f"{a.get('name')} · HIT {fmt_num(dmg)}" if dmg else f"{a.get('name')} · HIT"
        parts.append(
            f'<circle class="svg-actor-dot is-hit {fill_cls}" cx="{px:.1f}" cy="{py:.1f}" r="5.5" '
            f'tabindex="0" data-tip="{esc(tip)}"><title>{esc(tip)}</title></circle>'
        )
        if show_labels:
            short = str(a.get("name") or "").split()[0][:10]
            parts.append(f'<text class="svg-actor-lbl" x="{px:.1f}" y="{py - 8:.1f}" text-anchor="middle">{esc(short)}</text>')

    # Boss diamond marker
    for a in actors:
        if not a.get("is_boss"):
            continue
        bx, by = float(a.get("x") or 0.0), float(a.get("y") or 0.0)
        if abs(bx) > half_span or abs(by) > half_span:
            continue
        px, py = to_px(bx, by)
        pts = f"{px:.1f},{py - 7:.1f} {px + 7:.1f},{py:.1f} {px:.1f},{py + 7:.1f} {px - 7:.1f},{py:.1f}"
        tip = f"{a.get('name') or 'Boss'} (boss)"
        parts.append(
            f'<polygon class="svg-boss-marker" points="{pts}" tabindex="0" data-tip="{esc(tip)}">'
            f'<title>{esc(tip)}</title></polygon>'
        )

    # Scale bar (target_spread_yd or 10 yd)
    bar_yd = 10.0 if half_span >= 14.0 else 5.0
    bar_px = bar_yd * scale
    bx0, by0 = 14.0, h - 12.0
    parts.append(f'<line class="svg-scale-bar" x1="{bx0:.1f}" y1="{by0:.1f}" x2="{bx0 + bar_px:.1f}" y2="{by0:.1f}" />')
    parts.append(f'<text class="svg-axis-lbl" x="{bx0 + bar_px + 5:.1f}" y="{by0 + 3:.1f}">{bar_yd:g} yd</text>')
    parts.append(f'<text class="svg-axis-lbl" x="{w - 10:.1f}" y="{h - 10:.1f}" text-anchor="end">ring = {target_yd:g} yd</text>')
    parts.append("</svg>")

    ab_nm = clump_row["ability_name"] or "Clump"
    off_s = fmt_dur_s(clump_row["offset_s"])
    head = (
        '<div class="clump-map-head">'
        f'<span class="clump-map-title">{esc(ab_nm)} · #{clump_row["fight_id"]} @{esc(off_s)}</span>'
        f'<span class="pill pill-high">min {clump_row["min_dist_yd"]} yd · {clump_row["player_count"]} hit</span>'
        '</div>'
    )
    cap = f'<div class="prog-chart-caption muted">{fmt_num(clump_row["total_dmg"])} dmg · {esc(clump_row["players_hit"] or "")}</div>'
    return f'<div class="clump-map-card">{head}{"".join(parts)}{cap}</div>'


SLOT_FALLBACK_ICONS: dict[str, str] = {
    "head": "inv_helmet_08.jpg",
    "neck": "inv_jewelry_necklace_07.jpg",
    "shoulder": "inv_shoulder_23.jpg",
    "back": "inv_misc_cape_18.jpg",
    "chest": "inv_chest_cloth_25.jpg",
    "wrist": "inv_bracer_07.jpg",
    "hands": "inv_gauntlets_05.jpg",
    "waist": "inv_belt_03.jpg",
    "legs": "inv_pants_06.jpg",
    "feet": "inv_boots_05.jpg",
    "finger": "inv_jewelry_ring_03.jpg",
    "finger 1": "inv_jewelry_ring_03.jpg",
    "finger 2": "inv_jewelry_ring_03.jpg",
    "trinket": "inv_jewelry_talisman_08.jpg",
    "trinket 1": "inv_jewelry_talisman_08.jpg",
    "trinket 2": "inv_jewelry_talisman_08.jpg",
    "main hand": "inv_sword_19.jpg",
    "off hand": "inv_shield_06.jpg",
    "ranged": "inv_weapon_bow_07.jpg",
}


@dataclass
class IconCatalog:
    zone_ids: dict[str, int] = field(default_factory=dict)
    boss_ids: dict[str, int] = field(default_factory=dict)
    ability_icons: dict[str, str] = field(default_factory=dict)
    item_icons_by_id: dict[int, str] = field(default_factory=dict)
    item_icons_by_name: dict[str, str] = field(default_factory=dict)
    item_ids_by_name: dict[str, int] = field(default_factory=dict)
    spell_ids_by_name: dict[str, int] = field(default_factory=dict)
    encounter_spell_ids: dict[tuple[int, str], int] = field(default_factory=dict)

    @classmethod
    def from_db(cls, conn: sqlite3.Connection) -> IconCatalog:
        cat = cls()
        for row in conn.execute("SELECT kind, key_lower, icon_value FROM icons").fetchall():
            kind, key, val = row["kind"], row["key_lower"], row["icon_value"]
            if kind == "zone" and str(val).isdigit():
                cat.zone_ids[key] = int(val)
            elif kind == "boss" and str(val).isdigit():
                cat.boss_ids[key] = int(val)
            elif kind == "ability":
                cat.ability_icons[key] = str(val)
            elif kind == "item_id" and str(key).isdigit():
                cat.item_icons_by_id[int(key)] = str(val)
            elif kind == "item_name":
                cat.item_icons_by_name[key] = str(val)
            elif kind == "spell_id" and str(val).isdigit() and int(val) >= 10:
                cat.spell_ids_by_name[key] = int(val)
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        if "sim_items" in tables:
            for r in conn.execute(
                "SELECT item_id, name FROM sim_items "
                "WHERE item_id IS NOT NULL AND name IS NOT NULL "
                "ORDER BY COALESCE(ilvl, 0) DESC, item_id DESC"
            ).fetchall():
                nm = str(r[1]).strip().lower()
                if nm and int(r[0]) > 0:
                    cat.item_ids_by_name.setdefault(nm, int(r[0]))
        if "sim_consumables" in tables:
            for r in conn.execute(
                "SELECT item_id, name FROM sim_consumables "
                "WHERE item_id IS NOT NULL AND name IS NOT NULL"
            ).fetchall():
                nm = str(r[1]).strip().lower()
                if nm and int(r[0]) > 0:
                    cat.item_ids_by_name.setdefault(nm, int(r[0]))
        if "player_gear" in tables:
            for r in conn.execute(
                "SELECT item_id, item_name FROM player_gear "
                "WHERE item_id IS NOT NULL AND item_name IS NOT NULL "
                "ORDER BY raid_date ASC"
            ).fetchall():
                nm = str(r[1]).strip().lower()
                if nm and int(r[0]) > 0:
                    cat.item_ids_by_name[nm] = int(r[0])
        # Authoritative player buff/debuff overrides (e.g. Shadow Protection -> 10958, not potion 17548)
        if "sim_buffs" in tables:
            for r in conn.execute("SELECT label, spell_id, cast_id FROM sim_buffs").fetchall():
                sid = r[1] or r[2]
                nm = str(r[0] or "").strip().lower()
                if nm and sid and int(sid) >= 10:
                    cat.spell_ids_by_name[nm] = int(sid)
                    if nm == "innervates":
                        cat.spell_ids_by_name["innervate"] = int(sid)
        if "sim_debuffs" in tables:
            for r in conn.execute("SELECT label, spell_id, cast_id FROM sim_debuffs").fetchall():
                sid = r[1] or r[2]
                nm = str(r[0] or "").strip().lower()
                if nm and sid and int(sid) >= 10:
                    cat.spell_ids_by_name[nm] = int(sid)
        if "raid_debuffs" in tables:
            for r in conn.execute(
                "SELECT DISTINCT debuff_name, icon_spell_id FROM raid_debuffs "
                "WHERE icon_spell_id IS NOT NULL"
            ).fetchall():
                nm = str(r[0] or "").strip().lower()
                if nm and int(r[1]) >= 10:
                    cat.spell_ids_by_name[nm] = int(r[1])
        # Authoritative encounter-scoped boss spells (resolves boss vs player name collisions)
        if "mechanic_rules" in tables:
            for r in conn.execute(
                "SELECT encounter_id, ability_name, spell_ids_json FROM mechanic_rules "
                "WHERE spell_ids_json IS NOT NULL AND spell_ids_json != '[]'"
            ).fetchall():
                eid_val = r[0]
                ab_low = str(r[1] or "").strip().lower()
                if eid_val is None or not ab_low or ab_low in _NON_LINKABLE_SPELL_NAMES:
                    continue
                sids = _loads(r[2], [])
                first_sid = next(
                    (int(x) for x in sids if isinstance(x, (int, float)) and not isinstance(x, bool) and int(x) >= 10),
                    None,
                )
                if first_sid is not None:
                    cat.encounter_spell_ids[(int(eid_val), ab_low)] = first_sid
                    cat.spell_ids_by_name.setdefault(ab_low, first_sid)
        return cat

    def lookup_spell_id(
        self,
        name: str = "",
        *,
        encounter_id: int | None = None,
        spell_id: int | None = None,
    ) -> int | None:
        if spell_id is not None:
            try:
                sid = int(spell_id)
                if sid >= 10:
                    return sid
            except (TypeError, ValueError):
                pass
        raw = (name or "").strip().lower()
        if not raw or raw in _NON_LINKABLE_SPELL_NAMES:
            return None
        candidates = [raw]
        base = RANK_SUFFIX_RE.sub("", raw).strip()
        if base and base != raw and base not in _NON_LINKABLE_SPELL_NAMES:
            candidates.append(base)
        if " (" in raw:
            prefix = raw.split(" (", 1)[0].strip()
            if prefix and prefix not in candidates and prefix not in _NON_LINKABLE_SPELL_NAMES:
                candidates.append(prefix)
        if encounter_id is not None:
            eid_i = int(encounter_id)
            for key in candidates:
                if (eid_i, key) in self.encounter_spell_ids:
                    return self.encounter_spell_ids[(eid_i, key)]
        for key in candidates:
            if key in self.spell_ids_by_name:
                return self.spell_ids_by_name[key]
        return None

    def lookup_item_id(self, item_id: int | None = None, name: str = "") -> int | None:
        if item_id is not None:
            try:
                iid = int(item_id)
                if iid > 0:
                    return iid
            except (TypeError, ValueError):
                pass
        low = (name or "").strip().lower()
        if not low:
            return None
        if low in self.item_ids_by_name:
            return self.item_ids_by_name[low]
        alias = CONSUME_NAME_ALIASES.get(low)
        if alias and alias in self.item_ids_by_name:
            return self.item_ids_by_name[alias]
        return None

    def _img(
        self,
        url: str,
        size: int,
        extra_cls: str = "",
        eager: bool = False,
        title: str | None = None,
    ) -> str:
        c = f"wow-icon {extra_cls}".strip()
        load = "eager" if eager else "lazy"
        t_attr = f' title="{esc(title)}"' if title else ""
        return (
            f'<img class="{c}" src="{esc(url)}" width="{size}" height="{size}" '
            f'alt=""{t_attr} loading="{load}" decoding="async">'
        )

    def zone_icon_html(self, zone_name: str, size: int = 22, zone_id: int | None = None, eager: bool = False) -> str:
        zlow = (zone_name or "").strip().lower()
        zid = zone_id or self.zone_ids.get(zlow) or ZONE_ID_FALLBACKS.get(zlow)
        if not zid:
            return ""
        return self._img(f"{WCL_ICON_BASE}/zones/zone-{zid}.png", size, "wow-icon-zone", eager=eager)

    def boss_icon_html(self, boss_name: str, size: int = 18, encounter_id: int | None = None, eager: bool = False) -> str:
        eid = encounter_id or self.boss_ids.get((boss_name or "").strip().lower())
        if not eid:
            return ""
        icon_eid = BOSS_ICON_ID_ALIASES.get(int(eid), int(eid))
        return self._img(f"{WCL_ICON_BASE}/bosses/{icon_eid}-icon.jpg", size, "wow-icon-boss", eager=eager)

    def class_icon_html(self, cls_name: str, size: int = 15, eager: bool = False) -> str:
        low = (cls_name or "").strip().lower()
        if low not in CLASS_NAMES:
            return ""
        return self._img(f"{WCL_ICON_BASE}/icons/{low.capitalize()}.jpg", size, "wow-icon-class", eager=eager)

    def spec_icon_html(
        self,
        spec_text: str,
        size: int = 15,
        eager: bool = False,
        title: str | None = None,
    ) -> str:
        s = (spec_text or "").strip()
        if not SPEC_CODE_RE.match(s):
            return ""
        resolved_title = (
            f"{format_spec_name(s)} {s.split('-', 1)[0]}"
            if title is None
            else title
        )
        return self._img(
            f"{WCL_ICON_BASE}/icons/{s}.jpg",
            size,
            "wow-icon-spec",
            eager=eager,
            title=resolved_title or None,
        )

    def lookup_ability_icon(self, name: str) -> str | None:
        raw = (name or "").strip().lower()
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

    def ability_icon_html(
        self,
        name: str,
        size: int = 15,
        eager: bool = False,
        title: str | None = None,
        extra_cls: str = "",
    ) -> str:
        icon = self.lookup_ability_icon(name)
        if not icon:
            return ""
        cls = f"wow-icon-ability {extra_cls}".strip()
        return self._img(f"{WCL_ICON_BASE}/abilities/{icon}", size, cls, eager=eager, title=title)

    def consumable_icon_html(self, kind: str, size: int = 15, eager: bool = False) -> str:
        fallbacks = {
            "flask": ("Flask of Supreme Power", "inv_potion_41.jpg"),
            "food": ("Smoked Desert Dumplings", "inv_misc_food_64.jpg"),
            "oil": ("Wizard Oil", "inv_potion_104.jpg"),
        }
        name, icon_file = fallbacks.get(kind, ("", "inv_potion_41.jpg"))
        icon = self.lookup_ability_icon(name) or icon_file
        return self._img(f"{WCL_ICON_BASE}/abilities/{icon}", size, "wow-icon-ability", eager=eager)

    def lookup_item_icon(self, item_id: int | None = None, name: str = "", slot: str = "") -> str | None:
        if item_id:
            try:
                iid = int(item_id)
                if iid in self.item_icons_by_id:
                    return self.item_icons_by_id[iid]
            except (TypeError, ValueError):
                pass
        low_nm = (name or "").strip().lower()
        if low_nm and low_nm in self.item_icons_by_name:
            return self.item_icons_by_name[low_nm]
        if low_nm:
            ab_ic = self.lookup_ability_icon(low_nm)
            if ab_ic:
                return ab_ic
        low_sl = (slot or "").strip().lower()
        if low_sl in SLOT_FALLBACK_ICONS:
            return SLOT_FALLBACK_ICONS[low_sl]
        return None

    def item_icon_html(
        self,
        item_id: int | None = None,
        name: str = "",
        slot: str = "",
        size: int = 16,
        quality: int | None = None,
        eager: bool = False,
        title: str | None = None,
        extra_cls: str = "",
    ) -> str:
        icon = self.lookup_item_icon(item_id=item_id, name=name, slot=slot)
        if not icon:
            return ""
        q_cls = ""
        if quality is not None:
            try:
                qv = int(quality)
                if 2 <= qv <= 5:
                    q_cls = f"item-q{qv}"
            except (TypeError, ValueError):
                pass
        cls = f"wow-icon-item {q_cls} {extra_cls}".strip()
        return self._img(f"{WCL_ICON_BASE}/abilities/{icon}", size, cls, eager=eager, title=title)


def render_consume_icon_strip(
    items: list[str],
    icons: IconCatalog,
    *,
    flask_items: set[str] | None = None,
    size: int = 15,
) -> str:
    """Render a compact strip with 1 icon per consume and hover tooltips."""
    if not items:
        return ""
    fl_low = {s.strip().lower() for s in (flask_items or set()) if s}
    parts: list[str] = []
    for raw in items:
        nm = (raw or "").strip()
        if not nm:
            continue
        extra = "wow-icon-flask" if nm.lower() in fl_low else ""
        cid = icons.lookup_item_id(None, nm)
        ic = icons.ability_icon_html(nm, size, title=None if cid else nm, extra_cls=extra)
        if ic:
            if cid:
                parts.append(
                    render_wowhead_item_link(
                        ic,
                        cid,
                        cls="consume-icon-link",
                        aria_label=nm,
                        fallback_tag="",
                    )
                )
            else:
                parts.append(ic)
    if not parts:
        return ""
    return f'<div class="consume-icons">{"".join(parts)}</div>'


def render_combat_consumes_cell(
    total: int,
    combat_str: str,
    icons: IconCatalog,
) -> str:
    """Render compact combat consumable chips ([icon] count) with tooltips."""
    tot = int(total or 0)
    if tot <= 0:
        return '<span class="cell-warn">0</span>'
    chips: list[str] = []
    for tok in (combat_str or "").split(","):
        tok = tok.strip()
        if not tok:
            continue
        m = re.match(r"^([a-z_]+)\s*x\s*(\d+)$", tok, re.IGNORECASE)
        if not m:
            continue
        key, cnt_s = m.group(1).lower(), m.group(2)
        lbl = COMBAT_CONSUME_LABELS.get(key, key.replace("_", " ").title())
        ic = icons.ability_icon_html(key, 14, title=f"{lbl} ×{cnt_s}")
        if ic:
            chips.append(
                f'<span class="combat-consume-chip" title="{esc(lbl)} ×{esc(cnt_s)}">'
                f"{ic}<span>{esc(cnt_s)}</span></span>"
            )
    if not chips:
        return str(tot)
    return f'<div class="combat-consume-list">{"".join(chips)}</div>'


@dataclass
class RosterLookup:
    """Canonical class/role/spec mapping per report (zero regex inference)."""
    by_name: dict[str, dict[str, str]] = field(default_factory=dict)
    player_slugs: dict[str, str] = field(default_factory=dict)
    player_href_prefix: str = "../players"

    def cls(self, name: str, fallback: str = "") -> str:
        c = (self.by_name.get(name, {}).get("class") or fallback or "").strip().lower()
        return c if c in CLASS_NAMES else ""

    def role(self, name: str, fallback: str = "") -> str:
        return (self.by_name.get(name, {}).get("role") or fallback or "").strip().lower()

    def spec(self, name: str, fallback: str = "") -> str:
        return (self.by_name.get(name, {}).get("spec") or fallback or "").strip()

    def player_href(self, name: str) -> str | None:
        slug = self.player_slugs.get(name)
        if not slug:
            return None
        return f"{self.player_href_prefix.rstrip('/')}/{slug}.html"


def short_player_name(name: str) -> str:
    """Return only the first name token for compact display (e.g. 'Firedust Asheborn' -> 'Firedust')."""
    clean = (name or "").strip()
    if not clean:
        return ""
    return clean.split(None, 1)[0]


def compact_metric_label(label: str) -> str:
    """Shorten '6 times near tank' / '1 time hit by ghost' -> '6x near tank' / '1x hit by ghost'."""
    return re.sub(r"^(\d+)\s+times?\b", r"\1x", (label or "").strip())


def render_metric_label_html(label: str) -> str:
    """Render '6x near tank' with the count highlighted and descriptor in regular white."""
    compact = compact_metric_label(label)
    m = re.match(r"^(\d+x)\s+(.+)$", compact)
    if not m:
        return esc(compact)
    return f'{esc(m.group(1))} <span class="fault-desc">{esc(m.group(2))}</span>'


def render_player_chip(
    name: str,
    roster: RosterLookup,
    icons: IconCatalog,
    size: int = 15,
    role_override: str | None = None,
    cls_override: str | None = None,
    spec_override: str | None = None,
    suffix: str = "",
    asset_prefix: str = "../assets",
    href: str | None = None,
    link: bool = True,
    eager: bool = False,
    prefer_spec_icon: bool = True,
) -> str:
    """Centralized player renderer with automatic Player Career page links."""
    clean = (name or "").strip()
    if not clean:
        return '<span class="muted">-</span>'
    cls = (cls_override or "").strip().lower() or roster.cls(clean)
    role = (role_override or "").strip().lower() or roster.role(clean)
    spec = (spec_override or "").strip() or roster.spec(clean)
    if prefer_spec_icon:
        icon = (
            icons.spec_icon_html(spec, size, eager=eager)
            or icons.class_icon_html(cls, size, eager=eager)
            or role_icon_html(role, size, asset_prefix=asset_prefix, eager=eager)
        )
    else:
        icon = role_icon_html(role, size, asset_prefix=asset_prefix, eager=eager) if role else icons.class_icon_html(cls, size, eager=eager)
    cls_attr = f"player-name cls-{cls}" if cls in CLASS_NAMES else "player-name"
    spec_attr = f' data-spec="{esc(spec)}"' if spec else ""
    display_name = short_player_name(clean)
    title_attr = f' title="{esc(clean)}"' if display_name != clean else ""
    resolved_href = href if href is not None else (roster.player_href(clean) if link else None)
    inner_name = (
        f'<a class="{cls_attr}" href="{esc(resolved_href)}" data-player="{esc(clean)}"{spec_attr}{title_attr}>{esc(display_name)}</a>'
        if resolved_href
        else f'<span class="{cls_attr}" data-player="{esc(clean)}"{spec_attr}{title_attr}>{esc(display_name)}</span>'
    )
    return f'<span class="icon-inline nowrap">{icon}{inner_name}{suffix}</span>'


def format_spec_name(spec: str) -> str:
    """Convert WCL spec slugs like 'Hunter-BeastMastery' to 'Beast Mastery'."""
    s = (spec or "").strip()
    if "-" not in s:
        return s
    part = s.split("-", 1)[1].strip()
    if not part:
        return s
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", part)


def render_spec_cell(
    spec: str,
    cls_hint: str,
    icons: IconCatalog,
    eager: bool = False,
    show_icon: bool = True,
) -> str:
    s = (spec or "").strip()
    if not s:
        return '<span class="muted">-</span>'
    cls = (cls_hint or "").strip().lower()
    if cls not in CLASS_NAMES and "-" in s:
        cand = s.split("-", 1)[0].strip().lower()
        if cand in CLASS_NAMES:
            cls = cand
    ic = icons.spec_icon_html(s, 15, eager=eager) if show_icon else ""
    disp = format_spec_name(s)
    if cls in CLASS_NAMES:
        if show_icon:
            return f'<span class="icon-inline">{ic}<span class="spec-text cls-{cls}" title="{esc(s)}">{esc(disp)}</span></span>'
        return f'<span class="spec-text cls-{cls}" title="{esc(s)}">{esc(disp)}</span>'
    return f'<span class="icon-inline">{ic}<span title="{esc(s)}">{esc(disp)}</span></span>' if ic else f'<span title="{esc(s)}">{esc(disp)}</span>'


def render_pct_bar(
    pct: float | None,
    *,
    warn_below: float = 75.0,
    bad_below: float = 50.0,
    target_pct: float | None = None,
    miss_best: bool = False,
    flag_zero: bool = True,
    title: str = "",
) -> str:
    """Render a compact percentage value with an inline 4px progress bar."""
    val = 0.0 if pct is None else float(pct)
    clamped = max(0.0, min(100.0, val))
    is_zero = val <= 0.0
    if is_zero:
        bar_cls = "bar-bad"
        val_cls = "cell-bad"
    elif miss_best or val < bad_below:
        bar_cls = "bar-bad" if val < bad_below else "bar-warn"
        val_cls = "cell-warn"
    elif val < warn_below:
        bar_cls = "bar-warn"
        val_cls = "cell-warn"
    else:
        bar_cls = "bar-good"
        val_cls = ""
    if miss_best:
        flag_html = ' <span class="miss-flag" title="Missing on best pull">!</span>'
    elif is_zero and flag_zero:
        flag_html = ' <span class="miss-flag miss-flag-bad" title="0% uptime logged">!</span>'
    else:
        flag_html = ""
    track_cls = "pct-bar-track bar-track-empty" if is_zero else "pct-bar-track"
    ref_html = (
        f'<span class="pct-bar-ref" style="left:{max(0.0, min(100.0, float(target_pct))):.0f}%"></span>'
        if target_pct is not None
        else ""
    )
    t_attr = f' title="{esc(title)}"' if title else ""
    return (
        f'<div class="pct-bar-cell"{t_attr}>'
        f'<span class="pct-bar-val {val_cls}">{val:.0f}%{flag_html}</span>'
        f'<div class="{track_cls}"><span class="pct-bar-fill {bar_cls}" style="width:{clamped:.1f}%"></span>{ref_html}</div>'
        f"</div>"
    )


def stack_html(lines: list[tuple[str, str]], extra_cls: str = "") -> str:
    clean_parts = []
    for content, c in lines:
        cls_attr = f"cell-line {c}".strip()
        clean_parts.append(f'<div class="{cls_attr}">{content}</div>')
    cls_wrap = f"cell-stack {extra_cls}".strip()
    return f'<div class="{cls_wrap}">{"".join(clean_parts)}</div>'


def td(
    content: str,
    align: str = "left",
    extra_cls: str = "",
    sort_val: Any = None,
) -> str:
    cls_attr = f"align-{align} {extra_cls}".strip()
    ds = f' data-sort="{esc(sort_val)}"' if sort_val is not None else ""
    return f'<td class="{cls_attr}"{ds}>{content}</td>'


def render_data_table(
    headers: list[tuple[str, str]],
    rows_html: list[str],
) -> str:
    ths = [
        f'<th class="align-{al}" scope="col" data-col="{idx}" title="Click to sort">'
        f'<span class="th-label">{esc(lbl)}</span><span class="sort-ind" aria-hidden="true"></span></th>'
        for idx, (lbl, al) in enumerate(headers)
    ]
    return (
        '<div class="table-wrap">'
        '<table class="data-table">'
        f"<thead><tr>{''.join(ths)}</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table></div>"
    )


def _specs_attr(
    players: set[str] | None = None,
    roster: RosterLookup | None = None,
    specs: set[str] | None = None,
) -> str:
    resolved: set[str] = {s for s in (specs or set()) if s}
    if roster is not None and players:
        for p in players:
            if not p:
                continue
            sp = roster.spec(p)
            if sp:
                resolved.add(sp)
    return f' data-specs="|{"|".join(sorted(resolved))}|"' if resolved else ""


def _render_spec_filter_bar(roster: RosterLookup, icons: IconCatalog) -> str:
    if not roster.by_name:
        return ""
    role_order = {"tank": 0, "healer": 1, "dps": 2}
    counts: dict[str, dict[str, Any]] = {}
    for info in roster.by_name.values():
        sp = (info.get("spec") or "").strip()
        if not sp:
            continue
        cls = (info.get("class") or "").strip().lower()
        role = (info.get("role") or "").strip().lower()
        entry = counts.setdefault(sp, {"spec": sp, "class": cls, "role": role, "count": 0})
        entry["count"] += 1
        if not entry["class"] and cls:
            entry["class"] = cls
        if role_order.get(role, 9) < role_order.get(entry["role"], 9):
            entry["role"] = role
    if not counts:
        return ""

    groups: list[list[dict[str, Any]]] = [[], [], []]
    extras: list[dict[str, Any]] = []
    for entry in counts.values():
        idx = role_order.get(entry["role"], -1)
        if 0 <= idx < 3:
            groups[idx].append(entry)
        else:
            extras.append(entry)
    non_empty_groups = [
        sorted(g, key=lambda x: (x["class"], format_spec_name(x["spec"]).lower()))
        for g in (*groups, extras)
        if g
    ]

    parts: list[str] = []
    for g_idx, group in enumerate(non_empty_groups):
        if g_idx > 0:
            parts.append('<span class="spec-filter-sep" aria-hidden="true"></span>')
        for e in group:
            sp = e["spec"]
            cls_lbl = e["class"].capitalize() if e["class"] else ""
            sp_name = format_spec_name(sp)
            label = f"{sp_name} {cls_lbl}".strip()
            ic = icons.spec_icon_html(sp, 18, eager=True) or icons.class_icon_html(e["class"], 18, eager=True)
            if not ic:
                continue
            parts.append(
                f'<button type="button" class="spec-filter-btn" '
                f'data-spec-filter="{esc(sp)}" data-spec-label="{esc(label)}" '
                f'aria-pressed="false" title="{esc(label)} ({e["count"]})">{ic}</button>'
            )
    if not parts:
        return ""
    return (
        '<div class="spec-filter-bar" id="spec-filter-bar" aria-label="Filter by spec">'
        '<span class="spec-filter-label">Specs</span>'
        + "".join(parts)
        + "</div>"
    )


def tr_row(
    cells: list[str],
    players: set[str] | None = None,
    row_id: str | None = None,
    row_cls: str = "",
    specs: set[str] | None = None,
    roster: RosterLookup | None = None,
) -> str:
    id_attr = f' id="{esc(row_id)}"' if row_id else ""
    cls_attr = f' class="{esc(row_cls)}"' if row_cls else ""
    dp_attr = f' data-players="|{"|".join(sorted(p for p in players if p))}|"' if players else ""
    ds_attr = _specs_attr(players=players, roster=roster, specs=specs)
    return f"<tr{id_attr}{cls_attr}{dp_attr}{ds_attr}>{''.join(cells)}</tr>"


def impact_pill(impact: str) -> str:
    up = (impact or "").upper()
    cls_map = {
        "CLOSE": "pill-close",
        "KILL": "pill-kill",
        "HIGH": "pill-high",
        "MED": "pill-med",
        "LOW": "pill-low",
        "PREP": "pill-blue",
        "INFO": "pill-neutral",
    }
    return render_badge(up or "INFO", cls_map.get(up, "pill-neutral"))


def _link_pull_refs(html_str: str, source_url: str) -> str:
    """Turn #NN pull references outside HTML tags into WCL fight deep links."""
    if not source_url or "#" not in html_str:
        return html_str
    base = source_url.split("#", 1)[0]
    parts = re.split(r"(<[^>]+>)", html_str)
    for i in range(0, len(parts), 2):
        parts[i] = re.sub(
            r"(?<![A-Za-z0-9&])#(\d+)",
            lambda m: f'<a class="pull-ref-link" href="{esc(base)}#fight={m.group(1)}" target="_blank" rel="noopener">#{m.group(1)}</a>',
            parts[i],
        )
    return "".join(parts)


def mechanic_label_pill(label: str) -> str:
    up = (label or "").upper()
    if "TANK ONLY" in up:
        return render_badge(label, "pill-high" if "NT HIT" in up else "pill-neutral")
    if "AVOIDABLE" in up:
        return render_badge(label, "pill-high")
    if "ELEVATED" in up:
        return render_badge(label, "pill-med")
    if "SPREAD" in up:
        return render_badge(label, "pill-spread")
    if "MITIGATABLE" in up:
        return render_badge(label, "pill-blue")
    return render_badge(label or "UNCLASSIFIED", "pill-neutral")


def highlight_tag(tag_text: str) -> str:
    s = esc(tag_text)
    for kw, cls in (
        ("ZERO HEALS", "flag-bad"),
        ("ARMOR SHRED", "flag-bad"),
        ("SHREDDED ARMOR", "flag-bad"),
        ("MELEE CRITS", "flag-bad"),
        ("AVOIDABLE", "flag-bad"),
        ("AGGRO / THREAT", "flag-bad"),
        ("UNDER-HEALED", "flag-warn"),
        ("OVERWHELMED", "flag-warn"),
        ("LOW HEALS", "flag-warn"),
        ("NO HS/POT", "flag-warn"),
    ):
        if kw in s:
            s = s.replace(kw, f'<span class="{cls}">{kw}</span>')
    return s


def render_annotations_block(
    anns: list[sqlite3.Row],
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    if not anns:
        return "", set()
    players: set[str] = set()
    cards: list[str] = []
    for a in anns:
        tag = (a["tag"] or "note").lower()
        tag_lbl = ANNOTATION_TAG_LABELS.get(tag, tag.capitalize())
        pname = a["player_name"] or ""
        p_chip = ""
        if pname:
            players.add(pname)
            p_chip = render_player_chip(pname, roster, icons, size=14)
        cards.append(
            f'<div class="annotation-card tag-{esc(tag)}">'
            f'<div class="annotation-head">'
            f'<span class="pill pill-ann-{esc(tag)}">{esc(tag_lbl)}</span>'
            f'<strong class="annotation-title">{esc(a["title"])}</strong>'
            f'{p_chip}'
            f'<span class="annotation-author muted">{esc(a["author"] or "")}</span>'
            f"</div>"
            f'<p class="annotation-body">{esc(a["body"])}</p>'
            f"</div>"
        )
    return f'<div class="annotation-stack">{"".join(cards)}</div>', players


# --- Raid report section renderers -----------------------------------------------------------

_HIGH_PRIORITY_IMPACTS = {"CLOSE", "CRITICAL", "CRIT", "HIGH"}


def _format_fault_count(count: int, singular: str = "", plural: str = "") -> str:
    n = int(count or 0)
    s_lbl = (singular or "").strip() or "fault"
    p_lbl = (plural or "").strip() or f"{s_lbl}s"
    return f"{n} {s_lbl if n == 1 else p_lbl}"


def _fault_tooltip(
    victims_total: int,
    raid_dmg_caused: int,
    avg_distance_yd: Any = None,
) -> str:
    bits: list[str] = []
    if avg_distance_yd is not None:
        bits.append(f"Avg {float(avg_distance_yd):.1f} yd from tank")
    if victims_total > 0:
        bits.append(f"{int(victims_total)}p hit")
    if raid_dmg_caused > 0:
        bits.append(f"{fmt_num(raid_dmg_caused)} raid dmg caused")
    return " · ".join(bits)


def _render_priorities_section(
    conn: sqlite3.Connection,
    code: str,
    roster: RosterLookup,
    icons: IconCatalog,
    source_url: str = "",
    boss_targets: dict[int, str] | None = None,
) -> tuple[str, set[str]]:
    rows = conn.execute(
        "SELECT * FROM report_priorities WHERE report_code = ? ORDER BY priority_rank ASC",
        (code,),
    ).fetchall()
    high_rows = [r for r in rows if (r["impact"] or "").upper() in _HIGH_PRIORITY_IMPACTS]
    if not high_rows:
        return "", set()

    # Pre-load mechanic offenders keyed by (encounter_id, ability_name_lower)
    off_map: dict[tuple[int, str], list[sqlite3.Row]] = {}
    for mo in conn.execute(
        """SELECT encounter_id, ability_name, player_name, player_class, role, spec,
                  total_dmg, attribution_mode, fault_count, victims_total,
                  avg_distance_yd, metric_label, raid_dmg_caused
           FROM mechanic_offenders
           WHERE report_code = ?
           ORDER BY fault_count DESC, total_dmg DESC""",
        (code,),
    ).fetchall():
        key = (int(mo["encounter_id"]), (mo["ability_name"] or "").strip().lower())
        off_map.setdefault(key, []).append(mo)

    # Pre-load mechanic classification/kind metadata for raid-wide unavoidable summaries
    mech_meta: dict[tuple[int, str], sqlite3.Row] = {}
    for mm in conn.execute(
        """SELECT m.encounter_id, m.ability_name, m.classification,
                  COALESCE(mr.mechanic_kind, '') AS mechanic_kind,
                  m.total_raid_dmg, m.our_nt_dpm, m.base_nt_dpm, m.attribution_mode
           FROM mechanics m
           LEFT JOIN mechanic_rules mr
             ON mr.encounter_id = m.encounter_id
            AND LOWER(mr.ability_name) = LOWER(m.ability_name)
           WHERE m.report_code = ?""",
        (code,),
    ).fetchall():
        mech_meta[(int(mm["encounter_id"]), (mm["ability_name"] or "").strip().lower())] = mm

    btargets = boss_targets or {}
    cards_html: list[str] = []
    sec_players: set[str] = set()
    for r in high_rows:
        row_p: set[str] = set()
        eid = r["encounter_id"]
        boss_name = r["boss_name"] or ""
        ab_name = r["ability_name"] or ""
        imp_up = (r["impact"] or "HIGH").upper()
        imp_low = imp_up.lower()
        tone = "bad" if imp_up in {"CLOSE", "CRITICAL", "CRIT", "HIGH"} else "warn"

        # Lead icon (28px ability icon, falling back to boss icon)
        prio_eid = int(eid) if eid is not None else None
        ab_sid = icons.lookup_spell_id(ab_name, encounter_id=prio_eid) if ab_name else None
        if ab_name:
            lead_ic = icons.ability_icon_html(ab_name, 28, eager=True, title=None if ab_sid else ab_name)
            if lead_ic and ab_sid:
                lead_ic = render_wowhead_spell_link(
                    lead_ic, ab_sid, cls="spell-link-icon", aria_label=ab_name, fallback_tag="",
                )
        elif boss_name and boss_name != "All":
            lead_ic = icons.boss_icon_html(boss_name, 28, encounter_id=eid, eager=True)
        else:
            lead_ic = ""
        lead_ic_html = f'<div class="prio-icon">{lead_ic}</div>' if lead_ic else ""

        # Boss tag (clickable jump to boss drawer if available)
        boss_tag_html = ""
        if boss_name and boss_name != "All":
            b_sm = icons.boss_icon_html(boss_name, 14, encounter_id=eid, eager=True)
            target = btargets.get(int(eid)) if eid is not None else None
            b_txt = f"{b_sm}<span>{esc(boss_name)}</span>"
            if target:
                boss_tag_html = f'<a class="prio-boss-link boss-jump" href="#{esc(target)}" data-jump-target="{esc(target)}">{b_txt}</a>'
            else:
                boss_tag_html = f'<span class="prio-boss-link">{b_txt}</span>'
        pill_html = impact_pill(imp_up) if imp_up in {"CLOSE", "CRITICAL", "CRIT"} else ""

        hl_clean = str(r["headline"] or "").replace(">=", "≥").replace("<=", "≤")
        if ab_name and ab_sid:
            m_ab = re.search(re.escape(ab_name), hl_clean, re.IGNORECASE)
            if m_ab:
                hl_linked = (
                    esc(hl_clean[:m_ab.start()])
                    + render_wowhead_spell_link(
                        esc(m_ab.group(0)), ab_sid, cls="spell-link", fallback_tag="",
                    )
                    + esc(hl_clean[m_ab.end():])
                )
                hl_html = _link_pull_refs(hl_linked, source_url)
            else:
                hl_html = _link_pull_refs(esc(hl_clean), source_url)
        else:
            hl_html = _link_pull_refs(esc(hl_clean), source_url)

        meta_line = f'<div class="prio-meta">{boss_tag_html}{pill_html}</div>' if (boss_tag_html or pill_html) else ""
        lead_html = (
            f'<div class="prio-lead">'
            f"{lead_ic_html}"
            f'<div class="prio-lead-body">'
            f"{meta_line}"
            f'<div class="prio-title">{hl_html}</div>'
            f"</div></div>"
        )

        # Middle: top 5 offenders, raid-wide mitigation summary, or starved-death player/pull rows
        off_rows_html: list[str] = []
        ftype = (r["finding_type"] or "").strip().lower()
        mm_key = (int(eid), ab_name.strip().lower()) if (eid is not None and ab_name) else None
        mm = mech_meta.get(mm_key) if mm_key is not None else None
        is_raid_wide_unav = bool(
            ftype == "mechanic"
            and mm is not None
            and (mm["attribution_mode"] or "") != "fault"
            and (
                (mm["classification"] or "") == "unavoidable_raid"
                or (mm["mechanic_kind"] or "").lower() in {"raid_aoe", "raid_dot", "boss_aura"}
            )
        )
        matched_off = off_map.get(mm_key, []) if (mm_key is not None and not is_raid_wide_unav) else []
        if is_raid_wide_unav and mm is not None:
            mkind = (mm["mechanic_kind"] or "").lower()
            rw_lbl = "Raid-wide AoE" if mkind == "raid_aoe" else ("Raid-wide DoT" if mkind == "raid_dot" else "Raid-wide")
            base_s = f' · {fmt_num(mm["our_nt_dpm"])}/m' + (f' vs {fmt_num(mm["base_nt_dpm"])}/m clean' if mm["base_nt_dpm"] else "") if mm["our_nt_dpm"] is not None else ""
            off_rows_html.append(
                f'<div class="prio-offender-row is-full">'
                f'{render_badge(rw_lbl, "pill-neutral")}'
                f'<span class="prio-offender-val">{fmt_num(mm["total_raid_dmg"] or 0)} raid dmg</span>'
                f'<span class="muted">{esc(base_s)}</span>'
                f'</div>'
            )
        elif ftype == "starved_deaths" and eid is not None:
            st_rows = conn.execute(
                """SELECT fight_id, player_name, player_class, role, spec,
                          healing_total, killing_blow, danger_s
                   FROM deaths
                   WHERE report_code = ? AND encounter_id = ?
                     AND is_early = 1 AND category = 'starved'
                   ORDER BY fight_id ASC, offset_s ASC""",
                (code, int(eid)),
            ).fetchall()
            by_p: dict[str, list[sqlite3.Row]] = {}
            for sr in st_rows:
                by_p.setdefault(sr["player_name"], []).append(sr)
            ranked_st = sorted(
                by_p.items(),
                key=lambda kv: (-len(kv[1]), int(kv[1][0]["fight_id"] or 0), kv[0].lower()),
            )
            if ranked_st:
                for pn, srs in ranked_st[:5]:
                    row_p.add(pn)
                    first = srs[0]
                    p_chip = render_player_chip(
                        pn, roster, icons, size=14,
                        role_override=first["role"], cls_override=first["player_class"],
                        spec_override=first["spec"], eager=True,
                    )
                    pulls_s = ", ".join(f"#{int(s['fight_id'])}" for s in srs[:2] if s["fight_id"] is not None)
                    if len(srs) > 2:
                        pulls_s += f" (+{len(srs) - 2})"
                    zero_cnt = sum(1 for s in srs if int(s["healing_total"] or 0) == 0)
                    if zero_cnt == len(srs):
                        heal_s = "0 heal"
                    elif len(srs) == 1:
                        heal_s = f"{fmt_num(int(srs[0]['healing_total'] or 0))} heal"
                    else:
                        heal_s = f"{zero_cnt}/{len(srs)} @0 heal"
                    tip_bits = []
                    for s in srs[:3]:
                        kb = str(s["killing_blow"] or "").strip()
                        ds_v = f"{float(s['danger_s']):.1f}s" if s["danger_s"] is not None else ""
                        tip_bits.append(f"#{int(s['fight_id'])}: {kb or 'death'} ({fmt_num(int(s['healing_total'] or 0))} heal{', ' + ds_v if ds_v else ''})")
                    t_attr = f' title="{esc(" · ".join(tip_bits))}"' if tip_bits else ""
                    val_html = f'<span class="prio-offender-val"{t_attr}>{_link_pull_refs(esc(f"{pulls_s} · {heal_s}"), source_url)}</span>'
                    off_rows_html.append(f'<div class="prio-offender-row">{p_chip}{val_html}</div>')
            else:
                off_rows_html.append(f'<div class="prio-offender-fallback muted">{esc(r["owner_text"] or "Healers / All")}</div>')
        elif matched_off:
            for mo in matched_off[:5]:
                pn = mo["player_name"]
                row_p.add(pn)
                p_chip = render_player_chip(
                    pn, roster, icons, size=14,
                    role_override=mo["role"], cls_override=mo["player_class"],
                    spec_override=mo["spec"], eager=True,
                )
                if mo["attribution_mode"] == "fault" and mo["metric_label"]:
                    tip = _fault_tooltip(
                        int(mo["victims_total"] or 0),
                        int(mo["raid_dmg_caused"] or 0),
                        mo["avg_distance_yd"],
                    )
                    t_attr = f' title="{esc(tip)}"' if tip else ""
                    val_html = f'<span class="prio-offender-val"{t_attr}>{render_metric_label_html(mo["metric_label"])}</span>'
                else:
                    val_html = f'<span class="prio-offender-val">{fmt_num(mo["total_dmg"])}</span>'
                off_rows_html.append(
                    f'<div class="prio-offender-row">{p_chip}{val_html}</div>'
                )
        else:
            owners_list = _loads(r["owners_json"], [])
            if owners_list:
                for oname in owners_list[:5]:
                    row_p.add(oname)
                    p_chip = render_player_chip(oname, roster, icons, size=14, eager=True)
                    off_rows_html.append(f'<div class="prio-offender-row">{p_chip}</div>')
            else:
                off_rows_html.append(f'<div class="prio-offender-fallback muted">{esc(r["owner_text"] or "Raid")}</div>')
        offenders_html = f'<div class="prio-offenders">{"".join(off_rows_html)}</div>'

        # Right: concise fix text
        fix_lines = _loads(r["fix_lines_json"], []) or ([r["fix_text"]] if r["fix_text"] else [])
        fix_bits = [
            f'<div class="prio-fix-line">{_link_pull_refs(inject_ability_icons_html(str(fl).rstrip("."), icons, size=14, encounter_id=prio_eid), source_url)}</div>'
            for fl in fix_lines
            if str(fl).strip()
        ]
        fix_inner = "".join(fix_bits) if fix_bits else '<span class="muted">-</span>'
        fix_html = f'<div class="prio-fix">{fix_inner}</div>'

        sec_players.update(row_p)
        dp_attr = f' data-players="|{"|".join(sorted(row_p))}|"' if row_p else ""
        ds_attr = _specs_attr(players=row_p, roster=roster)
        cards_html.append(
            f'<article class="prio-card tone-{tone} impact-row-{imp_low} filterable-card"{dp_attr}{ds_attr}>'
            f"{lead_html}{offenders_html}{fix_html}"
            f"</article>"
        )

    badges = render_badge(f"{len(high_rows)} high", "pill-high")
    dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
    sec_html = (
        f'<section class="prio-overview-panel" id="top-priorities" aria-label="Top priorities"{dp}>'
        f'<div class="panel-head">'
        f'<span class="panel-title">Top Priorities</span>'
        f'<span class="badge-group">{badges}</span>'
        f"</div>"
        f'<div class="prio-list">{"".join(cards_html)}</div>'
        f"</section>"
    )
    return sec_html, sec_players


def _render_sub_section(
    slug: str,
    title: str,
    body_html: str,
    badges: list[tuple[str, str]],
    players: set[str],
    roster: RosterLookup | None = None,
) -> str:
    badges_html = "".join(render_badge(lbl, cls) for lbl, cls in badges)
    dp = f' data-players="|{"|".join(sorted(players))}|"' if players else ""
    ds = _specs_attr(players=players, roster=roster)
    return (
        f'<details class="sub-section" id="{esc(slug)}" data-default-open="false"{dp}{ds}>'
        f'<summary class="sub-summary">'
        f'<span class="chev" aria-hidden="true"></span>'
        f'<span class="sub-title">{esc(title)}</span>'
        f'<span class="badge-group">{badges_html}</span>'
        f"</summary>"
        f'<div class="sub-body">{body_html}</div>'
        f"</details>"
    )


def _cluster_deaths(rows: list[sqlite3.Row], window_s: float = 5.0) -> list[list[sqlite3.Row]]:
    """Group deaths occurring within `window_s` seconds inside the same pull."""
    clusters: list[list[sqlite3.Row]] = []
    for d in rows:
        fid = d["fight_id"]
        off = float(d["offset_s"] or 0.0)
        if clusters:
            cur = clusters[-1]
            c_fid = cur[0]["fight_id"]
            c_start = float(cur[0]["offset_s"] or 0.0)
            if fid == c_fid and abs(off - c_start) <= window_s:
                cur.append(d)
                continue
        clusters.append([d])
    return clusters


def _render_boss_drawer_bar(
    enc: sqlite3.Row,
    boss_page_slug: str | None = None,
) -> str:
    facts: list[str] = []

    if enc["kill_gap_hp"]:
        ex_lbl = "exact" if enc["kill_gap_exact_hp"] else "est."
        pct_s = f"{enc['best_hp_left_pct']:.2f}%" if enc["best_hp_left_pct"] is not None else "wipe"
        facts.append(
            f'<span class="boss-fact-chip tone-bad">'
            f'<strong>Kill-Gap (#{enc["best_fight_id"]}):</strong> {pct_s} · {ex_lbl} '
            f'<strong>{fmt_num(enc["kill_gap_hp"])} HP</strong> '
            f'(~{enc["kill_gap_s"]}s @ {fmt_num(enc["kill_gap_raid_boss_dps"])} DPS)'
            f"</span>"
        )

    best_dur = enc["best_duration_s"]
    med_dur = enc["median_kill_duration_s"]
    if best_dur and med_dur:
        ratio = float(best_dur) / float(med_dur) if float(med_dur) > 0 else 1.0
        p_tone = "warn" if ratio > 1.4 else ("good" if ratio <= 1.1 else "neutral")
        facts.append(
            f'<span class="boss-fact-chip tone-{p_tone}" title="Clean median: {esc(fmt_dur_s(med_dur))}">'
            f'Pace <strong>{esc(fmt_dur_s(best_dur))}</strong></span>'
        )

    deaths_n = int(enc["deaths"] or 0)
    if deaths_n > 0:
        early_n = int(enc["early_deaths"] or 0)
        d_tone = "bad" if early_n >= 5 else ("warn" if early_n > 0 else "neutral")
        bits = [f"<strong>{early_n}/{deaths_n}</strong> early"]
        cause_map = [
            ("avoidable_deaths", "avoid"),
            ("starved_deaths", "heal gap"),
            ("aggro_deaths", "aggro"),
            ("burst_deaths", "burst"),
            ("overwhelmed_deaths", "tank"),
            ("no_consume_slow_count", "no HS/pot"),
        ]
        for col, lbl in cause_map:
            cnt = int(enc[col] or 0)
            if cnt > 0:
                bits.append(f"{cnt} {lbl}")
        facts.append(f'<span class="boss-fact-chip tone-{d_tone}">{" · ".join(bits)}</span>')

    link_html = (
        f'<a class="btn btn-sm" href="../bosses/{esc(boss_page_slug)}.html">'
        f'Boss Progression &amp; Rules →</a>'
        if boss_page_slug
        else ""
    )
    if not facts and not link_html:
        return ""
    facts_html = f'<div class="boss-drawer-facts">{"".join(facts)}</div>' if facts else "<div></div>"
    return f'<div class="boss-drawer-bar">{facts_html}{link_html}</div>'


def _render_boss_pulls_strip(
    fights: list[sqlite3.Row],
    enc: sqlite3.Row,
    roster: RosterLookup,
    icons: IconCatalog,
    early_counts_by_fid: dict[int, int] | None = None,
) -> tuple[str, set[str]]:
    if len(fights) < 2:
        return "", set()
    best_fid = enc["best_fight_id"]
    early_map = early_counts_by_fid or {}
    chips: list[str] = []
    players: set[str] = set()
    for fl in fights:
        is_k = bool(fl["kill"])
        fid = fl["fight_id"]
        is_best_wipe = (not is_k) and best_fid is not None and fid == best_fid
        tone = "good" if is_k else ("gold" if is_best_wipe else "bad")
        if is_k:
            out_pill = render_badge("KILL", "pill-kill")
        else:
            hp_s = f"{fl['hp_left_pct']:.1f}%" if fl["hp_left_pct"] is not None else "wipe"
            out_pill = render_badge(hp_s, "pill-pct-left")
            if is_best_wipe:
                out_pill += render_badge("BEST", "pill-gold pill-mini")

        rp: set[str] = set()
        fd_list = _loads(fl["first_deaths_json"], [])
        d_rows: list[str] = []
        for fd in fd_list[:2]:
            pname = str(fd.get("player") or "").strip()
            if not pname:
                continue
            rp.add(pname)
            ab_nm = str(fd.get("ability") or "Unknown")
            ab_sid = icons.lookup_spell_id(ab_nm, encounter_id=enc["encounter_id"])
            ab_ic = icons.ability_icon_html(ab_nm, 13, title=None)
            if ab_ic and ab_sid:
                ab_ic = render_wowhead_spell_link(
                    ab_ic, ab_sid, cls="spell-link-icon", aria_label=ab_nm, fallback_tag="",
                )
            off_s = fmt_dur_s(fd.get("offset_s"))
            p_chip = render_player_chip(
                pname, roster, icons, size=13,
                role_override=fd.get("role"), cls_override=fd.get("class"),
            )
            row_title = f' title="{esc(ab_nm)} @{esc(off_s)}"' if not ab_sid else ""
            d_rows.append(
                f'<div class="boss-pull-death-row"{row_title}>'
                f'{p_chip}<span class="boss-pull-death-ab">{ab_ic}@{esc(off_s)}</span></div>'
            )
        early_cnt = max(int(early_map.get(int(fid), 0)), len(fd_list))
        extra_early = early_cnt - len(d_rows)
        if extra_early > 0:
            d_rows.append(
                f'<div class="boss-pull-death-more muted">+{extra_early} more early</div>'
            )
        deaths_html = (
            f'<div class="boss-pull-deaths">{"".join(d_rows)}</div>'
            if d_rows
            else '<div class="boss-pull-clean muted">No early deaths</div>'
        )
        players.update(rp)
        dp = f' data-players="|{"|".join(sorted(rp))}|"' if rp else ""
        ds = _specs_attr(players=rp, roster=roster)
        chips.append(
            f'<article class="boss-pull-chip tone-{tone} filterable-card"{dp}{ds}>'
            f'<div class="boss-pull-head">'
            f'<span class="boss-pull-id">#{fid}</span>'
            f'<span class="boss-pull-badges">{out_pill}</span>'
            f'<span class="boss-pull-dur">{esc(fmt_dur_s(fl["duration_s"]))}</span>'
            f"</div>"
            f"{deaths_html}"
            f"</article>"
        )
    return (
        f'<div class="boss-block">'
        f'<div class="boss-block-label">Pulls ({len(fights)})</div>'
        f'<div class="boss-pulls-strip">{"".join(chips)}</div>'
        f"</div>",
        players,
    )


def _render_boss_mechanics_cards(
    conn: sqlite3.Connection,
    code: str,
    eid: int,
    rule_row: sqlite3.Row | None,
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    flagged_mechs = conn.execute(
        """SELECT * FROM mechanics
           WHERE report_code = ? AND encounter_id = ? AND flagged = 1
           ORDER BY sort_order ASC""",
        (code, eid),
    ).fetchall()

    shred_raw = conn.execute(
        "SELECT * FROM tank_armor_shred WHERE report_code = ? AND encounter_id = ? ORDER BY tank_name, fight_id",
        (code, eid),
    ).fetchall()
    by_tank: dict[str, dict[str, Any]] = {}
    nt_hits_any: list[dict[str, Any]] = []
    for sr in shred_raw:
        tname = sr["tank_name"]
        if not nt_hits_any and sr["non_tank_hits_json"]:
            nt_hits_any = _loads(sr["non_tank_hits_json"], [])
        entry = by_tank.setdefault(tname, {
            "name": tname, "class": sr["tank_class"], "base": sr["baseline_armor"],
            "hits": 0, "dmg": 0, "min_armor": None, "total_melee": sr["total_melee_hits"], "fights": [],
        })
        if (sr["shredded_hits"] or 0) > 0:
            entry["hits"] += int(sr["shredded_hits"])
            entry["dmg"] += int(sr["shredded_dmg"] or 0)
            if sr["min_armor"] is not None:
                entry["min_armor"] = sr["min_armor"] if entry["min_armor"] is None else min(entry["min_armor"], sr["min_armor"])
            if sr["fight_id"]:
                entry["fights"].append(f"#{sr['fight_id']}({sr['shredded_hits']}x)")
    shred_with_hits = [v for v in by_tank.values() if v["hits"] > 0]

    if not flagged_mechs and not shred_with_hits:
        return "", set()

    cards: list[str] = []
    sec_players: set[str] = set()

    for m in flagged_mechs:
        ab_nm = m["ability_name"] or ""
        lbl = str(m["label"] or "")
        ratio_val = m["baseline_ratio"]
        is_inf = bool(m["ratio_is_inf"])
        is_bad = (
            is_inf
            or (ratio_val is not None and float(ratio_val) >= 2.0)
            or "AVOIDABLE" in lbl.upper()
            or "NT HIT" in lbl.upper()
        )
        tone = "bad" if is_bad else "warn"

        ab_title_html = render_ability_link(
            ab_nm, icons, encounter_id=eid, icon_size=18,
            label_html=f'<span class="boss-mech-name">{esc(ab_nm)}</span>',
            cls="boss-mech-title spell-link",
        )
        nt_tip = ""
        if m["base_nt_dpm"] or m["our_nt_dpm"]:
            nt_tip = f'Our {fmt_num(m["our_nt_dpm"])} NT/m vs Clean {fmt_num(m["base_nt_dpm"])} NT/m'
        t_attr = f' title="{esc(nt_tip)}"' if nt_tip else ""
        if is_inf:
            badge_html = f'<span class="pill pill-high"{t_attr}>NEW!</span>'
        elif ratio_val is not None and float(ratio_val) >= 1.5:
            p_cls = "pill-high" if float(ratio_val) >= 2.0 else "pill-med"
            badge_html = f'<span class="pill {p_cls}"{t_attr}>{float(ratio_val):.1f}x</span>'
        else:
            pill = mechanic_label_pill(lbl)
            badge_html = f'<span{t_attr}>{pill}</span>' if nt_tip else pill

        is_fault = (m["attribution_mode"] or "") == "fault"
        meta_bits: list[str] = []
        if is_fault:
            fc_tot = int(m["fault_count_total"] or 0)
            meta_bits.append(esc(_format_fault_count(
                fc_tot,
                m["fault_label_singular"] or "",
                m["fault_label_plural"] or "",
            )))
        meta_bits.append(f"{esc(_fmt_compact_num(m['total_raid_dmg']))} dmg")
        if is_fault and m["attributed_pulls"] and m["total_pulls"] and int(m["attributed_pulls"]) < int(m["total_pulls"]):
            meta_bits.append(f"Sampled {m['attributed_pulls']}/{m['total_pulls']} pulls")

        pos_html = f'<div class="boss-mech-pos muted">{esc(m["pos_note"])}</div>' if m["pos_note"] else ""

        card_players: set[str] = set()
        off_rows: list[str] = []
        for off in _loads(m["top_offenders_json"], [])[:4]:
            oname = str(off.get("name") or "").strip()
            if not oname:
                continue
            card_players.add(oname)
            p_chip = render_player_chip(
                oname, roster, icons, size=14,
                role_override=off.get("role"), cls_override=off.get("class"),
            )
            if is_fault and off.get("metric_label"):
                f_tip = _fault_tooltip(
                    int(off.get("victims_total") or 0),
                    int(off.get("raid_dmg_caused") or 0),
                    off.get("avg_distance_yd"),
                )
                ft_attr = f' title="{esc(f_tip)}"' if f_tip else ""
                val_html = f'<span class="boss-mech-off-val"{ft_attr}>{render_metric_label_html(off["metric_label"])}</span>'
            else:
                val_html = f'<span class="boss-mech-off-val">{esc(_fmt_compact_num(off.get("total")))}</span>'
            off_rows.append(f'<div class="boss-mech-off-row">{p_chip}{val_html}</div>')

        off_html = f'<div class="boss-mech-offenders">{"".join(off_rows)}</div>' if off_rows else ""
        sec_players.update(card_players)
        dp = f' data-players="|{"|".join(sorted(card_players))}|"' if card_players else ""
        ds = _specs_attr(players=card_players, roster=roster)
        cards.append(
            f'<article class="boss-mech-card tone-{tone} filterable-card"{dp}{ds}>'
            f'<div class="boss-mech-head">'
            f"{ab_title_html}"
            f"{badge_html}"
            f"</div>"
            f'<div class="boss-mech-meta">{" · ".join(meta_bits)}</div>'
            f"{pos_html}"
            f"{off_html}"
            f"</article>"
        )

    if shred_with_hits:
        ts_ab = (rule_row["tank_swap_ability"] if rule_row else "") or "Armor Shred"
        ts_title_html = render_ability_link(
            ts_ab, icons, encounter_id=eid, icon_size=18,
            label_html=f'<span class="boss-mech-name">Tank Swap · {esc(ts_ab)}</span>',
            cls="boss-mech-title spell-link",
        )
        total_shred = sum(int(v["hits"]) for v in shred_with_hits)
        sh_players: set[str] = set()
        sh_rows: list[str] = []
        for v in sorted(shred_with_hits, key=lambda x: -x["hits"]):
            tname = v["name"]
            sh_players.add(tname)
            p_chip = render_player_chip(tname, roster, icons, size=14, role_override="tank", cls_override=v["class"])
            f_txt = ", ".join(v["fights"])
            sh_rows.append(
                f'<div class="boss-mech-off-row">{p_chip}'
                f'<span class="boss-mech-off-val">'
                f'<span class="flag-bad">{v["hits"]}/{v["total_melee"]}</span>'
                f' <span class="muted">min {fmt_num(v["min_armor"])}</span>'
                + (f' <span class="muted">{esc(f_txt)}</span>' if f_txt else "")
                + "</span></div>"
            )
        nt_html = ""
        if nt_hits_any:
            nt_chips: list[str] = []
            for h in nt_hits_any[:4]:
                nm = str(h.get("name") or "").strip()
                if nm:
                    sh_players.add(nm)
                    nt_chips.append(render_player_chip(nm, roster, icons, size=13, suffix=f" ({h.get('pulls', 1)}p)"))
            if nt_chips:
                nt_html = f'<div class="boss-mech-pos muted">Non-tanks hit: {" ".join(nt_chips)}</div>'
        sec_players.update(sh_players)
        dp = f' data-players="|{"|".join(sorted(sh_players))}|"' if sh_players else ""
        ds = _specs_attr(players=sh_players, roster=roster)
        cards.append(
            f'<article class="boss-mech-card tone-bad filterable-card"{dp}{ds}>'
            f'<div class="boss-mech-head">'
            f"{ts_title_html}"
            f'{render_badge(f"{total_shred} shredded", "pill-high")}'
            f"</div>"
            f"{nt_html}"
            f'<div class="boss-mech-offenders">{"".join(sh_rows)}</div>'
            f"</article>"
        )

    return (
        f'<div class="boss-block">'
        f'<div class="boss-block-label">Flagged Mechanics</div>'
        f'<div class="boss-mech-grid">{"".join(cards)}</div>'
        f"</div>",
        sec_players,
    )


_DISPEL_SCHOOL_PILL = {
    "Magic": "pill-blue",
    "Curse": "pill-spread",
    "Poison": "pill-kill",
    "Disease": "pill-med",
}


def _has_dispel_tables(conn: sqlite3.Connection) -> bool:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name IN ('dispel_summary', 'dispel_participants')"
    ).fetchall()
    return len(rows) == 2


def _dispel_school_pill(school: str) -> str:
    sch = (school or "").strip()
    if not sch:
        return ""
    tok = sch.split("/")[0].strip()
    cls = _DISPEL_SCHOOL_PILL.get(tok, "pill-neutral")
    return render_badge(sch, cls)


def _dispel_mode_pill(mode: str) -> str:
    if mode == "controlled":
        return (
            '<span class="pill pill-spread" '
            'title="Assigned/timed dispel — non-dispellers are not flagged">'
            "Controlled</span>"
        )
    return (
        '<span class="pill pill-blue" '
        'title="All capable non-tank classes expected to help">'
        "All Capable</span>"
    )


def _render_dispel_card_html(
    ds_row: sqlite3.Row,
    participants: list[sqlite3.Row],
    roster: RosterLookup,
    icons: IconCatalog,
    *,
    boss_header_html: str = "",
    compact: bool = False,
    is_tank_only: bool = False,
) -> tuple[str, set[str]]:
    ab_nm = ds_row["ability_name"] or ""
    eid = int(ds_row["encounter_id"])
    sch = ds_row["school"] or ""
    mode = ds_row["mode"] or "all_capable"
    apps = int(ds_row["applications"] or 0)
    disp = int(ds_row["dispels"] or 0)
    med = ds_row["median_delay_s"]
    fast_cnt = int(ds_row["too_fast_count"] or 0)
    slow_cnt = int(ds_row["too_slow_count"] or 0)
    tf = float(ds_row["too_fast_s"] or 0.0)
    ts = float(ds_row["too_slow_s"] or 0.0)

    head_left = boss_header_html if boss_header_html else render_ability_link(
        ab_nm, icons, encounter_id=eid, icon_size=16,
        label_html=f'<span class="boss-mech-name">{esc(ab_nm)}</span>',
        cls="boss-mech-title spell-link",
    )
    tank_pill = '<span class="pill pill-neutral" title="Tank-only debuff">Tank</span>' if is_tank_only else ""
    head_right = f'<span class="dispel-card-pills">{tank_pill}{_dispel_school_pill(sch)}{_dispel_mode_pill(mode)}</span>'

    stats_bits = [f"<span><strong>{apps}</strong> apps</span>", f"<span><strong>{disp}</strong> disp</span>"]
    if med is not None:
        stats_bits.append(f"<span><strong>{float(med):.1f}s</strong> med</span>")
    if fast_cnt > 0 and tf > 0:
        stats_bits.append(f'<span class="flag-bad"><strong>{fast_cnt}</strong> fast &lt;{tf:g}s</span>')
    if slow_cnt > 0 and ts > 0:
        stats_bits.append(f'<span class="flag-warn"><strong>{slow_cnt}</strong> slow &gt;{ts:g}s</span>')

    active_disp = [p for p in participants if int(p["dispels"] or 0) > 0]
    if any((p["status"] or "") == "praise" for p in active_disp):
        stats_bits.append('<span class="muted" title="Standout dispeller">★ standout</span>')
    bozo = [p for p in participants if (p["status"] or "") == "bozo"]
    low = [p for p in participants if (p["status"] or "") == "low"]
    card_players: set[str] = set()

    bars_html = ""
    if active_disp:
        limit = 4 if compact else 8
        shown_disp = list(active_disp[:limit])
        shown_names = {p["player_name"] for p in shown_disp}
        for p in active_disp[limit:]:
            if (p["status"] or "") in ("low", "bozo") and p["player_name"] not in shown_names:
                shown_disp.append(p)
                shown_names.add(p["player_name"])
        max_d = max(int(p["dispels"] or 0) for p in active_disp) or 1
        bar_rows: list[str] = []
        for p in shown_disp:
            pnm = p["player_name"]
            card_players.add(pnm)
            cnt = int(p["dispels"] or 0)
            fcnt = int(p["fast_dispels"] or 0)
            st = p["status"] or "ok"
            cls_low = (p["class"] or roster.cls(pnm) or "").lower()
            cls_mod = f"cls-bar-{cls_low}" if cls_low in CLASS_NAMES else "cls-bar-default"
            pw = max(0.0, min(100.0, cnt / max_d * 100.0))
            p_chip = render_player_chip(
                pnm, roster, icons, size=13,
                role_override=p["role"], cls_override=p["class"], spec_override=p["spec"],
            )
            tag_html = ""
            if st == "praise":
                tag_html = '<span class="pill pill-ok pill-mini" title="Standout dispeller">★</span>'
            elif st == "bozo" and fcnt > 0:
                tag_html = f'<span class="pill pill-high pill-mini">{fcnt}x &lt;{tf:g}s</span>'
            elif fcnt > 0 and tf > 0:
                tag_html = f'<span class="pill pill-med pill-mini">{fcnt}x fast</span>'
            elif st == "low":
                tag_html = '<span class="pill pill-med pill-mini">low</span>'
            dp_row = f' data-players="|{esc(pnm)}|"'
            ds_row_attr = _specs_attr(players={pnm}, roster=roster)
            bar_rows.append(
                f'<div class="boss-meter-row boss-dispel-bar {cls_mod} filterable-card"{dp_row}{ds_row_attr}>'
                f'<span class="boss-meter-fill" style="width:{pw:.1f}%"></span>'
                f'<div class="boss-meter-inner">'
                f'<span class="boss-meter-left">{p_chip}{tag_html}</span>'
                f'<span class="boss-meter-right"><span class="boss-meter-val">{cnt}</span></span>'
                f"</div></div>"
            )
        if len(active_disp) > len(shown_disp):
            bar_rows.append(
                f'<div class="debuff-caster-more muted">+{len(active_disp) - len(shown_disp)} more</div>'
            )
        bars_html = f'<div class="boss-dispel-bar-list">{"".join(bar_rows)}</div>'

    flags_rows: list[str] = []
    if mode == "all_capable":
        zero_bozo = [p for p in bozo if int(p["dispels"] or 0) == 0]
        if zero_bozo:
            z_chips: list[str] = []
            for p in zero_bozo:
                pnm = p["player_name"]
                card_players.add(pnm)
                chip = render_player_chip(
                    pnm, roster, icons, size=13,
                    role_override=p["role"], cls_override=p["class"], spec_override=p["spec"],
                )
                z_chips.append(f'<span class="dispel-tag-chip is-bad">{chip}</span>')
            flags_rows.append(
                f'<div class="boss-dispel-bozo"><span class="dispel-flag-lbl flag-bad">Bozo (0)</span>'
                f'<div class="dispel-chip-list">{"".join(z_chips)}</div></div>'
            )
        if low:
            l_chips: list[str] = []
            for p in low:
                pnm = p["player_name"]
                card_players.add(pnm)
                det = p["detail"] or f"{p['dispels']} low"
                chip = render_player_chip(
                    pnm, roster, icons, size=13,
                    role_override=p["role"], cls_override=p["class"], spec_override=p["spec"],
                )
                l_chips.append(f'<span class="dispel-tag-chip is-warn" title="{esc(det)}">{chip}<span class="dispel-chip-val">{esc(det)}</span></span>')
            flags_rows.append(
                f'<div class="boss-dispel-bozo"><span class="dispel-flag-lbl flag-warn">Low</span>'
                f'<div class="dispel-chip-list">{"".join(l_chips)}</div></div>'
            )
    elif bozo:
        f_chips: list[str] = []
        for p in bozo:
            pnm = p["player_name"]
            card_players.add(pnm)
            det = p["detail"] or "fast"
            chip = render_player_chip(
                pnm, roster, icons, size=13,
                role_override=p["role"], cls_override=p["class"], spec_override=p["spec"],
            )
            f_chips.append(f'<span class="dispel-tag-chip is-bad" title="Dispelled too fast">{chip}<span class="dispel-chip-val">{esc(det)}</span></span>')
        flags_rows.append(
            f'<div class="boss-dispel-bozo"><span class="dispel-flag-lbl flag-bad">Too Fast</span>'
            f'<div class="dispel-chip-list">{"".join(f_chips)}</div></div>'
        )

    dp = f' data-players="|{"|".join(sorted(card_players))}|"' if card_players else ""
    ds = _specs_attr(players=card_players, roster=roster)
    card_html = (
        f'<article class="boss-dispel-card filterable-card"{dp}{ds}>'
        f'<div class="boss-mech-head">{head_left}{head_right}</div>'
        f'<div class="boss-mech-meta">{" · ".join(stats_bits)}</div>'
        f"{bars_html}"
        f'{"".join(flags_rows)}'
        f"</article>"
    )
    return card_html, card_players


def _render_boss_dispels_block(
    conn: sqlite3.Connection,
    code: str,
    eid: int,
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    if not _has_dispel_tables(conn):
        return "", set()
    sum_rows = conn.execute(
        """SELECT * FROM dispel_summary
           WHERE report_code = ? AND encounter_id = ?
           ORDER BY bozo_count DESC, applications DESC, ability_name ASC""",
        (code, eid),
    ).fetchall()
    if not sum_rows:
        return "", set()
    parts_by_ab: dict[str, list[sqlite3.Row]] = {}
    for pr in conn.execute(
        """SELECT * FROM dispel_participants
           WHERE report_code = ? AND encounter_id = ?
           ORDER BY dispels DESC, LOWER(player_name) ASC""",
        (code, eid),
    ).fetchall():
        parts_by_ab.setdefault(pr["ability_name"], []).append(pr)

    tank_only_abs = {
        str(mr["ability_name"] or "").strip().lower()
        for mr in conn.execute(
            "SELECT ability_name FROM mechanic_rules WHERE encounter_id = ? AND classification = 'tank_only'",
            (eid,),
        ).fetchall()
    }
    cards: list[str] = []
    players: set[str] = set()
    for sr in sum_rows:
        ab_nm_s = sr["ability_name"] or ""
        chtml, cp = _render_dispel_card_html(
            sr, parts_by_ab.get(ab_nm_s, []), roster, icons,
            is_tank_only=(ab_nm_s.strip().lower() in tank_only_abs),
        )
        cards.append(chtml)
        players.update(cp)
    grid_cls = "boss-dispel-grid is-single" if len(cards) == 1 else "boss-dispel-grid"
    return (
        f'<div class="boss-block">'
        f'<div class="boss-block-label">Dispels</div>'
        f'<div class="{grid_cls}">{"".join(cards)}</div>'
        f"</div>",
        players,
    )


def _render_boss_performance_block(
    conn: sqlite3.Connection,
    code: str,
    enc: sqlite3.Row,
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    eid = enc["encounter_id"]
    perf_rows = conn.execute(
        "SELECT * FROM player_performance WHERE report_code = ? AND encounter_id = ?",
        (code, eid),
    ).fetchall()
    ts_rows = conn.execute(
        "SELECT * FROM tank_survivability WHERE report_code = ? AND encounter_id = ? ORDER BY dmg_taken DESC",
        (code, eid),
    ).fetchall()
    hd_rows = conn.execute(
        "SELECT * FROM healer_details WHERE report_code = ? AND encounter_id = ? ORDER BY overall_hps DESC",
        (code, eid),
    ).fetchall()
    if not (perf_rows or ts_rows or hd_rows):
        return "", set()

    def _parse_badge_html(r: sqlite3.Row | None) -> str:
        if r is None:
            return ""
        if r["rank_pct"] is not None:
            rp = int(r["rank_pct"])
            has_br = r["bracket_pct"] is not None
            txt = f"{rp}" if not has_br else f"{rp} ({r['bracket_pct']})"
            ptip = "WCL All-Star Parse % (iLvl Bracket %)" if has_br else "WCL All-Star Parse %"
            return f'<span class="parse-val {wcl_parse_class(rp)}" title="{ptip}">{esc(txt)}</span>'
        if r["bench_pct"] is not None:
            bp = round(float(r["bench_pct"]))
            return f'<span class="parse-val {wcl_parse_class(bp)}" title="Compared to Top-50 baseline">{bp}% T50</span>'
        return ""

    players: set[str] = set()
    sub_parts: list[str] = []

    # DPS meters (2-column Details!-style bars)
    dps_rows = sorted([r for r in perf_rows if r["role"] == "dps"], key=lambda r: -(r["best_dps"] or 0))
    if dps_rows:
        max_dps = max(float(r["best_dps"] or 0) for r in dps_rows) or 1.0
        meter_items: list[str] = []
        for r in dps_rows:
            pname = r["player_name"]
            players.add(pname)
            cls_low = (r["class"] or roster.cls(pname) or "").lower()
            cls_mod = f"cls-bar-{cls_low}" if cls_low in CLASS_NAMES else "cls-bar-default"
            dps_val = float(r["best_dps"] or 0)
            pct_w = max(0.0, min(100.0, dps_val / max_dps * 100.0))

            tip_parts: list[str] = []
            if r["boss_dps"] is not None:
                tip_parts.append(f"Boss {r['boss_dps']:.0f}")
            if r["add_dps"] is not None and float(r["add_dps"]) > 0:
                tip_parts.append(f"Add {r['add_dps']:.0f}")
            if r["ilvl"]:
                tip_parts.append(f"iLvl {r['ilvl']}")
            if r["active_pct"] is not None:
                act_s = f"Active {r['active_pct']:.0f}%"
                if r["alive_pct"] is not None:
                    act_s += f" (Alive {r['alive_pct']:.0f}%)"
                tip_parts.append(act_s)
            if r["cpm"] is not None:
                tip_parts.append(f"{r['cpm']:.1f} CPM")
            tip_attr = f' title="{esc(" · ".join(tip_parts))}"' if tip_parts else ""

            flag_html = ""
            if r["flags"]:
                non_parse_flags = [
                    f.strip() for f in str(r["flags"]).split(";")
                    if f.strip() and not re.match(r"^parse\s+\d+", f.strip(), re.IGNORECASE)
                ]
                if non_parse_flags:
                    flag_html = f'<span class="boss-flag-chip">{esc(non_parse_flags[0])}</span>'

            p_chip = render_player_chip(
                pname, roster, icons, size=14,
                role_override="dps", cls_override=r["class"], spec_override=r["spec"],
            )
            parse_html = _parse_badge_html(r)
            dp = f' data-players="|{esc(pname)}|"'
            ds = _specs_attr(players={pname}, roster=roster)
            meter_items.append(
                f'<div class="boss-meter-row {cls_mod} filterable-card"{dp}{ds}{tip_attr}>'
                f'<span class="boss-meter-fill" style="width:{pct_w:.1f}%"></span>'
                f'<div class="boss-meter-inner">'
                f'<span class="boss-meter-left">{p_chip}{flag_html}</span>'
                f'<span class="boss-meter-right">{parse_html}<span class="boss-meter-val">{dps_val:.0f}</span></span>'
                f"</div></div>"
            )
        sub_parts.append(
            '<div class="boss-meter-col-head"><span>DPS</span><span>Parse (iLvl) · Best DPS</span></div>'
            f'<div class="boss-meter-grid">{"".join(meter_items)}</div>'
        )

    # Merged Tank cards
    tank_perf_map = {r["player_name"]: r for r in perf_rows if r["role"] == "tank"}
    ts_map = {r["tank_name"]: r for r in ts_rows}
    tank_names = list(dict.fromkeys([r["tank_name"] for r in ts_rows] + [r["player_name"] for r in sorted(tank_perf_map.values(), key=lambda x: -(x["best_dps"] or 0))]))
    if tank_names:
        t_cards: list[str] = []
        for tname in tank_names:
            players.add(tname)
            tp = tank_perf_map.get(tname)
            ts = ts_map.get(tname)
            t_cls = (ts["class"] if ts else None) or (tp["class"] if tp else None)
            t_spec = (ts["spec"] if ts else None) or (tp["spec"] if tp else None)
            flags = _loads(ts["flags_json"], []) if ts else []
            tone = "bad" if flags else "good"
            if ts is not None:
                st_pill = render_badge(f"{len(flags)} alert", "pill-high") if flags else render_badge("OK", "pill-ok")
            else:
                st_pill = ""
            dps_s = f'<span class="boss-role-val">{tp["best_dps"]:.0f} DPS</span>' if (tp and tp["best_dps"] is not None) else ""
            stats: list[str] = []
            if ts is not None:
                if ts["melee_mit_pct"] is not None:
                    stats.append(f'<span class="boss-stat-chip">Mit <strong>{ts["melee_mit_pct"]:.0f}%</strong></span>')
                if ts["coverage_pct"] is not None:
                    c_cls = " is-warn" if float(ts["coverage_pct"]) < 80.0 else ""
                    stats.append(f'<span class="boss-stat-chip{c_cls}">Cov <strong>{ts["coverage_pct"]:.0f}%</strong></span>')
                if ts["dmg_taken"] is not None:
                    htip = f' title="Heal Recv: {fmt_num(ts["heal_received"])}"' if ts["heal_received"] is not None else ""
                    stats.append(f'<span class="boss-stat-chip"{htip}>Dmg <strong>{esc(_fmt_compact_num(ts["dmg_taken"]))}</strong></span>')
                if int(ts["melee_crits"] or 0) > 0:
                    stats.append(f'<span class="boss-stat-chip is-bad">{ts["melee_crits"]} crit</span>')
                if int(ts["melee_crushes"] or 0) > 0:
                    stats.append(f'<span class="boss-stat-chip is-warn">{ts["melee_crushes"]} crush</span>')
            elif tp is not None:
                p_html = _parse_badge_html(tp)
                if p_html:
                    stats.append(f'<span class="boss-stat-chip">Parse {p_html}</span>')
                if tp["active_pct"] is not None:
                    stats.append(f'<span class="boss-stat-chip">Active <strong>{tp["active_pct"]:.0f}%</strong></span>')
            flags_html = (
                f'<div class="boss-role-flags">{"".join(f"<span class=\"boss-role-flag-item\">{highlight_tag(f)}</span>" for f in flags)}</div>'
                if flags
                else ""
            )
            p_chip = render_player_chip(
                tname, roster, icons, size=14,
                role_override="tank", cls_override=t_cls, spec_override=t_spec,
            )
            dp = f' data-players="|{esc(tname)}|"'
            ds = _specs_attr(players={tname}, roster=roster)
            t_cards.append(
                f'<article class="boss-role-card tone-{tone} filterable-card"{dp}{ds}>'
                f'<div class="boss-role-head">{p_chip}<span class="boss-meter-right">{dps_s}{st_pill}</span></div>'
                + (f'<div class="boss-role-stats">{"".join(stats)}</div>' if stats else "")
                + flags_html
                + "</article>"
            )
        sub_parts.append(f'<div class="boss-sub-label">Tanks</div><div class="boss-role-grid boss-tank-grid">{"".join(t_cards)}</div>')

    # Merged Healer cards
    heal_perf_map = {r["player_name"]: r for r in perf_rows if r["role"] == "healer"}
    hd_map = {r["player_name"]: r for r in hd_rows}
    healer_names = list(set(heal_perf_map.keys()) | set(hd_map.keys()))
    if healer_names:
        def _healer_hps(nm: str) -> float:
            hp = heal_perf_map.get(nm)
            hd = hd_map.get(nm)
            if hp and hp["best_hps"] is not None:
                return float(hp["best_hps"])
            if hd and hd["best_hps"] is not None:
                return float(hd["best_hps"])
            if hd and hd["overall_hps"] is not None:
                return float(hd["overall_hps"])
            return 0.0

        healer_names.sort(key=_healer_hps, reverse=True)
        max_hps = max(_healer_hps(nm) for nm in healer_names) or 1.0
        h_cards: list[str] = []
        for hname in healer_names:
            players.add(hname)
            hp = heal_perf_map.get(hname)
            hd = hd_map.get(hname)
            h_cls = (hd["class"] if hd else None) or (hp["class"] if hp else None)
            h_spec = (hd["spec"] if hd else None) or (hp["spec"] if hp else None)
            hps_val = _healer_hps(hname)
            bar_pct = max(0.0, min(100.0, hps_val / max_hps * 100.0))
            parse_html = _parse_badge_html(hp)
            stats = []
            oh = (hd["overheal_pct"] if hd and hd["overheal_pct"] is not None else (hp["overheal_pct"] if hp else None))
            if oh is not None:
                oh_cls = " is-warn" if float(oh) >= 45.0 else ""
                stats.append(f'<span class="boss-stat-chip{oh_cls}">OH <strong>{float(oh):.0f}%</strong></span>')
            if hd and hd["tank_share_pct"] is not None:
                stats.append(f'<span class="boss-stat-chip">Tank <strong>{hd["tank_share_pct"]:.0f}%</strong></span>')
            dispels = int((hd["dispels"] if hd and hd["dispels"] is not None else (hp["dispels"] if hp else 0)) or 0)
            if dispels > 0:
                dtip = f' title="Schools: {esc(hd["dispel_schools"])}"' if (hd and hd["dispel_schools"]) else ""
                stats.append(f'<span class="boss-stat-chip"{dtip}><strong>{dispels}</strong> disp</span>')
            if hd and hd["mana_min_pct"] is not None:
                m_cls = " is-warn" if float(hd["mana_min_pct"]) < 15.0 else ""
                mtip = f' title="Min {hd["mana_min_pct"]:.0f}% / Med {hd["mana_med_pct"]:.0f}%"' if hd["mana_med_pct"] is not None else ""
                stats.append(f'<span class="boss-stat-chip{m_cls}"{mtip}>Mana <strong>{hd["mana_min_pct"]:.0f}%</strong></span>')
            if hd and int(hd["triage_attempts"] or 0) > 0:
                tr_tip = f' title="{fmt_num(hd["triage_healing"])} triage healing"'
                stats.append(f'<span class="boss-stat-chip"{tr_tip}>Triage <strong>{hd["triage_attempts"]}x</strong></span>')

            p_chip = render_player_chip(
                hname, roster, icons, size=14,
                role_override="healer", cls_override=h_cls, spec_override=h_spec,
            )
            dp = f' data-players="|{esc(hname)}|"'
            ds = _specs_attr(players={hname}, roster=roster)
            h_cards.append(
                f'<article class="boss-role-card tone-good filterable-card"{dp}{ds}>'
                f'<div class="boss-role-head">{p_chip}<span class="boss-meter-right">{parse_html}<span class="boss-role-val">{hps_val:.0f} HPS</span></span></div>'
                f'<div class="debuff-bar tone-good"><div class="debuff-bar-fill" style="width:{bar_pct:.1f}%"></div></div>'
                + (f'<div class="boss-role-stats">{"".join(stats)}</div>' if stats else "")
                + "</article>"
            )
        sub_parts.append(f'<div class="boss-sub-label">Healers</div><div class="boss-role-grid boss-healer-grid">{"".join(h_cards)}</div>')

    bf = enc["best_fight_id"]
    pulls_n = int(enc["pulls"] or 0)
    lbl = f"Performance · Best Pull #{bf}" if (bf and pulls_n >= 2) else "Performance"
    return (
        f'<div class="boss-block">'
        f'<div class="boss-block-label">{esc(lbl)}</div>'
        f'{"".join(sub_parts)}'
        f"</div>",
        players,
    )


def _render_death_cards(
    rows: list[sqlite3.Row],
    roster: RosterLookup,
    icons: IconCatalog,
    limit: int | None = None,
) -> tuple[str, set[str]]:
    clusters = _cluster_deaths(rows)
    shown = clusters[:limit] if limit else clusters
    rem = max(0, len(clusters) - len(shown))
    cards: list[str] = []
    players: set[str] = set()

    for cluster in shown:
        if len(cluster) == 1:
            d = cluster[0]
            rp: set[str] = set()
            pname = d["player_name"]
            rp.add(pname)
            p_chip = render_player_chip(
                pname, roster, icons, size=14,
                role_override=d["role"], cls_override=d["player_class"],
                spec_override=d["spec"],
            )
            danger_s = f'<span class="death-danger muted">{d["danger_s"]:.1f}s</span>' if d["danger_s"] is not None else ""
            tags = [t for t in _loads(d["tags_json"], []) if t]
            has_hs_tag = any("hs/pot" in str(t).lower() for t in tags)
            tag_bits = [f'<span class="death-tag-item">{highlight_tag(t)}</span>' for t in tags[:3]]
            d_eid = int(d["encounter_id"]) if "encounter_id" in d.keys() and d["encounter_id"] is not None else None
            if d["survival_consume"]:
                sc_list = [s.strip() for s in str(d["survival_consume"]).split(",") if s.strip()]
                if sc_list:
                    sc_nm = sc_list[0]
                    sc_cid = icons.lookup_item_id(None, sc_nm)
                    sc_sid = None if sc_cid else icons.lookup_spell_id(sc_nm)
                    sc_ic = icons.ability_icon_html(sc_nm, 13, title=None if (sc_cid or sc_sid) else d["survival_consume"])
                    if sc_cid:
                        tag_bits.append(render_wowhead_item_link(
                            f"{sc_ic}{esc(sc_nm)}", sc_cid, cls="boss-stat-chip item-link", aria_label=sc_nm, fallback_tag="",
                        ))
                    elif sc_sid:
                        tag_bits.append(render_wowhead_spell_link(
                            f"{sc_ic}{esc(sc_nm)}", sc_sid, cls="boss-stat-chip spell-link", aria_label=sc_nm, fallback_tag="",
                        ))
                    else:
                        tag_bits.append(f'<span class="boss-stat-chip">{sc_ic}{esc(sc_nm)}</span>')
            elif (d["danger_s"] or 0) >= 3.0 and not has_hs_tag:
                tag_bits.append('<span class="boss-stat-chip is-warn">no HS/pot</span>')

            dmg_abs = _loads(d["damage_abilities_json"], [])
            if dmg_abs:
                f_bits = []
                for a in dmg_abs[:3]:
                    anm = a.get("name") or ""
                    ab_link = render_ability_link(
                        anm, icons, encounter_id=d_eid, icon_size=13,
                        label_html=f"<span>{esc(anm)}</span>",
                        cls="spell-link icon-inline",
                    )
                    f_bits.append(
                        f'<span class="icon-inline nowrap">{ab_link}'
                        f'<strong>{esc(_fmt_compact_num(a.get("total")))}</strong></span>'
                    )
                fatal_html = '<span class="death-fatal">' + " + ".join(f_bits) + "</span>"
            else:
                fatal_html = f'<span class="death-fatal">{esc(d["fatal_chain"] or "-")}</span>'

            htot = int(d["healing_total"] or 0)
            if htot <= 0:
                heal_html = '<span class="death-heal"><span class="flag-bad">Healed 0</span></span>'
            else:
                h_chips: list[str] = []
                for hs in _loads(d["heal_sources_json"], [])[:2]:
                    hname = hs.get("name") or ""
                    if hname:
                        rp.add(hname)
                        h_chips.append(render_player_chip(
                            hname, roster, icons, size=13,
                            role_override=hs.get("role"), cls_override=hs.get("class"),
                        ))
                h_tail = f' {" ".join(h_chips)}' if h_chips else ""
                heal_html = f'<span class="death-heal">Healed <strong>{esc(_fmt_compact_num(htot))}</strong>{h_tail}</span>'

            players.update(rp)
            dp = f' data-players="|{"|".join(sorted(rp))}|"'
            ds = _specs_attr(players=rp, roster=roster)
            cards.append(
                f'<article class="death-card filterable-card"{dp}{ds}>'
                f'<div class="death-card-head">'
                f'<span class="death-pull-ref">#{d["fight_id"]} @{esc(fmt_dur_s(d["offset_s"]))}</span>'
                f'{p_chip}{danger_s}'
                f'<span class="death-tags">{"".join(tag_bits)}</span>'
                f"</div>"
                f'<div class="death-card-body">{fatal_html}{heal_html}</div>'
                f"</article>"
            )
            continue

        # Wipe-trigger death cluster (>= 2 deaths within 5s in same pull)
        rp = set()
        fid = cluster[0]["fight_id"]
        t_start = min(float(x["offset_s"] or 0.0) for x in cluster)
        t_end = max(float(x["offset_s"] or 0.0) for x in cluster)
        time_lbl = f"@{fmt_dur_s(t_start)}" if int(t_start) == int(t_end) else f"@{fmt_dur_s(t_start)}–{fmt_dur_s(t_end)}"

        p_chips: list[str] = []
        ab_totals: dict[str, int] = {}
        htot = 0
        no_pot_cnt = 0
        tags_seen: list[str] = []
        for d in cluster:
            pname = d["player_name"]
            rp.add(pname)
            p_chips.append(render_player_chip(
                pname, roster, icons, size=13,
                role_override=d["role"], cls_override=d["player_class"], spec_override=d["spec"],
            ))
            for a in _loads(d["damage_abilities_json"], [])[:3]:
                anm = a.get("name") or ""
                if anm:
                    ab_totals[anm] = ab_totals.get(anm, 0) + int(a.get("total") or 0)
            htot += int(d["healing_total"] or 0)
            for hs in _loads(d["heal_sources_json"], [])[:2]:
                if hs.get("name"):
                    rp.add(hs["name"])
            if not d["survival_consume"] and (d["danger_s"] or 0) >= 3.0:
                no_pot_cnt += 1
            for t in _loads(d["tags_json"], []):
                if t and t not in tags_seen:
                    tags_seen.append(t)

        c_eid = int(cluster[0]["encounter_id"]) if "encounter_id" in cluster[0].keys() and cluster[0]["encounter_id"] is not None else None
        f_bits = []
        for anm, atot in sorted(ab_totals.items(), key=lambda kv: -kv[1])[:3]:
            ab_link = render_ability_link(
                anm, icons, encounter_id=c_eid, icon_size=13,
                label_html=f"<span>{esc(anm)}</span>",
                cls="spell-link icon-inline",
            )
            f_bits.append(
                f'<span class="icon-inline nowrap">{ab_link}'
                f'<strong>{esc(_fmt_compact_num(atot))}</strong></span>'
            )
        fatal_html = (
            '<span class="death-fatal">' + " + ".join(f_bits) + "</span>"
            if f_bits
            else '<span class="death-fatal muted">burst cluster</span>'
        )
        heal_bits = (
            ['<span class="flag-bad">Healed 0</span>']
            if htot <= 0
            else [f'Healed <strong>{esc(_fmt_compact_num(htot))}</strong>']
        )
        if no_pot_cnt:
            heal_bits.append(f'<span class="flag-warn">{no_pot_cnt}/{len(cluster)} no HS/pot</span>')
        heal_html = f'<span class="death-heal">{" · ".join(heal_bits)}</span>'
        tag_bits = [f'<span class="death-tag-item">{highlight_tag(t)}</span>' for t in tags_seen[:3]]

        players.update(rp)
        dp = f' data-players="|{"|".join(sorted(rp))}|"'
        ds = _specs_attr(players=rp, roster=roster)
        cards.append(
            f'<article class="death-card death-cluster-row filterable-card"{dp}{ds}>'
            f'<div class="death-card-head">'
            f'<span class="death-pull-ref">#{fid} {esc(time_lbl)}</span>'
            f'<span class="pill pill-high">{len(cluster)} deaths</span>'
            f'<span class="death-cluster-players">{" ".join(p_chips)}</span>'
            f'<span class="death-tags">{"".join(tag_bits)}</span>'
            f"</div>"
            f'<div class="death-card-body">{fatal_html}{heal_html}</div>'
            f"</article>"
        )

    more_html = f'<div class="debuff-caster-more muted">+{rem} more late death event(s)</div>' if rem else ""
    return f'<div class="death-card-list">{"".join(cards)}</div>{more_html}', players


def _render_boss_deep_dive_body(
    conn: sqlite3.Connection,
    code: str,
    enc: sqlite3.Row,
    boss_slug: str,
    roster: RosterLookup,
    icons: IconCatalog,
    boss_annotations: list[sqlite3.Row],
    boss_page_slug: str | None = None,
) -> tuple[str, set[str]]:
    eid = int(enc["encounter_id"])
    sec_players: set[str] = set()
    blocks: list[str] = []

    bar_html = _render_boss_drawer_bar(enc, boss_page_slug=boss_page_slug)
    if bar_html:
        blocks.append(bar_html)

    if boss_annotations:
        ann_html, ann_p = render_annotations_block(boss_annotations, roster, icons)
        blocks.append(ann_html)
        sec_players.update(ann_p)

    # Pulls strip (>= 2 pulls)
    fights = conn.execute(
        "SELECT * FROM fights WHERE report_code = ? AND encounter_id = ? ORDER BY fight_id ASC",
        (code, eid),
    ).fetchall()
    early_counts_by_fid = {
        int(er["fight_id"]): int(er["cnt"])
        for er in conn.execute(
            "SELECT fight_id, COUNT(*) AS cnt FROM deaths WHERE report_code = ? AND encounter_id = ? AND is_early = 1 GROUP BY fight_id",
            (code, eid),
        ).fetchall()
    }
    pulls_html, pulls_p = _render_boss_pulls_strip(fights, enc, roster, icons, early_counts_by_fid=early_counts_by_fid)
    if pulls_html:
        blocks.append(pulls_html)
        sec_players.update(pulls_p)

    # Flagged mechanics + tank swap cards
    rule_row = conn.execute("SELECT tank_swap_ability FROM encounter_rules WHERE encounter_id = ?", (eid,)).fetchone()
    mechs_html, mechs_p = _render_boss_mechanics_cards(conn, code, eid, rule_row, roster, icons)
    if mechs_html:
        blocks.append(mechs_html)
        sec_players.update(mechs_p)

    # Dispel discipline cards (all-capable vs controlled)
    disp_html, disp_p = _render_boss_dispels_block(conn, code, eid, roster, icons)
    if disp_html:
        blocks.append(disp_html)
        sec_players.update(disp_p)

    # Unified Performance (DPS meters + Tank & Healer cards)
    perf_html, perf_p = _render_boss_performance_block(conn, code, enc, roster, icons)
    if perf_html:
        blocks.append(perf_html)
        sec_players.update(perf_p)

    # Deep Forensics (collapsed sub-sections)
    forensics: list[str] = []

    # 1. Death Autopsies
    if (enc["deaths"] or 0) > 0:
        d_body: list[str] = []
        d_players: set[str] = set()
        best_fid = enc["best_fight_id"]
        if best_fid:
            best_deaths = conn.execute(
                "SELECT * FROM deaths WHERE report_code = ? AND encounter_id = ? AND fight_id = ? ORDER BY death_order ASC",
                (code, eid, best_fid),
            ).fetchall()
            if best_deaths:
                d_body.append(f'<div class="boss-sub-label">Best Pull (#{best_fid})</div>')
                dcards, dp = _render_death_cards(best_deaths, roster, icons, limit=15)
                d_body.append(dcards)
                d_players.update(dp)
        other_starved = conn.execute(
            """SELECT * FROM deaths WHERE report_code = ? AND encounter_id = ?
               AND is_early = 1 AND category = 'starved' AND fight_id != COALESCE(?, -1)
               ORDER BY fight_id ASC, death_order ASC LIMIT 12""",
            (code, eid, best_fid),
        ).fetchall()
        if other_starved:
            d_body.append('<div class="boss-sub-label">Other Pulls — Healing-Gap Early Deaths</div>')
            scards, sp = _render_death_cards(other_starved, roster, icons, limit=8)
            d_body.append(scards)
            d_players.update(sp)
        if d_body:
            dbadge_cls = "pill-high" if (enc["early_deaths"] or 0) > 0 else "pill-ok"
            forensics.append(_render_sub_section(
                f"{boss_slug}-forensic-death-autopsies",
                "Death Autopsies",
                "\n".join(d_body),
                [(f"{enc['early_deaths']}/{enc['deaths']} early", dbadge_cls)],
                d_players,
                roster=roster,
            ))
            sec_players.update(d_players)

    # 2. Spread / Clump Maps
    clump_cols = {r[1] for r in conn.execute("PRAGMA table_info(clump_events)").fetchall()}
    if "actors_json" in clump_cols:
        clump_rows = conn.execute(
            """SELECT * FROM clump_events
               WHERE report_code = ? AND encounter_id = ?
                 AND actors_json IS NOT NULL AND actors_json != '[]' AND actors_json != ''
               ORDER BY min_dist_yd ASC, player_count DESC, total_dmg DESC
               LIMIT 3""",
            (code, eid),
        ).fetchall()
        clump_svgs = [s for s in (render_clump_map_svg(cr) for cr in clump_rows) if s]
        if clump_svgs:
            forensics.append(_render_sub_section(
                f"{boss_slug}-clump-maps",
                "Spread / Clump Maps",
                f'<div class="clump-maps-grid">{"".join(clump_svgs)}</div>',
                [(f"{len(clump_svgs)} snapshot{'s' if len(clump_svgs) != 1 else ''}", "pill-spread")],
                set(),
                roster=roster,
            ))

    # 3. Priority Add Switches
    add_rows = conn.execute(
        "SELECT * FROM add_switches WHERE report_code = ? AND encounter_id = ? ORDER BY add_name, total_dmg DESC",
        (code, eid),
    ).fetchall()
    if add_rows:
        by_add: dict[str, list[sqlite3.Row]] = {}
        for ar in add_rows:
            by_add.setdefault(ar["add_name"], []).append(ar)
        a_parts: list[str] = []
        a_players: set[str] = set()
        for aname, alist in by_add.items():
            a0 = alist[0]
            share_s = f" · {a0['add_share_pct']:.1f}% dmg" if a0["add_share_pct"] is not None else ""
            act_s = f" · {a0['add_active_s']:.1f}s active" if a0["add_active_s"] is not None else ""
            a_parts.append(f'<div class="boss-sub-label">{esc(aname)} (Fight #{a0["fight_id"]}{share_s}{act_s})</div>')
            max_admg = max(float(ar["total_dmg"] or 0) for ar in alist) or 1.0
            a_bars: list[str] = []
            for ar in alist:
                pname = ar["player_name"]
                a_players.add(pname)
                cls_low = (ar["player_class"] or roster.cls(pname) or "").lower()
                cls_mod = f"cls-bar-{cls_low}" if cls_low in CLASS_NAMES else "cls-bar-default"
                dmg_v = float(ar["total_dmg"] or 0)
                pw = max(0.0, min(100.0, dmg_v / max_admg * 100.0))
                d_val = ar["delay_s"]
                if d_val is not None:
                    df = float(d_val)
                    d_tone = "pill-kill" if df <= 2.5 else ("pill-med" if df >= 5.0 else "pill-neutral")
                    d_pill = f'<span class="pill {d_tone} pill-mini boss-delay-pill">{df:.1f}s</span>'
                else:
                    d_pill = ""
                p_chip = render_player_chip(
                    pname, roster, icons, size=14,
                    role_override=ar["role"], cls_override=ar["player_class"], spec_override=ar["spec"],
                )
                dp = f' data-players="|{esc(pname)}|"'
                ds = _specs_attr(players={pname}, roster=roster)
                a_bars.append(
                    f'<div class="boss-meter-row {cls_mod} filterable-card"{dp}{ds}>'
                    f'<span class="boss-meter-fill" style="width:{pw:.1f}%"></span>'
                    f'<div class="boss-meter-inner">'
                    f'<span class="boss-meter-left">{p_chip}{d_pill}</span>'
                    f'<span class="boss-meter-right"><span class="muted">{ar["hits"] or 0}h</span>'
                    f'<span class="boss-meter-val">{esc(_fmt_compact_num(dmg_v))}</span></span>'
                    f"</div></div>"
                )
            a_parts.append(f'<div class="boss-meter-grid">{"".join(a_bars)}</div>')
        forensics.append(_render_sub_section(
            f"{boss_slug}-add-switches",
            "Priority Add Switches",
            "\n".join(a_parts),
            [(f"{len(by_add)} add{'s' if len(by_add) != 1 else ''}", "pill-blue")],
            a_players,
            roster=roster,
        ))
        sec_players.update(a_players)

    # 4. Mechanic Fault Log
    has_faults_tbl = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mechanic_faults'").fetchone()
    )
    if has_faults_tbl:
        mf_rows = conn.execute(
            """SELECT fight_id, offset_s, ability_name, player_name, player_class,
                      role, spec, detail
               FROM mechanic_faults
               WHERE report_code = ? AND encounter_id = ?
               ORDER BY ability_name ASC, fight_id ASC, offset_s ASC""",
            (code, eid),
        ).fetchall()
        if mf_rows:
            mf_items: list[str] = []
            mf_players: set[str] = set()
            for mf in mf_rows:
                pname = mf["player_name"] or ""
                rp_mf = {pname} if pname else set()
                mf_players.update(rp_mf)
                ab_nm = mf["ability_name"] or ""
                ab_html = render_ability_link(ab_nm, icons, encounter_id=eid, icon_size=14, cls="spell-link icon-inline")
                p_chip = (
                    render_player_chip(
                        pname, roster, icons, size=14,
                        role_override=mf["role"], cls_override=mf["player_class"],
                        spec_override=mf["spec"],
                    )
                    if pname
                    else '<span class="muted">-</span>'
                )
                dp = f' data-players="|{"|".join(sorted(rp_mf))}|"' if rp_mf else ""
                ds = _specs_attr(players=rp_mf, roster=roster)
                mf_items.append(
                    f'<div class="fault-log-row filterable-card"{dp}{ds}>'
                    f'<span class="fault-log-ref">#{mf["fight_id"]} @{esc(fmt_dur_s(mf["offset_s"]))}</span>'
                    f'<span class="fault-log-ab">{ab_html}</span>'
                    f'<span class="fault-log-player">{p_chip}</span>'
                    f'<span class="fault-log-detail muted">{esc(mf["detail"] or "-")}</span>'
                    f"</div>"
                )
            forensics.append(_render_sub_section(
                f"{boss_slug}-mechanic-fault-log",
                "Mechanic Fault Log",
                f'<div class="fault-log-list">{"".join(mf_items)}</div>',
                [(f"{len(mf_rows)} event{'s' if len(mf_rows) != 1 else ''}", "pill-high")],
                mf_players,
                roster=roster,
            ))
            sec_players.update(mf_players)

    if forensics:
        blocks.append(f'<div class="boss-forensics">{"".join(forensics)}</div>')

    return "".join(blocks), sec_players


def _render_farm_boss_drawer_body(
    conn: sqlite3.Connection,
    code: str,
    enc: sqlite3.Row,
    roster: RosterLookup,
    icons: IconCatalog,
    boss_annotations: list[sqlite3.Row],
    boss_page_slug: str | None = None,
) -> tuple[str, set[str]]:
    parts: list[str] = []
    sec_players: set[str] = set()

    bar_html = _render_boss_drawer_bar(enc, boss_page_slug=boss_page_slug)
    if bar_html:
        parts.append(bar_html)
    if boss_annotations:
        ann_html, ann_p = render_annotations_block(boss_annotations, roster, icons)
        parts.append(ann_html)
        sec_players.update(ann_p)

    disp_html, disp_p = _render_boss_dispels_block(conn, code, enc["encounter_id"], roster, icons)
    if disp_html:
        parts.append(disp_html)
        sec_players.update(disp_p)

    perf_html, perf_p = _render_boss_performance_block(conn, code, enc, roster, icons)
    if perf_html:
        parts.append(perf_html)
        sec_players.update(perf_p)
    else:
        parts.append('<p class="md-para muted">No detailed performance breakdown logged.</p>')
    return "".join(parts), sec_players


def _render_raid_bosses_panel(
    conn: sqlite3.Connection,
    code: str,
    encs: list[sqlite3.Row],
    boss_targets: dict[int, str],
    roster: RosterLookup,
    icons: IconCatalog,
    boss_anns_map: dict[int, list[sqlite3.Row]],
    boss_slugs: dict[int, str] | None = None,
    prev_encs_by_eid: dict[int, sqlite3.Row] | None = None,
) -> tuple[str, set[str]]:
    if not encs:
        return "", set()

    prev_map = prev_encs_by_eid or {}

    # Pre-query flagged mechanic offenders per encounter (fault count first, then damage)
    off_by_eid: dict[int, list[sqlite3.Row]] = {}
    for mo in conn.execute(
        """SELECT encounter_id, ability_name, player_name, player_class, role, spec,
                  total_dmg, attribution_mode, fault_count, victims_total,
                  avg_distance_yd, metric_label, raid_dmg_caused
           FROM mechanic_offenders
           WHERE report_code = ? AND flagged = 1
           ORDER BY fault_count DESC, total_dmg DESC""",
        (code,),
    ).fetchall():
        off_by_eid.setdefault(int(mo["encounter_id"]), []).append(mo)

    # Pre-query fallback first-death players per encounter for cards without flagged mechanic offenders
    first_deaths_by_eid: dict[int, list[dict[str, Any]]] = {}
    for fl in conn.execute(
        "SELECT encounter_id, first_deaths_json FROM fights WHERE report_code = ? ORDER BY fight_id ASC",
        (code,),
    ).fetchall():
        eid_i = int(fl["encounter_id"])
        for fd in _loads(fl["first_deaths_json"], []):
            if isinstance(fd, dict) and fd.get("player"):
                first_deaths_by_eid.setdefault(eid_i, []).append(fd)

    detailed_cards: list[str] = []
    compact_cards: list[str] = []
    drawers_html: list[str] = []
    panel_players: set[str] = set()
    kills_cnt = 0

    for e in encs:
        eid = int(e["encounter_id"])
        d_slug = boss_targets[eid]
        bname = e["encounter_name"] or f"Encounter {eid}"
        bp_slug = (boss_slugs or {}).get(eid)
        pe = prev_map.get(eid)
        is_kill = bool(e["best_kill"])
        if is_kill:
            kills_cnt += 1
        pulls_n = int(e["pulls"] or 0)
        wipes_n = int(e["wipes"] or 0)
        dur_s = e["best_duration_s"]
        deaths_n = int(e["deaths"] or 0)
        early_d = int(e["early_deaths"] or 0)
        is_detailed = bool(e["is_deep_dive"])

        # Prev-run delta chip
        delta_chip = ""
        if pe is not None:
            if is_kill and not bool(pe["best_kill"]):
                delta_chip = _render_delta_chip("NEW", "good", "Previously a wipe")
            elif is_kill and bool(pe["best_kill"]) and dur_s and pe["best_duration_s"]:
                dd = int(dur_s) - int(pe["best_duration_s"])
                if abs(dd) >= 3:
                    delta_chip = _render_delta_chip(
                        f"{dd:+d}s", "good" if dd < 0 else "bad",
                        f"vs prev kill ({fmt_dur_s(pe['best_duration_s'])})",
                    )
            elif not is_kill and not bool(pe["best_kill"]) and e["best_hp_left_pct"] is not None and pe["best_hp_left_pct"] is not None:
                prev_pct = float(pe["best_hp_left_pct"])
                dpct = float(e["best_hp_left_pct"]) - prev_pct
                if abs(dpct) >= 0.5:
                    delta_chip = _render_delta_chip(
                        f"prev {prev_pct:.1f}%", "good" if dpct < 0 else "bad",
                        f"vs prev best ({prev_pct:.2f}%)",
                    )

        # Render drawer body first so card knows total players for filtering? Keep card players focused on offenders!
        if is_detailed:
            d_body, d_players = _render_boss_deep_dive_body(
                conn, code, e, d_slug, roster, icons,
                boss_anns_map.get(eid, []),
                boss_page_slug=bp_slug,
            )
        else:
            d_body, d_players = _render_farm_boss_drawer_body(
                conn, code, e, roster, icons,
                boss_anns_map.get(eid, []),
                boss_page_slug=bp_slug,
            )
        panel_players.update(d_players)

        # Drawer header badges
        rec_pill = render_badge(f"{e['kills']}K/{wipes_n}W", "pill-neutral")
        if is_kill:
            out_pill = render_badge(f"KILL · {fmt_dur_s(dur_s)}", "pill-kill")
        else:
            pct_s = f"{e['best_hp_left_pct']:.2f}% left" if e["best_hp_left_pct"] is not None else "wipe"
            out_pill = render_badge(pct_s, "pill-pct-left")
        boss_ic_drw = icons.boss_icon_html(bname, 20, encounter_id=eid)
        drw_dp = f' data-players="|{"|".join(sorted(d_players))}|"' if d_players else ""
        drw_ds = _specs_attr(players=d_players, roster=roster)
        drawers_html.append(
            f'<details class="report-section boss-drawer" id="{esc(d_slug)}" '
            f'data-boss-drawer="{esc(d_slug)}" data-default-open="false"{drw_dp}{drw_ds}>'
            f'<summary class="section-summary">'
            f'<span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap">{boss_ic_drw}<span class="section-title">{esc(bname)}</span>'
            f'<span class="section-meta">{pulls_n} {"pull" if pulls_n == 1 else "pulls"}</span></span>'
            f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
            f'<span class="badge-group">{rec_pill}{out_pill}</span>'
            f"</summary>"
            f'<div class="section-body">{d_body}</div>'
            f"</details>"
        )

        # Boss card title link (Boss Career page if available)
        b_name_html = (
            f'<a class="boss-card-name" href="../bosses/{esc(bp_slug)}.html">{esc(bname)}</a>'
            if bp_slug
            else f'<span class="boss-card-name">{esc(bname)}</span>'
        )

        if not is_detailed:
            b_ic = icons.boss_icon_html(bname, 20, encounter_id=eid, eager=True)
            d_lbl = f'<span class="boss-deaths muted">{deaths_n}D</span>'
            res_badge = render_badge("1-shot", "pill-kill") if (is_kill and pulls_n == 1) else out_pill
            compact_cards.append(
                f'<article class="boss-card boss-card-compact tone-good" '
                f'data-boss-toggle="{esc(d_slug)}" role="button" tabindex="0" '
                f'aria-expanded="false" aria-controls="{esc(d_slug)}" '
                f'title="Click to inspect {esc(bname)} details">'
                f'<div class="boss-compact-left">{b_ic}{b_name_html}</div>'
                f'<div class="boss-compact-right">{res_badge}'
                f'<span class="boss-dur">{esc(fmt_dur_s(dur_s))}</span>{delta_chip}{d_lbl}'
                f'<span class="boss-compact-chev" aria-hidden="true">▾</span></div>'
                f"</article>"
            )
            continue

        # Detailed boss card
        tone = "bad" if (not is_kill or wipes_n >= 3) else "warn"
        b_ic = icons.boss_icon_html(bname, 22, encounter_id=eid, eager=True)
        if is_kill and pulls_n == 1:
            res_badge = render_badge("1-shot", "pill-med")
        elif is_kill:
            res_badge = render_badge(f"{pulls_n}p · {wipes_n}W", "pill-med" if wipes_n < 3 else "pill-high")
        else:
            pct_s = f"{e['best_hp_left_pct']:.1f}% left" if e["best_hp_left_pct"] is not None else "wipe"
            res_badge = render_badge(f"{pulls_n}p · {pct_s}", "pill-pct-left")

        deaths_txt = (
            f"{early_d} early / {deaths_n}D" if early_d > 0 else f"{deaths_n}D"
        )
        deaths_cls = "boss-deaths flag-bad" if early_d >= 5 else ("boss-deaths flag-warn" if early_d > 0 else "boss-deaths muted")

        # Bottleneck + top 2-3 offenders
        bn = (e["primary_bottleneck"] or "").strip()
        bn_ab = (e["primary_bottleneck_ability"] or "").strip()
        card_players: set[str] = set()
        bn_html = ""
        if bn and bn.lower() != "clean kill":
            if bn_ab:
                m_bn = re.search(re.escape(bn_ab), bn, re.IGNORECASE)
                if m_bn:
                    bn_lbl_html = (
                        esc(bn[:m_bn.start()])
                        + render_ability_link(
                            bn_ab, icons, encounter_id=eid, icon_size=15, eager=True,
                            label_html=f"<span>{esc(m_bn.group(0))}</span>",
                            cls="spell-link icon-inline",
                        )
                        + esc(bn[m_bn.end():])
                    )
                    bn_head = f'<div class="boss-bn-head">{bn_lbl_html}</div>'
                else:
                    bn_ic = icons.ability_icon_html(bn_ab, 15, eager=True)
                    bn_head = f'<div class="boss-bn-head">{bn_ic}<span>{esc(bn)}</span></div>'
            else:
                bn_head = f'<div class="boss-bn-head"><span>{esc(bn)}</span></div>'
            enc_offs = off_by_eid.get(eid, [])
            matched_offs = (
                [mo for mo in enc_offs if (mo["ability_name"] or "").strip().lower() == bn_ab.lower()]
                if bn_ab
                else []
            )
            chosen_offs = matched_offs[:3] if matched_offs else enc_offs[:3]
            off_lines: list[str] = []
            if chosen_offs:
                for mo in chosen_offs:
                    pn = mo["player_name"]
                    card_players.add(pn)
                    p_chip = render_player_chip(
                        pn, roster, icons, size=14,
                        role_override=mo["role"], cls_override=mo["player_class"],
                        spec_override=mo["spec"], eager=True,
                    )
                    if mo["attribution_mode"] == "fault" and mo["metric_label"]:
                        tip = _fault_tooltip(
                            int(mo["victims_total"] or 0),
                            int(mo["raid_dmg_caused"] or 0),
                            mo["avg_distance_yd"],
                        )
                        t_attr = f' title="{esc(tip)}"' if tip else ""
                        val_html = f'<span class="boss-offender-val"{t_attr}>{render_metric_label_html(mo["metric_label"])}</span>'
                    else:
                        val_html = f'<span class="boss-offender-val">{fmt_num(mo["total_dmg"])}</span>'
                    off_lines.append(
                        f'<div class="boss-offender-row">{p_chip}{val_html}</div>'
                    )
            else:
                fd_seen: dict[str, int] = {}
                for fd in first_deaths_by_eid.get(eid, []):
                    pn = str(fd.get("player") or "")
                    if pn:
                        fd_seen[pn] = fd_seen.get(pn, 0) + 1
                for pn, cnt in sorted(fd_seen.items(), key=lambda x: -x[1])[:3]:
                    card_players.add(pn)
                    p_chip = render_player_chip(pn, roster, icons, size=14, eager=True)
                    val_s = f"{cnt}x" if cnt > 1 else "1st D"
                    off_lines.append(
                        f'<div class="boss-offender-row">{p_chip}'
                        f'<span class="boss-offender-val muted">{val_s}</span></div>'
                    )
            off_block = f'<div class="boss-offenders">{"".join(off_lines)}</div>' if off_lines else ""
            bn_html = f'<div class="boss-bn">{bn_head}{off_block}</div>'

        card_dp = f' data-players="|{"|".join(sorted(card_players))}|"' if card_players else ""
        card_ds = _specs_attr(players=card_players, roster=roster)
        dur_html = f'<span class="boss-dur">{esc(fmt_dur_s(dur_s))}</span>' if dur_s else ""
        detailed_cards.append(
            f'<article class="boss-card boss-card-detailed tone-{tone} filterable-card" '
            f'data-boss-toggle="{esc(d_slug)}" role="button" tabindex="0" '
            f'aria-expanded="false" aria-controls="{esc(d_slug)}"{card_dp}{card_ds}>'
            f'<div class="boss-card-head">'
            f'<div class="boss-card-title">{b_ic}{b_name_html}</div>'
            f'<div class="boss-card-res">{res_badge}{dur_html}{delta_chip}</div>'
            f"</div>"
            f'<div class="boss-card-meta"><span class="{deaths_cls}">{esc(deaths_txt)}</span></div>'
            f"{bn_html}"
            f'<div class="boss-card-cue">Inspect details ▾</div>'
            f"</article>"
        )

    grids_html: list[str] = []
    if detailed_cards:
        grids_html.append(f'<div class="boss-card-grid boss-grid-detailed">{"".join(detailed_cards)}</div>')
    if compact_cards:
        grids_html.append(f'<div class="boss-card-grid boss-grid-compact">{"".join(compact_cards)}</div>')

    badge_cls = "pill-kill" if kills_cnt == len(encs) else "pill-neutral"
    badges = render_badge(f"{kills_cnt}/{len(encs)} killed", badge_cls)
    panel_html = (
        f'<section class="boss-overview-panel" id="raid-bosses" aria-label="Raid bosses">'
        f'<div class="panel-head">'
        f'<span class="panel-title">Raid Bosses</span>'
        f'<span class="badge-group">{badges}</span>'
        f"</div>"
        f'{"".join(grids_html)}'
        f'<div class="boss-drawers">{"".join(drawers_html)}</div>'
        f"</section>"
    )
    return panel_html, panel_players


def _prep_exception_counts(rows: list[sqlite3.Row]) -> dict[str, int]:
    ench_gaps = sum(1 for r in rows if int(r["missing_std_enchants_count"] or 0) > 0)
    ench_slots = sum(int(r["missing_std_enchants_count"] or 0) for r in rows)
    flask_drops_best = sum(1 for r in rows if not bool(r["best_has_flask_or_elix"]))
    no_flask = sum(
        1 for r in rows
        if (not bool(r["best_has_flask_or_elix"])) or float(r["elixir_uptime_pct"] or 0.0) < 80.0
    )
    food_drops_best = sum(1 for r in rows if not bool(r["best_has_food"]))
    no_food = sum(
        1 for r in rows
        if (not bool(r["best_has_food"])) or float(r["food_uptime_pct"] or 0.0) < 75.0
    )
    oil_zero = sum(1 for r in rows if float(r["weapon_enchant_pct"] or 0.0) <= 0.0)
    no_oil = sum(1 for r in rows if float(r["weapon_enchant_pct"] or 0.0) < 70.0)
    weak_slots = sum(1 for r in rows if int(r["weak_items_count"] or 0) > 0)
    players_any = sum(1 for r in rows if _is_prep_exception(r))
    return {
        "ench_gaps": ench_gaps,
        "ench_slots": ench_slots,
        "flask_drops_best": flask_drops_best,
        "no_flask": no_flask,
        "food_drops_best": food_drops_best,
        "no_food": no_food,
        "oil_zero": oil_zero,
        "no_oil": no_oil,
        "weak_slots": weak_slots,
        "players_any": players_any,
    }


def _is_prep_exception(r: sqlite3.Row) -> bool:
    return (
        int(r["missing_std_enchants_count"] or 0) > 0
        or not bool(r["best_has_flask_or_elix"])
        or float(r["elixir_uptime_pct"] or 0.0) < 80.0
        or not bool(r["best_has_food"])
        or float(r["food_uptime_pct"] or 0.0) < 75.0
        or float(r["weapon_enchant_pct"] or 0.0) < 70.0
    )


def _render_readiness_section(
    rows: list[sqlite3.Row],
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    if not rows:
        return "", set()
    prep_counts = _prep_exception_counts(rows)
    exc_rows = [r for r in rows if _is_prep_exception(r)]
    ok_rows = [r for r in rows if not _is_prep_exception(r)]
    exc_rows.sort(
        key=lambda r: (
            0 if (int(r["missing_std_enchants_count"] or 0) >= 2 or not bool(r["best_has_flask_or_elix"]) or float(r["weapon_enchant_pct"] or 0.0) <= 0.0) else 1,
            -int(r["missing_std_enchants_count"] or 0),
            float(r["elixir_uptime_pct"] or 0.0),
            (r["player_name"] or "").lower(),
        )
    )

    sec_players: set[str] = set()
    body_parts: list[str] = []

    if exc_rows:
        cards_html: list[str] = []
        for r in exc_rows:
            pname = r["player_name"]
            sec_players.add(pname)
            miss_std_cnt = int(r["missing_std_enchants_count"] or 0)
            ench_done = max(0, 6 - miss_std_cnt)
            miss_std = str(r["missing_std_enchants"] or "").strip()
            miss_rep = str(r["missing_rep_enchants"] or "").strip()
            elix = float(r["elixir_uptime_pct"] or 0.0)
            elix_miss_best = not bool(r["best_has_flask_or_elix"])
            food = float(r["food_uptime_pct"] or 0.0)
            food_miss_best = not bool(r["best_has_food"])
            oil = float(r["weapon_enchant_pct"] or 0.0)
            pots = int(r["combat_consumes_total"] or 0)

            is_bad = miss_std_cnt >= 2 or elix_miss_best or oil <= 0.0
            tone = "bad" if is_bad else "warn"

            p_chip = render_player_chip(
                pname, roster, icons, size=16,
                role_override=r["role"], cls_override=r["class"], spec_override=r["spec"],
            )
            pots_html = render_combat_consumes_cell(pots, r["combat_consumes"] or "", icons) if pots > 0 else ""
            pots_span = f'<span class="prep-pots">{pots_html}</span>' if pots_html else ""
            head_html = f'<div class="prep-card-head">{p_chip}{pots_span}</div>'

            # Ench row
            ench_fail = miss_std_cnt > 0
            ench_row_cls = "prep-metric-row is-warn" if ench_fail else "prep-metric-row is-ok"
            if miss_std:
                ench_val = f'<span class="flag-warn">{ench_done}/6</span> <span class="prep-ench-miss">{esc(miss_std)}</span>'
            elif miss_rep:
                ench_val = f'<span>{ench_done}/6</span> <span class="muted prep-ench-miss" title="Missing reputation-gated enchant: {esc(miss_rep)}">Rep ench: {esc(miss_rep)}</span>'
            else:
                ench_val = f'<span class="muted">{ench_done}/6</span>'

            # Flask/Elix row
            elix_fail = elix_miss_best or elix < 80.0
            elix_row_cls = "prep-metric-row is-bad" if elix_miss_best else ("prep-metric-row is-warn" if elix < 80.0 else "prep-metric-row is-ok")
            elix_bar = render_pct_bar(
                elix, warn_below=80.0, bad_below=50.0, miss_best=elix_miss_best,
                title="Missing flask/elixir on best pull" if elix_miss_best else "",
            )
            fl_list = [x.strip() for x in (r["flasks"] or "").split(",") if x.strip()]
            ex_list = [x.strip() for x in (r["elixirs"] or "").split(",") if x.strip()]
            elix_strip = render_consume_icon_strip(fl_list + ex_list, icons, flask_items=set(fl_list), size=14)
            elix_html = f'<div class="consume-cell">{elix_bar}{elix_strip}</div>' if elix_strip else elix_bar

            # Food row
            food_row_cls = "prep-metric-row is-bad" if food_miss_best else ("prep-metric-row is-warn" if food < 75.0 else "prep-metric-row is-ok")
            food_bar = render_pct_bar(
                food, warn_below=75.0, bad_below=50.0, miss_best=food_miss_best,
                title="Missing food buff on best pull" if food_miss_best else "",
            )
            food_strip = render_consume_icon_strip(["Well Fed"], icons, size=14) if food > 0 else ""
            food_html = f'<div class="consume-cell">{food_bar}{food_strip}</div>' if food_strip else food_bar

            # Oil/Stone row
            oil_row_cls = "prep-metric-row is-bad" if oil <= 0.0 else ("prep-metric-row is-warn" if oil < 70.0 else "prep-metric-row is-ok")
            oil_bar = render_pct_bar(oil, warn_below=70.0, bad_below=30.0)
            we_list = [x.strip() for x in (r["weapon_enchants"] or "").split(",") if x.strip()]
            oil_strip = render_consume_icon_strip(we_list, icons, size=14)
            oil_html = f'<div class="consume-cell">{oil_bar}{oil_strip}</div>' if oil_strip else oil_bar

            dp_attr = f' data-players="|{esc(pname)}|"'
            ds_attr = _specs_attr(players={pname}, roster=roster)
            c_notes = str(r["consume_notes"] or "").strip() if "consume_notes" in r.keys() else ""
            note_html = f'<div class="prep-note" title="{esc(c_notes)}">Note: {esc(c_notes)}</div>' if c_notes else ""
            cards_html.append(
                f'<article class="prep-card tone-{tone} filterable-card"{dp_attr}{ds_attr}>'
                f"{head_html}"
                f'<div class="prep-metrics">'
                f'<div class="{ench_row_cls}"><span class="prep-label">Ench</span><span class="prep-val">{ench_val}</span></div>'
                f'<div class="{elix_row_cls}"><span class="prep-label">Flask/Elix</span><span class="prep-val">{elix_html}</span></div>'
                f'<div class="{food_row_cls}"><span class="prep-label">Food</span><span class="prep-val">{food_html}</span></div>'
                f'<div class="{oil_row_cls}"><span class="prep-label">Oil/Stone</span><span class="prep-val">{oil_html}</span></div>'
                f"</div>{note_html}</article>"
            )
        body_parts.append(f'<div class="prep-grid-exceptions">{"".join(cards_html)}</div>')

    if ok_rows:
        chips: list[str] = []
        for r in ok_rows:
            pname = r["player_name"]
            sec_players.add(pname)
            c_notes = str(r["consume_notes"] or "").strip() if "consume_notes" in r.keys() else ""
            tip = (
                f"Ench 6/6 · Flask/Elix {float(r['elixir_uptime_pct'] or 0):.0f}% · "
                f"Food {float(r['food_uptime_pct'] or 0):.0f}% · "
                f"Oil {float(r['weapon_enchant_pct'] or 0):.0f}% · "
                f"Pots/HS {int(r['combat_consumes_total'] or 0)}"
                + (f" · Note: {c_notes}" if c_notes else "")
            )
            p_chip = render_player_chip(
                pname, roster, icons, size=14,
                role_override=r["role"], cls_override=r["class"], spec_override=r["spec"],
            )
            ds_attr = _specs_attr(players={pname}, roster=roster)
            chips.append(
                f'<span class="prep-ok-chip filterable-card" data-players="|{esc(pname)}|"{ds_attr} title="{esc(tip)}">'
                f"{p_chip}</span>"
            )
        body_parts.append(
            f'<div class="prep-ok-strip">'
            f'<span class="prep-ok-title">Prep OK ({len(ok_rows)})</span>'
            f'<div class="prep-ok-chips">{"".join(chips)}</div>'
            f"</div>"
        )

    badge_bits = [render_badge(f"{len(rows)} raiders", "pill-neutral")]
    if prep_counts["ench_gaps"]:
        badge_bits.append(render_badge(f"{prep_counts['ench_gaps']} ench gap{'s' if prep_counts['ench_gaps'] != 1 else ''}", "pill-med"))
    if prep_counts["no_flask"]:
        nf = prep_counts["no_flask"]
        fd = prep_counts["flask_drops_best"]
        if fd == nf:
            fl_lbl = f"{nf} flask drop{'s' if nf != 1 else ''} (best pull)"
            fl_cls = "pill-high"
        elif fd > 0:
            fl_lbl = f"{nf} flask gap{'s' if nf != 1 else ''} ({fd} best drop)"
            fl_cls = "pill-high"
        else:
            fl_lbl = f"{nf} flask gap{'s' if nf != 1 else ''}"
            fl_cls = "pill-med"
        badge_bits.append(render_badge(fl_lbl, fl_cls))
    if prep_counts["no_food"]:
        nfd = prep_counts["no_food"]
        fd_cls = "pill-high" if prep_counts["food_drops_best"] > 0 else "pill-med"
        badge_bits.append(render_badge(f"{nfd} food gap{'s' if nfd != 1 else ''}", fd_cls))
    if prep_counts["no_oil"]:
        noil = prep_counts["no_oil"]
        oz = prep_counts["oil_zero"]
        if oz == noil:
            oil_lbl = f"{noil} no oil/stone"
            oil_cls = "pill-high"
        elif oz > 0:
            oil_lbl = f"{noil} oil gap{'s' if noil != 1 else ''} ({oz} none)"
            oil_cls = "pill-high"
        else:
            oil_lbl = f"{noil} oil gap{'s' if noil != 1 else ''}"
            oil_cls = "pill-med"
        badge_bits.append(render_badge(oil_lbl, oil_cls))
    if not exc_rows:
        badge_bits.append(render_badge("Prep OK", "pill-ok"))
    dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
    ds = _specs_attr(players=sec_players, roster=roster)
    sec_html = (
        f'<details class="report-section kind-readiness" id="consumes-and-enchants" data-default-open="false"{dp}{ds}>'
        f'<summary class="section-summary">'
        f'<span class="chev" aria-hidden="true"></span>'
        f'<span class="section-title-wrap"><span class="section-title">Consumes &amp; Enchants</span></span>'
        f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
        f'<span class="badge-group">{"".join(badge_bits)}</span>'
        f"</summary>"
        f'<div class="section-body">{"".join(body_parts)}</div>'
        f"</details>"
    )
    return sec_html, sec_players


_HIDDEN_COOLDOWN_CARDS = {
    "Lay on Hands",
    "Tranquility",
    "Blessing of Protection",
    "Ice Block",
}


def _render_mvps_tldr_section(
    conn: sqlite3.Connection,
    code: str,
    readiness_rows: list[sqlite3.Row],
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    awards = conn.execute("SELECT * FROM mvp_awards WHERE report_code = ? ORDER BY sort_order", (code,)).fetchall()
    ranks = conn.execute("SELECT * FROM mvp_rankings WHERE report_code = ? ORDER BY rank_order LIMIT 5", (code,)).fetchall()
    prep = _prep_exception_counts(readiness_rows) if readiness_rows else None
    if not (awards or ranks or prep):
        return "", set()

    sec_players: set[str] = set()
    body_parts: list[str] = []

    if awards:
        award_cards: list[str] = []
        for a in awards:
            pn = a["player_name"]
            sec_players.add(pn)
            p_chip = render_player_chip(
                pn, roster, icons, size=16,
                role_override=a["player_role"], cls_override=a["player_class"], eager=True,
            )
            ds_attr = _specs_attr(players={pn}, roster=roster)
            award_cards.append(
                f'<article class="mvp-award-card filterable-card" data-players="|{esc(pn)}|"{ds_attr}>'
                f'<div class="mvp-award-label">{esc(a["award"])}</div>'
                f'<div class="mvp-award-player">{p_chip}</div>'
                f'<div class="mvp-award-detail">{esc(a["detail"])}</div>'
                f"</article>"
            )
        body_parts.append(f'<div class="mvp-awards-grid">{"".join(award_cards)}</div>')

    footer_left = ""
    if ranks:
        r_bits = []
        for r in ranks:
            pn = r["player_name"]
            sec_players.add(pn)
            chip = render_player_chip(
                pn, roster, icons, size=14,
                role_override=r["role"], cls_override=r["class"],
                suffix=f' <span class="mvp-score">{r["score"]:.0f}</span>', eager=True,
            )
            r_bits.append(f'<span class="mvp-rank-chip">{chip}</span>')
        footer_left = (
            '<div class="mvp-ranks-wrap">'
            '<span class="mvp-ranks-label">Top 5 Reliability</span>'
            f'<div class="mvp-ranks-list">{"".join(r_bits)}</div>'
            "</div>"
        )

    footer_right = ""
    if prep is not None:
        if prep["players_any"]:
            p_bits = []
            if prep["ench_gaps"]:
                p_bits.append(f"{prep['ench_gaps']} ench")
            if prep["no_flask"]:
                p_bits.append(f"{prep['no_flask']} flask")
            if prep["no_food"]:
                p_bits.append(f"{prep['no_food']} food")
            if prep["no_oil"]:
                p_bits.append(f"{prep['no_oil']} oil")
            footer_right = (
                f'<div class="tldr-prep-bar">'
                f'<strong>Prep:</strong> {esc(" · ".join(p_bits))} '
                f'<a class="boss-jump" href="#consumes-and-enchants" data-jump-target="consumes-and-enchants">Inspect →</a>'
                f"</div>"
            )
        else:
            footer_right = '<div class="tldr-prep-bar tone-ok"><strong>Prep:</strong> All clean</div>'

    if footer_left or footer_right:
        body_parts.append(f'<div class="mvp-footer-bar">{footer_left}{footer_right}</div>')

    badge = render_badge(f"{prep['players_any']} prep flags", "pill-med") if (prep and prep["players_any"]) else render_badge("Prep OK", "pill-ok")
    dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
    sec_html = (
        f'<section class="mvp-overview-panel" id="raid-mvps" aria-label="MVPs and prep"{dp}>'
        f'<div class="panel-head">'
        f'<span class="panel-title">MVPs &amp; Prep</span>'
        f'<span class="badge-group">{badge}</span>'
        f"</div>"
        f'{"".join(body_parts)}'
        f"</section>"
    )
    return sec_html, sec_players


def _render_utility_section(
    conn: sqlite3.Connection,
    code: str,
    rep: sqlite3.Row,
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    buffs = conn.execute("SELECT * FROM raid_buffs WHERE report_code = ? ORDER BY buff_name", (code,)).fetchall()
    cds = conn.execute("SELECT * FROM cooldown_usage WHERE report_code = ? ORDER BY total_casts DESC, cooldown_name", (code,)).fetchall()
    if not (buffs or cds):
        return "", set()

    total_boss_pulls = max(1, int(rep["kills"] or 0) + int(rep["wipes"] or 0))
    sec_players: set[str] = set()
    body_parts: list[str] = []

    # Part A: Raid Buffs (stacked detailed / compact card rows)
    buff_gaps = 0
    if buffs:
        detailed_buffs: list[str] = []
        compact_buffs: list[str] = []
        for b in buffs:
            bname = b["buff_name"] or ""
            miss_list = _loads(b["missing_json"], [])
            low_list = _loads(b["low_json"], [])
            has_gap = bool(miss_list or low_list)
            if has_gap:
                buff_gaps += 1
            pct = float(b["coverage_pct"] if b["kind"] == "long_buff" else (b["avg_uptime_pct"] or 0.0))
            if not has_gap:
                tone = "good"
            elif pct < 40.0:
                tone = "bad"
            else:
                tone = "warn"
            b_ic = icons.ability_icon_html(bname, 18)
            bar_html = (
                f'<div class="debuff-bar tone-{tone}">'
                f'<div class="debuff-bar-fill" style="width:{max(0.0, min(100.0, pct)):.1f}%"></div>'
                f"</div>"
            )
            card_players: set[str] = set()
            issues_html = ""
            if has_gap:
                rows_html: list[str] = []
                for nm in miss_list:
                    card_players.add(nm)
                    sec_players.add(nm)
                    rows_html.append(
                        f'<div class="buff-issue-row">{render_player_chip(nm, roster, icons, size=14)}'
                        f'<span class="flag-bad buff-issue-tag">miss</span></div>'
                    )
                for low_s in low_list[:5]:
                    m_low = re.match(r"^(.+?)\s*\((\d+%)\)$", str(low_s).strip())
                    if m_low:
                        pname, pct_s = m_low.group(1).strip(), m_low.group(2)
                        card_players.add(pname)
                        sec_players.add(pname)
                        rows_html.append(
                            f'<div class="buff-issue-row">{render_player_chip(pname, roster, icons, size=14)}'
                            f'<span class="flag-warn buff-issue-tag">{esc(pct_s)}</span></div>'
                        )
                    else:
                        rows_html.append(f'<div class="buff-issue-row"><span class="flag-warn">{esc(low_s)}</span></div>')
                issues_html = f'<div class="buff-issues">{"".join(rows_html)}</div>'

            dp_attr = f' data-players="|{"|".join(sorted(card_players))}|"' if card_players else ""
            ds_attr = _specs_attr(players=card_players, roster=roster)
            b_link_html = render_ability_link(
                bname, icons, icon_size=18,
                label_html=f'<span class="debuff-name-text">{esc(bname)}</span>',
                cls="debuff-name-link",
            )
            card = (
                f'<article class="buff-card tone-{tone} filterable-card"{dp_attr}{ds_attr}>'
                f'<div class="debuff-card-head">'
                f"{b_link_html}"
                f'<span class="debuff-uptime">{pct:.0f}%</span>'
                f"</div>"
                f"{bar_html}"
                f"{issues_html}"
                f"</article>"
            )
            if has_gap:
                detailed_buffs.append(card)
            else:
                compact_buffs.append(card)

        b_grids: list[str] = []
        if detailed_buffs:
            b_grids.append(f'<div class="buff-card-grid buff-grid-detailed">{"".join(detailed_buffs)}</div>')
        if compact_buffs:
            b_grids.append(f'<div class="buff-card-grid buff-grid-compact">{"".join(compact_buffs)}</div>')
        body_parts.append(f'<div class="utility-block"><h4 class="sub-banner">Raid Buffs (Boss Pulls)</h4>{"".join(b_grids)}</div>')

    # Part B: Cooldowns (Innervate avg/pull, Battle Rez & Soulstone number pills, exception-only missed CDs)
    cd_exceptions = 0
    if cds:
        stat_pills: list[str] = []
        cd_cards: list[str] = []
        by_name = {c["cooldown_name"]: c for c in cds}

        # Battle Rezzes & Soulstones (number only)
        if "Rebirth" in by_name:
            br = by_name["Rebirth"]
            br_link = render_ability_link(
                "Rebirth", icons, icon_size=18,
                label_html='<span class="cd-stat-label">Battle Rezzes</span>',
                cls="spell-link icon-inline",
            )
            stat_pills.append(
                f'<div class="cd-stat-pill">{br_link}'
                f'<span class="cd-stat-val">{int(br["total_casts"] or 0)}</span></div>'
            )
        if "Soulstone Resurrection" in by_name:
            ss = by_name["Soulstone Resurrection"]
            ss_link = render_ability_link(
                "Soulstone Resurrection", icons, icon_size=18,
                label_html='<span class="cd-stat-label">Soulstones</span>',
                cls="spell-link icon-inline",
            )
            stat_pills.append(
                f'<div class="cd-stat-pill">{ss_link}'
                f'<span class="cd-stat-val">{int(ss["total_casts"] or 0)}</span></div>'
            )

        # Innervate (neutral avg casts / boss pull — no pass/fail judgment)
        if "Innervate" in by_name:
            inn = by_name["Innervate"]
            inn_link = render_ability_link(
                "Innervate", icons, icon_size=18,
                label_html='<span class="debuff-name-text">Innervate</span>',
                cls="debuff-name-link",
            )
            used_list = _loads(inn["used_by_json"], [])
            i_players: set[str] = set()
            i_rows: list[str] = []
            for u in used_list:
                un = (u.get("name") or "").strip()
                cnt = int(u.get("count") or 0)
                if not un:
                    continue
                i_players.add(un)
                sec_players.add(un)
                avg_pull = cnt / total_boss_pulls
                i_rows.append(
                    f'<div class="cd-row">{render_player_chip(un, roster, icons, size=14, role_override=u.get("role"))}'
                    f'<span class="cd-val" title="{cnt} casts across {total_boss_pulls} boss pulls">{avg_pull:.1f}/pull</span></div>'
                )
            if i_rows:
                dp_attr = f' data-players="|{"|".join(sorted(i_players))}|"'
                ds_attr = _specs_attr(players=i_players, roster=roster)
                cd_cards.append(
                    f'<article class="cd-card tone-neutral filterable-card"{dp_attr}{ds_attr}>'
                    f'<div class="debuff-card-head">'
                    f"{inn_link}"
                    f'<span class="cd-meta muted">avg / pull</span>'
                    f"</div>"
                    f'<div class="cd-rows">{"".join(i_rows)}</div>'
                    f"</article>"
                )

        # Exception-only cards for remaining visible CDs with unused eligible raiders
        special = {"Rebirth", "Soulstone Resurrection", "Innervate"}
        for c in cds:
            cname = c["cooldown_name"] or ""
            if cname in _HIDDEN_COOLDOWN_CARDS or cname in special:
                continue
            unused_list = _loads(c["unused_by_json"], [])
            if not unused_list:
                continue
            cd_exceptions += 1
            c_link = render_ability_link(
                cname, icons, icon_size=18,
                label_html=f'<span class="debuff-name-text">{esc(cname)}</span>',
                cls="debuff-name-link",
            )
            u_players: set[str] = set()
            u_rows: list[str] = []
            for nm in unused_list[:6]:
                u_players.add(nm)
                sec_players.add(nm)
                u_rows.append(
                    f'<div class="cd-row">{render_player_chip(nm, roster, icons, size=14)}'
                    f'<span class="flag-warn buff-issue-tag">0 casts</span></div>'
                )
            if len(unused_list) > 6:
                u_rows.append(f'<div class="debuff-caster-more muted">+{len(unused_list) - 6} more</div>')
            dp_attr = f' data-players="|{"|".join(sorted(u_players))}|"'
            ds_attr = _specs_attr(players=u_players, roster=roster)
            cd_cards.append(
                f'<article class="cd-card tone-warn filterable-card"{dp_attr}{ds_attr}>'
                f'<div class="debuff-card-head">'
                f"{c_link}"
                f'<span class="cd-meta flag-warn">{len(unused_list)} unused</span>'
                f"</div>"
                f'<div class="cd-rows">{"".join(u_rows)}</div>'
                f"</article>"
            )

        cd_parts: list[str] = []
        if stat_pills:
            cd_parts.append(f'<div class="cd-stat-strip">{"".join(stat_pills)}</div>')
        if cd_cards:
            cd_parts.append(f'<div class="cd-card-grid">{"".join(cd_cards)}</div>')
        if cd_parts:
            body_parts.append(f'<div class="utility-block"><h4 class="sub-banner">Cooldowns &amp; Utility</h4>{"".join(cd_parts)}</div>')

    if not body_parts:
        return "", set()

    u_badges: list[str] = []
    if buff_gaps:
        u_badges.append(render_badge(f"{buff_gaps} buff gap{'s' if buff_gaps != 1 else ''}", "pill-med"))
    if cd_exceptions:
        u_badges.append(render_badge(f"{cd_exceptions} missed CD{'s' if cd_exceptions != 1 else ''}", "pill-high"))
    if not u_badges:
        u_badges.append(render_badge("Clean", "pill-ok"))
    dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
    ds = _specs_attr(players=sec_players, roster=roster)
    sec_html = (
        f'<details class="report-section kind-utility" id="raid-buffs-cooldowns" data-default-open="false"{dp}{ds}>'
        f'<summary class="section-summary">'
        f'<span class="chev" aria-hidden="true"></span>'
        f'<span class="section-title-wrap"><span class="section-title">Raid Buffs &amp; Cooldowns</span></span>'
        f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
        f'<span class="badge-group">{"".join(u_badges)}</span>'
        f"</summary>"
        f'<div class="section-body">{"".join(body_parts)}</div>'
        f"</details>"
    )
    return sec_html, sec_players


_ACTION_KIND_META: dict[str, tuple[int, str, str]] = {
    "shred": (0, "Tank Swap", "pill-high"),
    "dispel": (1, "Dispel", "pill-high"),
    "mechanic": (2, "Mechanic", "pill-high"),
    "enchants": (3, "Enchants", "pill-med"),
    "consumes": (4, "Consumes", "pill-med"),
    "deaths": (5, "Survival", "pill-med"),
    "perf": (6, "Uptime", "pill-med"),
}


def _classify_player_action(
    gaps: list[dict[str, Any]],
) -> tuple[bool, str, int, tuple[str, str]]:
    non_clean = [g for g in gaps if (g.get("kind") or "").lower() != "clean" and (g.get("text") or "").strip()]
    if not non_clean:
        return True, "good", 99, ("Clean", "pill-ok")

    primary = non_clean[0]
    p_kind = (primary.get("kind") or "").lower()
    rank, pill_lbl, pill_cls = _ACTION_KIND_META.get(p_kind, (7, "Action", "pill-med"))

    deaths_cnt = 0
    enchants_done: int | None = None
    for g in non_clean:
        txt = str(g.get("text") or "").strip()
        m_d = re.match(r"^(\d+)\s+early\s+deaths?\b", txt, re.IGNORECASE)
        if m_d:
            deaths_cnt = max(deaths_cnt, int(m_d.group(1)))
        m_e = re.match(r"^(\d+)/6\s+std\s+enchants\b", txt, re.IGNORECASE)
        if m_e:
            val = int(m_e.group(1))
            enchants_done = val if enchants_done is None else min(enchants_done, val)

    if p_kind == "deaths" and deaths_cnt >= 4:
        pill_cls = "pill-high"
    if p_kind == "enchants" and enchants_done is not None and enchants_done <= 2:
        pill_cls = "pill-high"

    is_bad = (
        p_kind in {"shred", "dispel", "mechanic"}
        or deaths_cnt >= 4
        or (enchants_done is not None and enchants_done <= 2)
    )
    tone = "bad" if is_bad else "warn"
    return False, tone, rank, (pill_lbl, pill_cls)


def _render_action_gap_row(gap: dict[str, Any], icons: IconCatalog, player_role: str = "") -> str:
    kind = (gap.get("kind") or "").lower()
    ab = (gap.get("ability_name") or "").strip()
    raw_text = str(gap.get("text") or "").strip()
    text = raw_text.replace(">=", "≥").replace("<=", "≤")
    text = re.sub(r"\b(\d+)\s+times?\b", r"\1x", text)
    is_tank = (player_role or "").lower() == "tank"

    def _pair_row(icon_html: str, label_html: str, val_html: str) -> str:
        return (
            '<div class="action-gap-row">'
            f'<span class="action-gap-label">{icon_html}'
            f'<span class="action-gap-label-text">{label_html}</span></span>'
            f"{val_html}</div>"
        )

    def _full_row(icon_html: str, label_html: str) -> str:
        return (
            '<div class="action-gap-row">'
            f'<span class="action-gap-label is-full">{icon_html}<span>{label_html}</span></span>'
            "</div>"
        )

    if kind == "shred":
        ic = icons.ability_icon_html("Sunder Armor", 14)
        m = re.match(r"^(\d+)\s+shredded tank melee hits?\b", text, re.IGNORECASE)
        if m:
            n = int(m.group(1))
            return _pair_row(
                ic,
                "Shredded melee",
                f'<span class="action-gap-val flag-bad">{n} {"hit" if n == 1 else "hits"}</span>',
            )
        return _full_row(ic, esc(text))

    if kind == "mechanic":
        ab_sid = icons.lookup_spell_id(ab) if ab else None
        ic = icons.ability_icon_html(ab, 14, title=None) if ab else ""
        if ic and ab_sid:
            ic = render_wowhead_spell_link(ic, ab_sid, cls="spell-link-icon", aria_label=ab, fallback_tag="")
        m = re.match(r"^(.+?)\s*\(([^()]+)\)$", text)
        if m:
            left_s, detail_s = m.group(1).strip(), m.group(2).strip()
            if is_tank:
                detail_s = detail_s.replace("near tank", "near co-tank")
            lbl_html = (
                render_wowhead_spell_link(esc(left_s), ab_sid, cls="spell-link", fallback_tag="")
                if ab_sid and left_s.lower() == ab.lower()
                else esc(left_s)
            )
            return _pair_row(
                ic,
                lbl_html,
                f'<span class="action-gap-val">{render_metric_label_html(detail_s)}</span>',
            )
        return _full_row(ic, esc(text))

    if kind == "dispel":
        ab_sid = icons.lookup_spell_id(ab) if ab else None
        ic = icons.ability_icon_html(ab, 14, title=None) if ab else ""
        if ic and ab_sid:
            ic = render_wowhead_spell_link(ic, ab_sid, cls="spell-link-icon", aria_label=ab, fallback_tag="")
        m = re.match(r"^Fast dispel on (.+?)\s*\(([^()]+)\)$", text, re.IGNORECASE)
        if m:
            d_ab, detail_s = m.group(1).strip(), m.group(2).strip()
            d_sid = icons.lookup_spell_id(d_ab) or ab_sid
            d_lbl = render_wowhead_spell_link(esc(d_ab), d_sid, cls="spell-link", fallback_tag="") if d_sid else esc(d_ab)
            return _pair_row(
                ic,
                f"Fast dispel · {d_lbl}",
                f'<span class="action-gap-val flag-bad">{esc(detail_s)}</span>',
            )
        sch = str(gap.get("school") or "").strip().lower()
        dispel_noun = "decurses" if sch == "curse" else "dispels"
        m0 = re.match(r"^0 dispels on (.+?)\s*\(([^()]+)\)$", text, re.IGNORECASE)
        if m0:
            left_s, detail_s = m0.group(1).strip(), m0.group(2).strip()
            if re.match(r"^\d+\s+bosses?$", left_s, re.IGNORECASE):
                return _pair_row(
                    ic,
                    f"Low {dispel_noun} · {esc(detail_s)}",
                    f'<span class="action-gap-val flag-bad">0 dispels ({esc(left_s)})</span>',
                )
            l_sid = icons.lookup_spell_id(left_s) or ab_sid
            l_lbl = render_wowhead_spell_link(esc(left_s), l_sid, cls="spell-link", fallback_tag="") if l_sid else esc(left_s)
            return _pair_row(
                ic,
                f"Low {dispel_noun} · {l_lbl}",
                f'<span class="action-gap-val flag-bad">0 dispels ({esc(detail_s)})</span>',
            )
        ml = re.match(r"^Low dispels on (.+?)\s*\(([^()]+)\)$", text, re.IGNORECASE)
        if ml:
            d_ab, detail_s = ml.group(1).strip(), ml.group(2).strip()
            d_sid = icons.lookup_spell_id(d_ab) or ab_sid
            d_lbl = render_wowhead_spell_link(esc(d_ab), d_sid, cls="spell-link", fallback_tag="") if d_sid else esc(d_ab)
            return _pair_row(
                ic,
                f"Low {dispel_noun} · {d_lbl}",
                f'<span class="action-gap-val flag-warn">{esc(detail_s)}</span>',
            )
        return _full_row(ic, esc(text))

    if kind == "deaths":
        m = re.match(r"^(\d+)\s+early deaths?$", text, re.IGNORECASE)
        if m:
            n = int(m.group(1))
            v_cls = "flag-bad" if n >= 4 else "flag-warn"
            return _pair_row("", "Early deaths", f'<span class="action-gap-val {v_cls}">{n}</span>')
        return _full_row("", esc(text))

    if kind == "enchants":
        ic = icons.ability_icon_html(ab or "Enchanting", 14)
        m = re.match(r"^(\d+)/6\s+std enchants$", text, re.IGNORECASE)
        if m:
            done = int(m.group(1))
            v_cls = "flag-bad" if done <= 2 else "flag-warn"
            return _pair_row(ic, "Std enchants", f'<span class="action-gap-val {v_cls}">{done}/6</span>')
        return _full_row(ic, esc(text))

    ic = icons.ability_icon_html(ab, 14) if ab else ""
    return _full_row(ic, esc(text))


def _render_player_actions_section(
    conn: sqlite3.Connection,
    code: str,
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    rows = conn.execute(
        "SELECT * FROM player_actions WHERE report_code = ? ORDER BY player_name",
        (code,),
    ).fetchall()
    if not rows:
        return "", set()

    action_items: list[tuple[int, int, int, str, sqlite3.Row, list[dict[str, Any]], list[dict[str, Any]], str, tuple[str, str]]] = []
    clean_rows: list[sqlite3.Row] = []
    sec_players: set[str] = set()

    for r in rows:
        pname = r["player_name"]
        sec_players.add(pname)
        gaps = _loads(r["gaps_json"], [])
        non_clean = [g for g in gaps if (g.get("kind") or "").lower() != "clean" and (g.get("text") or "").strip()]
        is_clean, tone, sort_rank, pill_meta = _classify_player_action(gaps)
        if is_clean:
            clean_rows.append(r)
        else:
            tone_ord = 0 if tone == "bad" else 1
            action_items.append((tone_ord, sort_rank, -len(non_clean), pname.lower(), r, non_clean[:2], non_clean[2:], tone, pill_meta))

    action_items.sort(key=lambda it: (it[0], it[1], it[2], it[3]))
    clean_rows.sort(key=lambda r: (r["player_name"] or "").lower())

    body_parts: list[str] = []
    if action_items:
        cards_html: list[str] = []
        for _tord, _rank, _ng, _low, r, shown_gaps, extra_gaps, tone, (pill_lbl, pill_cls) in action_items:
            pname = r["player_name"]
            p_chip = render_player_chip(
                pname, roster, icons, size=16,
                role_override=r["role"], cls_override=r["class"], spec_override=r["spec"],
            )
            pill_html = render_badge(pill_lbl, pill_cls)
            gap_rows_html = "".join(_render_action_gap_row(g, icons, player_role=r["role"] or "") for g in shown_gaps)
            if extra_gaps:
                extra_tip = "; ".join(str(g.get("text") or "").strip() for g in extra_gaps)
                gap_rows_html += (
                    f'<div class="action-gap-more muted" title="{esc(extra_tip)}">'
                    f'+{len(extra_gaps)} more: {esc(str(extra_gaps[0].get("text") or "").strip())}'
                    f'</div>'
                )

            fix_raw = str(r["fix_text"] or "").strip()
            fix_clean = fix_raw.replace(">=", "≥").replace("<=", "≤").rstrip(".")
            fix_inner = inject_ability_icons_html(fix_clean, icons, size=13) if fix_clean else '<span class="muted">-</span>'
            fix_html = (
                '<div class="action-fix">'
                '<span class="action-fix-arrow" aria-hidden="true">→</span>'
                f'<span>{fix_inner}</span>'
                "</div>"
            )

            dp_attr = f' data-players="|{esc(pname)}|"'
            ds_attr = _specs_attr(players={pname}, roster=roster)
            cards_html.append(
                f'<article class="action-card tone-{tone} filterable-card"{dp_attr}{ds_attr}>'
                f'<div class="action-card-head">{p_chip}{pill_html}</div>'
                f'<div class="action-gaps">{gap_rows_html}</div>'
                f"{fix_html}"
                f"</article>"
            )
        body_parts.append(f'<div class="action-grid">{"".join(cards_html)}</div>')

    if clean_rows:
        chips: list[str] = []
        for r in clean_rows:
            pname = r["player_name"]
            p_chip = render_player_chip(
                pname, roster, icons, size=14,
                role_override=r["role"], cls_override=r["class"], spec_override=r["spec"],
            )
            ds_attr = _specs_attr(players={pname}, roster=roster)
            chips.append(
                f'<span class="prep-ok-chip filterable-card" data-players="|{esc(pname)}|"{ds_attr} '
                'title="Clean / consistent — Keep current routine">'
                f"{p_chip}</span>"
            )
        body_parts.append(
            f'<div class="action-ok-strip">'
            f'<span class="prep-ok-title">Clean / Consistent ({len(clean_rows)})</span>'
            f'<div class="prep-ok-chips">{"".join(chips)}</div>'
            f"</div>"
        )

    badge_bits: list[str] = []
    if action_items:
        has_bad = any(it[6] == "bad" for it in action_items)
        badge_bits.append(render_badge(f"{len(action_items)} with fixes", "pill-high" if has_bad else "pill-med"))
        if clean_rows:
            badge_bits.append(render_badge(f"{len(clean_rows)} clean", "pill-ok"))
    else:
        badge_bits.append(render_badge("All clean", "pill-ok"))

    dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
    ds = _specs_attr(players=sec_players, roster=roster)
    sec_html = (
        f'<details class="report-section kind-actions" id="player-action-table" data-default-open="false"{dp}{ds}>'
        f'<summary class="section-summary">'
        f'<span class="chev" aria-hidden="true"></span>'
        f'<span class="section-title-wrap"><span class="section-title">Player Actions</span></span>'
        f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
        f'<span class="badge-group">{"".join(badge_bits)}</span>'
        f"</summary>"
        f'<div class="section-body">{"".join(body_parts)}</div>'
        f"</details>"
    )
    return sec_html, sec_players


def _render_dispel_discipline_section(
    conn: sqlite3.Connection,
    code: str,
    boss_targets: dict[int, str],
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    if not _has_dispel_tables(conn):
        return "", set()
    sum_rows = conn.execute(
        """SELECT * FROM dispel_summary
           WHERE report_code = ?
           ORDER BY bozo_count DESC, applications DESC, encounter_name ASC, ability_name ASC""",
        (code,),
    ).fetchall()
    if not sum_rows:
        return "", set()

    part_rows = conn.execute(
        """SELECT * FROM dispel_participants
           WHERE report_code = ?
           ORDER BY dispels DESC, LOWER(player_name) ASC""",
        (code,),
    ).fetchall()
    parts_by_key: dict[tuple[int, str], list[sqlite3.Row]] = {}
    bozo_by_player: dict[str, dict[str, Any]] = {}
    praise_by_player: dict[str, dict[str, Any]] = {}
    low_players_set: set[str] = set()
    sec_players: set[str] = set()

    for pr in part_rows:
        eid = int(pr["encounter_id"])
        ab = pr["ability_name"] or ""
        parts_by_key.setdefault((eid, ab), []).append(pr)
        pnm = pr["player_name"] or ""
        if not pnm:
            continue
        sec_players.add(pnm)
        st = pr["status"] or "ok"
        bname = (pr["encounter_name"] or f"Encounter {eid}").split(",")[0].strip()
        target_id = boss_targets.get(eid) or ""
        if st in ("bozo", "low"):
            if st == "low":
                low_players_set.add(pnm)
            entry = bozo_by_player.setdefault(pnm, {
                "name": pnm, "class": pr["class"], "spec": pr["spec"], "role": pr["role"],
                "bozo_cnt": 0, "low_cnt": 0, "items": [],
            })
            if st == "bozo":
                entry["bozo_cnt"] += 1
            else:
                entry["low_cnt"] += 1
            dcnt = int(pr["dispels"] or 0)
            det = pr["detail"] or ("0" if dcnt == 0 else str(dcnt))
            if det == "0 dispels":
                det = "0"
            elif " vs " in det and det.endswith(" avg"):
                det = det.replace(" vs ", "/").replace(" avg", "")
            entry["items"].append((st, eid, target_id, bname, ab, det))
        elif st == "praise":
            entry = praise_by_player.setdefault(pnm, {
                "name": pnm, "class": pr["class"], "spec": pr["spec"], "role": pr["role"],
                "total": 0, "items": [],
            })
            dcnt = int(pr["dispels"] or 0)
            entry["total"] += dcnt
            det = f"{dcnt} clean" if (pr["mode"] == "controlled" and int(pr["fast_dispels"] or 0) == 0) else str(dcnt)
            entry["items"].append((eid, target_id, bname, ab, det))

    def _jump_chip(eid: int, target_id: str, bname: str, ab: str, det: str, tone_cls: str) -> str:
        boss_part = (
            f'<a class="boss-jump" href="#{esc(target_id)}" data-jump-target="{esc(target_id)}">{esc(bname)}</a>'
            if target_id
            else esc(bname)
        )
        ab_part = render_ability_link(
            ab, icons, encounter_id=eid, icon_size=0, label_html=esc(ab), cls="spell-link", fallback_tag="",
        )
        return f'<span class="dispel-tag-chip {tone_cls}">{boss_part} · {ab_part} <strong>{esc(det)}</strong></span>'

    # 1. Bozo List card
    bozo_sorted = sorted(
        bozo_by_player.values(),
        key=lambda e: (-e["bozo_cnt"], -e["low_cnt"], e["name"].lower()),
    )
    if bozo_sorted:
        n_rows: list[str] = []
        for e in bozo_sorted:
            pnm = e["name"]
            p_chip = render_player_chip(
                pnm, roster, icons, size=14,
                role_override=e["role"], cls_override=e["class"], spec_override=e["spec"],
            )
            tag_chips = [
                _jump_chip(it_eid, tid, bn, ab, det, "is-bad" if st == "bozo" else "is-warn")
                for st, it_eid, tid, bn, ab, det in e["items"]
            ]
            dp_r = f' data-players="|{esc(pnm)}|"'
            ds_r = _specs_attr(players={pnm}, roster=roster)
            n_rows.append(
                f'<div class="dispel-board-row filterable-card"{dp_r}{ds_r}>'
                f'<span class="dispel-board-player">{p_chip}</span>'
                f'<div class="dispel-chip-list">{"".join(tag_chips)}</div>'
                f"</div>"
            )
        bozo_body = f'<div class="dispel-board-list">{"".join(n_rows)}</div>'
    else:
        bozo_body = f'<div class="dispel-board-empty">{render_badge("All clear — nobody on the bozo list", "pill-ok")}</div>'

    bozo_card = (
        '<article class="dispel-board-card">'
        f'<div class="dispel-board-head"><span class="dispel-board-title">Bozo List</span>'
        f'{render_badge(str(len([e for e in bozo_sorted if e["bozo_cnt"] > 0])), "pill-high" if any(e["bozo_cnt"] > 0 for e in bozo_sorted) else "pill-ok")}</div>'
        f"{bozo_body}"
        "</article>"
    )

    # 2. Dispel Shoutouts card
    praise_sorted = sorted(
        praise_by_player.values(),
        key=lambda e: (-e["total"], e["name"].lower()),
    )
    if praise_sorted:
        p_rows: list[str] = []
        for e in praise_sorted:
            pnm = e["name"]
            p_chip = render_player_chip(
                pnm, roster, icons, size=14,
                role_override=e["role"], cls_override=e["class"], spec_override=e["spec"],
            )
            tag_chips = [
                _jump_chip(it_eid, tid, bn, ab, det, "is-good")
                for it_eid, tid, bn, ab, det in e["items"]
            ]
            dp_r = f' data-players="|{esc(pnm)}|"'
            ds_r = _specs_attr(players={pnm}, roster=roster)
            p_rows.append(
                f'<div class="dispel-board-row filterable-card"{dp_r}{ds_r}>'
                f'<span class="dispel-board-player">{p_chip}</span>'
                f'<div class="dispel-chip-list">{"".join(tag_chips)}</div>'
                f"</div>"
            )
        praise_body = f'<div class="dispel-board-list">{"".join(p_rows)}</div>'
    else:
        praise_body = '<div class="dispel-board-empty muted">No standout dispel totals logged.</div>'

    praise_card = (
        '<article class="dispel-board-card">'
        f'<div class="dispel-board-head"><span class="dispel-board-title">Dispel Shoutouts</span>'
        f'{render_badge(str(len(praise_sorted)), "pill-ok" if praise_sorted else "pill-neutral")}</div>'
        f"{praise_body}"
        "</article>"
    )

    # 3. Per-boss dispel breakdown cards
    tank_only_by_eid: dict[int, set[str]] = {}
    for mr in conn.execute(
        "SELECT encounter_id, ability_name FROM mechanic_rules WHERE classification = 'tank_only'"
    ).fetchall():
        tank_only_by_eid.setdefault(int(mr["encounter_id"]), set()).add(str(mr["ability_name"] or "").strip().lower())
    boss_cards: list[str] = []
    for sr in sum_rows:
        eid = int(sr["encounter_id"])
        ab_nm = sr["ability_name"] or ""
        bname = sr["encounter_name"] or f"Encounter {eid}"
        b_short = bname.split(",")[0].strip()
        b_ic = icons.boss_icon_html(bname, 16, encounter_id=eid)
        ab_link = render_ability_link(
            ab_nm, icons, encounter_id=eid, icon_size=14,
            label_html=f'<span class="dispel-ab-sub">{esc(ab_nm)}</span>',
            cls="spell-link icon-inline dispel-ab-link",
        )
        tid = boss_targets.get(eid) or ""
        b_lbl = (
            f'<a class="boss-jump boss-mech-name" href="#{esc(tid)}" data-jump-target="{esc(tid)}">{esc(b_short)}</a>'
            if tid
            else f'<span class="boss-mech-name">{esc(b_short)}</span>'
        )
        boss_hdr = (
            f'<span class="boss-mech-title">{b_ic}{b_lbl}'
            f'<span class="muted">·</span>{ab_link}</span>'
        )
        chtml, cp = _render_dispel_card_html(
            sr, parts_by_key.get((eid, ab_nm), []), roster, icons,
            boss_header_html=boss_hdr, compact=True,
            is_tank_only=(ab_nm.strip().lower() in tank_only_by_eid.get(eid, set())),
        )
        boss_cards.append(chtml)
        sec_players.update(cp)

    n_bozo_players = sum(1 for e in bozo_sorted if e["bozo_cnt"] > 0)
    n_low_only = sum(1 for e in bozo_sorted if e["bozo_cnt"] == 0 and e["low_cnt"] > 0)
    badges: list[str] = []
    if n_bozo_players:
        badges.append(render_badge(f"{n_bozo_players} {'bozo' if n_bozo_players == 1 else 'bozos'}", "pill-high"))
    if n_low_only:
        badges.append(render_badge(f"{n_low_only} low", "pill-med"))
    if praise_sorted:
        badges.append(render_badge(f"{len(praise_sorted)} praised", "pill-ok"))
    if not badges:
        badges.append(render_badge("All clean", "pill-ok"))

    body_html = (
        f'<div class="dispel-overview-grid">{bozo_card}{praise_card}</div>'
        f'<div class="boss-sub-label dispel-grid-label">By Boss</div>'
        f'<div class="dispel-boss-grid">{"".join(boss_cards)}</div>'
    )
    dp = f' data-players="|{"|".join(sorted(sec_players))}|"' if sec_players else ""
    ds = _specs_attr(players=sec_players, roster=roster)
    sec_html = (
        f'<details class="report-section kind-dispels" id="dispel-discipline" data-default-open="false"{dp}{ds}>'
        f'<summary class="section-summary">'
        f'<span class="chev" aria-hidden="true"></span>'
        f'<span class="section-title-wrap"><span class="section-title">Dispel Discipline</span></span>'
        f'<span class="player-dot" title="Contains highlighted player" aria-hidden="true"></span>'
        f'<span class="badge-group">{"".join(badges)}</span>'
        f"</summary>"
        f'<div class="section-body">{body_html}</div>'
        f"</details>"
    )
    return sec_html, sec_players


# --- Page shell & top-level renderers --------------------------------------------------------

def render_page_shell(
    page_title: str,
    body_html: str,
    css_href: str,
    js_href: str,
    body_class: str = "",
) -> str:
    cls_attr = f' class="{esc(body_class)}"' if body_class else ""
    rp = ".." if css_href.startswith("../") else "."
    css_ver = css_href.split("?v=", 1)[1].split("&", 1)[0] if "?v=" in css_href else ""
    fav_ver = _site_asset_ver("favicon.ico") or css_ver
    fqs = f"?v={esc(fav_ver)}" if fav_ver else ""
    logo_ver = _site_asset_ver(BRAND_LOGO_FILE) or css_ver
    lqs = f"?v={esc(logo_ver)}" if logo_ver else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{esc(page_title)}</title>
  <link rel="icon" type="image/png" sizes="32x32" href="{rp}/assets/favicon-32.png{fqs}">
  <link rel="icon" type="image/png" sizes="64x64" href="{rp}/assets/favicon-64.png{fqs}">
  <link rel="icon" href="{rp}/favicon.ico{fqs}" sizes="any">
  <link rel="apple-touch-icon" sizes="180x180" href="{rp}/assets/apple-touch-icon.png{fqs}">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=IBM+Plex+Mono:wght@400;500;600&display=swap">
  <link rel="stylesheet" href="{esc(css_href)}">
</head>
<body{cls_attr}>
{body_html}
<footer class="site-footer">
  <div class="container footer-inner">
    <span class="footer-brand"><img class="footer-crest" src="{rp}/assets/{BRAND_LOGO_FILE}{lqs}" width="22" height="18" alt="" loading="lazy" decoding="async"><span>Rank One · WoW: Forever Raid Logs</span></span>
    <span class="footer-links">
      <a href="{rp}/index.html">Raids</a>
      <a href="{rp}/players/index.html">Players</a>
      <a href="{rp}/bosses/index.html">Bosses</a>
    </span>
  </div>
</footer>
<script>const whTooltips = {{colorLinks: false, iconizeLinks: false, renameLinks: false}};</script>
<script src="https://wow.zamimg.com/widgets/power.js" defer></script>
<script src="{esc(js_href)}" defer></script>
</body>
</html>
"""


def _build_roster_lookup(
    conn: sqlite3.Connection,
    code: str,
    player_slugs: dict[str, str] | None = None,
    player_href_prefix: str = "../players",
) -> RosterLookup:
    by_name: dict[str, dict[str, str]] = {}
    for r in conn.execute(
        "SELECT player_name, class, spec, role FROM report_players WHERE report_code = ?",
        (code,),
    ).fetchall():
        by_name[r["player_name"]] = {
            "class": (r["class"] or "").lower(),
            "spec": r["spec"] or "",
            "role": (r["role"] or "").lower(),
        }
    return RosterLookup(
        by_name=by_name,
        player_slugs=player_slugs or {},
        player_href_prefix=player_href_prefix,
    )


def _boss_targets_for_report(encs: list[sqlite3.Row]) -> tuple[dict[int, str], dict[int, str]]:
    """Return (drawer_id_by_eid, drawer_id_by_eid) with a unified #boss-<slug> ID for every encounter."""
    targets: dict[int, str] = {}
    used: set[str] = set()
    for e in encs:
        eid = e["encounter_id"]
        base = f"boss-{slugify(e['encounter_name'] or f'encounter-{eid}')}"
        s = base
        n = 2
        while s in used:
            s = f"{base}-{n}"
            n += 1
        used.add(s)
        targets[eid] = s
    return targets, dict(targets)


def _render_delta_vs_last_raid_banner(
    conn: sqlite3.Connection,
    rep: sqlite3.Row,
    encs: list[sqlite3.Row],
    readiness_rows: list[sqlite3.Row],
    prev_rep: sqlite3.Row | None,
    prev_encs_by_eid: dict[int, sqlite3.Row],
    prev_early_d: int | None,
    prev_miss_ench: int | None,
    icons: IconCatalog,
) -> str:
    """Render a compact 4-metric comparison banner vs. the previous archived run in the same zone."""
    if prev_rep is None:
        return ""
    code = rep["code"]
    pcode = prev_rep["code"]
    prev_date = prev_rep["raid_date"] or ""

    # 1. Kill-time delta across shared killed encounters
    shared_kills = 0
    dur_delta = 0
    for e in encs:
        eid = int(e["encounter_id"])
        pe = prev_encs_by_eid.get(eid)
        if (
            pe is not None
            and e["best_kill"]
            and pe["best_kill"]
            and e["best_duration_s"] is not None
            and pe["best_duration_s"] is not None
        ):
            shared_kills += 1
            dur_delta += int(e["best_duration_s"]) - int(pe["best_duration_s"])
    if shared_kills == 0:
        kt_val, kt_tone = "No shared kills", "flat"
    elif dur_delta == 0:
        kt_val, kt_tone = f"0s ({shared_kills} kills)", "flat"
    else:
        sign = "-" if dur_delta < 0 else "+"
        kt_val = f"{sign}{fmt_dur_s(abs(dur_delta))} ({shared_kills} kills)"
        kt_tone = "good" if dur_delta < 0 else "bad"

    # 2. Early-deaths delta
    cur_early_d = sum(int(e["early_deaths"] or 0) for e in encs)
    if prev_early_d is None:
        ed_val, ed_tone = f"{cur_early_d}", "flat"
    else:
        ed_diff = cur_early_d - prev_early_d
        ed_val = f"{ed_diff:+d} ({cur_early_d} vs {prev_early_d})"
        ed_tone = "good" if ed_diff < 0 else ("bad" if ed_diff > 0 else "flat")

    # 3. Enchant gaps fixed / remaining (explicit slot units, split tone!)
    cur_miss_ench = sum(int(r["missing_std_enchants_count"] or 0) for r in readiness_rows)
    if cur_miss_ench == 0 and (prev_miss_ench or 0) == 0:
        en_val_html, en_tone = "0 slots", "good"
    elif prev_miss_ench is None:
        en_val_html, en_tone = esc(f"{cur_miss_ench} slots left"), "flat"
    else:
        en_diff = cur_miss_ench - prev_miss_ench
        if en_diff < 0 and cur_miss_ench > 0:
            en_val_html = (
                f'<span class="delta-part-good">{abs(en_diff)} fixed</span> · '
                f'<span class="delta-part-warn">{cur_miss_ench} slots left</span>'
            )
            en_tone = "flat"
        elif en_diff < 0:
            en_val_html = f'<span class="delta-part-good">{abs(en_diff)} fixed · 0 left</span>'
            en_tone = "good"
        elif en_diff > 0:
            en_val_html, en_tone = esc(f"+{en_diff} new · {cur_miss_ench} slots left"), "bad"
        else:
            en_val_html, en_tone = esc(f"{cur_miss_ench} slots left (flat)"), "flat"

    # 4. Top improved / regressed shared mechanic
    cur_mechs = {
        (int(r["encounter_id"]), str(r["ability_name"])): r
        for r in conn.execute(
            "SELECT encounter_id, ability_name, our_nt_dpm, total_raid_dmg, flagged FROM mechanics WHERE report_code = ?",
            (code,),
        ).fetchall()
    }
    prev_mechs = {
        (int(r["encounter_id"]), str(r["ability_name"])): r
        for r in conn.execute(
            "SELECT encounter_id, ability_name, our_nt_dpm, total_raid_dmg, flagged FROM mechanics WHERE report_code = ?",
            (pcode,),
        ).fetchall()
    }
    best_mech: tuple[int, float, float, str] | None = None
    for key, cm in cur_mechs.items():
        pm = prev_mechs.get(key)
        if pm is None:
            continue
        c_dpm, p_dpm = float(cm["our_nt_dpm"] or 0), float(pm["our_nt_dpm"] or 0)
        if c_dpm > 0 or p_dpm > 0:
            c_val, p_val = c_dpm, p_dpm
        else:
            c_val, p_val = float(cm["total_raid_dmg"] or 0), float(pm["total_raid_dmg"] or 0)
        if p_val <= 0 or max(c_val, p_val) < 500:
            continue
        pct = (c_val - p_val) / p_val * 100.0
        if abs(pct) < 5.0:
            continue
        prio = 1 if (cm["flagged"] or pm["flagged"]) else 0
        cand = (prio, min(abs(pct), 500.0), pct, key[1])
        if best_mech is None or cand[:2] > best_mech[:2]:
            best_mech = cand

    if best_mech is None:
        m_val_html, m_tone = "No major shift", "flat"
    else:
        _, _, m_pct, m_name = best_mech
        m_link = render_ability_link(
            m_name, icons, icon_size=14, eager=True,
            label_html=f"<span>{esc(m_name)}</span>",
            cls="spell-link icon-inline",
        )
        m_tone = "good" if m_pct < 0 else "bad"
        m_val_html = f'<span class="icon-inline nowrap">{m_link} {m_pct:+.0f}%</span>'

    return (
        f'<section class="delta-banner" aria-label="Delta vs last raid">'
        f'<div class="delta-banner-head">'
        f'<span class="delta-banner-title">Delta vs. Last Raid</span>'
        f'<a class="delta-banner-link" href="./{esc(prev_rep["slug"])}.html">{esc(prev_date)} ←</a>'
        f"</div>"
        f'<div class="delta-banner-grid">'
        f'<div class="delta-metric tone-{kt_tone}"><span class="delta-metric-label">Kill Time</span><span class="delta-metric-val">{esc(kt_val)}</span></div>'
        f'<div class="delta-metric tone-{ed_tone}"><span class="delta-metric-label">Early Deaths</span><span class="delta-metric-val">{esc(ed_val)}</span></div>'
        f'<div class="delta-metric tone-{en_tone}"><span class="delta-metric-label">Enchant Gaps</span><span class="delta-metric-val">{en_val_html}</span></div>'
        f'<div class="delta-metric tone-{m_tone}" title="vs {esc(prev_date)}"><span class="delta-metric-label">Top Mechanic Shift</span><span class="delta-metric-val">{m_val_html}</span></div>'
        f"</div>"
        f"</section>"
    )


_DEBUFF_CAT_ORDER = {
    "armor": 0,
    "mitigation": 1,
    "curse": 2,
    "raid_utility": 3,
    "dps": 4,
}

_HIDDEN_DEBUFF_CARDS = {
    "Insect Swarm",
    "Insect Swarm / Scorpid Sting",
    "Judgement of Light",
    "Judgement of the Crusader",
    "Gift of Arthas",
    "Hunter's Mark",
    "Fire Vulnerability",
}

_CASTERS_ONLY_WHEN_BELOW_TARGET = {
    "Demo Shout / Roar",
    "Thunder Clap / Thunderfury",
    "Curse of Recklessness",
    "Curse of the Elements",
    "Curse of Shadow",
    "Judgement of Wisdom",
}


def _sunder_discrepancy_flags(
    casters: list[sqlite3.Row],
    has_trash: bool,
) -> tuple[str | None, dict[str, tuple[str, str]], dict[str, tuple[str, str]]]:
    """Flag DPS/off-tank Warriors trailing peer Sunder leader by >=22% (warn) or >=50%/0 (bad).

    Excludes a clear Main Tank (top Warrior by boss sunders, role=tank, >=50 and >=1.8x #2).
    """
    warriors = [c for c in casters if (c["class"] or "").lower() == "warrior"]
    mt_name: str | None = None
    if len(warriors) >= 2:
        by_boss = sorted(warriors, key=lambda c: int(c["boss_casts"] or 0), reverse=True)
        top, second = by_boss[0], by_boss[1]
        top_b = int(top["boss_casts"] or 0)
        sec_b = int(second["boss_casts"] or 0)
        if (top["role"] or "").lower() == "tank" and top_b >= max(50, int(round(1.8 * sec_b))):
            mt_name = top["player_name"]

    peers = [w for w in warriors if w["player_name"] != mt_name]
    boss_flags: dict[str, tuple[str, str]] = {}
    trash_flags: dict[str, tuple[str, str]] = {}

    if len(peers) >= 2:
        b_leader = max(peers, key=lambda c: int(c["boss_casts"] or 0))
        b_ref = int(b_leader["boss_casts"] or 0)
        if b_ref >= 5:
            for p in peers:
                val = int(p["boss_casts"] or 0)
                drop = (b_ref - val) / b_ref
                if val == 0 or drop >= 0.50:
                    boss_flags[p["player_name"]] = (
                        "bad",
                        f"-{drop * 100:.0f}% boss sunders vs {b_leader['player_name']} ({b_ref})",
                    )
                elif drop >= 0.22:
                    boss_flags[p["player_name"]] = (
                        "warn",
                        f"-{drop * 100:.0f}% boss sunders vs {b_leader['player_name']} ({b_ref})",
                    )

        if has_trash:
            t_peers = [p for p in peers if p["trash_casts"] is not None]
            if len(t_peers) >= 2:
                t_leader = max(t_peers, key=lambda c: int(c["trash_casts"] or 0))
                t_ref = int(t_leader["trash_casts"] or 0)
                if t_ref >= 5:
                    for p in t_peers:
                        val = int(p["trash_casts"] or 0)
                        drop = (t_ref - val) / t_ref
                        if val == 0 or drop >= 0.50:
                            trash_flags[p["player_name"]] = (
                                "bad",
                                f"-{drop * 100:.0f}% trash sunders vs {t_leader['player_name']} ({t_ref})",
                            )
                        elif drop >= 0.22:
                            trash_flags[p["player_name"]] = (
                                "warn",
                                f"-{drop * 100:.0f}% trash sunders vs {t_leader['player_name']} ({t_ref})",
                            )

    return mt_name, boss_flags, trash_flags


def _render_raid_debuffs_cards(
    conn: sqlite3.Connection,
    rep: sqlite3.Row,
    roster: RosterLookup,
    icons: IconCatalog,
) -> tuple[str, set[str]]:
    code = rep["code"]
    debuffs = conn.execute(
        "SELECT * FROM raid_debuffs WHERE report_code = ? AND encounter_id = 0",
        (code,),
    ).fetchall()
    debuffs = [r for r in debuffs if (r["debuff_name"] or "") not in _HIDDEN_DEBUFF_CARDS]
    if not debuffs:
        return "", set()

    debuffs = sorted(
        debuffs,
        key=lambda r: (_DEBUFF_CAT_ORDER.get(r["category"] or "", 9), (r["debuff_name"] or "").lower()),
    )
    casters_by_debuff: dict[str, list[sqlite3.Row]] = {}
    for c in conn.execute(
        """SELECT * FROM raid_debuff_casters
           WHERE report_code = ?
           ORDER BY debuff_name, (boss_casts + COALESCE(trash_casts, 0)) DESC,
                    CASE WHEN role = 'tank' THEN 0 ELSE 1 END, LOWER(player_name)""",
        (code,),
    ).fetchall():
        casters_by_debuff.setdefault(c["debuff_name"], []).append(c)

    has_trash = bool(rep["has_trash_casts"]) if "has_trash_casts" in rep.keys() else False

    low_count = sum(1 for r in debuffs if r["is_low"])
    status_badge = (
        render_badge(f"{low_count} below target", "pill-med")
        if low_count
        else render_badge("All targets met", "pill-ok")
    )

    detailed_cards: list[str] = []
    compact_cards: list[str] = []
    panel_players: set[str] = set()
    for rd in debuffs:
        dname = rd["debuff_name"] or ""
        up = float(rd["uptime_pct"] or 0.0)
        tgt = float(rd["target_pct"]) if rd["target_pct"] is not None else 80.0
        is_low = bool(rd["is_low"])
        if up >= tgt or (not is_low and up >= tgt - 5.0):
            tone = "good"
        elif is_low and up < max(25.0, tgt - 25.0):
            tone = "bad"
        elif is_low:
            tone = "warn"
        else:
            tone = "neutral"

        d_ic = icons.ability_icon_html(dname, 18, eager=True, title=None)
        d_inner = f'{d_ic}<span class="debuff-name-text">{esc(dname)}</span>'
        d_sid = icons.lookup_spell_id(
            dname,
            spell_id=rd["icon_spell_id"] if "icon_spell_id" in rd.keys() else None,
        )
        d_link = render_wowhead_spell_link(
            d_inner,
            d_sid,
            cls="debuff-name-link",
            fallback_tag="span",
        )

        fill_pct = max(0.0, min(100.0, up))
        tick_pct = max(0.0, min(100.0, tgt))
        bar_html = (
            f'<div class="debuff-bar tone-{tone}">'
            f'<div class="debuff-bar-fill" style="width:{fill_pct:.1f}%"></div>'
            f'<span class="debuff-bar-tick" style="left:{tick_pct:.1f}%"></span>'
            f"</div>"
        )

        casters = list(casters_by_debuff.get(dname) or [])
        if dname in ("Faerie Fire", "Faerie Fire / CoR") and casters:
            non_healer_druids = [
                c for c in casters
                if (c["class"] or "").lower() == "druid"
                and (c["role"] or "").lower() != "healer"
                and (c["spec"] or "").lower() != "druid-restoration"
            ]
            if non_healer_druids:
                casters = [
                    c for c in casters
                    if (c["class"] or "").lower() != "druid"
                    or (
                        (c["role"] or "").lower() != "healer"
                        and (c["spec"] or "").lower() != "druid-restoration"
                    )
                ]
        if dname in _CASTERS_ONLY_WHEN_BELOW_TARGET and up >= tgt:
            casters = []

        mt_name: str | None = None
        boss_flags: dict[str, tuple[str, str]] = {}
        trash_flags: dict[str, tuple[str, str]] = {}
        if dname == "Sunder / Expose Armor" and casters:
            mt_name, boss_flags, trash_flags = _sunder_discrepancy_flags(casters, has_trash)

        card_players: set[str] = set()
        casters_html = ""
        if casters:
            c_rows: list[str] = []
            if has_trash:
                c_rows.append(
                    '<div class="debuff-caster-head">'
                    '<span>Player</span><span class="num">Boss</span><span class="num">Trash</span>'
                    "</div>"
                )
            for c in casters[:4]:
                pname = c["player_name"]
                card_players.add(pname)
                panel_players.add(pname)
                bc = int(c["boss_casts"] or 0)
                bpp = c["boss_per_pull"]
                tc = c["trash_casts"]
                tpp = c["trash_per_pull"]
                bf = boss_flags.get(pname)
                if bf:
                    b_cls = f" debuff-cast-{bf[0]}"
                    b_title = f' title="{esc(bf[1])}"'
                else:
                    b_cls = " flag-bad" if (bc == 0 and is_low) else (" muted" if bc == 0 else "")
                    b_title = ""
                b_cell = f'<span class="debuff-cast-num{b_cls}"{b_title}>{bc}</span>'
                p_chip = render_player_chip(
                    pname, roster, icons, size=14,
                    role_override=c["role"], cls_override=c["class"],
                    spec_override=c["spec"],
                )
                if pname == mt_name:
                    p_html = (
                        f'<span class="debuff-caster-player">{p_chip}'
                        '<span class="debuff-mt-tag" title="Main Tank (excluded from DPS/off-tank peer check)">MT</span>'
                        "</span>"
                    )
                else:
                    p_html = f'<span class="debuff-caster-player">{p_chip}</span>'
                if has_trash:
                    if tc is not None:
                        tc_i = int(tc)
                        tf = trash_flags.get(pname)
                        if tf:
                            t_cls = f" debuff-cast-{tf[0]}"
                            t_title = f' title="{esc(tf[1])}"'
                        else:
                            t_cls = " muted" if tc_i == 0 else ""
                            t_title = ""
                        t_cell = f'<span class="debuff-cast-num{t_cls}"{t_title}>{tc_i}</span>'
                    else:
                        t_cell = '<span class="debuff-cast-num muted">-</span>'
                    c_rows.append(f'<div class="debuff-caster-row has-trash">{p_html}{b_cell}{t_cell}</div>')
                else:
                    c_rows.append(f'<div class="debuff-caster-row">{p_html}{b_cell}</div>')
            if len(casters) > 4:
                c_rows.append(f'<div class="debuff-caster-more muted">+{len(casters) - 4} more</div>')
            casters_html = f'<div class="debuff-casters">{"".join(c_rows)}</div>'

        dp = f' data-players="|{"|".join(sorted(card_players))}|"' if card_players else ""
        ds = _specs_attr(players=card_players, roster=roster)
        card_html = (
            f'<article class="debuff-card tone-{tone} filterable-card"{dp}{ds}>'
            f'<div class="debuff-card-head">'
            f"{d_link}"
            f'<span class="debuff-uptime" title="Target: {tgt:.0f}%">{up:.0f}%</span>'
            f"</div>"
            f"{bar_html}"
            f"{casters_html}"
            f"</article>"
        )
        if casters_html:
            detailed_cards.append(card_html)
        else:
            compact_cards.append(card_html)

    grids_html: list[str] = []
    if detailed_cards:
        grids_html.append(f'<div class="debuff-card-grid debuff-grid-detailed">{"".join(detailed_cards)}</div>')
    if compact_cards:
        grids_html.append(f'<div class="debuff-card-grid debuff-grid-compact">{"".join(compact_cards)}</div>')

    panel_html = (
        f'<section class="debuff-overview-panel" id="raid-debuffs-overview" aria-label="Raid debuffs">'
        f'<div class="debuff-panel-head">'
        f'<div class="debuff-panel-title-wrap">'
        f'<span class="debuff-panel-title">Raid Debuffs</span>'
        f"</div>"
        f"{status_badge}"
        f"</div>"
        f'{"".join(grids_html)}'
        f"</section>"
    )
    return panel_html, panel_players


def render_raid_report_page(
    conn: sqlite3.Connection,
    rep: sqlite3.Row,
    css_ver: str,
    js_ver: str,
    icons: IconCatalog,
    player_slugs: dict[str, str] | None = None,
    boss_slugs: dict[int, str] | None = None,
) -> str:
    code = rep["code"]
    zone = rep["zone"] or "Raid"
    zone_slug = slugify(zone)
    rdate = rep["raid_date"] or ""
    roster = _build_roster_lookup(conn, code, player_slugs=player_slugs, player_href_prefix="../players")

    encs = conn.execute(
        "SELECT * FROM encounters WHERE report_code = ? ORDER BY sort_order ASC",
        (code,),
    ).fetchall()
    prev_rep = _find_previous_zone_report(conn, rep)
    prev_encs_by_eid: dict[int, sqlite3.Row] = {}
    prev_early_d = prev_avoid_dmg = prev_miss_ench = None
    if prev_rep is not None:
        pcode = prev_rep["code"]
        prev_encs_by_eid = {
            int(r["encounter_id"]): r
            for r in conn.execute("SELECT * FROM encounters WHERE report_code = ?", (pcode,)).fetchall()
        }
        prev_early_d = sum(int(r["early_deaths"] or 0) for r in prev_encs_by_eid.values())
        prev_avoid_dmg = int(
            conn.execute(
                "SELECT COALESCE(SUM(total_dmg), 0) FROM mechanic_offenders WHERE report_code = ? AND flagged = 1",
                (pcode,),
            ).fetchone()[0]
            or 0
        )
        prev_miss_ench = int(
            conn.execute(
                "SELECT COALESCE(SUM(missing_std_enchants_count), 0) FROM player_readiness WHERE report_code = ?",
                (pcode,),
            ).fetchone()[0]
            or 0
        )
    cur_avoid_dmg = int(
        conn.execute(
            "SELECT COALESCE(SUM(total_dmg), 0) FROM mechanic_offenders WHERE report_code = ? AND flagged = 1",
            (code,),
        ).fetchone()[0]
        or 0
    )
    boss_targets, deep_slugs = _boss_targets_for_report(encs)

    all_anns = conn.execute(
        "SELECT * FROM report_annotations WHERE report_code = ? ORDER BY created_at ASC",
        (code,),
    ).fetchall()
    raid_anns = [a for a in all_anns if a["encounter_id"] is None]
    boss_anns_map: dict[int, list[sqlite3.Row]] = {}
    for a in all_anns:
        if a["encounter_id"] is not None:
            boss_anns_map.setdefault(int(a["encounter_id"]), []).append(a)

    sections_html: list[str] = []
    jump_items: list[tuple[str, str]] = []

    if raid_anns:
        ra_html, _ = render_annotations_block(raid_anns, roster, icons)
        sections_html.append(ra_html)

    readiness_rows = conn.execute(
        "SELECT * FROM player_readiness WHERE report_code = ? ORDER BY player_name",
        (code,),
    ).fetchall()

    prio_html, _ = _render_priorities_section(
        conn, code, roster, icons,
        source_url=rep["source_url"] or "",
        boss_targets=boss_targets,
    )
    if prio_html:
        sections_html.append(prio_html)
        jump_items.append(("top-priorities", "Priorities"))

    bosses_html, _ = _render_raid_bosses_panel(
        conn, code, encs, boss_targets, roster, icons,
        boss_anns_map=boss_anns_map,
        boss_slugs=boss_slugs,
        prev_encs_by_eid=prev_encs_by_eid,
    )
    if bosses_html:
        sections_html.append(bosses_html)
        jump_items.append(("raid-bosses", "Bosses"))

    pa_html, _ = _render_player_actions_section(conn, code, roster, icons)
    if pa_html:
        sections_html.append(pa_html)
        jump_items.append(("player-action-table", "Actions"))

    disp_html, _ = _render_dispel_discipline_section(conn, code, boss_targets, roster, icons)
    if disp_html:
        sections_html.append(disp_html)
        jump_items.append(("dispel-discipline", "Dispels"))

    r_html, _ = _render_readiness_section(readiness_rows, roster, icons)
    if r_html:
        sections_html.append(r_html)
        jump_items.append(("consumes-and-enchants", "Consumes & Enchants"))

    u_html, _ = _render_utility_section(conn, code, rep, roster, icons)
    if u_html:
        sections_html.append(u_html)
        jump_items.append(("raid-buffs-cooldowns", "Buffs & CDs"))

    # Compact uniform raid summary strip (no multi-line footers, no duplicate header stats)
    kills = int(rep["kills"] or 0)
    wipes = int(rep["wipes"] or 0)
    k_word = "kill" if kills == 1 else "kills"
    w_word = "wipe" if wipes == 1 else "wipes"
    summary_tiles: list[str] = []

    def _fmt_raid_dur(ms: int) -> str:
        tot_m = max(0, round(ms / 60000.0))
        h, m = divmod(tot_m, 60)
        return f"{h}h {m:02d}m" if h else f"{m}m"

    def _fmt_dmg_short(dmg: int) -> str:
        if dmg >= 1_000_000:
            return f"{dmg / 1_000_000:.2f}M"
        if dmg >= 1_000:
            return f"{round(dmg / 1_000)}k"
        return str(dmg)

    prev_date = (prev_rep["raid_date"] or "") if prev_rep is not None else ""
    if rep["start_ms"] and rep["end_ms"] and int(rep["end_ms"]) > int(rep["start_ms"]):
        dur_ms = int(rep["end_ms"]) - int(rep["start_ms"])
        dur_str = _fmt_raid_dur(dur_ms)
        clock_tip = f"{fmt_hhmm_berlin(rep['start_ms'])} – {fmt_hhmm_berlin(rep['end_ms'])}"
        dur_delta_html = ""
        if prev_rep is not None and prev_rep["start_ms"] and prev_rep["end_ms"] and int(prev_rep["end_ms"]) > int(prev_rep["start_ms"]):
            prev_dur_ms = int(prev_rep["end_ms"]) - int(prev_rep["start_ms"])
            diff_m = round((dur_ms - prev_dur_ms) / 60000.0)
            if abs(diff_m) >= 1:
                sign = "+" if diff_m > 0 else "-"
                d_str = f"{sign}{_fmt_raid_dur(abs(diff_m) * 60000)}"
                d_cls = "summary-delta is-good" if diff_m < 0 else "summary-delta"
                dur_delta_html = f'<span class="{d_cls}" title="vs. previous {esc(zone)} ({esc(prev_date)})">{esc(d_str)}</span>'
        summary_tiles.append(
            f'<div class="summary-tile tone-neutral" title="{esc(clock_tip)}">'
            f'<span class="summary-label">Raid Duration</span>'
            f'<span class="summary-val summary-inline-list"><span>{esc(dur_str)}</span>{dur_delta_html}</span>'
            f"</div>"
        )

    avoid_str = _fmt_dmg_short(cur_avoid_dmg)
    avoid_delta_html = ""
    if cur_avoid_dmg == 0:
        avoid_tone = "good"
    elif prev_avoid_dmg is not None and prev_avoid_dmg > 0:
        pct_diff = round(((cur_avoid_dmg - prev_avoid_dmg) / prev_avoid_dmg) * 100.0)
        if pct_diff <= -10:
            avoid_tone = "good"
        elif pct_diff >= 15:
            avoid_tone = "bad"
        else:
            avoid_tone = "warn"
        if pct_diff != 0:
            d_cls = "summary-delta is-good" if pct_diff <= -5 else ("summary-delta is-bad" if pct_diff >= 15 else "summary-delta")
            avoid_delta_html = f'<span class="{d_cls}" title="vs. previous {esc(zone)} ({esc(prev_date)}): {esc(_fmt_dmg_short(prev_avoid_dmg))}">{pct_diff:+d}%</span>'
    else:
        avoid_tone = "warn"
    summary_tiles.append(
        f'<div class="summary-tile tone-{avoid_tone}" title="Total flagged avoidable damage: {fmt_num(cur_avoid_dmg)}">'
        f'<span class="summary-label">Avoidable Damage</span>'
        f'<span class="summary-val summary-inline-list"><span>{esc(avoid_str)}</span>{avoid_delta_html}</span>'
        f"</div>"
    )

    unkilled = [e for e in encs if not e["best_kill"]]
    if unkilled:
        focus = min(unkilled, key=lambda e: (float(e["best_hp_left_pct"]) if e["best_hp_left_pct"] is not None else 100.0, -int(e["pulls"] or 0)))
        f_pct = focus["best_hp_left_pct"]
        f_name = focus["encounter_name"] or "Boss"
        f_ic = icons.boss_icon_html(f_name, 16, encounter_id=focus["encounter_id"], eager=True)
        f_short = f_name.split(",")[0]
        f_val = f"{f_pct:.1f}%" if f_pct is not None else f"{int(focus['pulls'] or 0)}p"
        f_tone = "bad" if int(focus["wipes"] or 0) >= 5 else "warn"
        summary_tiles.append(
            f'<div class="summary-tile tone-{f_tone}">'
            f'<span class="summary-label">Progression Focus</span>'
            f'<span class="summary-val summary-inline-list">'
            f'<span class="summary-chip">{f_ic}{esc(f_short)} · {esc(f_val)}</span>'
            f"</span>"
            f"</div>"
        )

    total_early_d = sum(int(e["early_deaths"] or 0) for e in encs)
    total_deaths = sum(int(e["deaths"] or 0) for e in encs)
    early_delta_html = ""
    if prev_early_d is not None and total_early_d != prev_early_d:
        ed_diff = total_early_d - prev_early_d
        ed_cls = "summary-delta is-good" if ed_diff < 0 else "summary-delta is-bad"
        early_delta_html = f'<span class="{ed_cls}" title="vs. previous {esc(zone)} ({esc(prev_date)}): {prev_early_d} early">{ed_diff:+d}</span>'
    d_tone = "good" if total_early_d == 0 else ("warn" if total_early_d <= 10 else "bad")
    summary_tiles.append(
        f'<div class="summary-tile tone-{d_tone}" title="{total_early_d} early deaths out of {total_deaths} total deaths">'
        f'<span class="summary-label">Early Deaths</span>'
        f'<span class="summary-val summary-inline-list"><span>{total_early_d}</span>{early_delta_html}<span class="summary-chip-tag">of {total_deaths} total</span></span>'
        f"</div>"
    )

    if readiness_rows:
        full_ench = sum(1 for r in readiness_rows if int(r["missing_std_enchants_count"] or 0) == 0)
        ench_pct = (full_ench / len(readiness_rows)) * 100.0
        avg_elix = sum(float(r["elixir_uptime_pct"] or 0) for r in readiness_rows) / len(readiness_rows)
        ench_bad = ench_pct < 90.0
        cons_bad = avg_elix < 80.0
        r_tone = "bad" if (ench_bad or cons_bad) else "good"
        ench_cls = "summary-chip summary-chip-bad" if ench_bad else "summary-chip summary-chip-good"
        cons_cls = "summary-chip summary-chip-bad" if cons_bad else "summary-chip summary-chip-good"
        fl_ic = icons.consumable_icon_html("flask", 14, eager=True)
        summary_tiles.append(
            f'<div class="summary-tile tone-{r_tone}">'
            f'<span class="summary-label">Readiness</span>'
            f'<span class="summary-val summary-inline-list">'
            f'<span class="{ench_cls}" title="Raiders with 6/6 standard enchants (target ≥90%)">Ench {full_ench}/{len(readiness_rows)} raiders</span>'
            f'<span class="{cons_cls}" title="Average Flask / Elixir uptime (target ≥80%)">{fl_ic}{avg_elix:.0f}% avg</span>'
            f"</span>"
            f"</div>"
        )

    kpi_strip_html = f'<section class="summary-strip raid-summary-strip tiles-{len(summary_tiles)}" aria-label="Raid summary">{"".join(summary_tiles)}</section>'
    mvp_html, _ = _render_mvps_tldr_section(conn, code, readiness_rows, roster, icons)
    debuffs_panel_html, _ = _render_raid_debuffs_cards(conn, rep, roster, icons)
    if debuffs_panel_html:
        jump_items.insert(0, ("raid-debuffs-overview", "Debuffs"))
    if mvp_html:
        jump_items.insert(0, ("raid-mvps", "MVPs"))

    # Roster dropdown + Filter Only button
    roster_opts = ['<option value="">Highlight player…</option>']
    for pname in sorted(roster.by_name.keys(), key=str.lower):
        cls = roster.cls(pname)
        phref = roster.player_href(pname) or ""
        roster_opts.append(
            f'<option value="{esc(pname)}" data-cls="{cls}" data-href="{esc(phref)}">{esc(short_player_name(pname))}</option>'
        )
    player_select_html = (
        f'<label class="player-picker" title="Highlight a player across all tables">'
        f'<select id="player-select" aria-label="Highlight player">{"".join(roster_opts)}</select></label>'
        f'<button type="button" class="btn btn-sm" id="btn-filter-player" aria-pressed="false" hidden '
        f'title="Show only rows matching the selected player">Filter Only</button>'
        if roster.by_name
        else ""
    )

    jumps_html = (
        '<div class="toolbar-jumps" aria-label="Jump to section">'
        + "".join(
            f'<a class="jump-pill boss-jump" href="#{esc(tid)}" data-jump-target="{esc(tid)}">{esc(lbl)}</a>'
            for tid, lbl in jump_items
        )
        + "</div>"
        if jump_items
        else ""
    )

    hero_eyebrow_html = (
        f'<div class="hero-eyebrow">'
        f'<strong class="text-kill">{kills} {k_word}</strong>'
        f'<span class="hero-eyebrow-sep">/</span>'
        f'<strong class="text-wipe">{wipes} {w_word}</strong>'
        f"</div>"
    )

    wcl_btn = (
        f'<a class="btn btn-gold" href="{esc(rep["source_url"])}" target="_blank" rel="noopener" '
        f'title="WCL Report {esc(code)}">View on WCL ↗</a>'
        if rep["source_url"]
        else ""
    )
    hero_title = f"{zone} — {rdate}" if rdate else zone
    hero_icon = icons.zone_icon_html(zone, 28, rep["zone_id"], eager=True)

    spec_bar_html = _render_spec_filter_bar(roster, icons)
    spec_row_html = f'<div class="container toolbar-spec-row">{spec_bar_html}</div>' if spec_bar_html else ""

    nav_html = render_site_nav("raids", "..", trail=[("All Reports", "../index.html")])

    body_html = f"""
<header class="report-hero zone-{esc(zone_slug)}">
  <div class="container">
    {nav_html}
    <div class="hero-row">
      <div class="hero-heading">
        {hero_eyebrow_html}
        <h1 class="hero-title hero-title-flex">{hero_icon}<span>{esc(hero_title)}</span></h1>
      </div>
      <div class="hero-actions">{wcl_btn}</div>
    </div>
  </div>
</header>

<div class="toolbar-sticky">
  <div class="container toolbar-inner">
    {jumps_html}
    <div class="toolbar-group toolbar-player">
      {player_select_html}
    </div>
  </div>
  {spec_row_html}
</div>

<main class="container report-main">
  <div class="player-focus-bar" id="player-focus-bar" hidden></div>
  {kpi_strip_html}
  {mvp_html}
  {debuffs_panel_html}
  {"".join(sections_html)}
</main>
"""
    return render_page_shell(
        page_title=f"{hero_title} — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class=f"page-report zone-{zone_slug}",
    )


def render_audit_page(
    conn: sqlite3.Connection,
    audit: sqlite3.Row,
    css_ver: str,
    js_ver: str,
    icons: IconCatalog,
    report_slug_map: dict[str, str],
    player_slugs: dict[str, str] | None = None,
    boss_slugs: dict[int, str] | None = None,
) -> str:
    slug = audit["slug"]
    rc = audit["report_code"] or ""
    roster = (
        _build_roster_lookup(conn, rc, player_slugs=player_slugs, player_href_prefix="../players")
        if rc
        else build_global_roster(conn, player_slugs or {}, player_href_prefix="../players")
    )
    if rc and audit["player_name"] and audit["player_name"] not in roster.by_name:
        global_roster = build_global_roster(conn, player_slugs or {}, player_href_prefix="../players")
        if audit["player_name"] in global_roster.by_name:
            roster.by_name[audit["player_name"]] = global_roster.by_name[audit["player_name"]]
    kind_lbl = AUDIT_KIND_LABELS.get(audit["kind"], audit["kind"])
    boss_ic = icons.boss_icon_html(audit["boss_name"] or "", 26, encounter_id=audit["encounter_id"], eager=True)

    meta_pills = [
        f'<span class="meta-chip zone-chip zone-audit">{esc(kind_lbl)}</span>',
    ]
    if audit["audit_date"]:
        meta_pills.append(f'<span class="meta-chip">{esc(audit["audit_date"])}</span>')
    if audit["boss_name"]:
        b_sm = icons.boss_icon_html(audit["boss_name"], 15, encounter_id=audit["encounter_id"], eager=True)
        bp_slug = (boss_slugs or {}).get(int(audit["encounter_id"])) if audit["encounter_id"] is not None else None
        if bp_slug:
            meta_pills.append(f'<a class="meta-chip meta-chip-link" href="../bosses/{esc(bp_slug)}.html">{b_sm}{esc(audit["boss_name"])}</a>')
        else:
            meta_pills.append(f'<span class="meta-chip">{b_sm}{esc(audit["boss_name"])}</span>')
    if audit["player_name"]:
        p_chip = render_player_chip(
            audit["player_name"], roster, icons, size=14,
            role_override=audit["player_role"], cls_override=audit["player_class"],
            eager=True,
        )
        meta_pills.append(f'<span class="meta-chip">{p_chip}</span>')
    if audit["author"]:
        meta_pills.append(f'<span class="meta-chip">Author: {esc(audit["author"])}</span>')
    if rc and not audit["source_url"]:
        meta_pills.append(f'<span class="meta-chip muted">WCL: {esc(rc)}</span>')

    actions_btns: list[str] = []
    if rc and rc in report_slug_map:
        actions_btns.append(f'<a class="btn" href="./{esc(report_slug_map[rc])}.html">Parent Raid Report</a>')
    if audit["source_url"]:
        wcl_title = f' title="WCL Report {esc(rc)}"' if rc else ""
        actions_btns.append(f'<a class="btn btn-gold" href="{esc(audit["source_url"])}" target="_blank" rel="noopener"{wcl_title}>View on WCL ↗</a>')

    sections: list[str] = []

    # Executive summary + scope
    scope_html = f'<p class="audit-scope muted">{esc(audit["scope_summary"])}</p>' if audit["scope_summary"] else ""
    sections.append(
        f'<section class="audit-summary-card">'
        f"{scope_html}"
        f'<p class="audit-summary-text">{esc(audit["summary"])}</p>'
        f"</section>"
    )

    # Metrics KPI cards
    metrics = conn.execute(
        "SELECT * FROM audit_metrics WHERE audit_slug = ? ORDER BY sort_order ASC",
        (slug,),
    ).fetchall()
    if metrics:
        cards = []
        for m in metrics:
            tone = (m["tone"] or "neutral").lower()
            det = f'<div class="kpi-detail">{inject_ability_icons_html(m["detail"], icons, 13)}</div>' if m["detail"] else ""
            bench = f'<div class="kpi-bench">{esc(m["benchmark"])}</div>' if m["benchmark"] else ""
            cards.append(
                f'<div class="audit-kpi-card tone-{esc(tone)}">'
                f'<div class="kpi-group">{esc(m["group_name"])}</div>'
                f'<div class="kpi-label">{inject_ability_icons_html(m["label"], icons, 13)}</div>'
                f'<div class="kpi-value">{esc(m["value"])}</div>'
                f"{det}{bench}"
                f"</div>"
            )
        sections.append(
            f'<details class="report-section kind-scorecard" id="audit-metrics" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Key Metrics</span></span>'
            f'<span class="badge-group">{render_badge(f"{len(metrics)} metrics", "pill-neutral")}</span></summary>'
            f'<div class="section-body"><div class="audit-kpi-grid">{"".join(cards)}</div></div>'
            f"</details>"
        )

    # Findings cards
    findings = conn.execute(
        "SELECT * FROM audit_findings WHERE audit_slug = ? ORDER BY sort_order ASC",
        (slug,),
    ).fetchall()
    if findings:
        fcards = []
        for f in findings:
            ab_pill = (
                render_ability_link(
                    f["ability_name"], icons, icon_size=16, cls="meta-chip spell-link icon-inline",
                )
                if f["ability_name"]
                else ""
            )
            pull_bits = []
            if f["fight_id"]:
                pull_bits.append(f"#{f['fight_id']}")
            if f["timestamp_s"] is not None:
                pull_bits.append(f"@{fmt_dur_s(f['timestamp_s'])}")
            pull_pill = f'<span class="meta-chip muted">{" ".join(pull_bits)}</span>' if pull_bits else ""
            ev_list = _loads(f["evidence_json"], [])
            ev_html = (
                '<ul class="md-list finding-evidence">' + "".join(f"<li>{inject_ability_icons_html(e, icons, 13)}</li>" for e in ev_list) + "</ul>"
                if ev_list
                else ""
            )
            rec_html = (
                f'<div class="finding-rec"><strong>Recommendation:</strong> {inject_ability_icons_html(f["recommendation"], icons, 13)}</div>'
                if f["recommendation"]
                else ""
            )
            fcards.append(
                f'<article class="audit-finding-card impact-{esc((f["impact"] or "info").lower())}">'
                f'<div class="finding-head">'
                f'{impact_pill(f["impact"])}'
                f'<span class="pill pill-neutral">{esc(f["category"])}</span>'
                f"{ab_pill}{pull_pill}"
                f'<h3 class="finding-title">{esc(f["title"])}</h3>'
                f"</div>"
                f"{ev_html}{rec_html}"
                f"</article>"
            )
        sections.append(
            f'<details class="report-section kind-priorities" id="audit-findings" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Verified Findings</span></span>'
            f'<span class="badge-group">{render_badge(f"{len(findings)} findings", "pill-gold")}</span></summary>'
            f'<div class="section-body"><div class="audit-finding-list">{"".join(fcards)}</div></div>'
            f"</details>"
        )

    # Next-Raid Priorities
    prios = conn.execute(
        "SELECT * FROM audit_priorities WHERE audit_slug = ? ORDER BY sort_order ASC",
        (slug,),
    ).fetchall()
    if prios:
        p_items = [
            f'<li class="audit-priority-item"><strong>{esc(pr["title"])}</strong>'
            + (f'<div class="cell-sub">{esc(pr["detail"])}</div>' if pr["detail"] else "")
            + "</li>"
            for pr in prios
        ]
        sections.append(
            f'<details class="report-section kind-actions" id="audit-priorities" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Next-Raid Priorities</span></span>'
            f'<span class="badge-group">{render_badge(f"{len(prios)} items", "pill-ok")}</span></summary>'
            f'<div class="section-body"><ol class="audit-priority-list">{"".join(p_items)}</ol></div>'
            f"</details>"
        )

    nav_trail: list[tuple[str, str]] = [("All Reports", "../index.html")]
    if rc and rc in report_slug_map:
        parent_row = conn.execute(
            "SELECT raid_date, zone FROM reports WHERE code = ?", (rc,)
        ).fetchone()
        p_lbl = (
            f"{parent_row['zone']} {parent_row['raid_date']}"
            if parent_row and parent_row["zone"] and parent_row["raid_date"]
            else "Parent Raid"
        )
        nav_trail.append((p_lbl, f"./{report_slug_map[rc]}.html"))
    nav_html = render_site_nav("raids", "..", trail=nav_trail)
    audit_title_html = re.sub(
        r"(\d{4}-\d{2}-\d{2})",
        r'<span class="nowrap">\1</span>',
        esc(audit["title"]),
    )

    body_html = f"""
<header class="report-hero zone-audit">
  <div class="container">
    {nav_html}
    <div class="hero-row">
      <div>
        <h1 class="hero-title hero-title-flex">{boss_ic}<span>{audit_title_html}</span></h1>
        <div class="hero-meta">{"".join(meta_pills)}</div>
      </div>
      <div class="hero-actions">{"".join(actions_btns)}</div>
    </div>
  </div>
</header>

<main class="container report-main">
  {"".join(sections)}
</main>
"""
    return render_page_shell(
        page_title=f"{audit['title']} — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class="page-report page-audit zone-audit",
    )


# --- Index page & timeline helpers -----------------------------------------------------------

def _group_timeline_pulls(pulls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Group consecutive pulls of the same boss into contiguous timeline spans."""
    groups: list[dict[str, Any]] = []
    for p in pulls:
        name = str(p["name"])
        if groups and groups[-1]["name"] == name:
            groups[-1]["pulls"].append(p)
        else:
            groups.append({"name": name, "encounter_id": p.get("encounter_id"), "pulls": [p]})

    for g in groups:
        g_pulls: list[dict[str, Any]] = g["pulls"]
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


def _render_timeline_parts(
    conn: sqlite3.Connection,
    rep: sqlite3.Row,
    encs: list[sqlite3.Row],
    icons: IconCatalog,
    report_href: str,
) -> tuple[str, str]:
    code = rep["code"]
    boss_targets, _ = _boss_targets_for_report(encs)
    fights = conn.execute(
        "SELECT * FROM fights WHERE report_code = ? ORDER BY COALESCE(start_ms, fight_id) ASC, fight_id ASC",
        (code,),
    ).fetchall()

    pulls = [
        {
            "id": int(f["fight_id"]),
            "encounter_id": int(f["encounter_id"]),
            "name": f["encounter_name"] or "Boss",
            "kill": bool(f["kill"]),
            "dur_ms": max(1000, int(f["duration_ms"] or (f["duration_s"] or 1) * 1000)),
            "pct": f["hp_left_pct"],
        }
        for f in fights
    ]

    if pulls:
        groups = _group_timeline_pulls(pulls)
        total_dur = sum(int(g["dur_ms"]) for g in groups) or 1
        bar_groups: list[str] = []
        boss_slots: list[str] = []
        offset_ms = 0

        for g in groups:
            g_dur = int(g["dur_ms"])
            g_name = str(g["name"])
            g_eid = g.get("encounter_id")
            is_kill = bool(g["is_kill"])
            tooltip = str(g["tooltip"])
            state_cls = "is-kill" if is_kill else "is-wipe"

            segs: list[str] = []
            for p in g["pulls"]:
                res_txt = "KILL" if p["kill"] else (f"{p['pct']}% left" if p["pct"] is not None else "wipe")
                seg_cls = "tl-kill" if p["kill"] else "tl-wipe"
                title = f"#{p['id']} {p['name']} · {res_txt} ({fmt_dur_ms(p['dur_ms'])})"
                segs.append(f'<span class="tl-seg {seg_cls}" style="flex:{p["dur_ms"]} 1 0%" title="{esc(title)}"></span>')
            bar_groups.append(f'<div class="tl-group" style="flex:{g_dur} 1 0%">{"".join(segs)}</div>')

            center_pct = (offset_ms + g_dur / 2.0) / total_dur * 100.0
            offset_ms += g_dur
            tip_cls = " tip-left" if center_pct < 10.0 else (" tip-right" if center_pct > 90.0 else "")
            target = boss_targets.get(int(g_eid)) if g_eid is not None else None
            href = f"{report_href}#{target}" if target else report_href
            boss_ic = icons.boss_icon_html(g_name, 24, encounter_id=g_eid, eager=True) or f'<span class="tl-boss-fallback">{esc(g_name[:1].upper())}</span>'
            marker = (
                f'<a class="tl-boss-marker {state_cls}{tip_cls}" href="{esc(href)}" '
                f'data-tooltip="{esc(tooltip)}" aria-label="{esc(tooltip)}">{boss_ic}</a>'
            )
            boss_slots.append(f'<div class="tl-boss-slot {state_cls}" style="flex:{g_dur} 1 0%">{marker}</div>')

        time_tags = ""
        if rep["start_ms"] and rep["end_ms"]:
            time_tags = (
                '<div class="timeline-times">'
                f'<time class="tl-time tl-start" data-epoch-ms="{rep["start_ms"]}">{esc(fmt_hhmm_berlin(rep["start_ms"]))}</time>'
                f'<time class="tl-time tl-end" data-epoch-ms="{rep["end_ms"]}">{esc(fmt_hhmm_berlin(rep["end_ms"]))}</time>'
                "</div>"
            )
        bar_html = f'<div class="timeline-bar"><div class="timeline-segments">{"".join(bar_groups)}</div>{time_tags}</div>'
        bosses_html = f'<div class="timeline-bosses">{"".join(boss_slots)}</div>'
        return bar_html, bosses_html

    # Fallback when no fights exist
    kill_pct = (rep["kills"] / rep["pulls"] * 100.0) if rep["pulls"] else 0.0
    wipe_pct = 100.0 - kill_pct if rep["pulls"] else 0.0
    bar_html = (
        f'<div class="timeline-bar" title="{rep["kills"]} kills / {rep["wipes"]} wipes">'
        f'<div class="timeline-segments">'
        f'<span class="tl-seg tl-kill" style="flex:{kill_pct:.1f} 1 0%"></span>'
        f'<span class="tl-seg tl-wipe" style="flex:{wipe_pct:.1f} 1 0%"></span>'
        f"</div></div>"
    )
    return bar_html, ""


def _strip_audit_trailing_date(title: str, audit_date: str) -> str:
    t = str(title or "").strip()
    d = str(audit_date or "").strip()
    if d:
        t = re.sub(r"\s*[—–\-]\s*" + re.escape(d) + r"\s*$", "", t)
    return t


def render_index_page(
    conn: sqlite3.Connection,
    raids: list[sqlite3.Row],
    audits: list[sqlite3.Row],
    css_ver: str,
    js_ver: str,
    icons: IconCatalog,
) -> str:
    zones_seen: dict[str, tuple[str, int | None]] = {}
    for r in raids:
        zname = r["zone"] or "Raid"
        zones_seen[slugify(zname)] = (zname, r["zone_id"])

    filter_buttons = ['<button type="button" class="filter-pill is-active" data-zone-filter="all">All</button>']
    for zslug, (zname, zid) in sorted(zones_seen.items(), key=lambda kv: kv[1][0]):
        z_ic = icons.zone_icon_html(zname, 16, zone_id=zid, eager=True)
        filter_buttons.append(
            f'<button type="button" class="filter-pill zone-{esc(zslug)}" data-zone-filter="{esc(zslug)}">'
            f"{z_ic}<span>{esc(zname)}</span></button>"
        )
    if audits:
        filter_buttons.append('<button type="button" class="filter-pill zone-audit" data-zone-filter="audit">Audits</button>')

    raid_cards: list[str] = []
    for r in raids:
        code = r["code"]
        zone = r["zone"] or "Raid"
        zslug = slugify(zone)
        encs = conn.execute(
            "SELECT * FROM encounters WHERE report_code = ? ORDER BY sort_order ASC",
            (code,),
        ).fetchall()
        kills = int(r["kills"] or 0)
        wipes = int(r["wipes"] or 0)
        enc_cnt = len(encs)
        k_word = "kill" if kills == 1 else "kills"
        w_word = "wipe" if wipes == 1 else "wipes"
        b_word = "boss" if enc_cnt == 1 else "bosses"
        z_ic = icons.zone_icon_html(zone, 26, zone_id=r["zone_id"], eager=True)
        report_href = f"./reports/{r['slug']}.html"
        bar_html, bosses_html = _render_timeline_parts(conn, r, encs, icons, report_href)

        unkilled = [e for e in encs if not e["best_kill"]]
        if unkilled:
            prog_e = min(
                unkilled,
                key=lambda e: (float(e["best_hp_left_pct"]) if e["best_hp_left_pct"] is not None else 100.0, -int(e["pulls"] or 0)),
            )
            p_name = prog_e["encounter_name"] or "Boss"
            p_ic = icons.boss_icon_html(p_name, 14, encounter_id=prog_e["encounter_id"], eager=True)
            p_pct = prog_e["best_hp_left_pct"]
            p_best = f"{p_pct:.2f}% best" if p_pct is not None else "prog"
            p_wipes = int(prog_e["wipes"] or 0)
            prog_line = (
                f'<div class="card-prog-line">'
                f'<span class="icon-inline nowrap"><span class="muted">Blocked on</span> {p_ic}<strong>{esc(p_name)}</strong></span>'
                f'<span class="nowrap"><span class="text-wipe">{esc(p_best)}</span> '
                f'<span class="muted">({p_wipes} {"wipe" if p_wipes == 1 else "wipes"})</span></span>'
                f"</div>"
            )
        elif encs:
            prog_line = '<div class="card-prog-line"><span class="text-kill"><strong>Full clear</strong></span></div>'
        else:
            prog_line = ""

        raid_cards.append(
            f'<article class="raid-card zone-{esc(zslug)}" data-zone="{esc(zslug)}">'
            f'<a class="raid-card-link" href="{esc(report_href)}">'
            f'<div class="card-top">'
            f'<div class="card-identity">{z_ic}<span class="card-zone">{esc(zone)}</span><span class="card-date">{esc(r["raid_date"] or "")}</span></div>'
            f'<div class="card-stats">'
            f'<span class="text-kill"><strong>{kills}</strong> {k_word}</span>'
            f'<span class="text-wipe"><strong>{wipes}</strong> {w_word}</span>'
            f"<span><strong>{enc_cnt}</strong> {b_word}</span>"
            f"</div></div>"
            f"{prog_line}"
            f"{bar_html}"
            f"</a>"
            f"{bosses_html}"
            f"</article>"
        )

    global_roster = build_global_roster(conn, {}, player_href_prefix="./players")
    audit_items: list[str] = []
    for a in audits:
        kind_lbl = AUDIT_KIND_LABELS.get(a["kind"], "Audit")
        b_ic = icons.boss_icon_html(a["boss_name"] or "", 18, encounter_id=a["encounter_id"])
        p_badge = ""
        if a["player_name"]:
            p_badge = render_player_chip(
                a["player_name"], global_roster, icons, size=14,
                role_override=a["player_role"], cls_override=a["player_class"],
                asset_prefix="./assets", link=False,
            )
        clean_title = _strip_audit_trailing_date(a["title"] or "", a["audit_date"] or "")
        audit_title_html = re.sub(
            r"(\d{4}-\d{2}-\d{2})",
            r'<span class="nowrap">\1</span>',
            esc(clean_title),
        )
        audit_items.append(
            f'<a class="audit-row zone-audit" href="./reports/{esc(a["slug"])}.html" data-zone="audit">'
            f'<span class="pill pill-med">{esc(kind_lbl)}</span>'
            f"{b_ic}"
            f'<span class="audit-title">{audit_title_html}</span>'
            f"{p_badge}"
            f'<span class="audit-date">{esc(a["audit_date"] or "")}</span>'
            f"</a>"
        )

    audits_block = ""
    if audit_items:
        audits_block = (
            '<section class="index-section" data-zone-group="audit">'
            '<h2 class="index-heading">Audits</h2>'
            f'<div class="audit-list">{"".join(audit_items)}</div>'
            "</section>"
        )

    total_kills = sum(int(r["kills"] or 0) for r in raids)
    raid_word = "raid" if len(raids) == 1 else "raids"
    kill_word = "kill" if total_kills == 1 else "kills"
    audit_word = "audit" if len(audits) == 1 else "audits"

    nav_html = render_site_nav("raids", ".", title="Raid Reports")

    body_html = f"""
<header class="index-hero">
  <div class="container">
    {nav_html}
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
    db_path: Path,
    out_dir: Path,
    assets_dir: Path,
) -> list[Path]:
    if not db_path.is_file():
        raise FileNotFoundError(
            f"SQLite database not found at {db_path}. Run: python3 scripts/raid_db.py build"
        )

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        icons = IconCatalog.from_db(conn)
        raids = conn.execute(
            "SELECT * FROM reports ORDER BY raid_date DESC, COALESCE(start_ms, 0) DESC, slug DESC"
        ).fetchall()
        audits = conn.execute(
            "SELECT * FROM audits ORDER BY audit_date DESC, slug DESC"
        ).fetchall()
        report_slug_map = {r["code"]: r["slug"] for r in raids}
        player_slugs = build_player_slugs(conn)
        boss_slugs = build_boss_slugs(conn)

        import site_boss_pages  # noqa: E402
        import site_player_pages  # noqa: E402

        out_reports = out_dir / "reports"
        out_players = out_dir / "players"
        out_bosses = out_dir / "bosses"
        out_assets = out_dir / "assets"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_reports.mkdir(parents=True, exist_ok=True)
        out_players.mkdir(parents=True, exist_ok=True)
        out_bosses.mkdir(parents=True, exist_ok=True)
        out_assets.mkdir(parents=True, exist_ok=True)

        for d in (out_reports, out_players, out_bosses):
            for old in d.glob("*.html"):
                old.unlink()

        css_src = assets_dir / "style.css"
        js_src = assets_dir / "app.js"
        shutil.copy2(css_src, out_assets / "style.css")
        shutil.copy2(js_src, out_assets / "app.js")
        for fname in ROLE_ICON_FILES.values():
            icon_src = assets_dir / fname
            if icon_src.exists():
                shutil.copy2(icon_src, out_assets / fname)
        for fname in BRAND_ASSET_FILES:
            brand_src = assets_dir / fname
            if brand_src.exists():
                shutil.copy2(brand_src, out_assets / fname)
        favicon_ico_src = assets_dir / "favicon.ico"
        if favicon_ico_src.exists():
            shutil.copy2(favicon_ico_src, out_dir / "favicon.ico")
        css_ver = file_hash8(css_src)
        js_ver = file_hash8(js_src)

        (out_dir / ".nojekyll").write_text("", encoding="utf-8")

        written: list[Path] = []
        index_path = out_dir / "index.html"
        index_path.write_text(
            render_index_page(conn, raids, audits, css_ver, js_ver, icons),
            encoding="utf-8",
        )
        written.append(index_path)

        for rep in raids:
            rpath = out_reports / f"{rep['slug']}.html"
            rpath.write_text(
                render_raid_report_page(
                    conn, rep, css_ver, js_ver, icons,
                    player_slugs=player_slugs, boss_slugs=boss_slugs,
                ),
                encoding="utf-8",
            )
            written.append(rpath)

        for audit in audits:
            apath = out_reports / f"{audit['slug']}.html"
            apath.write_text(
                render_audit_page(
                    conn, audit, css_ver, js_ver, icons, report_slug_map,
                    player_slugs=player_slugs, boss_slugs=boss_slugs,
                ),
                encoding="utf-8",
            )
            written.append(apath)

        # Phase 2: Guild Roster & Player Career Pages
        players_idx = out_players / "index.html"
        players_idx.write_text(
            site_player_pages.render_players_index_page(conn, player_slugs, css_ver, js_ver, icons),
            encoding="utf-8",
        )
        written.append(players_idx)

        for pname, pslug in player_slugs.items():
            ppath = out_players / f"{pslug}.html"
            ppath.write_text(
                site_player_pages.render_player_career_page(
                    conn, pname, player_slugs, boss_slugs, report_slug_map, css_ver, js_ver, icons,
                ),
                encoding="utf-8",
            )
            written.append(ppath)

        # Phase 3: Boss Progression & Reference Pages
        bosses_idx = out_bosses / "index.html"
        bosses_idx.write_text(
            site_boss_pages.render_bosses_index_page(conn, boss_slugs, css_ver, js_ver, icons),
            encoding="utf-8",
        )
        written.append(bosses_idx)

        for eid, bslug in boss_slugs.items():
            bpath = out_bosses / f"{bslug}.html"
            bpath.write_text(
                site_boss_pages.render_boss_progression_page(
                    conn, eid, player_slugs, css_ver, js_ver, icons,
                ),
                encoding="utf-8",
            )
            written.append(bpath)
    finally:
        conn.close()

    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build static GitHub Pages site directly from data/raids.sqlite")
    ap.add_argument("--db", type=Path, default=REPO_ROOT / "data" / "raids.sqlite", help="Path to raids.sqlite")
    ap.add_argument("--out", type=Path, default=REPO_ROOT / "_site", help="Output directory for generated HTML")
    ap.add_argument("--assets-dir", type=Path, default=REPO_ROOT / "site", help="Directory containing style.css, app.js, role icons")
    ap.add_argument("--no-auto-build-db", action="store_true", help="Do not auto-build raids.sqlite if missing")
    args = ap.parse_args(argv)

    if not args.db.is_file() and not args.no_auto_build_db:
        import raid_db  # noqa: E402
        raid_db.build_db(db_path=str(args.db))

    written = build_site(args.db, args.out, args.assets_dir)
    print(f"Built {len(written)} HTML file(s) into {args.out} from {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
