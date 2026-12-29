#!/usr/bin/env python3
"""Table-first, multi-boss-native Warcraft Logs raid analyzer (offline, zero API calls).

Usage:
  python3 scripts/analyze.py [code]                                  # on-demand full table-first Markdown report
  python3 scripts/analyze.py [code] --out /tmp/report.md             # optional export to an explicit file path
  python3 scripts/analyze.py [code] --discord                        # compact Discord tables
  python3 scripts/analyze.py [code] --list-encounters                # list encounters in report
  python3 scripts/analyze.py [code] --encounter 3490                 # single-boss deep dive
  python3 scripts/analyze.py [code] --encounter Sonya --player Illy  # encounter-scoped player audit
  python3 scripts/analyze.py [code] --all-bosses                     # deep-dive farm bosses too
  python3 scripts/analyze.py [code] --section <sec> [--encounter X]  # single analyzer section
  python3 scripts/analyze.py [code] --json [--encounter X]           # machine-readable JSON
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)

from analyzers import (  # noqa: E402
    common,
    consumes,
    deaths,
    faults,
    gear,
    healing,
    mechanics,
    performance,
    positioning,
    utility,
    wipes,
)


def _run_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    res_pos = positioning.analyze(bundle)
    res_wipes = wipes.analyze(bundle, pos_res=res_pos)
    res_perf = performance.analyze(bundle)
    res_gear = gear.analyze(bundle)
    res_cons = consumes.analyze(bundle)
    res_mech = mechanics.analyze(bundle, pos_res=res_pos)
    res_deaths = deaths.analyze(bundle, pos_res=res_pos)
    res_healing = healing.analyze(bundle, pos_res=res_pos)
    res_utility = utility.analyze(
        bundle,
        wipes_res=res_wipes,
        perf_res=res_perf,
        cons_res=res_cons,
        mech_res=res_mech,
        heal_res=res_healing,
    )
    return {
        "bundle": bundle,
        "positioning": res_pos,
        "wipes": res_wipes,
        "performance": res_perf,
        "gear": res_gear,
        "consumes": res_cons,
        "mechanics": res_mech,
        "deaths": res_deaths,
        "healing": res_healing,
        "utility": res_utility,
    }


def run_all(
    code: str | None = None,
    data_dir: str = common.DATA_DIR,
    ref_dir: str = common.REF_DIR,
    encounter: str | int | None = None,
) -> dict[str, Any]:
    resolved = common.pick_report_code(code, data_dir=data_dir)
    if encounter is not None:
        bundle = common.load_encounter_bundle(resolved, encounter, data_dir=data_dir, ref_dir=ref_dir)
    else:
        bundle = common.load_report_bundle(resolved, data_dir=data_dir, ref_dir=ref_dir)
    return _run_bundle(bundle)


def run_multi(
    code: str | None = None,
    data_dir: str = common.DATA_DIR,
    ref_dir: str = common.REF_DIR,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run raid-wide readiness analysis + isolated per-encounter analyses."""
    resolved = common.pick_report_code(code, data_dir=data_dir)
    root_out = run_all(resolved, data_dir=data_dir, ref_dir=ref_dir)
    encs = root_out["bundle"]["manifest"].get("encounters") or []
    enc_outs: list[dict[str, Any]] = []
    if len(encs) >= 2 or (encs and os.path.isdir(os.path.join(data_dir, resolved, "encounters", str(encs[0].get("id"))))):
        for e in encs:
            eid = e.get("id")
            if not eid:
                continue
            try:
                enc_outs.append(run_all(resolved, data_dir=data_dir, ref_dir=ref_dir, encounter=eid))
            except SystemExit:
                continue
    if not enc_outs:
        enc_outs = [root_out]
    elif enc_outs[0] is not root_out:
        # Aggregate per-encounter personal avoidable damage into raid-wide MVPs/reliability.
        root_out["utility"] = utility.analyze(
            root_out["bundle"],
            wipes_res=root_out["wipes"],
            perf_res=root_out["performance"],
            cons_res=root_out["consumes"],
            mech_res=root_out["mechanics"],
            heal_res=root_out["healing"],
            enc_mech_results=[eo["mechanics"] for eo in enc_outs],
        )
    return root_out, enc_outs


def _strip_for_json(out: dict[str, Any]) -> dict[str, Any]:
    payload = {}
    for k, v in out.items():
        if k == "bundle":
            continue
        if k == "positioning" and isinstance(v, dict):
            payload[k] = {pk: pv for pk, pv in v.items() if pk != "index"}
        else:
            payload[k] = v
    payload["manifest"] = out["bundle"]["manifest"]
    if out["bundle"].get("encounter_id"):
        payload["encounter_id"] = out["bundle"]["encounter_id"]
        payload["encounter_name"] = out["bundle"].get("encounter_name")
    return payload


def boss_bottleneck_detail(eout: dict[str, Any]) -> tuple[str, str]:
    """Return (bottleneck_label, related_ability_name) for the Raid Boss Scorecard."""
    m = eout["bundle"]["manifest"]
    best = m.get("best_pull") or {}
    if m.get("wipes", 0) == 0 and eout["deaths"]["early_deaths_count"] == 0:
        return "Clean kill", ""
    ts = eout["mechanics"].get("tank_swap") or {}
    if ts.get("armor_shred"):
        tot_sh = sum(t["shredded_hits"] for t in ts["armor_shred"])
        return f"Tank swap ({tot_sh} shredded hits)", ts.get("ability") or ""
    flags = [r for r in eout["mechanics"]["unified"] if r["flagged"]]
    if flags:
        top = flags[0]
        if top["ratio"] is not None and not top["ratio_is_inf"]:
            return f"{top['ability']} ({top['ratio']:.1f}x)", top["ability"]
        lbl = str(top["label"] or "").strip()
        if "(" in lbl:
            if lbl.upper() == "TANK ONLY (NT HIT)":
                lbl = "Tank only (NT hit)"
            return f"{top['ability']} · {lbl}", top["ability"]
        return f"{top['ability']} ({lbl})", top["ability"]
    st = eout["deaths"]["category_counts"].get("starved", 0)
    if st >= 2:
        return f"Healing gaps ({st} starved)", ""
    if best and not best.get("kill"):
        return f"Wipe @ {best.get('boss_hp_left_pct')}%", ""
    return f"{eout['deaths']['early_deaths_count']} early death(s)", ""


def _boss_bottleneck(eout: dict[str, Any]) -> str:
    return boss_bottleneck_detail(eout)[0]


def is_deep_dive_encounter(enc_out: dict[str, Any]) -> bool:
    """True when an encounter warrants a full Deep Dive instead of folding into Farm summary."""
    m = enc_out["bundle"]["manifest"]
    if int(m.get("wipes") or 0) > 0 or int(m.get("kills") or 0) == 0:
        return True
    if int((enc_out.get("deaths") or {}).get("early_deaths_count") or 0) >= 2:
        return True
    for t in (enc_out.get("healing") or {}).get("tank_coverage") or []:
        if t.get("flags"):
            return True
    for mech in (enc_out.get("mechanics") or {}).get("unified") or []:
        if mech.get("flagged") and (
            mech.get("ratio_is_inf") or float(mech.get("ratio") or 0.0) >= 4.0
        ):
            return True
    return False


def build_priority_rows(root_out: dict[str, Any], enc_outs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Synthesize up to 5 raid-wide wipe causes and bottlenecks (individual prep belongs in Player Action Table)."""
    rows: list[dict[str, Any]] = []
    ordered_encs = sorted(
        enc_outs,
        key=lambda eo: (
            0 if eo["bundle"]["manifest"].get("wipes", 0) > 0 else 1,
            -(eo["bundle"]["manifest"].get("wipes", 0)),
            -(eo["deaths"]["early_deaths_count"]),
        ),
    )

    for eo in ordered_encs:
        is_prog = eo["bundle"]["manifest"].get("wipes", 0) > 0
        eid = eo["bundle"].get("encounter_id")
        bname = eo["bundle"].get("encounter_name") or eo["bundle"]["manifest"].get("zone") or "Boss"
        # 1. Kill-gap math
        kg = eo["wipes"].get("kill_gap")
        if kg:
            headline = f"Best #{kg['fight']} left {kg['hp_left_pct']:.2f}%"
            subdetail = f"~{common.fmt_num(kg['est_remaining_hp'])} HP · {kg['seconds_short']}s"
            best_pull_rec = next(
                (p for p in (eo["wipes"].get("pulls") or []) if p.get("fight") == kg["fight"]),
                None,
            )
            victim_names: list[str] = []
            if best_pull_rec:
                for d in best_pull_rec.get("early_deaths") or []:
                    pn = d.get("player") or ""
                    if pn and pn not in victim_names:
                        victim_names.append(pn)
                    if len(victim_names) >= 3:
                        break
            if victim_names:
                fix_lines = [
                    f"Cut early deaths on #{kg['fight']} ({', '.join(victim_names)})",
                    "Hold execute cleanly",
                ]
            else:
                fix_lines = ["Clean up 1-2 early deaths", "Hold execute cleanly"]
            rows.append({
                "impact": "CLOSE",
                "finding_type": "kill_gap",
                "encounter_id": eid,
                "boss": bname,
                "ability_name": "",
                "headline": headline,
                "subdetail": subdetail,
                "finding": f"{headline} (~{common.fmt_num(kg['est_remaining_hp'])} HP, {kg['seconds_short']}s)",
                "owners_list": [],
                "owners": "Raid",
                "fix_lines": fix_lines,
                "fix": " & ".join(fix_lines),
                "debuffs_detail": [],
            })
        # 2. Armor-shredded tank swaps (objective proof — merged multi-owner row!)
        ts = eo["mechanics"].get("tank_swap") or {}
        ts_ability = ts.get("ability") or "shred debuff"
        shred_tanks = ts.get("armor_shred") or []
        if shred_tanks:
            total_hits = sum(int(t.get("shredded_hits") or 0) for t in shred_tanks)
            total_dmg = sum(int(t.get("shredded_dmg") or 0) for t in shred_tanks)
            pull_ids = sorted({int(fid) for t in shred_tanks for fid in (t.get("by_fight") or {}).keys()})
            pulls_s = ", ".join(f"#{f}" for f in pull_ids[:4]) + (f" (+{len(pull_ids) - 4})" if len(pull_ids) > 4 else "")
            worst_ar = min((int(t["worst_armor"]) for t in shred_tanks if t.get("worst_armor") is not None), default=None)
            sub_bits = [f"{common.fmt_num(total_dmg)} dmg"]
            if pull_ids:
                sub_bits.append(f"pulls {pulls_s}")
            if worst_ar is not None:
                sub_bits.append(f"min {common.fmt_num(worst_ar)} armor")
            headline = f"{total_hits} boss melee hits while armor shredded"
            subdetail = " · ".join(sub_bits)
            owners_list = [t["name"] for t in shred_tanks if t.get("name")]
            owners_txt = ", ".join(owners_list) or "Tanks"
            fix_txt = f"Taunt-swap immediately on {ts_ability}".rstrip(".")
            rows.append({
                "impact": "HIGH",
                "finding_type": "armor_shred",
                "encounter_id": eid,
                "boss": bname,
                "ability_name": ts.get("ability") or "",
                "headline": headline,
                "subdetail": subdetail,
                "finding": f"{headline} ({subdetail})",
                "owners_list": owners_list,
                "owners": owners_txt,
                "fix_lines": [fix_txt],
                "fix": fix_txt,
                "debuffs_detail": [],
            })
        # 3. Empirical elevated / avoidable mechanics + positioning clumps
        enc_mech_added = 0
        for u in eo["mechanics"]["unified"]:
            if not u["flagged"] or len(rows) >= 14:
                continue
            if (u["ratio"] is not None and not u["ratio_is_inf"] and u["ratio"] < 0.6 and u["nt_dmg"] < 15_000):
                continue
            if not is_prog and enc_mech_added >= 1:
                continue
            has_num_ratio = u["ratio"] is not None and not u["ratio_is_inf"]
            ratio_s = "NEW!" if u["ratio_is_inf"] else (f"{u['ratio']:.1f}x" if u["ratio"] is not None else u["label"])
            is_raid_wide = mechanics.is_raid_wide_unavoidable_mechanic(u)
            if is_raid_wide:
                owners_list = []
                owners = "Raid / Healers"
            else:
                owners_list = [o["name"] for o in u["offenders"][:3]]
                owners = ", ".join(owners_list) or "Raid"
            if is_raid_wide:
                detail = (
                    f"{common.fmt_num(u['total_raid_dmg'])} raid dmg · "
                    f"{common.fmt_num(u['our_nt_dpm'])}/min vs {common.fmt_num(u['base_nt_dpm'])}/min clean"
                )
            elif u.get("attribution_mode") == "fault":
                fc_lbl = faults.format_fault_count(
                    int(u.get("fault_count_total") or 0),
                    u.get("fault_label_singular") or "",
                    u.get("fault_label_plural") or "",
                )
                ap = int(u.get("attributed_pulls") or 0)
                tp = int(u.get("total_pulls") or 0)
                sample_s = f" ({ap}/{tp} pulls)" if (ap and tp and ap < tp) else ""
                detail = f"{fc_lbl}{sample_s}" + (f" · {u['pos_note']}" if u["pos_note"] else "")
            else:
                detail = u["pos_note"] or f"{common.fmt_num(u['total_raid_dmg'])} dmg ({ratio_s} vs clean)"
            fix = (u["how_to_fix"] or f"Bring {u['ability']} down toward {common.fmt_num(u['base_nt_dpm'])}/min").rstrip(".")
            high_cond = is_prog and (u["ratio_is_inf"] or (u["ratio"] or 0) >= 2.0 or ("AVOIDABLE" in u["label"] and u["nt_dmg"] >= 15_000))
            headline = f"{u['ability']} {ratio_s} vs clean" if has_num_ratio else f"{u['ability']} {ratio_s}"
            rows.append({
                "impact": "HIGH" if high_cond else "MED",
                "finding_type": "mechanic",
                "encounter_id": eid,
                "boss": bname,
                "ability_name": u["ability"],
                "headline": headline,
                "subdetail": detail,
                "finding": f"{headline}: {detail}",
                "owners_list": owners_list,
                "owners": owners,
                "fix_lines": [fix],
                "fix": fix,
                "debuffs_detail": [],
            })
            enc_mech_added += 1
        # 4. Tank crits
        for t in eo["healing"]["tank_coverage"]:
            if t.get("melee_crits", 0) > 0:
                headline = f"{t['melee_crits']} melee crits in death windows"
                fix_txt = "Check defense/crit cap & crushing mitigation"
                rows.append({
                    "impact": "HIGH",
                    "finding_type": "tank_crit",
                    "encounter_id": eid,
                    "boss": bname,
                    "ability_name": "Melee",
                    "headline": headline,
                    "subdetail": "",
                    "finding": headline,
                    "owners_list": [t["name"]],
                    "owners": t["name"],
                    "fix_lines": [fix_txt],
                    "fix": fix_txt,
                    "debuffs_detail": [],
                })
        # 5. Starved / healing-gap deaths
        d_res = eo["deaths"]
        starved = d_res["category_counts"].get("starved", 0)
        if starved >= 3:
            headline = f"{starved}/{d_res['early_deaths_count']} early deaths starved >=3s"
            subdetail = f"{d_res['zero_heal_slow_count']} @0 heal · {d_res['no_consume_slow_count']} no HS/pot"
            fix_txt = "Assign triage/Healthstone usage inside dangerous windows"
            st_counts: dict[str, int] = {}
            for sd in d_res.get("starved_deaths") or []:
                pn = str(sd.get("player") or "").strip()
                if pn:
                    st_counts[pn] = st_counts.get(pn, 0) + 1
            st_owners = [
                pn for pn, _c in sorted(st_counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:5]
            ]
            rows.append({
                "impact": "HIGH",
                "finding_type": "starved_deaths",
                "encounter_id": eid,
                "boss": bname,
                "ability_name": "",
                "headline": headline,
                "subdetail": subdetail,
                "finding": f"{headline} ({d_res['zero_heal_slow_count']} @0 heal, {d_res['no_consume_slow_count']} no HS/pot)",
                "owners_list": st_owners,
                "owners": "Healers / All",
                "fix_lines": [fix_txt],
                "fix": fix_txt,
                "debuffs_detail": [],
            })

    # Raid-wide debuff coverage (individual consume/enchant gaps live in Readiness Matrix & Player Action Table)
    low_rd = [rd for rd in root_out["performance"]["raid_debuffs"] if rd["low"]]
    if low_rd:
        deb_detail = [{"name": rd["name"], "uptime_pct": round(rd["uptime_pct"])} for rd in low_rd[:3]]
        deb_str = ", ".join(f"{d['name']} {d['uptime_pct']}%" for d in deb_detail)
        fix_txt = "Assign reliable applicator per boss"
        rows.append({
            "impact": "MED",
            "finding_type": "low_debuffs",
            "encounter_id": None,
            "boss": "All",
            "ability_name": "",
            "headline": "Low debuffs",
            "subdetail": deb_str,
            "finding": f"Low debuffs: {deb_str}",
            "owners_list": [],
            "owners": "Raid",
            "fix_lines": [fix_txt],
            "fix": fix_txt,
            "debuffs_detail": deb_detail,
        })

    order = {"CLOSE": 0, "KILL": 0, "HIGH": 1, "MED": 2, "PREP": 3}
    rows.sort(key=lambda r: order.get(r["impact"], 9))
    for r in rows:
        r["fix_lines"] = [str(fl).rstrip(".") for fl in (r.get("fix_lines") or [])]
        r["fix"] = str(r.get("fix") or "").rstrip(".")
    return rows[:5]


def _priority_rows(root_out: dict[str, Any], enc_outs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return build_priority_rows(root_out, enc_outs)


def _render_encounter_deep_dive(eout: dict[str, Any]) -> str:
    b = eout["bundle"]
    m = b["manifest"]
    ename = b.get("encounter_name") or m.get("zone") or f"Encounter {b.get('encounter_id')}"
    best = m.get("best_pull") or {}
    res_s = "KILL" if best.get("kill") else f"{best.get('boss_hp_left_pct')}% left"
    med_dur = eout["performance"].get("median_kill_duration_s")
    dur_s = f"{common.fmt_dur(best.get('duration_s'))}" + (f" (med {common.fmt_dur(med_dur)})" if med_dur else "")

    lines = [f"## {ename} — {m.get('boss_pulls', 0)} Pulls ({m.get('kills', 0)}K/{m.get('wipes', 0)}W · Best #{best.get('fight')} {res_s} in {dur_s})\n"]

    kg = eout["wipes"].get("kill_gap")
    if kg:
        ex_lbl = "exact" if kg.get("exact_hp") else "est."
        lines.append(
            f"> **Kill-Gap (#{kg['fight']}):** {kg['hp_left_pct']:.2f}% left · {ex_lbl} **{common.fmt_num(kg['est_remaining_hp'])} HP** remaining "
            f"(~**{kg['seconds_short']}s** at {common.fmt_num(kg['raid_boss_dps'])} boss DPS)\n"
        )

    # Compact Pull Progression Table
    if len(eout["wipes"]["pulls"]) >= 2:
        lines.append("| Pull | Result | HP Left | Dur | First Deaths |")
        lines.append("|---:|---|---:|---:|---|")
        for p in eout["wipes"]["pulls"]:
            rs = "KILL" if p["kill"] else "wipe"
            hp = "0%" if p["kill"] else (f"{p['hp_left_pct']:.2f}%" if p["hp_left_pct"] is not None else "-")
            ed = "; ".join(f"{d['player']} ({d['ability']} @{common.fmt_dur(d['offset_s'])})" for d in p["early_deaths"][:2]) or "-"
            lines.append(f"| #{p['fight']} | {rs} | {hp} | {common.fmt_dur(p['duration_s'])} | {ed} |")
        lines.append("")

    # Mechanics & Positioning
    lines.append(mechanics.render_markdown(eout["mechanics"]))

    # Forensic Deaths (only if any deaths occurred)
    if eout["deaths"]["total_deaths"] > 0:
        lines.append(deaths.render_markdown(eout["deaths"]))

    # Encounter Performance Table
    lines.append(performance.render_markdown(eout["performance"]))
    lines.append("")

    # Compact Healing & Tank Table
    if eout["healing"]["tank_coverage"]:
        lines.append("### Tank Survivability\n")
        lines.append("| Tank | Spec | Dmg Taken | Heal Recv | Cov% | Mit% | Crits/Crush | Flags |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---|")
        for t in eout["healing"]["tank_coverage"]:
            cov = f"{t['coverage_pct']:.1f}%" if t["coverage_pct"] is not None else "-"
            mit = f"{t['melee_mit_pct']:.1f}%" if t.get("melee_mit_pct") is not None else "-"
            fl = "; ".join(t["flags"]) or "OK"
            lines.append(
                f"| {t['name']} | {t['spec']} | {common.fmt_num(t['dmg_taken'])} | {common.fmt_num(t['heal_received'] or 0)} | "
                f"{cov} | {mit} | {t['melee_crits']}/{t['melee_crushes']} | {fl} |"
            )
        lines.append("")

    if eout["healing"]["healers"]:
        lines.append("### Healer Profile\n")
        lines.append("| Healer | Spec | Best HPS | Avg HPS | OH% | Tank% | CPM | Dispels (Schools) | Triage | Mana (Min/Med) |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---|---|---|")
        for h in eout["healing"]["healers"]:
            cpm_s = f"{h['cpm']:.1f}" if h.get("cpm") is not None else "-"
            tri_s = f"{h['triage_attempts']}x ({common.fmt_num(h['triage_healing'])})" if h["triage_attempts"] else "0"
            mp_s = f"{h['mana_min_pct']:.0f}%/{h['mana_med_pct']:.0f}%" if h.get("mana_min_pct") is not None else "-"
            lines.append(
                f"| {h['name']} | {h['spec']} | {h['best_hps']:.0f} | {h['overall_hps']:.0f} | {h['overheal_pct']:.1f}% | "
                f"{h['tank_share_pct']:.0f}% | {cpm_s} | {h['dispels']} ({h.get('dispel_schools', '-')}) | {tri_s} | {mp_s} |"
            )
        lines.append("")

    return "\n".join(lines)


_NON_PERSONAL_MECHANIC_KINDS = {
    "raid_aoe",
    "raid_dot",
    "boss_aura",
    "dispel_drops_hazard",
    "dispel_bomb",
}


def _player_mechanic_fix(u: dict[str, Any], player_role: str = "") -> str:
    ab = u["ability"]
    mkind = (u.get("mechanic_kind") or "").lower()
    ftype = (u.get("fault_type") or "").lower()
    cls = (u.get("classification") or "").lower()
    spread = u.get("spread_yards")
    is_tank = (player_role or "").lower() == "tank"
    if ftype == "trigger_unit_melee" or mkind == "fixate_add":
        return f"Kite chasing add to prevent {ab}"
    if ftype == "chain_jump" or mkind == "chain":
        if is_tank:
            if spread:
                return f"Keep co-tank/melee >={spread:g} yd apart for {ab}"
            return f"Separate tanks / keep melee clear to prevent {ab} jumps"
        if spread:
            return f"Stay >={spread:g} yd from allies/tank for {ab}"
        return f"Stay clear of tank/allies to prevent {ab} jumps"
    if ftype == "debuff_splash" and mkind == "dispel_bomb":
        return f"Move clear of raid before dispelling {ab}"
    if ftype == "debuff_splash" or mkind == "expire_bomb":
        if spread:
            return f"Move >={spread:g} yd from allies before {ab} expires"
        return f"Move clear of allies before {ab} explodes"
    if cls == "tank_only" or mkind == "frontal_cone":
        if is_tank:
            return f"Face boss away from raid for {ab}"
        return f"Stay behind boss / out of {ab}"
    if mkind == "ground_zone":
        return f"Move out of {ab} ground zone immediately"
    if mkind == "interruptible":
        return f"Interrupt {ab} casts"
    if mkind == "shared_soak":
        return f"Stack in front to soak {ab}"
    if spread:
        return f"Spread >={spread:g} yd for {ab}"
    if cls == "strictly_avoidable":
        return f"Avoid {ab}"
    return f"Mitigate/position cleanly for {ab}"


_DISPEL_SCHOOL_VERB = {
    "Curse": "decurse",
    "Poison": "cleanse Poison",
    "Disease": "cure Disease",
    "Magic": "dispel Magic",
}


def _dispel_school_verb(school: str) -> str:
    toks = [t.strip() for t in str(school or "").split("/") if t.strip()]
    if toks and toks[0] in _DISPEL_SCHOOL_VERB:
        return _DISPEL_SCHOOL_VERB[toks[0]]
    return f"dispel {school}".strip() if school else "dispel"


def build_player_action_rows(root_out: dict[str, Any], enc_outs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build structured per-player verified gaps & #1 fixes for the Player Action Table."""
    cons_map = {r["name"]: r for r in root_out["consumes"]["players"]}
    gear_map = {r["name"]: r for r in root_out["gear"]["players"]}
    perf_map = {r["name"]: r for grp in ("dps", "tanks", "healers") for r in root_out["performance"][grp]}

    role_by_name = {p["name"]: (p.get("role") or "").lower() for p in root_out["bundle"]["players"]}
    prog_outs = [eo for eo in enc_outs if eo["bundle"]["manifest"].get("wipes", 0) > 0] or enc_outs[:1]
    prog_deaths: dict[str, int] = {}
    prog_shred: dict[str, int] = {}
    prog_avoid: dict[str, tuple[int, str, str, str]] = {}
    prog_fast_dispel: dict[str, tuple[int, str, float]] = {}
    for eo in prog_outs:
        for nm, cnt in eo["wipes"]["early_by_player"]:
            prog_deaths[nm] = prog_deaths.get(nm, 0) + cnt
        for t in ((eo["mechanics"].get("tank_swap") or {}).get("armor_shred") or []):
            prog_shred[t["name"]] = prog_shred.get(t["name"], 0) + t["shredded_hits"]
        for u in eo["mechanics"]["unified"]:
            if not mechanics.is_personal_avoidable_mechanic(u):
                continue
            is_fault = u.get("attribution_mode") == "fault"
            for o in u["offenders"][:3]:
                fix_txt = _player_mechanic_fix(u, player_role=role_by_name.get(o["name"], ""))
                if is_fault:
                    fc = int(o.get("fault_count") or 0)
                    if fc < 1:
                        continue
                    lbl = (o.get("metric_label") or "").strip() or f"{fc}x fault"
                    gap_text = f"{u['ability']} ({lbl})"
                    score = 1_000_000 + fc * 100_000 + int(o.get("raid_dmg_caused") or o.get("total") or 0)
                else:
                    amt = int(o.get("total") or 0)
                    if amt < 5000:
                        continue
                    gap_text = f"{u['ability']} ({common.fmt_num(amt)} dmg)"
                    score = amt
                prev = prog_avoid.get(o["name"])
                if prev is None or score > prev[0]:
                    prog_avoid[o["name"]] = (score, u["ability"], gap_text, fix_txt)

        disp_list = eo["mechanics"].get("dispels") or (
            [eo["mechanics"]["dispel"]] if eo["mechanics"].get("dispel") else []
        )
        for d in disp_list:
            too_fast = float(d.get("too_fast_s") or 0.0)
            if too_fast <= 0:
                continue
            for pname, cnt in d.get("fast_dispellers") or []:
                cnt_i = int(cnt)
                if cnt_i >= 2:
                    prev_d = prog_fast_dispel.get(pname)
                    if prev_d is None or cnt_i > prev_d[0]:
                        prog_fast_dispel[pname] = (cnt_i, str(d["ability"]), too_fast)

    # Across ALL encounters (including 1-shot kills), collect all-capable dispel participation gaps.
    zero_dispels: dict[str, list[tuple[int, str, str, str]]] = {}
    low_dispels: dict[str, list[tuple[float, str, str, str, int, float]]] = {}
    for eo in enc_outs:
        bname = str(eo["bundle"].get("encounter_name") or (eo["bundle"].get("manifest", {}).get("best_pull") or {}).get("encounter_name") or "Boss")
        boss_short = bname.split(",")[0].strip()
        disp_list = eo["mechanics"].get("dispels") or (
            [eo["mechanics"]["dispel"]] if eo["mechanics"]["dispel"] else []
        )
        for d in disp_list:
            if d.get("mode") != "all_capable":
                continue
            d_ab = str(d.get("ability") or "")
            d_sch = str(d.get("school") or "")
            apps = int(d.get("applications") or 0)
            fs = float(d.get("fair_share") or 0.0)
            for part in d.get("bozo_list") or []:
                pnm = part.get("player_name")
                if pnm:
                    zero_dispels.setdefault(pnm, []).append((apps, boss_short, d_ab, d_sch))
            for part in d.get("low_list") or []:
                pnm = part.get("player_name")
                if pnm:
                    dcnt = int(part.get("dispels") or 0)
                    low_dispels.setdefault(pnm, []).append((fs - dcnt, boss_short, d_ab, d_sch, dcnt, fs))

    out: list[dict[str, Any]] = []
    for p in root_out["bundle"]["players"]:
        nm = p["name"]
        gaps: list[dict[str, Any]] = []
        fixes: list[str] = []
        if prog_shred.get(nm):
            gaps.append({"kind": "shred", "text": f"{prog_shred[nm]} shredded tank melee hits", "ability_name": ""})
            fixes.append("Taunt-swap immediately on shred")
        if prog_avoid.get(nm):
            _score, ab, gap_text, fix_text = prog_avoid[nm]
            gaps.append({"kind": "mechanic", "text": gap_text, "ability_name": ab})
            fixes.append(fix_text)
        if prog_fast_dispel.get(nm):
            cnt, d_ab, tf = prog_fast_dispel[nm]
            gaps.append({"kind": "dispel", "text": f"Fast dispel on {d_ab} ({cnt}x <{tf:g}s)", "ability_name": d_ab})
            if not fixes:
                fixes.append(f"Wait >={tf:g}s before dispelling {d_ab}")
        elif zero_dispels.get(nm):
            items = sorted(zero_dispels[nm], key=lambda x: -x[0])
            _apps, top_boss, top_ab, top_sch = items[0]
            verb = _dispel_school_verb(top_sch)
            if len(items) == 1:
                gaps.append({"kind": "dispel", "text": f"0 dispels on {top_ab} ({top_boss})", "ability_name": top_ab, "school": top_sch})
                if not fixes:
                    fixes.append(f"Help {verb} ({top_ab}) on {top_boss}")
            else:
                distinct_bosses = list(dict.fromkeys(it[1] for it in items))
                top2_abs = list(dict.fromkeys(it[2] for it in items))[:2]
                gaps.append({
                    "kind": "dispel",
                    "text": f"0 dispels on {len(distinct_bosses)} bosses ({', '.join(top2_abs)})",
                    "ability_name": top_ab,
                    "school": top_sch,
                })
                if not fixes:
                    fixes.append(f"Help {verb} ({top_ab}) on {top_boss}")
        if low_dispels.get(nm):
            items_l = sorted(low_dispels[nm], key=lambda x: -x[0])
            _sf, boss_short, d_ab, d_sch, dcnt, fs = items_l[0]
            verb = _dispel_school_verb(d_sch)
            gaps.append({"kind": "dispel", "text": f"Low dispels on {d_ab} ({dcnt} vs {fs:.0f} avg)", "ability_name": d_ab, "school": d_sch})
            if not fixes:
                fixes.append(f"Help {verb} ({d_ab}) on {boss_short}")
        gr = gear_map.get(nm) or {}
        if len(gr.get("missing_standard") or []) >= 2:
            gaps.append({"kind": "enchants", "text": f"{6-len(gr['missing_standard'])}/6 std enchants", "ability_name": "Enchanting"})
            if not fixes:
                fixes.append("Enchant " + ", ".join(gr["missing_standard"][:3]))
        cr = cons_map.get(nm) or {}
        core_missing = [m for m in (cr.get("missing") or []) if "combat pots" not in m.lower()]
        if core_missing:
            miss_s = core_missing[0]
            rec_txt, rec_icon = consumes.format_consume_recommendation(
                miss_s,
                cr.get("subrole") or "",
                p.get("spec") or "",
                root_out["bundle"].get("ref_consumes") or {},
            )
            gaps.append({"kind": "consumes", "text": miss_s, "ability_name": rec_icon})
            if not fixes:
                fixes.append(rec_txt)
        if prog_deaths.get(nm, 0) >= 2:
            gaps.append({"kind": "deaths", "text": f"{prog_deaths[nm]} early deaths", "ability_name": ""})
            if not fixes:
                fixes.append("Use defensive/Healthstone earlier")
        pr = perf_map.get(nm) or {}
        if not gaps and pr.get("flags"):
            gaps.append({"kind": "perf", "text": pr["flags"][0], "ability_name": ""})
            fixes.append("Review active uptime & rotation")
        if not gaps:
            gaps.append({"kind": "clean", "text": "Clean / consistent", "ability_name": ""})
            fixes.append("Keep current routine")
        out.append({
            "player_name": nm,
            "class": p.get("class") or "",
            "spec": p.get("spec") or "",
            "role": p.get("role") or "",
            "gaps": gaps[:5],
            "fix": fixes[0],
        })
    return out


def _render_player_action_table(root_out: dict[str, Any], enc_outs: list[dict[str, Any]]) -> str:
    lines = ["## Player Action Table\n"]
    lines.append("| Player | Role | Verified Gap | #1 Fix Next Raid |")
    lines.append("|---|---|---|---|")
    for row in build_player_action_rows(root_out, enc_outs):
        gap_txt = "; ".join(g["text"] for g in row["gaps"])
        lines.append(f"| {row['player_name']} | {row['spec']} | {gap_txt} | {row['fix']} |")
    return "\n".join(lines)


def _render_readiness_matrix(root_out: dict[str, Any]) -> str:
    gear_map = {r["name"]: r for r in root_out["gear"]["players"]}
    cons_map = {r["name"]: r for r in root_out["consumes"]["players"]}
    perf_map = {r["name"]: r for grp in ("dps", "tanks", "healers") for r in root_out["performance"][grp]}
    early_map = dict(root_out["wipes"]["early_by_player"])
    pulls = max(1, root_out["bundle"]["manifest"].get("boss_pulls") or 1)
    avoid_map: dict[str, int] = {}
    for u in root_out["mechanics"]["unified"]:
        if u["flagged"]:
            for o in u["offenders"]:
                avoid_map[o["name"]] = avoid_map.get(o["name"], 0) + o["total"]

    lines = ["## Master Raid Readiness Matrix\n"]
    lines.append("| Player | Spec | iLvl | Ench | Flask/Elix | Food | Oil/Stone | Pots/HS | Active | Early D | Avoid/Pull |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for p in root_out["bundle"]["players"]:
        nm = p["name"]
        gr = gear_map.get(nm) or {}
        cr = cons_map.get(nm) or {}
        pr = perf_map.get(nm) or {}
        ench_s = f"{max(0, 6 - len(gr.get('missing_standard') or []))}/6"
        fl_s = f"{cr.get('elixir_uptime_pct', 0):.0f}%" + ("" if cr.get("best_has_flask_or_elix", True) else "!")
        fd_s = f"{cr.get('food_uptime_pct', 0):.0f}%" + ("" if cr.get("best_has_food", True) else "!")
        oil_s = f"{cr.get('weapon_enchant_pct', 0)}%"
        pot_s = str(cr.get("total_combat_uses", 0))
        act_s = f"{pr.get('active_pct', 0):.0f}%"
        if pr.get("alive_pct") is not None:
            act_s += f" ({pr['alive_pct']:.0f}%)"
        av_s = common.fmt_num(avoid_map.get(nm, 0) / pulls) if avoid_map else "-"
        lines.append(
            f"| {nm} | {p['spec']} | {p.get('item_level') or '-'} | {ench_s} | {fl_s} | {fd_s} | {oil_s} | {pot_s} | {act_s} | {early_map.get(nm, 0)} | {av_s} |"
        )
    return "\n".join(lines)


def render_full_markdown(root_out: dict[str, Any], enc_outs: list[dict[str, Any]], all_bosses: bool = False) -> str:
    b = root_out["bundle"]
    m = b["manifest"]
    lines = [
        f"# Raid Analysis: {m.get('label', b['code'])} (`{b['code']}`)\n",
        f"Source: {m.get('source_url', '-')} · Zone: **{m.get('zone', '-')}** · Uploader: {m.get('owner', '-')} · Schema v{m.get('schema_version', 3)}  ",
        f"Summary: **{m.get('boss_pulls', 0)}** pulls (**{m.get('kills', 0)}** kills / **{m.get('wipes', 0)}** wipes) · **{len(enc_outs)}** encounter(s)\n",
    ]

    # 1. Top Priorities Table
    prows = _priority_rows(root_out, enc_outs)
    if prows:
        lines.append("## Top Priorities\n")
        lines.append("| # | Impact | Boss | Owner(s) | Problem | Fix |")
        lines.append("|---:|---|---|---|---|---|")
        for i, pr in enumerate(prows, 1):
            lines.append(f"| {i} | **{pr['impact']}** | {pr['boss']} | {pr['owners']} | {pr['finding']} | {pr['fix']} |")
        lines.append("")

    # 2. Raid Boss Scorecard Table
    lines.append("## Raid Boss Scorecard\n")
    lines.append("| Boss | Pulls | Result / Best | Dur (Med) | Early D | Raid DPS | Raid HPS | Primary Bottleneck |")
    lines.append("|---|---:|---|---:|---:|---:|---:|---|")
    for eo in enc_outs:
        em = eo["bundle"]["manifest"]
        eb = em.get("best_pull") or {}
        en = eo["bundle"].get("encounter_name") or eb.get("encounter_name") or "Boss"
        res_s = "KILL" if eb.get("kill") else f"{eb.get('boss_hp_left_pct')}% left"
        med = eo["performance"].get("median_kill_duration_s")
        dur_s = common.fmt_dur(eb.get("duration_s")) + (f" ({common.fmt_dur(med)})" if med else "")
        rdps = sum(r["best_dps"] for r in eo["performance"]["dps"] + eo["performance"]["tanks"])
        rhps = sum(r["best_hps"] for r in eo["performance"]["healers"])
        lines.append(
            f"| {en} | {em.get('boss_pulls', 0)} ({em.get('kills', 0)}K/{em.get('wipes', 0)}W) | {res_s} | {dur_s} | "
            f"{eo['deaths']['early_deaths_count']} | {common.fmt_num(rdps)} | {common.fmt_num(rhps)} | {_boss_bottleneck(eo)} |"
        )
    lines.append("")

    # 3. Progression Deep Dives vs Farm Summary
    prog = [eo for eo in enc_outs if all_bosses or eo["bundle"]["manifest"].get("wipes", 0) > 0 or eo["deaths"]["early_deaths_count"] >= 2]
    farm = [eo for eo in enc_outs if eo not in prog]
    if not prog and enc_outs:
        prog = [enc_outs[0]]
        farm = enc_outs[1:]

    for eo in prog:
        lines.append(_render_encounter_deep_dive(eo))

    if farm:
        lines.append("## Farm Bosses Summary\n")
        lines.append("| Boss | Dur | Top 3 DPS (Parse%) | Healers (HPS) | Deaths |")
        lines.append("|---|---:|---|---|---:|")
        for eo in farm:
            en = eo["bundle"].get("encounter_name") or "Boss"
            eb = eo["bundle"]["manifest"].get("best_pull") or {}
            top3 = ", ".join(
                f"{r['name']} {r['best_dps']:.0f}" + (f" ({r['rank_pct']}%)" if r.get("rank_pct") is not None else "")
                for r in eo["performance"]["dps"][:3]
            )
            hlrs = ", ".join(f"{h['name']} {h['best_hps']:.0f}" for h in eo["performance"]["healers"])
            lines.append(f"| {en} | {common.fmt_dur(eb.get('duration_s'))} | {top3 or '-'} | {hlrs or '-'} | {eo['deaths']['total_deaths']} |")
        lines.append("")

    # 4. Master Raid Readiness Matrix
    lines.append(_render_readiness_matrix(root_out))
    lines.append("")

    # 5. Gear & Enchant Exceptions
    lines.append(gear.render_markdown(root_out["gear"]))
    lines.append("")

    # 6. Utility, Buffs, CDs & MVPs
    lines.append(utility.render_markdown(root_out["utility"]))
    lines.append("")

    # 7. Player Action Table
    lines.append(_render_player_action_table(root_out, enc_outs))
    return "\n".join(lines)


def render_discord_summary(root_out: dict[str, Any], enc_outs: list[dict[str, Any]]) -> str:
    """Compact, mobile-friendly Discord summary (tables <= 5 columns)."""
    m = root_out["bundle"]["manifest"]
    lines = [
        f"**{m.get('label', root_out['bundle']['code'])}** (`{root_out['bundle']['code']}` · {m.get('kills', 0)}K/{m.get('wipes', 0)}W)\n",
        "| Boss | Best | Dur | Early D | Bottleneck |",
        "|---|---|---:|---:|---|",
    ]
    for eo in enc_outs:
        em = eo["bundle"]["manifest"]
        eb = em.get("best_pull") or {}
        en = eo["bundle"].get("encounter_name") or eb.get("encounter_name") or "Boss"
        rs = "KILL" if eb.get("kill") else f"{eb.get('boss_hp_left_pct')}%"
        lines.append(f"| {en} | {rs} | {common.fmt_dur(eb.get('duration_s'))} | {eo['deaths']['early_deaths_count']} | {_boss_bottleneck(eo)} |")

    prows = _priority_rows(root_out, enc_outs)[:5]
    if prows:
        lines.append("\n**Top Fixes:**")
        for pr in prows:
            lines.append(f"• **[{pr['impact']}] {pr['boss']}** — {pr['finding']} (*{pr['owners']}*) -> {pr['fix']}")

    praise_cnt: dict[str, int] = {}
    bozo_cnt: dict[str, int] = {}
    for eo in enc_outs:
        for d in (eo["mechanics"].get("dispels") or []):
            for e in (d.get("praise_list") or []):
                pn = e.get("player_name")
                if pn:
                    praise_cnt[pn] = praise_cnt.get(pn, 0) + int(e.get("dispels") or 0)
            for e in (d.get("bozo_list") or []):
                pn = e.get("player_name")
                if pn:
                    bozo_cnt[pn] = bozo_cnt.get(pn, 0) + 1
    if praise_cnt or bozo_cnt:
        d_bits: list[str] = []
        if praise_cnt:
            top_p = sorted(praise_cnt.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:3]
            d_bits.append("Top: " + ", ".join(f"**{n}** ({c})" for n, c in top_p))
        if bozo_cnt:
            top_n = sorted(bozo_cnt.items(), key=lambda kv: (-kv[1], kv[0].lower()))[:5]
            d_bits.append("Bozo: " + ", ".join(f"{n} ({c})" if c > 1 else n for n, c in top_n))
        lines.append("\n**Dispels:** " + " · ".join(d_bits))

    if root_out["utility"]["awards"]:
        lines.append("\n**MVPs:** " + " · ".join(f"{a['award']}: **{a['player']}**" for a in root_out["utility"]["awards"][:3]))
    return "\n".join(lines)


def render_player_card(out: dict[str, Any], query: str) -> str:
    q = query.strip().lower()
    matches = [p for p in out["bundle"]["players"] if q in p["name"].lower()]
    if not matches:
        names = ", ".join(p["name"] for p in out["bundle"]["players"])
        raise SystemExit(f"No player matching {query!r}. Roster: {names}")
    p = matches[0]
    pid, pname = p["id"], p["name"]
    scope = out["bundle"].get("encounter_name") or "All Bosses"
    lines = [f"# Player Audit: {pname} — {p['spec']} · i{p.get('item_level')} ({scope})\n"]

    perf_row = next(
        (r for grp in ("dps", "tanks", "healers") for r in out["performance"][grp] if r["id"] == pid),
        None,
    )
    if perf_row:
        lines.append("| Metric | Value |")
        lines.append("|---|---:|")
        if "best_dps" in perf_row:
            lines.append(f"| Best DPS (Boss / Add) | {perf_row['best_dps']:.0f} ({perf_row.get('boss_dps', 0):.0f} / {perf_row.get('add_dps', 0):.0f}) |")
            if perf_row.get("rank_pct") is not None:
                lines.append(f"| WCL Parse (iLvl%) | {perf_row['rank_pct']} ({perf_row.get('bracket_pct', '-')}) |")
            lines.append(f"| Active% (Alive%) | {perf_row['active_pct']:.0f}% ({perf_row.get('alive_pct', 100):.0f}%) |")
            if perf_row.get("cpm") is not None:
                lines.append(f"| CPM | {perf_row['cpm']:.1f} |")
        else:
            lines.append(f"| Best / Avg HPS | {perf_row['best_hps']:.0f} / {perf_row['overall_hps']:.0f} |")
            lines.append(f"| Overheal / Dispels | {perf_row['overheal_pct']:.0f}% / {perf_row['dispels']} |")
        if perf_row.get("flags"):
            lines.append(f"| Flags | {'; '.join(perf_row['flags'])} |")
        lines.append("")

    # Mechanics / Avoidable hits
    mech_rows = []
    for u in out["mechanics"]["unified"]:
        hit = next((o for o in u["offenders"] if o["id"] == pid), None)
        if hit:
            mech_rows.append((u["ability"], u["label"], hit["total"], hit["best_pull"], u["pos_note"]))
    if mech_rows:
        lines.append("| Mechanic | Type | Total Dmg | Best Pull | Context |")
        lines.append("|---|---|---:|---:|---|")
        for ab, lb, tot, bp, pn in mech_rows:
            lines.append(f"| {ab} | {lb} | {common.fmt_num(tot)} | {common.fmt_num(bp)} | {pn or '-'} |")
        lines.append("")

    # Early deaths
    p_autopsies = out["deaths"]["by_player_early"].get(pname) or []
    if p_autopsies:
        lines.append("| Pull | Time | Danger | Fatal Chain | Healed | Root Cause |")
        lines.append("|---:|---:|---:|---|---|---|")
        for r in p_autopsies[:6]:
            dmg_s = " + ".join(f"{a['name']} {common.fmt_num(a['total'])}" for a in r["damage_abilities"][:3])
            lines.append(
                f"| #{r['fight']} | @{common.fmt_dur(r['offset_s'])} | {r['danger_s']:.1f}s | {dmg_s} | "
                f"{common.fmt_num(r['healing_total'])} | {', '.join(r['tags'][:2])} |"
            )
        lines.append("")

    # Gear slot-by-slot (best-pull gear!)
    grow = next((r for r in out["gear"]["players"] if r["id"] == pid), None)
    if grow:
        lines.append(f"## Gear & Enchants (source: {grow['prebis_source']})\n")
        lines.append("| Slot | Item | iLvl | Enchant | Status |")
        lines.append("|---|---|---:|---|---|")
        for s in grow["slots"]:
            ench = s["enchant"] or ("**MISSING**" if s.get("enchant_tier") == "standard" else ("missing (rep)" if s.get("enchantable") else "-"))
            ref = s["ref_status"] or "-"
            if s["ref_top"] and s["ref_status"] not in ("BiS", "Pre-BiS", "Top-Forever"):
                ref += f" -> {s['ref_top']}"
            lines.append(f"| {s['slot']} | {s['name']} | {s['ilvl']} | {ench} | {ref} |")
    return "\n".join(lines)


def _list_encounters_output(code: str, as_json: bool) -> str:
    bundle = common.load_report_bundle(code)
    encs = bundle["manifest"].get("encounters") or []
    if as_json:
        return json.dumps({"code": code, "encounters": encs}, indent=2)
    lines = [f"Encounters in `{code}` ({bundle['manifest'].get('label')}):\n"]
    lines.append("| ID | Boss | Pulls | Result | Prog | Pos | Rankings |")
    lines.append("|---:|---|---:|---|---|---|---|")
    for e in encs:
        rs = f"{e.get('kills', 0)}K/{e.get('wipes', 0)}W" if "kills" in e else "-"
        lines.append(
            f"| {e.get('id')} | {e.get('name')} | {e.get('pulls', '-')} | {rs} | "
            f"{'yes' if e.get('is_progression') else 'no'} | {'yes' if e.get('has_positioning') else '-'} | {'yes' if e.get('has_rankings') else '-'} |"
        )
    return "\n".join(lines)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "raid").lower()).strip("-") or "raid"


def main() -> None:
    ap = argparse.ArgumentParser(description="Analyze an archived Warcraft Logs report (table-first, multi-boss).")
    ap.add_argument("code", nargs="?", help="Report code or URL (default: newest in data/)")
    ap.add_argument("--encounter", help="Single encounter ID or name substring for isolated deep dive")
    ap.add_argument("--list-encounters", action="store_true", help="List encounters in the report")
    ap.add_argument("--all-bosses", action="store_true", help="Deep-dive farm bosses too in full report")
    ap.add_argument(
        "--section",
        choices=["all", "summary", "wipes", "performance", "gear", "consumes", "mechanics", "deaths", "healing", "utility"],
        default="all",
    )
    ap.add_argument("--player", help="Deep single-player report card (substring match)")
    ap.add_argument("--discord", action="store_true", help="Compact Discord-ready output")
    ap.add_argument("--json", action="store_true", help="Dump structured analysis JSON")
    ap.add_argument("--out", help="Optional path to export on-demand Markdown (do not commit reports/*.md)")
    args = ap.parse_args()

    resolved = common.pick_report_code(args.code)
    if args.list_encounters:
        print(_list_encounters_output(resolved, as_json=args.json))
        return

    if args.encounter:
        eout = run_all(resolved, encounter=args.encounter)
        if args.json:
            print(json.dumps(_strip_for_json(eout), ensure_ascii=False, indent=2))
            return
        if args.player:
            print(render_player_card(eout, args.player))
            return
        if args.discord:
            print(render_discord_summary(eout, [eout]))
            return
        if args.section != "all":
            if args.section == "summary":
                for pr in _priority_rows(eout, [eout]):
                    print(f"- **[{pr['impact']}] {pr['boss']}:** {pr['finding']} -> {pr['fix']}")
            else:
                mod_map = {"wipes": wipes, "performance": performance, "gear": gear, "consumes": consumes, "mechanics": mechanics, "deaths": deaths, "healing": healing, "utility": utility}
                print(mod_map[args.section].render_markdown(eout[args.section]))
            return
        print(_render_encounter_deep_dive(eout))
        return

    root_out, enc_outs = run_multi(resolved)
    if args.json:
        payload = _strip_for_json(root_out)
        payload["encounter_analyses"] = [_strip_for_json(eo) for eo in enc_outs]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if args.player:
        print(render_player_card(root_out, args.player))
        return

    full_md = render_full_markdown(root_out, enc_outs, all_bosses=args.all_bosses)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(full_md)
        print(f"Wrote {args.out}", file=sys.stderr)

    if args.discord:
        print(render_discord_summary(root_out, enc_outs))
    elif args.section == "all":
        print(full_md)
    elif args.section == "summary":
        for pr in _priority_rows(root_out, enc_outs):
            print(f"- **[{pr['impact']}] {pr['boss']}:** {pr['finding']} ({pr['owners']}) -> {pr['fix']}")
    else:
        mod_map = {"wipes": wipes, "performance": performance, "gear": gear, "consumes": consumes, "mechanics": mechanics, "deaths": deaths, "healing": healing, "utility": utility}
        print(mod_map[args.section].render_markdown(root_out[args.section]))


if __name__ == "__main__":
    main()
