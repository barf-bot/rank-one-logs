#!/usr/bin/env python3
"""Compare two archived raid reports week-over-week (progress, DPS/HPS, consumes, avoidable dmg).

Usage:
  python3 scripts/compare.py <old_code> <new_code>
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

import analyze  # noqa: E402
from analyzers.common import fmt_dur, fmt_num  # noqa: E402


def _delta(new: float | int, old: float | int, unit: str = "", invert: bool = False) -> str:
    diff = new - old
    sign = "+" if diff > 0 else ""
    if isinstance(new, float) or isinstance(old, float):
        return f"{sign}{diff:.1f}{unit}"
    return f"{sign}{diff:,}{unit}"


def compare_reports(old_code: str, new_code: str) -> str:
    a = analyze.run_all(old_code)
    b = analyze.run_all(new_code)

    ma, mb = a["bundle"]["manifest"], b["bundle"]["manifest"]
    ba, bb = ma.get("best_pull") or {}, mb.get("best_pull") or {}

    lines = [
        f"# Raid Comparison: `{ma['code']}` ({(ma.get('start') or '')[:10]}) -> `{mb['code']}` ({(mb.get('start') or '')[:10]})\n",
        "| Metric | Previous | Current | Delta |",
        "|---|---:|---:|---:|",
        f"| Pulls / Kills | {ma.get('boss_pulls', 0)} / {ma.get('kills', 0)} | {mb.get('boss_pulls', 0)} / {mb.get('kills', 0)} | {_delta(mb.get('kills', 0), ma.get('kills', 0))} kills |",
    ]
    if ba.get("boss_hp_left_pct") is not None and bb.get("boss_hp_left_pct") is not None:
        lines.append(
            f"| Best Pull HP Left | {ba['boss_hp_left_pct']:.2f}% | {bb['boss_hp_left_pct']:.2f}% | "
            f"{_delta(bb['boss_hp_left_pct'], ba['boss_hp_left_pct'], '%')} |"
        )
    lines.append(
        f"| Raid HPS (Overall) | {a['healing']['raid_hps']:.0f} | {b['healing']['raid_hps']:.0f} | "
        f"{_delta(b['healing']['raid_hps'], a['healing']['raid_hps'])} |"
    )
    lines.append(
        f"| Raid Overheal% | {a['healing']['raid_overheal_pct']:.1f}% | {b['healing']['raid_overheal_pct']:.1f}% | "
        f"{_delta(b['healing']['raid_overheal_pct'], a['healing']['raid_overheal_pct'], '%')} |"
    )

    avg_cons_a = sum(r["score"] for r in a["consumes"]["players"]) / max(1, len(a["consumes"]["players"]))
    avg_cons_b = sum(r["score"] for r in b["consumes"]["players"]) / max(1, len(b["consumes"]["players"]))
    lines.append(
        f"| Avg Consume Score | {avg_cons_a:.1f} | {avg_cons_b:.1f} | {_delta(avg_cons_b, avg_cons_a)} |"
    )

    avoid_a = sum(s["total_raid_dmg"] for s in a["mechanics"]["avoidable"]) / max(1, ma.get("boss_pulls", 1))
    avoid_b = sum(s["total_raid_dmg"] for s in b["mechanics"]["avoidable"]) / max(1, mb.get("boss_pulls", 1))
    lines.append(
        f"| Avoidable Dmg / Pull | {fmt_num(avoid_a)} | {fmt_num(avoid_b)} | {_delta(round(avoid_b), round(avoid_a))} |"
    )

    starved_a = a["deaths"]["category_counts"].get("starved", 0)
    starved_b = b["deaths"]["category_counts"].get("starved", 0)
    lines.append(
        f"| Starved Early Deaths | {starved_a} | {starved_b} | {_delta(starved_b, starved_a)} |"
    )

    # Per-player DPS / Consume deltas for returning raiders
    dps_a = {r["name"]: r["best_dps"] for r in a["performance"]["dps"]}
    dps_b = {r["name"]: r["best_dps"] for r in b["performance"]["dps"]}
    cons_a = {r["name"]: r["score"] for r in a["consumes"]["players"]}
    cons_b = {r["name"]: r["score"] for r in b["consumes"]["players"]}
    shared = sorted(set(dps_a) & set(dps_b), key=lambda nm: -(dps_b[nm] - dps_a[nm]))
    if shared:
        lines.append("\n## Returning DPS Movers (Best Pull DPS & Consumes)\n")
        lines.append("| Player | Prev DPS | New DPS | Delta | Consume Score |")
        lines.append("|---|---:|---:|---:|---:|")
        for nm in shared:
            lines.append(
                f"| {nm} | {dps_a[nm]:.0f} | {dps_b[nm]:.0f} | {_delta(dps_b[nm], dps_a[nm])} | "
                f"{cons_a.get(nm, 0)} -> {cons_b.get(nm, 0)} |"
            )

    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description="Compare two archived Warcraft Logs reports.")
    ap.add_argument("old_code", help="Previous report code or URL")
    ap.add_argument("new_code", help="Newer report code or URL")
    args = ap.parse_args()
    print(compare_reports(args.old_code, args.new_code))


if __name__ == "__main__":
    main()
