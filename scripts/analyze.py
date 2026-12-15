#!/usr/bin/env python3
"""Run a full raid analysis on an archived Warcraft Logs report (offline, no API calls).

Usage:
  python3 scripts/analyze.py [code]                          # full Markdown report to stdout
  python3 scripts/analyze.py [code] --write                  # also save to reports/YYYY-MM-DD-...md
  python3 scripts/analyze.py [code] --discord                # concise Discord-ready summary
  python3 scripts/analyze.py [code] --section gear|consumes|mechanics|performance|wipes
  python3 scripts/analyze.py [code] --player "Evo"           # single-player deep audit (fuzzy match)
  python3 scripts/analyze.py [code] --json                   # machine-readable JSON output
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

from analyzers import common, consumes, gear, mechanics, performance, wipes  # noqa: E402


def run_all(code: str | None = None, data_dir: str = common.DATA_DIR, ref_dir: str = common.REF_DIR) -> dict[str, Any]:
    resolved = common.pick_report_code(code, data_dir=data_dir)
    bundle = common.load_report_bundle(resolved, data_dir=data_dir, ref_dir=ref_dir)
    res_wipes = wipes.analyze(bundle)
    res_perf = performance.analyze(bundle)
    res_gear = gear.analyze(bundle)
    res_cons = consumes.analyze(bundle)
    res_mech = mechanics.analyze(bundle)
    return {
        "bundle": bundle,
        "wipes": res_wipes,
        "performance": res_perf,
        "gear": res_gear,
        "consumes": res_cons,
        "mechanics": res_mech,
    }


def _executive_priorities(out: dict[str, Any]) -> list[str]:
    """Synthesize the top actionable wins to kill the boss next raid."""
    items: list[str] = []
    m = out["bundle"]["manifest"]
    best = m.get("best_pull") or {}
    if best and not best.get("kill") and best.get("boss_hp_left_pct") is not None:
        items.append(
            f"**You are within kill range:** Best pull (Fight #{best['fight']}) reached "
            f"**{best['boss_hp_left_pct']:.2f}%** boss HP left in {common.fmt_dur(best.get('duration_s'))}."
        )

    # 1. Avoidable damage
    for sec in out["mechanics"]["avoidable"][:2]:
        top3 = sec["offenders"][:3]
        if top3 and sec["total_raid_dmg"] > 20_000:
            names = ", ".join(f"{r['name']} ({common.fmt_num(r['total'])})" for r in top3)
            items.append(f"**Cut avoidable {sec['ability']}** ({common.fmt_num(sec['total_raid_dmg'])} total): biggest hits on {names}.")

    # 2. Consumables
    bad_cons = [r for r in out["consumes"]["players"] if not r["best_has_flask_or_elix"]]
    if bad_cons:
        names = ", ".join(r["name"] for r in bad_cons[:6])
        more = f" (+{len(bad_cons)-6} more)" if len(bad_cons) > 6 else ""
        items.append(f"**Missing flask/elixirs on best pull ({len(bad_cons)} players):** {names}{more}.")
    cc_tot = out["consumes"]["raid_combat_totals"]
    if cc_tot.get("healthstone", 0) <= 3:
        items.append(f"**Near-zero Healthstone usage:** only {cc_tot.get('healthstone', 0)} Healthstones used across {m.get('boss_pulls')} pulls.")
    if cc_tot.get("protection_potion", 0) <= 3 and out["bundle"].get("encounter_id") == 3344:
        items.append(f"**Protection potions unused:** only {cc_tot.get('protection_potion', 0)} Nature Protection Potions used across {m.get('boss_pulls')} pulls.")

    # 3. Missing standard enchants / low ilvl
    no_ench = [r for r in out["gear"]["players"] if len(r["missing_standard"]) >= 4]
    if no_ench:
        names = ", ".join(f"{r['name']} ({len(r['missing_standard'])}/6 missing)" for r in no_ench[:5])
        items.append(f"**Free stats left on the table (standard enchants):** {names}.")

    # 4. Low raid debuffs
    low_rd = [rd for rd in out["performance"]["raid_debuffs"] if rd["low"]]
    if low_rd:
        bits = ", ".join(f"{rd['name']} ({rd['uptime_pct']:.0f}% vs {rd['target_pct']}%)" for rd in low_rd[:4])
        items.append(f"**Low boss raid-debuff uptime:** {bits}.")

    # 5. Dispel discipline
    dm = out["mechanics"].get("dispel")
    if dm and dm.get("too_fast_count", 0) > 20:
        items.append(
            f"**{dm['ability']} dispel discipline:** {dm['too_fast_count']}/{dm['dispels']} dispels happened in <{dm['too_fast_s']}s "
            f"(risks dropping puddles inside the raid) while {dm['deaths']} deaths were directly to {dm['ability']}."
        )
    return items


def render_full_markdown(out: dict[str, Any]) -> str:
    b = out["bundle"]
    m = b["manifest"]
    best = m.get("best_pull") or {}
    lines = [f"# Raid Analysis: {m.get('label', b['code'])} (`{b['code']}`)\n"]
    lines.append(
        f"- **Source:** {m.get('source_url', '-')} · **Zone:** {m.get('zone', '-')} · "
        f"**Uploader:** {m.get('owner', '-')} · **Fetched:** {m.get('fetched_at', '-')}"
    )
    best_line = (
        f"Best pull: Fight #{best['fight']} ({'KILL' if best.get('kill') else str(best.get('boss_hp_left_pct')) + '% left'}, "
        f"{common.fmt_dur(best.get('duration_s'))})"
        if best
        else "No boss pulls"
    )
    lines.append(
        f"- **Summary:** {m.get('boss_pulls', 0)} boss pulls · {m.get('kills', 0)} kills · "
        f"{m.get('wipes', 0)} wipes · {best_line}\n"
    )

    lines.append("## Executive Action Plan (What Will Kill the Boss)\n")
    for idx, item in enumerate(_executive_priorities(out), 1):
        lines.append(f"{idx}. {item}")
    lines.append("")

    lines.append(wipes.render_markdown(out["wipes"]))
    lines.append("")
    lines.append(performance.render_markdown(out["performance"]))
    lines.append("")
    lines.append(gear.render_markdown(out["gear"]))
    lines.append("")
    lines.append(consumes.render_markdown(out["consumes"]))
    lines.append("")
    lines.append(mechanics.render_markdown(out["mechanics"]))
    lines.append("")
    return "\n".join(lines)


def render_discord_summary(out: dict[str, Any]) -> str:
    """Compact, punchy Discord summary (splits cleanly into 2-3 short messages)."""
    m = out["bundle"]["manifest"]
    best = m.get("best_pull") or {}
    lines = [
        f"**Raid Analysis — {m.get('label', out['bundle']['code'])}** (`{out['bundle']['code']}`)",
        f"{m.get('boss_pulls')} pulls ({m.get('kills')} kills / {m.get('wipes')} wipes) · "
        f"Best: Fight #{best.get('fight')} (**{best.get('boss_hp_left_pct')}% left**, {common.fmt_dur(best.get('duration_s'))})",
        "",
        "**Top Wins to Kill the Boss:**",
    ]
    for item in _executive_priorities(out)[:6]:
        lines.append(f"• {item}")

    # Underperformers snapshot
    ups = out["performance"]["underperformers"]
    if ups:
        lines.append("\n**Performance Flags (Best Pull / Active% / Benchmark):**")
        for r in ups[:8]:
            metric_str = f"{r['best_dps']:.0f} DPS" if "best_dps" in r else f"{r['best_hps']:.0f} HPS"
            lines.append(f"• **{r['name']}** ({r['spec']}, i{r['ilvl']}): {metric_str} — {'; '.join(r['flags'])}")

    # Worst consumes
    bad_c = [r for r in out["consumes"]["players"] if r["score"] < 70]
    if bad_c:
        lines.append("\n**Missing Consumes:**")
        for r in bad_c[:8]:
            lines.append(f"• **{r['name']}** ({r['spec']}): {', '.join(r['missing'])}")

    # Worst enchants/gear
    bad_g = [r for r in out["gear"]["players"] if len(r["missing_standard"]) >= 3 or len(r["weak_items"]) >= 2]
    if bad_g:
        lines.append("\n**Gear / Enchants to Fix First:**")
        for r in bad_g[:8]:
            parts = []
            if r["missing_standard"]:
                parts.append(f"missing enchants: {', '.join(r['missing_standard'])}")
            if r["weak_items"]:
                parts.append("weak: " + ", ".join(f"{w['slot']}({w['ilvl']})" for w in r["weak_items"][:3]))
            lines.append(f"• **{r['name']}** (i{r['ilvl']}): {'; '.join(parts)}")

    return "\n".join(lines)


def render_player_card(out: dict[str, Any], query: str) -> str:
    q = query.strip().lower()
    matches = [p for p in out["bundle"]["players"] if q in p["name"].lower()]
    if not matches:
        names = ", ".join(p["name"] for p in out["bundle"]["players"])
        raise SystemExit(f"No player matching {query!r}. Roster: {names}")
    p = matches[0]
    pid, pname = p["id"], p["name"]

    lines = [f"# Player Audit: {pname} ({p['spec']} · {p['role']} · iLvl {p.get('item_level')})\n"]

    # Performance
    perf_row = next(
        (r for grp in ("dps", "tanks", "healers") for r in out["performance"][grp] if r["id"] == pid),
        None,
    )
    if perf_row:
        lines.append("## Performance")
        if "best_dps" in perf_row:
            lines.append(
                f"- Best Pull DPS: **{perf_row['best_dps']:.0f}** · Overall Boss DPS: **{perf_row['overall_dps']:.0f}** · "
                f"Active: **{perf_row['active_pct']:.0f}%**"
            )
        else:
            lines.append(
                f"- Best Pull HPS: **{perf_row['best_hps']:.0f}** · Overall HPS: **{perf_row['overall_hps']:.0f}** · "
                f"Overheal: **{perf_row['overheal_pct']:.0f}%** · Dispels: **{perf_row['dispels']}**"
            )
        if perf_row.get("bench_pct") is not None:
            lines.append(f"- vs WoW: Forever Top-50 {p['spec']}: **{perf_row['bench_pct']:.0f}%** (top-50 = {perf_row['bench_top50']:.0f})")
        if perf_row.get("flags"):
            lines.append(f"- Flags: {', '.join(perf_row['flags'])}")
        lines.append("")

    # Consumes
    crow = next((r for r in out["consumes"]["players"] if r["id"] == pid), None)
    if crow:
        lines.append("## Consumables")
        lines.append(f"- Flasks: {', '.join(crow['flasks']) or 'NONE'}")
        lines.append(f"- Elixirs: {', '.join(crow['elixirs']) or 'NONE'} (best uptime {crow['elixir_uptime_pct']:.0f}%)")
        lines.append(f"- Food (Well Fed): **{crow['food_uptime_pct']:.0f}%** · Best pull food: {'YES' if crow['best_has_food'] else 'NO'}")
        lines.append(f"- Weapon Oil/Stone: {', '.join(crow['weapon_enchants']) or 'NONE'} ({crow['weapon_enchant_pct']}% of pulls)")
        lines.append(f"- Combat pots/runes/HS: {crow['combat_consumables'] or 'NONE'}")
        if crow["missing"]:
            lines.append(f"- Missing: **{', '.join(crow['missing'])}**")
        lines.append("")

    # Avoidable damage & deaths
    lines.append("## Avoidable Damage & Deaths")
    early_d = dict(out["wipes"]["early_by_player"]).get(pname, 0)
    all_d = dict(out["wipes"]["all_by_player"]).get(pname, 0)
    lines.append(f"- Deaths: **{all_d}** total (**{early_d}** inside first {out['wipes']['early_death_n']} deaths of a pull)")
    for sec in out["mechanics"]["avoidable"]:
        hit = next((r for r in sec["offenders"] if r["id"] == pid), None)
        if hit:
            lines.append(
                f"- {sec['ability']}: **{common.fmt_num(hit['total'])}** total "
                f"({common.fmt_num(hit['per_pull'])}/pull, best pull {common.fmt_num(hit['best_pull'])})"
            )
    pen = out["mechanics"].get("penalty_debuff")
    if pen:
        phit = next((r for r in pen["by_player"] if r["name"] == pname), None)
        if phit:
            lines.append(f"- {pen['ability']}: **{phit['applications']}x** applications (max {phit['max_stacks']} stacks)")
    lines.append("")

    # Gear slot by slot
    grow = next((r for r in out["gear"]["players"] if r["id"] == pid), None)
    if grow:
        lines.append(f"## Gear & Enchants (Pre-BiS/Top source: {grow['prebis_source']})\n")
        lines.append("| Slot | Item | iLvl | Enchant | Status / Top Forever Alternative |")
        lines.append("|---|---|---:|---|---|")
        for s in grow["slots"]:
            if s["enchant"]:
                ench = s["enchant"]
            elif s.get("enchantable"):
                ench = "**MISSING**" if s.get("enchant_tier") == "standard" else "missing (rep)"
            else:
                ench = "-"
            ref = s["ref_status"] or "-"
            if s["ref_top"] and s["ref_status"] not in ("BiS", "Pre-BiS", "Top-Forever"):
                ref += f" -> {s['ref_top']}"
            lines.append(f"| {s['slot']} | {s['name']} | {s['ilvl']} | {ench} | {ref} |")
    return "\n".join(lines)


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (s or "raid").lower()).strip("-") or "raid"


def main() -> None:
    ap = argparse.ArgumentParser(description="Analyze an archived Warcraft Logs report.")
    ap.add_argument("code", nargs="?", help="Report code or URL (default: newest in data/)")
    ap.add_argument(
        "--section",
        choices=["all", "summary", "wipes", "performance", "gear", "consumes", "mechanics"],
        default="all",
    )
    ap.add_argument("--player", help="Deep single-player report card (substring match)")
    ap.add_argument("--discord", action="store_true", help="Compact Discord-ready output")
    ap.add_argument("--json", action="store_true", help="Dump structured analysis JSON")
    ap.add_argument("--write", action="store_true", help="Save full Markdown report to reports/")
    args = ap.parse_args()

    out = run_all(args.code)

    if args.json:
        payload = {k: v for k, v in out.items() if k != "bundle"}
        payload["manifest"] = out["bundle"]["manifest"]
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return

    if args.player:
        print(render_player_card(out, args.player))
        return

    full_md = render_full_markdown(out)
    if args.write:
        m = out["bundle"]["manifest"]
        date_s = (m.get("start") or "undated")[:10]
        zone_s = _slug(m.get("zone") or m.get("title") or "raid")
        rpath = os.path.join(ROOT, "reports", f"{date_s}-{zone_s}-{out['bundle']['code']}.md")
        os.makedirs(os.path.dirname(rpath), exist_ok=True)
        with open(rpath, "w", encoding="utf-8") as fh:
            fh.write(full_md)
        print(f"Wrote {rpath}", file=sys.stderr)

    if args.discord:
        print(render_discord_summary(out))
    elif args.section == "all":
        print(full_md)
    elif args.section == "summary":
        print("\n".join(f"- {x}" for x in _executive_priorities(out)))
    elif args.section == "wipes":
        print(wipes.render_markdown(out["wipes"]))
    elif args.section == "performance":
        print(performance.render_markdown(out["performance"]))
    elif args.section == "gear":
        print(gear.render_markdown(out["gear"]))
    elif args.section == "consumes":
        print(consumes.render_markdown(out["consumes"]))
    elif args.section == "mechanics":
        print(mechanics.render_markdown(out["mechanics"]))


if __name__ == "__main__":
    main()
