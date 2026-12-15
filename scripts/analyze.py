#!/usr/bin/env python3
"""Run a full raid analysis on an archived Warcraft Logs report (offline, no API calls).

Usage:
  python3 scripts/analyze.py [code]                          # full Markdown report to stdout
  python3 scripts/analyze.py [code] --write                  # also save to reports/YYYY-MM-DD-...md
  python3 scripts/analyze.py [code] --discord                # concise Discord-ready summary
  python3 scripts/analyze.py [code] --section wipes|performance|gear|consumes|mechanics|deaths|healing|utility|summary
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

from analyzers import (  # noqa: E402
    common,
    consumes,
    deaths,
    gear,
    healing,
    mechanics,
    performance,
    utility,
    wipes,
)


def run_all(code: str | None = None, data_dir: str = common.DATA_DIR, ref_dir: str = common.REF_DIR) -> dict[str, Any]:
    resolved = common.pick_report_code(code, data_dir=data_dir)
    bundle = common.load_report_bundle(resolved, data_dir=data_dir, ref_dir=ref_dir)
    res_wipes = wipes.analyze(bundle)
    res_perf = performance.analyze(bundle)
    res_gear = gear.analyze(bundle)
    res_cons = consumes.analyze(bundle)
    res_mech = mechanics.analyze(bundle)
    res_deaths = deaths.analyze(bundle)
    res_healing = healing.analyze(bundle)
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
        "wipes": res_wipes,
        "performance": res_perf,
        "gear": res_gear,
        "consumes": res_cons,
        "mechanics": res_mech,
        "deaths": res_deaths,
        "healing": res_healing,
        "utility": res_utility,
    }


def _executive_priorities(out: dict[str, Any]) -> list[str]:
    """Synthesize the top actionable wins to kill the boss next raid."""
    items: list[str] = []
    m = out["bundle"]["manifest"]
    best = m.get("best_pull") or {}
    kg = out["wipes"].get("kill_gap")
    if kg:
        items.append(
            f"**You are within kill range:** Best pull (Fight #{kg['fight']}) left only "
            f"**{kg['hp_left_pct']:.2f}%** (~{common.fmt_num(kg['est_remaining_hp'])} HP, "
            f"~{kg['seconds_short']}s of raid DPS)."
        )
    elif best and not best.get("kill") and best.get("boss_hp_left_pct") is not None:
        items.append(
            f"**Best pull:** Fight #{best['fight']} reached "
            f"**{best['boss_hp_left_pct']:.2f}%** boss HP left in {common.fmt_dur(best.get('duration_s'))}."
        )

    # 1. Tank healing coverage & survivability flags (high-impact wipe triggers!)
    for t in out["healing"]["tank_coverage"]:
        if t["flags"]:
            items.append(f"**Tank survivability — {t['name']}:** {'; '.join(t['flags'])}.")

    # 2. Starved / healing-gap early deaths
    d_res = out["deaths"]
    starved = d_res["category_counts"].get("starved", 0)
    if starved >= 3:
        items.append(
            f"**Healing gaps on wipe-trigger deaths:** {starved}/{d_res['early_deaths_count']} early deaths "
            f"lasted >=3s with <25% healed ({d_res['zero_heal_slow_count']} received **0 healing**; "
            f"{d_res['close_call_count']} early deaths were <1,000 overkill — literally one heal away)."
        )

    # 3. Avoidable damage
    for sec in out["mechanics"]["avoidable"][:2]:
        top3 = sec["offenders"][:3]
        if top3 and sec["total_raid_dmg"] > 20_000:
            names = ", ".join(f"{r['name']} ({common.fmt_num(r['total'])})" for r in top3)
            items.append(f"**Cut avoidable {sec['ability']}** ({common.fmt_num(sec['total_raid_dmg'])} total): biggest hits on {names}.")

    # 4. Consumables
    bad_cons = [r for r in out["consumes"]["players"] if not r["best_has_flask_or_elix"]]
    if bad_cons:
        names = ", ".join(r["name"] for r in bad_cons[:6])
        more = f" (+{len(bad_cons)-6} more)" if len(bad_cons) > 6 else ""
        items.append(f"**Missing flask/elixirs on best pull ({len(bad_cons)} players):** {names}{more}.")
    cc_tot = out["consumes"]["raid_combat_totals"]
    if cc_tot.get("healthstone", 0) <= 3 and d_res["no_consume_slow_count"] >= 5:
        items.append(
            f"**Unused Healthstones on slow deaths:** only {cc_tot.get('healthstone', 0)} Healthstones used across "
            f"{m.get('boss_pulls')} pulls while {d_res['no_consume_slow_count']} slow early deaths (>=3s) had no HS/pot."
        )

    # 5. Unused high-impact raid cooldowns (Battle Rez, Innervate, BoP, Shield Wall)
    for u in out["utility"]["unused_high_impact"]:
        if u["category"] in ("battle_rez", "tank_defensive", "mana_utility") and u["total_casts"] == 0:
            items.append(f"**0 casts of {u['ability']}** across all pulls (eligible: {', '.join(u['players'][:5])}).")

    # 6. Missing standard enchants
    no_ench = [r for r in out["gear"]["players"] if len(r["missing_standard"]) >= 4]
    if no_ench:
        names = ", ".join(f"{r['name']} ({len(r['missing_standard'])}/6 missing)" for r in no_ench[:5])
        items.append(f"**Free stats left on the table (standard enchants):** {names}.")

    # 7. Low raid debuffs
    low_rd = [rd for rd in out["performance"]["raid_debuffs"] if rd["low"]]
    if low_rd:
        bits = ", ".join(f"{rd['name']} ({rd['uptime_pct']:.0f}% vs {rd['target_pct']}%)" for rd in low_rd[:4])
        items.append(f"**Low boss raid-debuff uptime:** {bits}.")

    # 8. Dispel discipline
    dm = out["mechanics"].get("dispel")
    if dm and dm.get("too_fast_count", 0) > 20:
        items.append(
            f"**{dm['ability']} dispel discipline:** {dm['too_fast_count']}/{dm['dispels']} dispels happened in <{dm['too_fast_s']}s "
            f"while {dm['deaths']} deaths were directly to {dm['ability']}."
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

    for mod, key in (
        (wipes, "wipes"),
        (performance, "performance"),
        (gear, "gear"),
        (consumes, "consumes"),
        (mechanics, "mechanics"),
        (deaths, "deaths"),
        (healing, "healing"),
        (utility, "utility"),
    ):
        lines.append(mod.render_markdown(out[key]))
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
    for item in _executive_priorities(out)[:7]:
        lines.append(f"• {item}")

    # Death & Healing snapshot
    d_res = out["deaths"]
    cc = d_res["category_counts"]
    lines.append(
        f"\n**Why People Died (First {d_res['early_death_n']}/pull = {d_res['early_deaths_count']} wipe-triggers):**\n"
        f"• Avoidable-triggered: **{cc.get('avoidable', 0)}** · Healing gap (>=3s, <25% healed): **{cc.get('starved', 0)}** "
        f"({d_res['zero_heal_slow_count']} got 0 heals) · Instant burst: **{cc.get('burst', 0)}** · "
        f"\"One Heal Away\" (<1k overkill): **{d_res['close_call_count']}**"
    )
    if out["healing"]["tank_coverage"]:
        tbits = []
        for t in out["healing"]["tank_coverage"]:
            cov = f"{t['coverage_pct']:.0f}% heal cov" if t["coverage_pct"] is not None else ""
            mit = f"{t['melee_mit_pct']:.0f}% mit" if t.get("melee_mit_pct") is not None else ""
            crit = f", {t['melee_crits']} crits!" if t.get("melee_crits") else ""
            tbits.append(f"{t['name']} ({cov}, {mit}{crit})")
        lines.append("• Tank check: " + " · ".join(tbits))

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
        for r in bad_g[:6]:
            parts = []
            if r["missing_standard"]:
                parts.append(f"missing enchants: {', '.join(r['missing_standard'])}")
            if r["weak_items"]:
                parts.append("weak: " + ", ".join(f"{w['slot']}({w['ilvl']})" for w in r["weak_items"][:3]))
            lines.append(f"• **{r['name']}** (i{r['ilvl']}): {'; '.join(parts)}")

    # Positive MVPs
    if out["utility"]["awards"]:
        lines.append("\n**Raid MVPs & Shoutouts:**")
        for a in out["utility"]["awards"][:4]:
            lines.append(f"• **{a['award']}:** {a['player']} — {a['detail']}")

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
            alive_bit = (
                f" ({perf_row['alive_pct']:.0f}% alive, {perf_row['active_while_alive_pct']:.0f}% active while alive)"
                if "alive_pct" in perf_row
                else ""
            )
            cpm_bit = f" · CPM: **{perf_row['cpm']:.1f}**" if perf_row.get("cpm") is not None else ""
            lines.append(
                f"- Best Pull DPS: **{perf_row['best_dps']:.0f}** · Overall Boss DPS: **{perf_row['overall_dps']:.0f}** · "
                f"Active: **{perf_row['active_pct']:.0f}%**{alive_bit}{cpm_bit}"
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

    # Healing profile (if healer or tank)
    hrow = next((r for r in out["healing"]["healers"] if r["id"] == pid), None)
    if hrow:
        lines.append("## Healing Profile")
        lines.append(
            f"- Effective HPS: **{hrow['overall_hps']:.0f}** (Raw {hrow['raw_hps']:.0f}, Overheal {hrow['overheal_pct']:.1f}%) · "
            f"Tank Share: **{hrow['tank_share_pct']:.0f}%** · Triage on dying players: **{hrow['triage_attempts']}x** ({common.fmt_num(hrow['triage_healing'])})"
        )
        if hrow["top_spells"]:
            sp_s = ", ".join(
                f"{s['name']} {s['share_pct']:.0f}%" + (f" ({s['overheal_pct']:.0f}% OH)" if s["overheal_pct"] is not None else "")
                for s in hrow["top_spells"]
            )
            lines.append(f"- Top spells: {sp_s}")
        if hrow["mana_recovery"]:
            lines.append(f"- Mana recovery: {', '.join(hrow['mana_recovery'])}")
        lines.append("")

    trow = next((r for r in out["healing"]["tank_coverage"] if r["id"] == pid), None)
    if trow:
        lines.append("## Tank Survivability & Healing Received")
        cov_s = f"**{trow['coverage_pct']:.1f}%**" if trow["coverage_pct"] is not None else "-"
        mit_s = f"**{trow['melee_mit_pct']:.1f}%**" if trow.get("melee_mit_pct") is not None else "-"
        lines.append(
            f"- Damage Taken: **{common.fmt_num(trow['dmg_taken'])}** · Healing Received: **{common.fmt_num(trow['heal_received'] or 0)}** ({cov_s} coverage)"
        )
        lines.append(
            f"- Melee Mitigation (death windows): {mit_s} · Crits taken: **{trow.get('melee_crits', 0)}** · Crushing blows: **{trow.get('melee_crushes', 0)}**"
        )
        if trow["top_healers"]:
            lines.append("- Top healers on target: " + ", ".join(f"{h['name']} ({common.fmt_num(h['total'])})" for h in trow["top_healers"]))
        if trow["flags"]:
            lines.append(f"- Flags: **{'; '.join(trow['flags'])}**")
        lines.append("")

    # Cooldowns used
    p_cds = out["utility"]["player_cooldowns"].get(pname)
    if p_cds:
        lines.append("## Major Cooldowns & Utility Cast")
        lines.append("- " + ", ".join(p_cds))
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

    # Avoidable damage & Death Autopsies
    lines.append("## Avoidable Damage & Death Autopsies")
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
    p_autopsies = out["deaths"]["by_player_early"].get(pname) or []
    if p_autopsies:
        lines.append("\n**Early Death Autopsies:**")
        for r in p_autopsies[:6]:
            dmg_s = " + ".join(f"{a['name']} {common.fmt_num(a['total'])}" for a in r["damage_abilities"][:3])
            lines.append(
                f"- Pull #{r['fight']} @{common.fmt_dur(r['offset_s'])} ({r['window_s']:.1f}s window): "
                f"took {dmg_s} · healed **{common.fmt_num(r['healing_total'])}** · {', '.join(r['tags'][:3])}"
            )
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
        choices=["all", "summary", "wipes", "performance", "gear", "consumes", "mechanics", "deaths", "healing", "utility"],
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

    section_map = {
        "wipes": wipes,
        "performance": performance,
        "gear": gear,
        "consumes": consumes,
        "mechanics": mechanics,
        "deaths": deaths,
        "healing": healing,
        "utility": utility,
    }

    if args.discord:
        print(render_discord_summary(out))
    elif args.section == "all":
        print(full_md)
    elif args.section == "summary":
        print("\n".join(f"- {x}" for x in _executive_priorities(out)))
    else:
        print(section_map[args.section].render_markdown(out[args.section]))


if __name__ == "__main__":
    main()
