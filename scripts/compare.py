#!/usr/bin/env python3
"""Encounter-matched week-over-week raid comparison.

Usage:
  python3 scripts/compare.py <old_code> <new_code>
  python3 scripts/compare.py <old_code> <new_code> --encounter 3490
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

import analyze  # noqa: E402
from analyzers import common  # noqa: E402


def _delta(new: float | int, old: float | int, unit: str = "") -> str:
    diff = new - old
    sign = "+" if diff > 0 else ""
    if isinstance(new, float) or isinstance(old, float):
        return f"{sign}{diff:.1f}{unit}"
    return f"{sign}{diff:,}{unit}"


def _compare_pair(a: dict[str, Any], b: dict[str, Any], title: str) -> str:
    ma, mb = a["bundle"]["manifest"], b["bundle"]["manifest"]
    ba, bb = ma.get("best_pull") or {}, mb.get("best_pull") or {}
    lines = [
        f"## {title}\n",
        "| Metric | Previous | Current | Delta |",
        "|---|---:|---:|---:|",
        f"| Pulls (K/W) | {ma.get('boss_pulls', 0)} ({ma.get('kills', 0)}/{ma.get('wipes', 0)}) | {mb.get('boss_pulls', 0)} ({mb.get('kills', 0)}/{mb.get('wipes', 0)}) | {_delta(mb.get('kills', 0), ma.get('kills', 0))} kills |",
    ]
    if ba.get("boss_hp_left_pct") is not None and bb.get("boss_hp_left_pct") is not None:
        lines.append(
            f"| Best HP Left | {ba['boss_hp_left_pct']:.2f}% | {bb['boss_hp_left_pct']:.2f}% | {_delta(bb['boss_hp_left_pct'], ba['boss_hp_left_pct'], '%')} |"
        )
    if ba.get("duration_s") and bb.get("duration_s"):
        lines.append(
            f"| Best Duration | {common.fmt_dur(ba['duration_s'])} | {common.fmt_dur(bb['duration_s'])} | {_delta(bb['duration_s'], ba['duration_s'], 's')} |"
        )
    lines.append(
        f"| Early Deaths | {a['deaths']['early_deaths_count']} | {b['deaths']['early_deaths_count']} | {_delta(b['deaths']['early_deaths_count'], a['deaths']['early_deaths_count'])} |"
    )
    lines.append(
        f"| Starved Deaths | {a['deaths']['category_counts'].get('starved', 0)} | {b['deaths']['category_counts'].get('starved', 0)} | "
        f"{_delta(b['deaths']['category_counts'].get('starved', 0), a['deaths']['category_counts'].get('starved', 0))} |"
    )
    lines.append(
        f"| Raid HPS | {a['healing']['raid_hps']:.0f} | {b['healing']['raid_hps']:.0f} | {_delta(b['healing']['raid_hps'], a['healing']['raid_hps'])} |"
    )
    lines.append(
        f"| Raid Overheal% | {a['healing']['raid_overheal_pct']:.1f}% | {b['healing']['raid_overheal_pct']:.1f}% | {_delta(b['healing']['raid_overheal_pct'], a['healing']['raid_overheal_pct'], '%')} |"
    )
    av_a = sum(s["total_raid_dmg"] for s in a["mechanics"]["avoidable"]) / max(1, ma.get("boss_pulls", 1))
    av_b = sum(s["total_raid_dmg"] for s in b["mechanics"]["avoidable"]) / max(1, mb.get("boss_pulls", 1))
    lines.append(
        f"| Flagged Dmg / Pull | {common.fmt_num(av_a)} | {common.fmt_num(av_b)} | {_delta(round(av_b), round(av_a))} |"
    )

    dps_a = {r["name"]: r["best_dps"] for r in a["performance"]["dps"]}
    dps_b = {r["name"]: r["best_dps"] for r in b["performance"]["dps"]}
    shared = sorted(set(dps_a) & set(dps_b), key=lambda nm: -(dps_b[nm] - dps_a[nm]))
    if shared:
        lines.append("\n| Returning DPS | Prev | New | Delta |")
        lines.append("|---|---:|---:|---:|")
        for nm in shared:
            lines.append(f"| {nm} | {dps_a[nm]:.0f} | {dps_b[nm]:.0f} | {_delta(dps_b[nm], dps_a[nm])} |")
    return "\n".join(lines)


def compare_reports(old_code: str, new_code: str, encounter: str | int | None = None) -> str:
    if encounter is not None:
        a = analyze.run_all(old_code, encounter=encounter)
        b = analyze.run_all(new_code, encounter=encounter)
        en = b["bundle"].get("encounter_name") or str(encounter)
        return f"# Comparison ({en}): `{old_code}` -> `{new_code}`\n\n" + _compare_pair(a, b, en)

    ra = common.load_report_bundle(old_code)
    rb = common.load_report_bundle(new_code)
    ma, mb = ra["manifest"], rb["manifest"]
    encs_a = {int(e["id"]): e for e in (ma.get("encounters") or []) if e.get("id")}
    encs_b = {int(e["id"]): e for e in (mb.get("encounters") or []) if e.get("id")}
    shared_ids = [eid for eid in encs_b if eid in encs_a]

    if not shared_ids:
        a = analyze.run_all(old_code)
        b = analyze.run_all(new_code)
        return f"# Raid Comparison: `{old_code}` -> `{new_code}`\n\n" + _compare_pair(a, b, "Overall (no shared encounters)")

    lines = [
        f"# Raid Comparison: `{ma['code']}` ({(ma.get('start') or '')[:10]}) -> `{mb['code']}` ({(mb.get('start') or '')[:10]})\n",
        "| Encounter | Prev Best | New Best | Prev Dur | New Dur | Dur Delta | Early D |",
        "|---|---|---|---:|---:|---:|---|",
    ]
    prog_pairs = []
    for eid in shared_ids:
        ea = analyze.run_all(old_code, encounter=eid)
        eb = analyze.run_all(new_code, encounter=eid)
        en = eb["bundle"].get("encounter_name") or str(eid)
        ba, bb = ea["bundle"]["manifest"].get("best_pull") or {}, eb["bundle"]["manifest"].get("best_pull") or {}
        pa = "KILL" if ba.get("kill") else f"{ba.get('boss_hp_left_pct')}%"
        pb = "KILL" if bb.get("kill") else f"{bb.get('boss_hp_left_pct')}%"
        da_s = common.fmt_dur(ba.get("duration_s"))
        db_s = common.fmt_dur(bb.get("duration_s"))
        dd = _delta(bb["duration_s"], ba["duration_s"], "s") if (ba.get("duration_s") and bb.get("duration_s")) else "-"
        lines.append(
            f"| {en} | {pa} | {pb} | {da_s} | {db_s} | {dd} | "
            f"{ea['deaths']['early_deaths_count']} -> {eb['deaths']['early_deaths_count']} |"
        )
        if ea["bundle"]["manifest"].get("wipes", 0) > 0 or eb["bundle"]["manifest"].get("wipes", 0) > 0:
            prog_pairs.append((en, ea, eb))

    for en, ea, eb in prog_pairs[:3]:
        lines.append("")
        lines.append(_compare_pair(ea, eb, en))

    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare two archived Warcraft Logs reports (encounter-matched).")
    ap.add_argument("old_code", help="Previous report code or URL")
    ap.add_argument("new_code", help="Newer report code or URL")
    ap.add_argument("--encounter", help="Compare only one encounter ID or name")
    args = ap.parse_args()
    print(compare_reports(args.old_code, args.new_code, encounter=args.encounter))


if __name__ == "__main__":
    main()
