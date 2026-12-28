"""Phase 3: Boss Progression & Reference Pages (pure stdlib).

Renders:
  - bosses/index.html (zone-filterable Boss Compendium & Progression directory)
  - bosses/<encounter_id>-<slug>.html (per-boss multi-raid pull/kill/wipe timeline,
    pure inline SVG kill-gap / kill-duration progression chart, mechanic damage ratio
    trend vs Top-Clean baseline, full boss rules cheat-sheet from encounter_rules +
    mechanic_rules, top guild records, and linked audits/annotations)
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from typing import Any

import build_site as bs

_FLASK_ROLE_TAGS: list[tuple[str, str]] = [
    ("distilled wisdom", "Heal"),
    ("supreme power", "Caster"),
    ("titans", "Tank"),
    ("chromatic resistance", "Resist"),
    ("natural aggression", "Phys"),
    ("natural accuracy", "Hit"),
    ("natural precision", "Crit"),
    ("natural swiftness", "Haste"),
]

_SLOT_NORM_MAP: dict[str, str] = {
    "Finger 1": "Ring",
    "Finger 2": "Ring",
    "Trinket 1": "Trinket",
    "Trinket 2": "Trinket",
}


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _classification_pill(classification: str | None) -> str:
    c = (classification or "").strip().lower()
    mapping = {
        "strictly_avoidable": ("AVOIDABLE", "pill-high"),
        "tank_only": ("TANK ONLY", "pill-neutral"),
        "spread_positioning": ("SPREAD / POS", "pill-spread"),
        "spread_or_mitigatable": ("MITIGATABLE", "pill-blue"),
        "unavoidable_raid": ("UNAVOIDABLE", "pill-neutral"),
    }
    lbl, css = mapping.get(c, (c.replace("_", " ").upper() or "UNCLASSIFIED", "pill-neutral"))
    return bs.render_badge(lbl, css)


def _mechanic_kind_pill(kind: str | None) -> str:
    k = (kind or "").strip().lower()
    if not k:
        return ""
    mapping = {
        "dispel_drops_hazard": ("Dispel Hazard", "pill-high"),
        "dispel_bomb": ("Dispel Bomb", "pill-high"),
        "expire_bomb": ("Expire Bomb", "pill-high"),
        "fixate_add": ("Fixate Add", "pill-high"),
        "interruptible": ("Interrupt", "pill-high"),
        "chain": ("Chain", "pill-spread"),
        "ground_zone": ("Ground Zone", "pill-spread"),
        "shared_soak": ("Shared Soak", "pill-spread"),
        "frontal_cone": ("Frontal Cone", "pill-blue"),
        "tank_swap": ("Tank Swap", "pill-blue"),
        "raid_aoe": ("Raid AoE", "pill-neutral"),
        "raid_dot": ("Raid DoT", "pill-neutral"),
        "boss_aura": ("Boss Aura", "pill-neutral"),
        "targeted_hit": ("Targeted", "pill-neutral"),
    }
    lbl, css = mapping.get(k, (k.replace("_", " ").title(), "pill-neutral"))
    return bs.render_badge(lbl, f"{css} mech-kind-pill")


def _format_trigger_event(ev: str) -> str:
    return {
        "on_dispel": "On dispel",
        "on_expire": "On expire",
        "on_melee": "On melee",
        "on_cast": "On cast",
        "on_kill": "On kill",
        "on_stack": "On stack",
        "on_hit": "On hit",
    }.get((ev or "").strip().lower(), (ev or "").replace("_", " ").capitalize())


def _render_boss_sim_profile_html(profile: dict[str, Any], icons: bs.IconCatalog | None = None) -> str:
    if not profile:
        return ""
    rows: list[str] = []

    ec = profile.get("encounter") or {}
    if ec:
        c_chips: list[str] = []
        if ec.get("mob_type_name"):
            fam = f" · {ec['creature_family_name']}" if ec.get("creature_family_name") else ""
            c_chips.append(bs.render_badge(f"{ec['mob_type_name']}{fam}", "pill-blue"))
        if ec.get("armor"):
            c_chips.append(f'<span class="meta-chip">Armor {int(ec["armor"]):,}</span>')
        if ec.get("min_base_damage") and ec.get("swing_speed"):
            c_chips.append(
                f'<span class="meta-chip">Melee {float(ec["min_base_damage"]):,.0f} / {float(ec["swing_speed"]):.1f}s</span>'
            )
        flag_styles = {
            "Parry Haste": "pill-med",
            "Can Crush": "pill-high",
            "Dual Wield": "pill-med",
            "Bleed Immune": "pill-neutral",
            "Mounted": "pill-neutral",
            "Suppress Dodge": "pill-high",
        }
        for fl in ec.get("flags") or []:
            c_chips.append(bs.render_badge(fl, flag_styles.get(fl, "pill-neutral")))
        hm = ec.get("healing_model") or {}
        if hm.get("hps"):
            insp_pct = float(hm.get("inspiration_uptime") or 0.0) * 100.0
            c_chips.append(
                bs.render_badge(
                    f"Tank Ref: {float(hm['hps']):.0f} HPS · {float(hm.get('cadence_seconds') or 0):.2f}s · {insp_pct:.0f}% Insp",
                    "pill-gold",
                )
            )
        if c_chips:
            rows.append(
                '<div class="boss-sim-row">'
                '<span class="boss-sim-label">WoWSims Profile</span>'
                f'<span class="boss-sim-values">{" ".join(c_chips)}</span>'
                "</div>"
            )

    zc = profile.get("zone_consumables") or []
    mc = profile.get("mob_consumables") or []
    if zc or mc:
        def _con_chip(c: dict[str, Any], tip: str) -> str:
            nm = c["name"]
            nl = nm.lower()
            role_tag = next((lbl for tok, lbl in _FLASK_ROLE_TAGS if tok in nl), "")
            tag_html = f' <span class="flask-role-tag">{bs.esc(role_tag)}</span>' if role_tag else ""
            cid = icons.lookup_item_id(c.get("item_id"), nm) if icons else None
            ic = icons.ability_icon_html(nm, 15, title=None if cid else nm) if icons else ""
            inner = f"{ic}<span>{bs.esc(nm)}</span>{tag_html}" if ic else f"{bs.esc(nm)}{tag_html}"
            cls = "meta-chip item-link icon-inline" if ic else "meta-chip item-link"
            return bs.render_wowhead_item_link(
                inner,
                cid,
                cls=cls,
                aria_label=f"{nm} ({tip}{', ' + role_tag if role_tag else ''})",
                fallback_tag="span",
                fallback_title=tip,
            )
        con_chips = [
            _con_chip(c, "Zone-scoped consumable") for c in zc
        ] + [
            _con_chip(c, "Mob-type slaying consumable") for c in mc
        ]
        rows.append(
            '<div class="boss-sim-row">'
            '<span class="boss-sim-label">Active Consumes</span>'
            f'<span class="boss-sim-values">{" ".join(con_chips)}</span>'
            "</div>"
        )

    z = profile.get("zone") or {}
    if z.get("area_type_names"):
        chips = [f'<span class="muted">{bs.esc(nm)}</span>' for nm in z["area_type_names"]]
        rows.append(
            '<div class="boss-sim-row boss-sim-row-meta">'
            '<span class="boss-sim-label">Terrain</span>'
            f'<span class="boss-sim-values">{" · ".join(chips)}</span>'
            "</div>"
        )

    if not rows:
        return ""
    return f'<div class="boss-sim-profile">{"".join(rows)}</div>'


def _render_progression_svg(
    fights: list[sqlite3.Row],
    target_kill_s: float | None,
) -> str:
    """Pure inline SVG chart: HP% remaining curve for progression/multi-pull bosses,
    or kill duration trend vs Clean Median for farm bosses."""
    if not fights:
        return ""

    has_wipes = any(not bool(f["kill"]) for f in fights)
    w, h = 860, 220
    pad_l, pad_r, pad_t, pad_b = 48, 26, 26, 38
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    n = len(fights)
    x_inset = 42.0 if n <= 4 else 12.0
    usable_w = max(1.0, plot_w - 2.0 * x_inset)

    def x_at(idx: int) -> float:
        if n == 1:
            return pad_l + plot_w / 2.0
        return pad_l + x_inset + (idx / (n - 1)) * usable_w

    # Identify raid date boundaries for visual separators & labels
    raid_spans: list[tuple[str, int, int]] = []
    for idx, f in enumerate(fights):
        rd = f["raid_date"] or ""
        if raid_spans and raid_spans[-1][0] == rd:
            raid_spans[-1] = (rd, raid_spans[-1][1], idx)
        else:
            raid_spans.append((rd, idx, idx))

    parts: list[str] = [
        f'<svg class="prog-svg" viewBox="0 0 {w} {h}" role="img" '
        f'aria-label="Boss pull progression chart" preserveAspectRatio="xMidYMid meet">'
    ]

    if has_wipes:
        # Y-axis: 0% (bottom, kill) to 100% (top)
        def y_pct(pct: float) -> float:
            clamped = max(0.0, min(100.0, pct))
            return pad_t + (1.0 - clamped / 100.0) * plot_h

        for tick in (100, 75, 50, 25, 0):
            yy = y_pct(float(tick))
            cls = "svg-grid-kill" if tick == 0 else "svg-grid"
            parts.append(f'<line class="{cls}" x1="{pad_l}" y1="{yy:.1f}" x2="{w - pad_r}" y2="{yy:.1f}" />')
            lbl = "KILL" if tick == 0 else f"{tick}%"
            parts.append(f'<text class="svg-axis-lbl" x="{pad_l - 8}" y="{yy + 3.5:.1f}" text-anchor="end">{lbl}</text>')

        # Raid night separators & labels
        for s_idx, (rd, i0, i1) in enumerate(raid_spans):
            if s_idx > 0:
                sep_x = (x_at(i0 - 1) + x_at(i0)) / 2.0
                parts.append(f'<line class="svg-raid-sep" x1="{sep_x:.1f}" y1="{pad_t}" x2="{sep_x:.1f}" y2="{pad_t + plot_h}" />')
            mid_x = (x_at(i0) + x_at(i1)) / 2.0
            parts.append(f'<text class="svg-date-lbl" x="{mid_x:.1f}" y="{h - 10}" text-anchor="middle">{bs.esc(rd)}</text>')

        pts: list[tuple[float, float, sqlite3.Row, float]] = []
        best_pt: tuple[float, float, sqlite3.Row, float] | None = None
        best_idx = 0
        for idx, f in enumerate(fights):
            pct = 0.0 if f["kill"] else float(f["hp_left_pct"] if f["hp_left_pct"] is not None else 100.0)
            px, py = x_at(idx), y_pct(pct)
            pts.append((px, py, f, pct))
            if best_pt is None or pct < best_pt[3]:
                best_pt = (px, py, f, pct)
                best_idx = idx

        if len(pts) >= 2:
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py, _, _ in pts)
            parts.append(f'<polyline class="svg-line" points="{poly}" />')
            # Running best-so-far dashed curve
            best_so_far = 100.0
            b_pts = []
            for px, _, _, pct in pts:
                best_so_far = min(best_so_far, pct)
                b_pts.append(f"{px:.1f},{y_pct(best_so_far):.1f}")
            parts.append(f'<polyline class="svg-best-line" points="{" ".join(b_pts)}" />')

        for px, py, f, pct in pts:
            is_k = bool(f["kill"])
            dot_cls = "svg-dot-kill" if is_k else "svg-dot-wipe"
            r_px = 5.0 if (best_pt and best_pt[2]["fight_id"] == f["fight_id"] and best_pt[2]["report_code"] == f["report_code"]) else 4.0
            res_s = "KILL" if is_k else f"{pct:.2f}% left"
            tip = f"{f['raid_date']} · Pull #{f['fight_id']} · {res_s} ({bs.fmt_dur_s(f['duration_s'])})"
            parts.append(
                f'<circle class="{dot_cls}" cx="{px:.1f}" cy="{py:.1f}" r="{r_px}" '
                f'tabindex="0" data-tip="{bs.esc(tip)}">'
                f"<title>{bs.esc(tip)}</title></circle>"
            )

        if best_pt and not best_pt[2]["kill"]:
            bpx, bpy, bf, bpct = best_pt
            anchor = "end" if bpx > w - 160 else "start"
            dx = -10 if anchor == "end" else 10
            label_y = max(pad_t + 12, bpy - 12)
            if best_idx > 0:
                prev_px, prev_py, _, _ = pts[best_idx - 1]
                if prev_py < bpy and abs(bpx - prev_px) < 140:
                    label_y = max(pad_t + 10, min(bpy, prev_py) - 14)
            label_txt = f'Best #{bf["fight_id"]}: {bpct:.2f}% left'
            pill_w = len(label_txt) * 6.4 + 14.0
            pill_h = 18.0
            tx = bpx + dx
            rx = tx - pill_w + 5.0 if anchor == "end" else tx - 5.0
            ry = label_y - 12.5
            parts.append(
                f'<rect class="svg-callout-bg" x="{rx:.1f}" y="{ry:.1f}" width="{pill_w:.1f}" height="{pill_h:.1f}" rx="4" />'
                f'<text class="svg-callout" x="{tx:.1f}" y="{label_y:.1f}" text-anchor="{anchor}">'
                f"{bs.esc(label_txt)}</text>"
            )
        caption = f"Pull-by-pull boss HP remaining across {len(raid_spans)} raid(s) · {n} pulls (dashed gold = running best)"
    else:
        # Farm boss (100% kills): plot kill duration vs Clean Median
        durs = [float(f["duration_s"] or 0) for f in fights]
        max_d = max(durs + ([float(target_kill_s)] if target_kill_s else [60.0]))
        y_max = max(60.0, ((int(max_d) // 30) + 2) * 30.0)

        def y_dur(sec: float) -> float:
            return pad_t + (1.0 - max(0.0, min(y_max, sec)) / y_max) * plot_h

        for frac in (1.0, 0.75, 0.5, 0.25, 0.0):
            val = y_max * frac
            yy = y_dur(val)
            parts.append(f'<line class="svg-grid" x1="{pad_l}" y1="{yy:.1f}" x2="{w - pad_r}" y2="{yy:.1f}" />')
            parts.append(f'<text class="svg-axis-lbl" x="{pad_l - 8}" y="{yy + 3.5:.1f}" text-anchor="end">{bs.fmt_dur_s(val)}</text>')

        if target_kill_s and target_kill_s > 0:
            ty = y_dur(float(target_kill_s))
            parts.append(f'<line class="svg-target-line" x1="{pad_l}" y1="{ty:.1f}" x2="{w - pad_r}" y2="{ty:.1f}" />')
            parts.append(
                f'<text class="svg-callout" x="{w - pad_r - 4}" y="{max(pad_t + 11, ty - 5):.1f}" text-anchor="end">'
                f'Ref Med: {bs.fmt_dur_s(target_kill_s)}</text>'
            )

        pts_d: list[tuple[float, float, sqlite3.Row]] = []
        for idx, f in enumerate(fights):
            px = x_at(idx)
            py = y_dur(float(f["duration_s"] or 0))
            pts_d.append((px, py, f))
            parts.append(f'<text class="svg-date-lbl" x="{px:.1f}" y="{h - 10}" text-anchor="middle">{bs.esc(f["raid_date"] or "")}</text>')

        if len(pts_d) >= 2:
            poly = " ".join(f"{px:.1f},{py:.1f}" for px, py, _ in pts_d)
            parts.append(f'<polyline class="svg-line svg-line-kill" points="{poly}" />')
        for px, py, f in pts_d:
            tip = f"{f['raid_date']} · KILL #{f['fight_id']} ({bs.fmt_dur_s(f['duration_s'])})"
            parts.append(
                f'<circle class="svg-dot-kill" cx="{px:.1f}" cy="{py:.1f}" r="5" '
                f'tabindex="0" data-tip="{bs.esc(tip)}">'
                f"<title>{bs.esc(tip)}</title></circle>"
            )
            parts.append(
                f'<text class="svg-val-lbl" x="{px:.1f}" y="{max(pad_t + 11, py - 9):.1f}" text-anchor="middle">'
                f'{bs.fmt_dur_s(f["duration_s"])}</text>'
            )
        caption = f"Kill duration trend across {n} kill(s)" + (f" vs Ref Top-Clean Median ({bs.fmt_dur_s(target_kill_s)})" if target_kill_s else "")

    parts.append("</svg>")
    return f'<div class="prog-chart-card">{"".join(parts)}<div class="prog-chart-caption muted">{bs.esc(caption)}</div></div>'


def render_bosses_index_page(
    conn: sqlite3.Connection,
    boss_slugs: dict[int, str],
    css_ver: str,
    js_ver: str,
    icons: bs.IconCatalog,
) -> str:
    """Render bosses/index.html — zone-filterable Boss Compendium & Progression directory."""
    # Collect metadata from encounter_rules + encounters
    rules_map: dict[int, sqlite3.Row] = {
        int(r["encounter_id"]): r
        for r in conn.execute("SELECT * FROM encounter_rules").fetchall()
    }
    mech_counts: dict[int, int] = {
        int(r["encounter_id"]): int(r["cnt"])
        for r in conn.execute("SELECT encounter_id, COUNT(*) AS cnt FROM mechanic_rules GROUP BY encounter_id").fetchall()
    }
    # Precompute guild loot demand per boss (matching #guild-upgrade-drops)
    boss_loot_demand: dict[str, tuple[int, int]] = {}
    has_diff_idx = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_gear_diff'").fetchone()
    )
    if has_diff_idx:
        slot_by_wcl = {
            0: "Head", 1: "Neck", 2: "Shoulder", 4: "Chest", 5: "Waist", 6: "Legs",
            7: "Feet", 8: "Wrist", 9: "Hands", 14: "Back", 15: "Main Hand",
            16: "Off Hand", 17: "Ranged",
        }
        preset_specs: dict[int, dict[str, str]] = {}
        for pr in conn.execute("SELECT DISTINCT item_id, wcl_spec, tier FROM sim_presets").fetchall():
            iid = int(pr["item_id"])
            sp = str(pr["wcl_spec"])
            tk = str(pr["tier"]).lower()
            if preset_specs.setdefault(iid, {}).get(sp) != "bis":
                preset_specs[iid][sp] = tk
        gear_by_spec: dict[str, list[tuple[str, int, int]]] = {}
        for rg in conn.execute(
            "SELECT player_name, spec, wcl_slot, equipped_item_id, status FROM player_gear_diff WHERE status NOT IN ('BiS', 'Above Pre-BiS')"
        ).fetchall():
            gear_by_spec.setdefault(str(rg["spec"]), []).append(
                (str(rg["player_name"]), int(rg["wcl_slot"]) if rg["wcl_slot"] is not None else -1, int(rg["equipped_item_id"] or 0))
            )
        items_by_boss: dict[str, list[tuple[int, str]]] = {}
        for ir in conn.execute("SELECT item_id, slot_name, source FROM sim_items WHERE source LIKE 'Drop: %'").fetchall():
            src = str(ir["source"] or "")[6:]
            bname = src.split(" (", 1)[0].strip().lower()
            if bname:
                items_by_boss.setdefault(bname, []).append((int(ir["item_id"]), str(ir["slot_name"] or "")))
        for bname_low, blist in items_by_boss.items():
            drops_needed = 0
            total_needs = 0
            for iid, sn in blist:
                sp_map = preset_specs.get(iid)
                if not sp_map:
                    continue
                seen_p: set[str] = set()
                for sp in sp_map:
                    for pn, rg_slot, eq_id in gear_by_spec.get(sp, ()):
                        if pn in seen_p or eq_id == iid:
                            continue
                        slot_ok = (
                            (sn in ("Finger 1", "Finger 2") and rg_slot in (10, 11))
                            or (sn in ("Trinket 1", "Trinket 2") and rg_slot in (12, 13))
                            or (sn and sn == slot_by_wcl.get(rg_slot, ""))
                        )
                        if slot_ok:
                            seen_p.add(pn)
                if seen_p:
                    drops_needed += 1
                    total_needs += len(seen_p)
            if drops_needed:
                boss_loot_demand[bname_low] = (drops_needed, total_needs)
    enc_agg_rows = conn.execute(
        """SELECT e.encounter_id, e.encounter_name, r.zone, r.zone_id,
                  COUNT(DISTINCT e.report_code) AS raids,
                  SUM(e.pulls) AS pulls,
                  SUM(e.kills) AS kills,
                  SUM(e.wipes) AS wipes,
                  MIN(CASE WHEN e.best_kill = 1 THEN e.best_duration_s END) AS fastest_kill_s,
                  MIN(CASE WHEN e.best_kill = 0 THEN e.best_hp_left_pct END) AS best_wipe_pct,
                  MAX(e.median_kill_duration_s) AS med_dur_s,
                  MAX(e.raid_date) AS latest_date
           FROM encounters e
           JOIN reports r ON r.code = e.report_code
           GROUP BY e.encounter_id"""
    ).fetchall()
    enc_map = {int(r["encounter_id"]): r for r in enc_agg_rows}

    # Latest report slug per encounter
    latest_rep_map: dict[int, tuple[str, str, int]] = {}
    for row in conn.execute(
        """SELECT e.encounter_id, e.encounter_name, e.is_deep_dive, r.slug, r.raid_date, r.start_ms
           FROM encounters e
           JOIN reports r ON r.code = e.report_code
           ORDER BY r.raid_date DESC, COALESCE(r.start_ms, 0) DESC"""
    ).fetchall():
        eid = int(row["encounter_id"])
        if eid not in latest_rep_map:
            latest_rep_map[eid] = (row["slug"], row["raid_date"] or "", int(row["is_deep_dive"] or 0))

    all_eids = sorted(set(rules_map.keys()) | set(enc_map.keys()))
    by_zone: dict[str, list[dict[str, Any]]] = {}
    zone_ids: dict[str, int | None] = {}

    killed_bosses = 0
    prog_bosses = 0
    curated_cnt = 0

    for eid in all_eids:
        er = rules_map.get(eid)
        ea = enc_map.get(eid)
        name = (ea["encounter_name"] if ea else None) or (er["name"] if er else f"Encounter {eid}")
        zone = (ea["zone"] if ea and ea["zone"] else None) or (er["zone"] if er and er["zone"] else "Other")
        zid = ea["zone_id"] if ea else icons.zone_ids.get(zone.lower())
        zone_ids[zone] = zid

        pulls = int(ea["pulls"] or 0) if ea else 0
        kills = int(ea["kills"] or 0) if ea else 0
        wipes = int(ea["wipes"] or 0) if ea else 0
        raids = int(ea["raids"] or 0) if ea else 0
        has_cur = bool(er and er["has_curated"])
        has_base = bool(er and er["has_baseline"])
        if has_cur:
            curated_cnt += 1
        if kills > 0:
            killed_bosses += 1
        elif pulls > 0:
            prog_bosses += 1

        by_zone.setdefault(zone, []).append({
            "eid": eid,
            "name": name,
            "zone": zone,
            "slug": boss_slugs.get(eid, f"{eid}-{bs.ascii_slugify(name)}"),
            "raids": raids,
            "pulls": pulls,
            "kills": kills,
            "wipes": wipes,
            "fastest_kill_s": ea["fastest_kill_s"] if ea else None,
            "best_wipe_pct": ea["best_wipe_pct"] if ea else None,
            "med_dur_s": (ea["med_dur_s"] if ea and ea["med_dur_s"] else None) or (er["target_kill_duration_s"] if er else None),
            "latest_date": ea["latest_date"] if ea else "",
            "latest_rep": latest_rep_map.get(eid),
            "has_curated": has_cur,
            "has_baseline": has_base,
            "mech_count": mech_counts.get(eid, 0),
        })

    filter_buttons = ['<button type="button" class="filter-pill is-active" data-zone-filter="all">All</button>']
    zone_sections: list[str] = []

    for zone in sorted(by_zone.keys()):
        zslug = bs.slugify(zone)
        zid = zone_ids.get(zone)
        z_ic_sm = icons.zone_icon_html(zone, 16, zone_id=zid, eager=True)
        z_ic_md = icons.zone_icon_html(zone, 22, zone_id=zid, eager=True)
        filter_buttons.append(
            f'<button type="button" class="filter-pill zone-{bs.esc(zslug)}" data-zone-filter="{bs.esc(zslug)}">'
            f"{z_ic_sm}<span>{bs.esc(zone)}</span></button>"
        )

        # Sort progression bosses first, then by encounter_id
        items = sorted(by_zone[zone], key=lambda x: (0 if (x["pulls"] > 0 and x["kills"] == 0) else 1, x["eid"]))
        trs: list[str] = []
        for idx, b in enumerate(items):
            b_ic = icons.boss_icon_html(b["name"], 20, encounter_id=b["eid"], eager=(idx < 15))
            b_cell = (
                f'<span class="icon-inline">{b_ic}'
                f'<a class="boss-jump" href="./{bs.esc(b["slug"])}.html">{bs.esc(b["name"])}</a></span>'
            )
            if b["kills"] > 0 and b["wipes"] == 0:
                status_html = bs.render_badge("ON FARM", "pill-kill")
                status_sort = 0.0
            elif b["kills"] > 0:
                status_html = bs.render_badge("KILLED", "pill-ok")
                status_sort = 1.0
            elif b["pulls"] > 0:
                bp = b["best_wipe_pct"]
                lbl = f"PROG · {bp:.2f}% left" if bp is not None else "PROGRESSION"
                status_html = bs.render_badge(lbl, "pill-pct-left")
                status_sort = 10.0 + (float(bp) if bp is not None else 100.0)
            else:
                status_html = bs.render_badge("REFERENCE", "pill-neutral")
                status_sort = 200.0

            if b["fastest_kill_s"] is not None:
                best_s = bs.fmt_dur_s(b["fastest_kill_s"])
                if b["med_dur_s"]:
                    best_s += f" (med {bs.fmt_dur_s(b['med_dur_s'])})"
                best_sort = float(b["fastest_kill_s"])
            elif b["best_wipe_pct"] is not None:
                best_s = f"{b['best_wipe_pct']:.2f}% left"
                best_sort = 10000.0 + float(b["best_wipe_pct"])
            else:
                best_s = f"Target {bs.fmt_dur_s(b['med_dur_s'])}" if b["med_dur_s"] else "-"
                best_sort = 99999.0

            if b["has_curated"] and b["has_baseline"]:
                rule_html = '<span class="muted">Curated + Baseline</span>'
                rule_sort = 2
            elif b["has_curated"]:
                rule_html = bs.render_badge("Curated", "pill-blue")
                rule_sort = 1
            elif b["has_baseline"]:
                rule_html = bs.render_badge("Baseline", "pill-neutral")
                rule_sort = 0
            else:
                rule_html = '<span class="muted">-</span>'
                rule_sort = -1

            ld_drops, ld_needs = boss_loot_demand.get(b["name"].strip().lower(), (0, 0))
            if ld_drops:
                loot_html = f'<span class="nowrap"><strong>{ld_drops}</strong> <span class="muted">({ld_needs} need)</span></span>'
            else:
                loot_html = '<span class="muted">-</span>'

            if b["latest_rep"]:
                rslug, rdate, is_dd = b["latest_rep"]
                anchor = bs.slugify(b["name"]) if is_dd else f"farm-boss-{bs.slugify(b['name'])}"
                latest_html = f'<a href="../reports/{bs.esc(rslug)}.html#{bs.esc(anchor)}">{bs.esc(rdate)}</a>'
            else:
                latest_html = '<span class="muted">-</span>'

            trs.append(bs.tr_row([
                bs.td(b_cell, "left", "cell-boss", sort_val=b["name"].lower()),
                bs.td(status_html, "left", sort_val=status_sort),
                bs.td(str(b["raids"]), "right", sort_val=b["raids"]),
                bs.td(f"{b['pulls']} ({b['kills']}K/{b['wipes']}W)" if b["pulls"] else "-", "right", sort_val=b["pulls"]),
                bs.td(best_s, "right", sort_val=best_sort),
                bs.td(loot_html, "right", sort_val=ld_needs),
                bs.td(latest_html, "left", sort_val=b["latest_date"]),
                bs.td(rule_html, "left", sort_val=rule_sort),
                bs.td(str(b["mech_count"]), "right", sort_val=b["mech_count"]),
            ]))

        tbl = bs.render_data_table(
            [
                ("Boss", "left"), ("Status", "left"), ("Raids", "right"), ("Pulls (K/W)", "right"),
                ("Best / Ref Med", "right"), ("Upgrades", "right"), ("Latest Raid", "left"), ("Rulebook", "left"), ("Rules", "right"),
            ],
            trs,
        )
        zone_sections.append(
            f'<section class="index-section boss-zone-group zone-{bs.esc(zslug)}" data-zone="{bs.esc(zslug)}">'
            f'<h2 class="index-heading icon-inline">{z_ic_md}<span>{bs.esc(zone)}</span></h2>'
            f"{tbl}"
            f"</section>"
        )

    nav_html = bs.render_site_nav("bosses", "..", title="Boss Progression & Reference")

    body_html = f"""
<header class="index-hero">
  <div class="container">
    {nav_html}
    <div class="index-metrics">
      <span class="meta-chip"><strong>{len(all_eids)}</strong> bosses</span>
      <span class="meta-chip"><strong class="text-kill">{killed_bosses}</strong> killed</span>
      <span class="meta-chip"><strong class="text-wipe">{prog_bosses}</strong> in progression</span>
      <span class="meta-chip"><strong>{curated_cnt}</strong> curated rulebooks</span>
    </div>
  </div>
</header>

<main class="container index-main">
  <div class="filter-bar" role="group" aria-label="Filter bosses by zone">
    {"".join(filter_buttons)}
  </div>
  {"".join(zone_sections)}
</main>
"""
    return bs.render_page_shell(
        page_title="Boss Progression & Reference — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class="page-bosses",
    )


def render_boss_progression_page(
    conn: sqlite3.Connection,
    encounter_id: int,
    player_slugs: dict[str, str],
    css_ver: str,
    js_ver: str,
    icons: bs.IconCatalog,
) -> str:
    """Render bosses/<encounter_id>-<slug>.html — multi-raid progression & boss rulebook."""
    rule = conn.execute(
        "SELECT * FROM encounter_rules WHERE encounter_id = ?", (encounter_id,)
    ).fetchone()
    mech_rules = conn.execute(
        """SELECT * FROM mechanic_rules
           WHERE encounter_id = ?
           ORDER BY CASE classification
             WHEN 'tank_only' THEN 1
             WHEN 'strictly_avoidable' THEN 2
             WHEN 'spread_positioning' THEN 3
             WHEN 'spread_or_mitigatable' THEN 4
             WHEN 'unavoidable_raid' THEN 5
             ELSE 6 END, COALESCE(base_nt_dpm, 0) DESC, ability_name ASC""",
        (encounter_id,),
    ).fetchall()

    enc_rows = conn.execute(
        """SELECT e.*, r.zone, r.zone_id, r.slug AS report_slug, r.start_ms
           FROM encounters e
           JOIN reports r ON r.code = e.report_code
           WHERE e.encounter_id = ?
           ORDER BY e.raid_date ASC, COALESCE(r.start_ms, 0) ASC""",
        (encounter_id,),
    ).fetchall()

    fights = conn.execute(
        """SELECT f.*, r.slug AS report_slug, r.start_ms AS report_start_ms
           FROM fights f
           JOIN reports r ON r.code = f.report_code
           WHERE f.encounter_id = ?
           ORDER BY f.raid_date ASC, COALESCE(r.start_ms, 0) ASC, f.fight_id ASC""",
        (encounter_id,),
    ).fetchall()

    mechs_hist = conn.execute(
        """SELECT m.*, r.start_ms
           FROM mechanics m
           JOIN reports r ON r.code = m.report_code
           WHERE m.encounter_id = ?
           ORDER BY m.raid_date ASC, COALESCE(r.start_ms, 0) ASC, m.sort_order ASC""",
        (encounter_id,),
    ).fetchall()

    audits = conn.execute(
        "SELECT * FROM audits WHERE encounter_id = ? ORDER BY audit_date DESC, slug DESC",
        (encounter_id,),
    ).fetchall()
    annotations = conn.execute(
        """SELECT a.*, r.raid_date, r.zone, r.slug AS report_slug
           FROM report_annotations a
           JOIN reports r ON r.code = a.report_code
           WHERE a.encounter_id = ?
           ORDER BY r.raid_date DESC, a.created_at DESC""",
        (encounter_id,),
    ).fetchall()

    boss_name = (
        (enc_rows[-1]["encounter_name"] if enc_rows else None)
        or (rule["name"] if rule else f"Encounter {encounter_id}")
    )
    zone = (
        (enc_rows[-1]["zone"] if enc_rows and enc_rows[-1]["zone"] else None)
        or (rule["zone"] if rule and rule["zone"] else "Raid")
    )
    zone_id = (enc_rows[-1]["zone_id"] if enc_rows else None) or icons.zone_ids.get(zone.lower())
    zone_slug = bs.slugify(zone)

    total_pulls = sum(int(e["pulls"] or 0) for e in enc_rows)
    total_kills = sum(int(e["kills"] or 0) for e in enc_rows)
    total_wipes = sum(int(e["wipes"] or 0) for e in enc_rows)
    fastest_kill = min((int(e["best_duration_s"]) for e in enc_rows if e["best_kill"] and e["best_duration_s"]), default=None)
    best_wipe_pct = min((float(e["best_hp_left_pct"]) for e in enc_rows if not e["best_kill"] and e["best_hp_left_pct"] is not None), default=None)
    target_dur = (
        (rule["target_kill_duration_s"] if rule and rule["target_kill_duration_s"] else None)
        or max((float(e["median_kill_duration_s"]) for e in enc_rows if e["median_kill_duration_s"]), default=None)
    )

    global_roster = bs.build_global_roster(conn, player_slugs, player_href_prefix="../players")
    sections: list[str] = []

    # 1. Overview / Tactics Summary Card from encounter_rules + WoWSims combat profile
    import raid_db as rdb

    sim_profile = rdb.get_boss_sim_profile(conn, boss_name, zone)
    sim_html = _render_boss_sim_profile_html(sim_profile, icons=icons)
    rule_has_body = bool(rule and (rule["summary"] or rule["tank_swap_ability"] or _loads(rule["analysis_notes_json"], [])))
    if rule_has_body or sim_html:
        card_parts: list[str] = []
        if rule and rule["summary"]:
            card_parts.append(f'<p class="audit-summary-text">{bs.inject_ability_icons_html(rule["summary"], icons, 14, encounter_id=encounter_id)}</p>')
        if sim_html:
            card_parts.append(sim_html)
        if rule and rule["tank_swap_ability"]:
            ts_ab = rule["tank_swap_ability"]
            ts_link = bs.render_ability_link(
                ts_ab, icons, encounter_id=encounter_id, icon_size=16,
                label_html=f"<strong>{bs.esc(ts_ab)}</strong>",
                cls="spell-link icon-inline",
            )
            stacks_s = f" (max {rule['tank_swap_max_stacks']} stack)" if rule["tank_swap_max_stacks"] else ""
            card_parts.append(
                f'<div class="tank-swap-callout">'
                f'<span class="pill pill-high">TANK SWAP</span>'
                f'<span class="icon-inline">{ts_link}{bs.esc(stacks_s)}</span>'
                f'<span class="tank-swap-desc">{bs.inject_ability_icons_html(rule["tank_swap_explanation"] or "", icons, 13, encounter_id=encounter_id)}</span>'
                f"</div>"
            )
        notes = _loads(rule["analysis_notes_json"], []) if rule else []
        if notes:
            card_parts.append(
                f'<details class="boss-tech-notes">'
                f'<summary>Analysis &amp; Telemetry Notes ({len(notes)})</summary>'
                f'<ul class="md-list boss-notes-list">'
                + "".join(f"<li>{bs.inject_ability_icons_html(n, icons, 13, encounter_id=encounter_id)}</li>" for n in notes)
                + "</ul></details>"
            )
        sections.append(f'<section class="audit-summary-card boss-overview-card">{"".join(card_parts)}</section>')

    # 2. Linked Audits & Boss Coaching Annotations
    if audits or annotations:
        ac_parts: list[str] = []
        if audits:
            a_cards = []
            for a in audits:
                klbl = bs.AUDIT_KIND_LABELS.get(a["kind"], "Audit")
                p_badge = ""
                if a["player_name"]:
                    p_badge = bs.render_player_chip(
                        a["player_name"], global_roster, icons, size=14,
                        role_override=a["player_role"], cls_override=a["player_class"],
                        asset_prefix="../assets", link=False,
                    )
                a_cards.append(
                    f'<a class="audit-row zone-audit" href="../reports/{bs.esc(a["slug"])}.html">'
                    f'<span class="pill pill-med">{bs.esc(klbl)}</span>'
                    f'<span class="audit-title">{bs.esc(a["title"])}</span>'
                    f"{p_badge}"
                    f'<span class="audit-date">{bs.esc(a["audit_date"] or "")}</span>'
                    f"</a>"
                )
            ac_parts.append(f'<div class="audit-list">{"".join(a_cards)}</div>')
        if annotations:
            ann_cards = []
            for an in annotations:
                tag = (an["tag"] or "note").lower()
                tlbl = bs.ANNOTATION_TAG_LABELS.get(tag, tag.capitalize())
                p_chip = (
                    bs.render_player_chip(an["player_name"], global_roster, icons, size=14, asset_prefix="../assets")
                    if an["player_name"]
                    else ""
                )
                rlink = f'<a class="meta-chip" href="../reports/{bs.esc(an["report_slug"])}.html">{bs.esc(an["raid_date"])}</a>'
                ann_cards.append(
                    f'<div class="annotation-card tag-{bs.esc(tag)}">'
                    f'<div class="annotation-head">'
                    f'<span class="pill pill-ann-{bs.esc(tag)}">{bs.esc(tlbl)}</span>'
                    f'<strong class="annotation-title">{bs.esc(an["title"])}</strong>'
                    f"{p_chip}{rlink}"
                    f'<span class="annotation-author muted">{bs.esc(an["author"] or "")}</span>'
                    f"</div>"
                    f'<p class="annotation-body">{bs.esc(an["body"])}</p>'
                    f"</div>"
                )
            ac_parts.append(f'<div class="annotation-stack">{"".join(ann_cards)}</div>')
        ac_cnt = len(audits) + len(annotations)
        sections.append(
            f'<details class="report-section kind-priorities" id="boss-audits" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Audits &amp; Tactical Notes</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{ac_cnt} " + ("item" if ac_cnt == 1 else "items"), "pill-gold")}</span></summary>'
            f'<div class="section-body">{"".join(ac_parts)}</div>'
            f"</details>"
        )

    # 3. Multi-Raid Progression Timeline & Kill-Gap Curve
    if enc_rows:
        svg_html = _render_progression_svg(fights, float(target_dur) if target_dur else None)
        p_trs: list[str] = []
        for e in reversed(enc_rows):
            anchor = bs.slugify(boss_name) if e["is_deep_dive"] else f"farm-boss-{bs.slugify(boss_name)}"
            r_link = f'<a href="../reports/{bs.esc(e["report_slug"])}.html#{bs.esc(anchor)}">{bs.esc(e["raid_date"])}</a>'

            if e["best_kill"]:
                res_html = bs.render_badge("KILL", "pill-kill")
                res_sort = 0.0
            else:
                pct = e["best_hp_left_pct"]
                res_html = bs.render_badge(f"{pct:.2f}% left" if pct is not None else "wipe", "pill-pct-left")
                res_sort = float(pct) if pct is not None else 100.0

            dur_s = e["best_duration_s"]
            med_s = e["median_kill_duration_s"] or target_dur
            dur_txt = bs.fmt_dur_s(dur_s) + (f" ({bs.fmt_dur_s(med_s)})" if med_s else "")

            if e["kill_gap_hp"]:
                kg_html = bs.stack_html([
                    (f"<strong>{bs.fmt_num(e['kill_gap_hp'])} HP</strong>", ""),
                    (f"~{e['kill_gap_s']}s short", "cell-sub"),
                ])
                kg_sort = int(e["kill_gap_hp"])
            else:
                kg_html = '<span class="muted">-</span>'
                kg_sort = 0

            ed_bits = []
            if e["avoidable_deaths"]:
                ed_bits.append(f"{e['avoidable_deaths']} avoid")
            if e["starved_deaths"]:
                ed_bits.append(f"{e['starved_deaths']} heal-gap")
            if e["aggro_deaths"]:
                ed_bits.append(f"{e['aggro_deaths']} aggro")
            ed_html = bs.stack_html(
                [(f"<strong>{e['early_deaths']}</strong>/{e['deaths']}", "")]
                + ([(" · ".join(ed_bits), "cell-sub")] if ed_bits else [])
            )

            bn = e["primary_bottleneck"] or "-"
            bn_ab = e["primary_bottleneck_ability"] or ""
            if bn.lower() == "clean kill":
                bn_html = bs.render_badge("Clean kill", "pill-ok")
            else:
                m_nested = re.match(r"^(.+?)\s*\(\s*ELEVATED\s*\(([^)]+)\)\s*\)\s*$", bn, re.IGNORECASE)
                if m_nested:
                    bn_name, bn_sub = m_nested.group(1).strip(), m_nested.group(2).strip()
                    bn_sub_cls = "pill-high" if bn_sub.upper() == "NEW" else "pill-med"
                    if bn_ab and bn_ab.lower() in bn_name.lower():
                        m_ab = re.search(re.escape(bn_ab), bn_name, re.IGNORECASE)
                        bn_lbl = (
                            bs.esc(bn_name[:m_ab.start()])
                            + bs.render_ability_link(
                                bn_ab, icons, encounter_id=encounter_id, icon_size=15,
                                label_html=f"<span>{bs.esc(m_ab.group(0))}</span>",
                                cls="spell-link icon-inline",
                            )
                            + bs.esc(bn_name[m_ab.end():])
                        )
                    else:
                        bn_ic = icons.ability_icon_html(bn_ab, 15) if bn_ab else ""
                        bn_lbl = f'{bn_ic}<span>{bs.esc(bn_name)}</span>'
                    bn_html = (
                        f'<span class="icon-inline">{bn_lbl} '
                        f'{bs.render_badge("ELEVATED", "pill-med")} '
                        f'{bs.render_badge(bn_sub, bn_sub_cls)}</span>'
                    )
                elif bn_ab and bn_ab.lower() in bn.lower():
                    m_ab = re.search(re.escape(bn_ab), bn, re.IGNORECASE)
                    bn_html = (
                        '<span class="icon-inline">'
                        + bs.esc(bn[:m_ab.start()])
                        + bs.render_ability_link(
                            bn_ab, icons, encounter_id=encounter_id, icon_size=15,
                            label_html=f"<span>{bs.esc(m_ab.group(0))}</span>",
                            cls="spell-link icon-inline",
                        )
                        + bs.esc(bn[m_ab.end():])
                        + "</span>"
                    )
                else:
                    bn_ic = icons.ability_icon_html(bn_ab, 15) if bn_ab else ""
                    bn_html = f'<span class="icon-inline">{bn_ic}<span>{bs.esc(bn)}</span></span>' if bn_ic else bs.esc(bn)

            p_trs.append(bs.tr_row([
                bs.td(r_link, "left", sort_val=e["raid_date"] or ""),
                bs.td(f"{e['pulls']} ({e['kills']}K/{e['wipes']}W)", "right", sort_val=e["pulls"] or 0),
                bs.td(res_html, "left", sort_val=res_sort),
                bs.td(dur_txt, "right", sort_val=dur_s or 0),
                bs.td(kg_html, "right", sort_val=kg_sort),
                bs.td(ed_html, "right", sort_val=e["early_deaths"] or 0),
                bs.td(bs.fmt_num(e["raid_dps"]), "right", sort_val=e["raid_dps"] or 0),
                bs.td(bs.fmt_num(e["raid_hps"]), "right", sort_val=e["raid_hps"] or 0),
                bs.td(bn_html, "left"),
            ]))

        prog_tbl = bs.render_data_table(
            [
                ("Raid Date", "left"), ("Pulls", "right"), ("Best Result", "left"), ("Dur (Ref Med)", "right"),
                ("Kill-Gap", "right"), ("Early/Tot D", "right"), ("Raid DPS", "right"), ("Raid HPS", "right"), ("Primary Bottleneck", "left"),
            ],
            p_trs,
        )
        sections.append(
            f'<details class="report-section kind-scorecard" id="progression-timeline" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Multi-Raid Progression &amp; Kill-Gap</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(enc_rows)} raids · {total_pulls} pulls", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{svg_html}{prog_tbl}</div>'
            f"</details>"
        )

    # 4. Mechanic Damage Ratio Trend vs Top-Clean Baseline
    if mechs_hist:
        # Distinct chronological raids that have mechanics logged
        raid_cols: list[tuple[str, str]] = []  # (report_code, raid_date)
        seen_rc: set[str] = set()
        for m in mechs_hist:
            if m["report_code"] not in seen_rc:
                seen_rc.add(m["report_code"])
                raid_cols.append((m["report_code"], m["raid_date"] or m["report_code"]))

        by_ab: dict[str, dict[str, Any]] = {}
        for m in mechs_hist:
            ab = m["ability_name"]
            entry = by_ab.setdefault(
                ab,
                {
                    "ability": ab,
                    "label": m["label"],
                    "classification": m["classification"],
                    "base_nt_dpm": m["base_nt_dpm"],
                    "by_rc": {},
                    "max_ratio": 0.0,
                    "any_flagged": False,
                },
            )
            entry["by_rc"][m["report_code"]] = m
            if m["flagged"]:
                entry["any_flagged"] = True
            if m["label"] and not entry["label"]:
                entry["label"] = m["label"]
            if m["base_nt_dpm"] and not entry["base_nt_dpm"]:
                entry["base_nt_dpm"] = m["base_nt_dpm"]
            rv = 99.0 if m["ratio_is_inf"] else float(m["baseline_ratio"] or 0.0)
            entry["max_ratio"] = max(entry["max_ratio"], rv)

        sorted_abs = sorted(
            by_ab.values(),
            key=lambda x: (0 if x["any_flagged"] else 1, -x["max_ratio"], x["ability"].lower()),
        )

        m_trs: list[str] = []
        for item in sorted_abs:
            ab_cell = bs.render_ability_link(
                item["ability"], icons, encounter_id=encounter_id, icon_size=16, cls="spell-link icon-inline",
            )
            cells = [
                bs.td(ab_cell, "left", sort_val=item["ability"].lower()),
                bs.td(_classification_pill(item["classification"]), "left"),
                bs.td(bs.fmt_num(item["base_nt_dpm"]) if item["base_nt_dpm"] else '<span class="muted">-</span>', "right", sort_val=item["base_nt_dpm"] or 0),
            ]
            ratios_seq: list[float] = []
            dpm_seq: list[float] = []
            all_inf = True
            for rc, _rd in raid_cols:
                m = item["by_rc"].get(rc)
                if not m:
                    cells.append(bs.td('<span class="muted">-</span>', "right", sort_val=-1))
                    continue
                if m["our_nt_dpm"] is not None:
                    dpm_seq.append(float(m["our_nt_dpm"]))
                if m["ratio_is_inf"]:
                    r_txt, r_cls, r_sort, bar_pct = "NEW!", "cell-bad", 999.0, 100.0
                    ratios_seq.append(10.0)
                elif m["baseline_ratio"] is not None:
                    all_inf = False
                    rv = float(m["baseline_ratio"])
                    ratios_seq.append(rv)
                    r_txt = f"{rv:.2f}x" if rv < 1.0 else f"{rv:.1f}x"
                    r_cls = "cell-bad" if rv >= 2.0 else ("cell-warn" if rv >= 1.25 else "text-kill")
                    r_sort = rv
                    if rv <= 1.0:
                        bar_pct = rv * 33.3
                    else:
                        bar_pct = 33.3 + 66.7 * min(1.0, math.log(rv) / math.log(20.0))
                else:
                    all_inf = False
                    r_txt, r_cls, r_sort, bar_pct = bs.fmt_num(m["our_nt_dpm"]), "", float(m["our_nt_dpm"] or 0), 0.0

                bar_cls = "bar-bad" if r_cls == "cell-bad" else ("bar-warn" if r_cls == "cell-warn" else "bar-good")
                bar_html = (
                    f'<div class="ratio-bar-track" title="1.0x Top-Clean baseline at 33%">'
                    f'<span class="ratio-bar-fill {bar_cls}" style="width:{bar_pct:.1f}%"></span>'
                    f'<span class="ratio-bar-ref"></span></div>'
                    if m["baseline_ratio"] is not None or m["ratio_is_inf"]
                    else ""
                )
                sub_dpm = f"{bs.fmt_num(m['our_nt_dpm'])} NT/m" if m["our_nt_dpm"] is not None else ""
                cell_lines = [(f'<span class="{r_cls}"><strong>{bs.esc(r_txt)}</strong></span>', "")]
                if bar_html:
                    cell_lines.append((bar_html, ""))
                if sub_dpm:
                    cell_lines.append((bs.esc(sub_dpm), "cell-sub"))
                cell_html = bs.stack_html(cell_lines)
                cells.append(bs.td(cell_html, "right", sort_val=r_sort))

            if len(raid_cols) >= 2:
                seq = dpm_seq if all_inf else ratios_seq
                if len(seq) >= 2 and seq[0] > 0:
                    delta_pct = ((seq[-1] - seq[0]) / seq[0]) * 100.0
                    if delta_pct <= -15.0:
                        t_html = bs.render_badge(f"↓ {abs(delta_pct):.0f}% better", "pill-kill")
                    elif delta_pct >= 15.0:
                        t_html = bs.render_badge(f"↑ +{delta_pct:.0f}% worse", "pill-high")
                    else:
                        t_html = bs.render_badge("→ steady", "pill-neutral")
                    t_sort = delta_pct
                else:
                    t_html = '<span class="muted">—</span>'
                    t_sort = 0.0
                cells.append(bs.td(t_html, "left", sort_val=t_sort))

            m_trs.append(bs.tr_row(cells))

        headers = [("Mechanic", "left"), ("Type", "left"), ("Clean NT/m", "right")] + [
            (rd, "right") for _, rd in raid_cols
        ]
        if len(raid_cols) >= 2:
            headers.append(("Trend", "left"))

        sections.append(
            f'<details class="report-section kind-boss" id="mechanic-trend" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Mechanic Damage Ratio vs Top-Clean Baseline</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(sorted_abs)} mechanics", "pill-neutral")}</span></summary>'
            f'<div class="section-body">'
            f'<p class="md-para">Ratio = Our Non-Tank Damage/Min ÷ Top-Clean Kill Baseline (lower is cleaner; gold tick = 1.0x clean baseline).</p>'
            f'{bs.render_data_table(headers, m_trs)}</div>'
            f"</details>"
        )

    # 5. Boss Rules & Mechanic Cheat-Sheet (from mechanic_rules + mechanic_links)
    if mech_rules:
        links_by_src: dict[str, list[sqlite3.Row]] = {}
        has_links_tbl = bool(
            conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mechanic_links'").fetchone()
        )
        if has_links_tbl:
            for lk in conn.execute(
                """SELECT source_ability, trigger_event, target_ability, target_kind, delay_s, notes
                   FROM mechanic_links WHERE encounter_id = ?
                   ORDER BY source_ability, trigger_event, target_ability""",
                (encounter_id,),
            ).fetchall():
                links_by_src.setdefault(str(lk["source_ability"]).lower(), []).append(lk)

        mr_trs: list[str] = []
        for mr in mech_rules:
            mr_keys = set(mr.keys())
            ab = mr["ability_name"]
            raw_ids = _loads(mr["spell_ids_json"], []) if "spell_ids_json" in mr_keys else []
            primary_sid = next(
                (int(x) for x in raw_ids if isinstance(x, (int, float)) and int(x) > 0),
                None,
            )
            primary_sid = icons.lookup_spell_id(ab, encounter_id=encounter_id, spell_id=primary_sid)
            ab_ic = icons.ability_icon_html(ab, 16, title=None if primary_sid else ab)
            ab_inner = f"{ab_ic}<strong>{bs.esc(ab)}</strong>" if ab_ic else f"<strong>{bs.esc(ab)}</strong>"
            ab_cell = bs.render_wowhead_spell_link(
                ab_inner,
                primary_sid,
                cls="spell-link icon-inline",
                aria_label=ab,
                fallback_tag="span",
            )

            cls_cell = _classification_pill(mr["classification"])
            mkind = mr["mechanic_kind"] if "mechanic_kind" in mr_keys else ""
            if mkind:
                cls_cell += f'<div class="mech-kind-wrap">{_mechanic_kind_pill(mkind)}</div>'

            checks: list[str] = []
            if mr["spread_yards"]:
                checks.append(bs.render_badge(f">= {mr['spread_yards']:g} yd", "pill-spread"))
            dsch = (mr["dispel_school"] if "dispel_school" in mr_keys else "") or ""
            dmode = (mr["dispel_mode"] if "dispel_mode" in mr_keys else "") or ""
            if dsch:
                tf = mr["dispel_too_fast_s"] if "dispel_too_fast_s" in mr_keys else None
                ts = mr["dispel_too_slow_s"] if "dispel_too_slow_s" in mr_keys else None
                d_tip = (mr["dispel_on_dispel"] if "dispel_on_dispel" in mr_keys else "") or ""
                if tf is not None and tf > 0 and ts is not None:
                    win_s = f"{tf:g}-{ts:g}s"
                    d_css = "pill-spread"
                elif ts is not None:
                    win_s = f"\u2264{ts:g}s"
                    d_css = "pill-gold"
                else:
                    win_s = ""
                    d_css = "pill-gold"
                d_lbl = f"Dispel: {dsch} ({win_s})" if win_s else f"Dispel: {dsch}"
                t_attr = f' title="{bs.esc(d_tip)}"' if d_tip else ""
                checks.append(f'<span class="pill {d_css}"{t_attr}>{bs.esc(d_lbl)}</span>')
                if dmode == "controlled":
                    checks.append(bs.render_badge("Controlled", "pill-spread"))
                elif dmode == "all_capable":
                    checks.append(bs.render_badge("All Capable", "pill-blue"))
            if mr["armor_shred_check"]:
                checks.append(bs.render_badge("Armor Shred", "pill-high"))
            if mr["boss_distance_check"]:
                checks.append(bs.render_badge("Boss Dist", "pill-blue"))
            if "fault_type" in mr_keys and mr["fault_type"]:
                checks.append(bs.render_badge(f"Fault: {str(mr['fault_type']).replace('_', ' ')}", "pill-high"))
            if mr["applies_to"] and mr["applies_to"] != "all":
                checks.append(bs.render_badge(mr["applies_to"].replace("_", " "), "pill-neutral"))
            checks_html = " ".join(checks) if checks else '<span class="muted">all</span>'

            base_lines = []
            if mr["base_nt_dpm"] is not None:
                base_lines.append((f"{bs.fmt_num(mr['base_nt_dpm'])} NT/m", ""))
            if mr["base_hit_pct"] is not None:
                base_lines.append((f"{mr['base_hit_pct']:.0f}% hit rate", "cell-sub"))
            base_html = bs.stack_html(base_lines) if base_lines else '<span class="muted">-</span>'

            tactics_parts = [bs.esc(mr["how_to_fix"] or "-")]
            out_links = links_by_src.get(ab.lower()) or []
            if out_links:
                lk_items: list[str] = []
                for lk in out_links:
                    ev_lbl = _format_trigger_event(lk["trigger_event"])
                    tgt = str(lk["target_ability"])
                    tkind = str(lk["target_kind"] or "spell")
                    verb = "spawns " if tkind in ("hazard", "add") else ""
                    add_suf = ' <span class="muted">(add)</span>' if tkind == "add" else ""
                    d_suf = (
                        f' <span class="muted">({lk["delay_s"]:g}s)</span>'
                        if lk["delay_s"] is not None and lk["delay_s"] > 0
                        else ""
                    )
                    t_html = bs.render_ability_link(
                        tgt, icons, encounter_id=encounter_id, icon_size=13,
                        label_html=f"<strong>{bs.esc(tgt)}</strong>",
                        cls="spell-link icon-inline",
                    )
                    n_attr = f' title="{bs.esc(lk["notes"])}"' if lk["notes"] else ""
                    lk_items.append(
                        f'<span class="mech-link-item"{n_attr}>'
                        f'<span class="mech-link-ev">{bs.esc(ev_lbl)}</span> '
                        f'<span class="mech-link-arrow" aria-hidden="true">\u2192</span> '
                        f'{verb}{t_html}{d_suf}{add_suf}</span>'
                    )
                tactics_parts.append(f'<div class="mech-links-line">{" ".join(lk_items)}</div>')

            desc_txt = ((mr["description"] if "description" in mr_keys else "") or "").strip()
            if desc_txt:
                dsrc = ((mr["description_source"] if "description_source" in mr_keys else "") or "").strip().lower()
                src_lbl = {"in-game": "In-game tooltip", "guide": "Guide", "inferred": "Inferred"}.get(dsrc, dsrc.title()) or "Spell tooltip"
                tactics_parts.append(
                    f'<details class="mech-spell-details">'
                    f'<summary>{bs.esc(src_lbl)}</summary>'
                    f'<div class="mech-spell-desc">{bs.esc(desc_txt)}</div>'
                    f'</details>'
                )

            src_cls = "pill-gold" if "curated" in (mr["source"] or "") else "pill-neutral"
            mr_trs.append(bs.tr_row([
                bs.td(ab_cell, "left", sort_val=ab.lower()),
                bs.td(cls_cell, "left"),
                bs.td(checks_html, "left"),
                bs.td(bs.esc(mr["school"] or "-"), "left"),
                bs.td(base_html, "right", sort_val=mr["base_nt_dpm"] or 0),
                bs.td("".join(tactics_parts), "left"),
                bs.td(bs.render_badge(mr["source"] or "rule", src_cls), "left"),
            ]))

        mr_tbl = bs.render_data_table(
            [
                ("Ability", "left"), ("Classification", "left"), ("Scope / Rules", "left"),
                ("School", "left"), ("Top-Clean Ref", "right"), ("Tactics / How to Fix", "left"), ("Source", "left"),
            ],
            mr_trs,
        )
        sections.append(
            f'<details class="report-section kind-utility" id="boss-rules-cheatsheet" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Boss Rules &amp; Mechanic Cheat-Sheet</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(mech_rules)} abilities", "pill-gold")}</span></summary>'
            f'<div class="section-body">{mr_tbl}</div>'
            f"</details>"
        )

    # 5b. Worst Positioning / Clump Mini-Maps (Static SVG)
    clump_cols = {r[1] for r in conn.execute("PRAGMA table_info(clump_events)").fetchall()}
    if "actors_json" in clump_cols:
        clump_rows = conn.execute(
            """SELECT * FROM clump_events
               WHERE encounter_id = ? AND actors_json IS NOT NULL AND actors_json != '[]' AND actors_json != ''
               ORDER BY min_dist_yd ASC, player_count DESC, total_dmg DESC
               LIMIT 3""",
            (encounter_id,),
        ).fetchall()
        clump_svgs = [bs.render_clump_map_svg(cr) for cr in clump_rows]
        clump_svgs = [s for s in clump_svgs if s]
        if clump_svgs:
            sections.append(
                f'<details class="report-section kind-boss" id="clump-maps" data-default-open="false">'
                f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
                f'<span class="section-title-wrap"><span class="section-title">Worst Positioning / Clump Snapshots</span></span>'
                f'<span class="badge-group">{bs.render_badge(f"{len(clump_svgs)} maps", "pill-spread")}</span></summary>'
                f'<div class="section-body"><div class="clump-maps-grid">{"".join(clump_svgs)}</div></div>'
                f"</details>"
            )

    # 5c. Guild Upgrade Drops (WoWSims BiS / Pre-BiS matching this boss)
    has_diff_tbl = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='player_gear_diff'").fetchone()
    )
    if has_diff_tbl and boss_name:
        drop_rows = conn.execute(
            """SELECT item_id, name, slot_name, ilvl, quality, source
               FROM sim_items
               WHERE LOWER(source) LIKE LOWER(?)
               ORDER BY ilvl DESC, name ASC""",
            (f"Drop: {boss_name}%",),
        ).fetchall()
        if drop_rows:
            drop_map = {int(r["item_id"]): r for r in drop_rows}
            d_ids = list(drop_map.keys())
            ph = ",".join("?" for _ in d_ids)
            preset_hits = conn.execute(
                f"""SELECT DISTINCT item_id, wcl_spec, tier
                    FROM sim_presets WHERE item_id IN ({ph})""",
                d_ids,
            ).fetchall()
            spec_tier_by_item: dict[int, dict[str, str]] = {}
            for pr in preset_hits:
                iid = int(pr["item_id"])
                wsp = str(pr["wcl_spec"])
                tk = str(pr["tier"]).lower()
                cur_t = spec_tier_by_item.setdefault(iid, {}).get(wsp)
                if cur_t != "bis":
                    spec_tier_by_item[iid][wsp] = tk

            # Active raiders from player_gear_diff
            raider_gear = conn.execute(
                """SELECT player_name, spec, wcl_slot, equipped_item_id, status
                   FROM player_gear_diff"""
            ).fetchall()
            latest_raid_players = {
                str(r["player_name"])
                for r in conn.execute(
                    """SELECT DISTINCT player_name FROM report_players
                       WHERE report_code = (
                         SELECT code FROM reports ORDER BY raid_date DESC, COALESCE(start_ms, 0) DESC LIMIT 1
                       )"""
                ).fetchall()
            }
            needs_entries: list[tuple[tuple[int, int, int, str], int, str]] = []
            for iid, dr in drop_map.items():
                st_map = spec_tier_by_item.get(iid) or {}
                if not st_map:
                    continue
                needers_bis: list[str] = []
                needers_pre: list[str] = []
                seen_p: set[str] = set()
                for rg in raider_gear:
                    pn = str(rg["player_name"])
                    if pn in seen_p:
                        continue
                    tier_want = st_map.get(str(rg["spec"]))
                    if not tier_want:
                        continue
                    if int(rg["equipped_item_id"] or 0) == iid or rg["status"] in ("BiS", "Above Pre-BiS"):
                        continue
                    # Match slot loosely (pool dual rings/trinkets)
                    sn = str(dr["slot_name"] or "")
                    rg_slot = int(rg["wcl_slot"]) if rg["wcl_slot"] is not None else -1
                    slot_match = (
                        (sn in ("Finger 1", "Finger 2") and rg_slot in (10, 11))
                        or (sn in ("Trinket 1", "Trinket 2") and rg_slot in (12, 13))
                        or (sn and sn == {"0": "Head", "1": "Neck", "2": "Shoulder", "4": "Chest", "5": "Waist", "6": "Legs", "7": "Feet", "8": "Wrist", "9": "Hands", "14": "Back", "15": "Main Hand", "16": "Off Hand", "17": "Ranged"}.get(str(rg_slot), ""))
                    )
                    if not slot_match:
                        continue
                    seen_p.add(pn)
                    (needers_bis if tier_want == "bis" else needers_pre).append(pn)
                all_needers = (
                    sorted(needers_bis, key=lambda n: (0 if (not latest_raid_players or n in latest_raid_players) else 1, n.lower()))
                    + sorted(needers_pre, key=lambda n: (0 if (not latest_raid_players or n in latest_raid_players) else 1, n.lower()))
                )
                if not all_needers:
                    continue
                tier_pill = bs.render_badge("BiS", "pill-kill") if needers_bis else bs.render_badge("Pre-BiS", "pill-ok")
                chip_bits: list[str] = []
                for pn in all_needers[:10]:
                    chip = bs.render_player_chip(pn, global_roster, icons, size=15, asset_prefix="../assets", prefer_spec_icon=True)
                    if latest_raid_players and pn not in latest_raid_players:
                        chip = f'<span class="raider-absent" title="Not in latest raid">{chip}</span>'
                    chip_bits.append(chip)
                chips = " ".join(chip_bits)
                if len(all_needers) > 10:
                    chips += f' <span class="muted">+{len(all_needers) - 10}</span>'
                d_nm = str(dr["name"] or "")
                slot_raw = str(dr["slot_name"] or "-")
                slot_norm = _SLOT_NORM_MAP.get(slot_raw, slot_raw)
                d_ic = icons.item_icon_html(
                    item_id=iid,
                    name=d_nm,
                    slot=slot_raw,
                    size=16,
                    quality=dr["quality"],
                )
                d_cell = bs.render_wowhead_item_link(
                    f"{d_ic}<strong>{bs.esc(d_nm)}</strong>",
                    iid,
                    cls="item-link icon-inline",
                    aria_label=d_nm,
                    fallback_tag="span",
                )
                sort_key = (-len(all_needers), 0 if needers_bis else 1, -int(dr["ilvl"] or 0), d_nm.lower())
                row_html = bs.tr_row([
                    bs.td(d_cell, "left", sort_val=d_nm.lower()),
                    bs.td(f'<span class="nowrap">{bs.esc(slot_norm)}</span>', "left", sort_val=slot_norm.lower()),
                    bs.td(str(dr["ilvl"] or "-"), "right", sort_val=dr["ilvl"] or 0),
                    bs.td(tier_pill, "left", sort_val=0 if needers_bis else 1),
                    bs.td(f"<strong>{len(all_needers)}</strong>", "right", sort_val=len(all_needers)),
                    bs.td(chips, "left", sort_val=len(all_needers)),
                ])
                needs_entries.append((sort_key, len(all_needers), row_html))
            needs_entries.sort(key=lambda x: x[0])
            total_needs = sum(n for _, n, _ in needs_entries)
            needs_trs = [row_html for _, _, row_html in needs_entries]
            if needs_trs:
                sections.append(
                    f'<details class="report-section kind-gear" id="guild-upgrade-drops" data-default-open="false">'
                    f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
                    f'<span class="section-title-wrap"><span class="section-title">Guild Upgrade Drops (WoWSims BiS / Pre-BiS)</span></span>'
                    f'<span class="badge-group">{bs.render_badge(f"{len(needs_trs)} items · {total_needs} needs", "pill-gold")}</span></summary>'
                    f'<div class="section-body">'
                    f'{bs.render_data_table([("Item", "left"), ("Slot", "left"), ("iLvl", "right"), ("Tier", "left"), ("Need", "right"), ("Raiders Who Need", "left")], needs_trs)}'
                    f'</div></details>'
                )

    # 6. Top Guild Performers & Tank Logs on This Boss
    perf_all = conn.execute(
        """SELECT pp.*, r.slug AS report_slug
           FROM player_performance pp
           JOIN reports r ON r.code = pp.report_code
           WHERE pp.encounter_id = ?""",
        (encounter_id,),
    ).fetchall()
    tank_all = conn.execute(
        """SELECT ts.*, r.slug AS report_slug
           FROM tank_survivability ts
           JOIN reports r ON r.code = ts.report_code
           WHERE ts.encounter_id = ?
           ORDER BY ts.raid_date DESC, ts.dmg_taken DESC""",
        (encounter_id,),
    ).fetchall()

    if perf_all or tank_all:
        rec_parts: list[str] = []

        # Best single-raid DPS per player
        best_dps_by_p: dict[str, sqlite3.Row] = {}
        best_hps_by_p: dict[str, sqlite3.Row] = {}
        for p in perf_all:
            pn = p["player_name"]
            if p["role"] == "dps":
                prev = best_dps_by_p.get(pn)
                if prev is None or (p["best_dps"] or 0) > (prev["best_dps"] or 0):
                    best_dps_by_p[pn] = p
            elif p["role"] == "healer":
                prev = best_hps_by_p.get(pn)
                if prev is None or (p["best_hps"] or 0) > (prev["best_hps"] or 0):
                    best_hps_by_p[pn] = p

        def _parse_cell(r: sqlite3.Row) -> tuple[str, float]:
            if r["rank_pct"] is not None:
                rp = int(r["rank_pct"])
                txt = f"{rp} ({r['bracket_pct']})" if r["bracket_pct"] is not None else str(rp)
                return f'<span class="parse-val {bs.wcl_parse_class(rp)}">{bs.esc(txt)}</span>', float(rp)
            if r["bench_pct"] is not None:
                bp = round(float(r["bench_pct"]))
                return f'<span class="parse-val {bs.wcl_parse_class(bp)}">{bp}% T50</span>', float(bp)
            return '<span class="muted">-</span>', -1.0

        if best_dps_by_p:
            d_trs = []
            for r in sorted(best_dps_by_p.values(), key=lambda x: -(x["best_dps"] or 0))[:20]:
                p_html, p_sort = _parse_cell(r)
                d_trs.append(bs.tr_row([
                    bs.td(bs.render_player_chip(r["player_name"], global_roster, icons, size=15, role_override="dps", cls_override=r["class"], spec_override=r["spec"], asset_prefix="../assets"), "left", "cell-player", sort_val=r["player_name"].lower()),
                    bs.td(p_html, "right", sort_val=p_sort),
                    bs.td(f"<strong>{r['best_dps']:.0f}</strong>" if r["best_dps"] is not None else "-", "right", sort_val=r["best_dps"] or 0),
                    bs.td(f"{r['boss_dps']:.0f}" if r["boss_dps"] is not None else "-", "right", sort_val=r["boss_dps"] or 0),
                    bs.td(f"{r['active_pct']:.0f}%" if r["active_pct"] is not None else "-", "right", sort_val=r["active_pct"] or 0),
                    bs.td(f'<a href="../reports/{bs.esc(r["report_slug"])}.html">{bs.esc(r["raid_date"])}</a>', "left", sort_val=r["raid_date"] or ""),
                ]))
            rec_parts.append(
                '<h4 class="sub-banner">Guild Best DPS Records</h4>'
                + bs.render_data_table(
                    [("Player", "left"), ("Parse", "right"), ("Best DPS", "right"), ("Boss DPS", "right"), ("Active%", "right"), ("Raid", "left")],
                    d_trs,
                )
            )

        if best_hps_by_p:
            h_trs = []
            for r in sorted(best_hps_by_p.values(), key=lambda x: -(x["best_hps"] or 0))[:15]:
                p_html, p_sort = _parse_cell(r)
                h_trs.append(bs.tr_row([
                    bs.td(bs.render_player_chip(r["player_name"], global_roster, icons, size=15, role_override="healer", cls_override=r["class"], spec_override=r["spec"], asset_prefix="../assets"), "left", "cell-player", sort_val=r["player_name"].lower()),
                    bs.td(p_html, "right", sort_val=p_sort),
                    bs.td(f"<strong>{r['best_hps']:.0f}</strong>" if r["best_hps"] is not None else "-", "right", sort_val=r["best_hps"] or 0),
                    bs.td(f"{r['overheal_pct']:.0f}%" if r["overheal_pct"] is not None else "-", "right", sort_val=r["overheal_pct"] or 0),
                    bs.td(str(r["dispels"] or 0), "right", sort_val=r["dispels"] or 0),
                    bs.td(f'<a href="../reports/{bs.esc(r["report_slug"])}.html">{bs.esc(r["raid_date"])}</a>', "left", sort_val=r["raid_date"] or ""),
                ]))
            rec_parts.append(
                '<h4 class="sub-banner">Guild Best Healer Records</h4>'
                + bs.render_data_table(
                    [("Healer", "left"), ("Parse", "right"), ("Best HPS", "right"), ("OH%", "right"), ("Dispels", "right"), ("Raid", "left")],
                    h_trs,
                )
            )

        if tank_all:
            t_trs = []
            for t in tank_all:
                flags = _loads(t["flags_json"], [])
                fl_html = bs.stack_html([(bs.highlight_tag(f), "") for f in flags]) if flags else bs.render_badge("OK", "pill-ok")
                t_trs.append(bs.tr_row([
                    bs.td(f'<a href="../reports/{bs.esc(t["report_slug"])}.html">{bs.esc(t["raid_date"])}</a>', "left", sort_val=t["raid_date"] or ""),
                    bs.td(bs.render_player_chip(t["tank_name"], global_roster, icons, size=15, role_override="tank", cls_override=t["class"], spec_override=t["spec"], asset_prefix="../assets"), "left", "cell-player", sort_val=t["tank_name"].lower()),
                    bs.td(bs.fmt_num(t["dmg_taken"]), "right", sort_val=t["dmg_taken"] or 0),
                    bs.td(f"{t['coverage_pct']:.1f}%" if t["coverage_pct"] is not None else "-", "right", sort_val=t["coverage_pct"] or 0),
                    bs.td(f"{t['melee_mit_pct']:.1f}%" if t["melee_mit_pct"] is not None else "-", "right", sort_val=t["melee_mit_pct"] or 0),
                    bs.td(f"{t['melee_crits']}/{t['melee_crushes']}", "right", sort_val=t["melee_crits"] or 0),
                    bs.td(str(t["shredded_hits"] or 0), "right", "cell-bad" if (t["shredded_hits"] or 0) > 0 else "", sort_val=t["shredded_hits"] or 0),
                    bs.td(fl_html, "left"),
                ]))
            rec_parts.append(
                '<h4 class="sub-banner">Tank Survivability Across Raids</h4>'
                + bs.render_data_table(
                    [("Raid", "left"), ("Tank", "left"), ("Dmg Taken", "right"), ("Cov%", "right"), ("Mit%", "right"), ("Crits/Crush", "right"), ("Shredded", "right"), ("Flags", "left")],
                    t_trs,
                )
            )

        sections.append(
            f'<details class="report-section kind-actions" id="guild-records" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Top Guild Performers &amp; Tank Logs</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(best_dps_by_p) + len(best_hps_by_p)} raiders", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{"".join(rec_parts)}</div>'
            f"</details>"
        )

    # Hero assembly
    boss_ic = icons.boss_icon_html(boss_name, 30, encounter_id=encounter_id, eager=True)
    meta_pills = [
        f'<span class="meta-chip zone-chip zone-{bs.esc(zone_slug)}">{icons.zone_icon_html(zone, 15, zone_id, eager=True)}{bs.esc(zone)}</span>',
    ]
    if rule and rule["raid_size"]:
        meta_pills.append(f'<span class="meta-chip">{rule["raid_size"]}-man</span>')
    if total_pulls:
        meta_pills.append(
            f'<span class="meta-chip"><strong class="text-kill">{total_kills}K</strong> / <strong class="text-wipe">{total_wipes}W</strong> ({total_pulls} pulls)</span>'
        )
    if fastest_kill is not None:
        meta_pills.append(f'<span class="meta-chip">Fastest Kill: <strong class="text-kill">{bs.fmt_dur_s(fastest_kill)}</strong></span>')
    elif best_wipe_pct is not None:
        meta_pills.append(f'<span class="meta-chip">Best Pull: <strong class="text-wipe">{best_wipe_pct:.2f}% left</strong></span>')
    if target_dur:
        meta_pills.append(
            f'<span class="meta-chip" title="Median kill duration from external WCL top-clean kills (reference benchmark)">'
            f'Ref Top-Clean Med: {bs.fmt_dur_s(target_dur)}</span>'
        )
    meta_pills.append(f'<span class="meta-chip muted">WCL ID: {encounter_id}</span>')

    latest_btn = ""
    if enc_rows:
        last_e = enc_rows[-1]
        anchor = bs.slugify(boss_name) if last_e["is_deep_dive"] else f"farm-boss-{bs.slugify(boss_name)}"
        latest_btn = f'<a class="btn btn-gold" href="../reports/{bs.esc(last_e["report_slug"])}.html#{bs.esc(anchor)}">Latest Raid Report</a>'

    nav_html = bs.render_site_nav("bosses", "..", trail=[("Bosses", "./index.html")])

    body_html = f"""
<header class="report-hero zone-{bs.esc(zone_slug)}">
  <div class="container">
    {nav_html}
    <div class="hero-row">
      <div>
        <h1 class="hero-title hero-title-flex">{boss_ic}<span>{bs.esc(boss_name)}</span></h1>
        <div class="hero-meta">{"".join(meta_pills)}</div>
      </div>
      <div class="hero-actions">{latest_btn}</div>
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
  </div>
</div>

<main class="container report-main">
  {"".join(sections)}
</main>
"""
    return bs.render_page_shell(
        page_title=f"{boss_name} — Boss Progression & Reference — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class=f"page-report page-boss zone-{zone_slug}",
    )
