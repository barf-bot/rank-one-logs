#!/usr/bin/env python3
"""Fetch live WoW: Forever encounter benchmarks (DPS/HPS & observed top gear) from WCL.

Usage:
  python3 scripts/fetch_benchmarks.py --report KLkwACdrxhWfGYZ1 [--with-gear]
  python3 scripts/fetch_benchmarks.py --encounter 3344 --specs Rogue-Subtlety,Warrior-Fury [--with-gear]

Writes:
  - reference/benchmarks/<encounter_id>.json
      Per-spec top1, p10, p50 (median of top 100), p100 DPS/HPS + typical kill duration.
  - reference/prebis/_observed_cache/<Class>-<Spec>.json  (when --with-gear is set)
      Observed most-equipped items & permanent enchants per slot from top Forever kills,
      giving immediate WoW: Forever gear comparison even before manual Pre-BiS lists exist.
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import statistics
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
import wcl  # noqa: E402

HEALER_SPECS = {
    "Priest-Holy", "Priest-Discipline",
    "Druid-Restoration", "Paladin-Holy", "Shaman-Restoration",
}

RANKINGS_Q = """query($eid: Int!, $cls: String!, $spec: String!, $metric: CharacterRankingMetricType!) {
  worldData {
    encounter(id: $eid) {
      id name
      characterRankings(className: $cls, specName: $spec, metric: $metric, page: 1)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""


def _specs_from_report(code: str) -> tuple[list[int], list[str]]:
    base = os.path.join(ROOT, "data", code)
    with open(os.path.join(base, "manifest.json"), encoding="utf-8") as fh:
        manifest = json.load(fh)
    with open(os.path.join(base, "players.json"), encoding="utf-8") as fh:
        players = json.load(fh)
    encounters = [e["id"] for e in manifest.get("encounters", []) if e.get("id")]
    specs: set[str] = set()
    for p in players:
        for sp in p.get("specs") or []:
            if "-" in sp:
                specs.add(sp)
    best_pd_path = os.path.join(base, "tables", "best_pull", "player_details.json")
    if os.path.isfile(best_pd_path):
        with open(best_pd_path, encoding="utf-8") as fh:
            bpd = ((json.load(fh).get("data") or {}).get("playerDetails")) or {}
        for grp in bpd.values():
            for pl in grp or []:
                ic = pl.get("icon") or ""
                if "-" in ic:
                    specs.add(ic)
    return encounters, sorted(specs)


def _harvest_gear(
    cli: wcl.WclClient,
    spec_key: str,
    rankings: list[dict[str, Any]],
    sample_limit: int = 5,
) -> dict[str, Any]:
    """Inspect top-ranked players' equipped gear & enchants from their public kill reports."""
    cls_name, spec_name = spec_key.split("-", 1)
    slot_items: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    slot_enchants: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    item_meta: dict[int, dict[str, Any]] = {}
    ilvls: list[int] = []
    sampled = 0
    seen_players: set[str] = set()

    for r in rankings:
        if sampled >= sample_limit:
            break
        pname = r.get("name")
        rep = r.get("report") or {}
        rcode, fid = rep.get("code"), rep.get("fightID")
        if not (pname and rcode and fid) or pname in seen_players:
            continue
        seen_players.add(pname)
        try:
            pd = wcl.fetch_player_details(cli, rcode, [int(fid)])
        except wcl.WclError:
            continue
        groups = ((pd.get("data") or {}).get("playerDetails")) or {}
        match = None
        for grp in groups.values():
            for pl in grp or []:
                if pl.get("name") == pname:
                    match = pl
                    break
            if match:
                break
        if not match:
            continue
        ci = match.get("combatantInfo")
        if not isinstance(ci, dict) or not ci.get("gear"):
            continue
        sampled += 1
        if match.get("maxItemLevel"):
            ilvls.append(int(match["maxItemLevel"]))
        for g in ci["gear"]:
            iid = g.get("id") or 0
            slot = g.get("slot")
            if iid <= 0 or slot is None:
                continue
            skey = str(slot)
            slot_items[skey][iid] += 1
            item_meta[iid] = {
                "id": iid,
                "name": g.get("name") or f"Item #{iid}",
                "itemLevel": g.get("itemLevel"),
                "quality": g.get("quality"),
            }
            ench_name = g.get("permanentEnchantName")
            if ench_name:
                slot_enchants[skey][ench_name] += 1

    slots_out: dict[str, Any] = {}
    for skey, counts in sorted(slot_items.items(), key=lambda x: int(x[0])):
        top_items = [
            {**item_meta[iid], "count": cnt, "pct": round(cnt / max(1, sampled) * 100)}
            for iid, cnt in counts.most_common(5)
        ]
        top_enchs = [
            {"name": ename, "count": cnt, "pct": round(cnt / max(1, sampled) * 100)}
            for ename, cnt in slot_enchants[skey].most_common(3)
        ]
        slots_out[skey] = {"items": top_items, "enchants": top_enchs}

    return {
        "spec": spec_key,
        "class": cls_name,
        "spec_name": spec_name,
        "source": "wcl_top_kills_observed",
        "sampled_players": sampled,
        "median_ilvl": round(statistics.median(ilvls), 1) if ilvls else None,
        "updated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "slots": slots_out,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Fetch WoW: Forever encounter DPS/HPS & gear benchmarks.")
    ap.add_argument("--report", help="Report code in data/<code>/ to read encounter & specs from")
    ap.add_argument("--encounter", type=int, help="Encounter ID (e.g. 3344 for Ancient of Decay)")
    ap.add_argument("--specs", help="Comma-separated Class-Spec list (e.g. Rogue-Subtlety,Warrior-Fury)")
    ap.add_argument("--site", default="forever")
    ap.add_argument("--with-gear", action="store_true", help="Also harvest observed top-player gear per spec")
    ap.add_argument("--gear-samples", type=int, default=4, help="Top kill reports to inspect per spec (default 4)")
    args = ap.parse_args()

    encounters: list[int] = []
    specs: list[str] = []
    if args.report:
        encounters, specs = _specs_from_report(wcl.report_code(args.report))
    if args.encounter:
        encounters = [args.encounter]
    if args.specs:
        specs = [s.strip() for s in args.specs.split(",") if s.strip()]
    if not encounters or not specs:
        raise SystemExit("Provide --report <code> or both --encounter <id> and --specs <Class-Spec,...>")

    cli = wcl.client(args.site)
    for eid in encounters:
        out_path = os.path.join(ROOT, "reference", "benchmarks", f"{eid}.json")
        existing = {}
        if os.path.isfile(out_path):
            with open(out_path, encoding="utf-8") as fh:
                existing = json.load(fh)
        bench: dict[str, Any] = {
            "encounter_id": eid,
            "encounter_name": existing.get("encounter_name"),
            "site": args.site,
            "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "specs": dict(existing.get("specs") or {}),
        }
        all_durations: list[float] = []
        for sp in specs:
            if "-" not in sp:
                continue
            cls_name, spec_name = sp.split("-", 1)
            metric = "hps" if sp in HEALER_SPECS else "dps"
            try:
                data = cli.query(
                    RANKINGS_Q,
                    {"eid": eid, "cls": cls_name, "spec": spec_name, "metric": metric},
                )
            except wcl.WclError as e:
                print(f"  warn {sp}: {e}")
                continue
            enc = (data.get("worldData") or {}).get("encounter") or {}
            bench["encounter_name"] = enc.get("name") or bench["encounter_name"]
            rk = ((enc.get("characterRankings") or {}).get("rankings")) or []
            amounts = [float(r["amount"]) for r in rk if isinstance(r.get("amount"), (int, float))]
            durs = [float(r["duration"]) / 1000.0 for r in rk if isinstance(r.get("duration"), (int, float))]
            all_durations.extend(durs)
            if not amounts:
                print(f"  {sp:24s} ({metric}): no rankings")
                continue
            amounts.sort(reverse=True)
            entry = {
                "metric": metric,
                "count": len(amounts),
                "top1": round(amounts[0], 1),
                "top10": round(amounts[min(9, len(amounts) - 1)], 1),
                "top50": round(amounts[min(49, len(amounts) - 1)], 1),
                "top100": round(amounts[-1], 1),
                "median_kill_duration_s": round(statistics.median(durs), 1) if durs else None,
            }
            bench["specs"][sp] = entry
            print(
                f"  {sp:24s} ({metric}): top1={entry['top1']:6.1f}  "
                f"top10={entry['top10']:6.1f}  top50={entry['top50']:6.1f}  "
                f"top100={entry['top100']:6.1f}  (n={len(amounts)})"
            )
            if args.with_gear:
                gdata = _harvest_gear(cli, sp, rk, sample_limit=args.gear_samples)
                gpath = os.path.join(ROOT, "reference", "prebis", "_observed_cache", f"{sp}.json")
                wcl.dump_json(gpath, gdata)
                print(f"    -> gear cache: {gdata['sampled_players']} top kills, median ilvl {gdata['median_ilvl']}")

        if all_durations:
            bench["median_kill_duration_s"] = round(statistics.median(all_durations), 1)
        out_path = os.path.join(ROOT, "reference", "benchmarks", f"{eid}.json")
        wcl.dump_json(out_path, bench)
        print(f"Wrote {out_path}")
        if cli.last_rate_limit:
            rl = cli.last_rate_limit
            print(f"WCL API points spent this hour: {rl.get('pointsSpentThisHour')} / {rl.get('limitPerHour')}")


if __name__ == "__main__":
    main()
