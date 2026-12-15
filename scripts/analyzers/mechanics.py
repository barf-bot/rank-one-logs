"""Avoidable damage and encounter-specific mechanics analyzer."""
from __future__ import annotations

import bisect
import collections
import statistics
from typing import Any

from .common import fmt_num


def analyze(bundle: dict[str, Any]) -> dict[str, Any]:
    cfg = bundle.get("encounter_cfg")
    players_by_id = bundle["players_by_id"]
    dt_all = bundle["tables"]["damagetaken"]
    dt_best = {e["id"]: e for e in bundle["best_pull"]["damagetaken"] if "id" in e}
    total_pulls = max(1, len(bundle["boss_fights"]))

    avoidable_sections = []

    if cfg:
        for ab in cfg.get("avoidable_abilities", []):
            ids = set(ab.get("ids", []))
            name = ab["name"]
            applies = ab.get("applies_to", "all")
            rows = []
            for e in dt_all:
                pid = e.get("id")
                p = players_by_id.get(pid)
                if not p:
                    continue
                if applies == "non_tanks" and p["is_tank"]:
                    continue
                total = 0
                for a in e.get("abilities") or []:
                    if a.get("guid") in ids or a.get("name") == name:
                        total += a.get("total", 0)
                best_total = 0
                be = dt_best.get(pid)
                if be:
                    for a in be.get("abilities") or []:
                        if a.get("guid") in ids or a.get("name") == name:
                            best_total += a.get("total", 0)
                if total > 0:
                    rows.append(
                        {
                            "id": pid,
                            "name": p["name"],
                            "role": p["role"],
                            "spec": p["spec"],
                            "total": total,
                            "per_pull": round(total / total_pulls),
                            "best_pull": best_total,
                        }
                    )
            rows.sort(key=lambda r: r["total"], reverse=True)
            avoidable_sections.append(
                {
                    "ability": name,
                    "applies_to": applies,
                    "explanation": ab.get("explanation", ""),
                    "total_raid_dmg": sum(r["total"] for r in rows),
                    "offenders": rows,
                }
            )
    else:
        # Generic fallback for bosses without an encounter config:
        # surface top non-Melee abilities hitting non-tanks.
        by_ab: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
        for e in dt_all:
            pid = e.get("id")
            p = players_by_id.get(pid)
            if not p or p["is_tank"]:
                continue
            for a in e.get("abilities") or []:
                aname = a.get("name") or "?"
                if aname == "Melee" or (a.get("total") or 0) <= 0:
                    continue
                by_ab[aname].append(
                    {
                        "id": pid,
                        "name": p["name"],
                        "role": p["role"],
                        "spec": p["spec"],
                        "total": a["total"],
                        "per_pull": round(a["total"] / total_pulls),
                        "best_pull": 0,
                    }
                )
        for aname, rows in sorted(by_ab.items(), key=lambda x: -sum(r["total"] for r in x[1]))[:4]:
            rows.sort(key=lambda r: r["total"], reverse=True)
            avoidable_sections.append(
                {
                    "ability": aname,
                    "applies_to": "non_tanks (generic)",
                    "explanation": "No encounter config for this boss yet; showing top non-melee damage taken by non-tanks.",
                    "total_raid_dmg": sum(r["total"] for r in rows),
                    "offenders": rows,
                }
            )

    debuffs = bundle["events"]["debuffs"]
    dispels = bundle["events"]["dispels"]
    deaths = bundle["events"]["deaths"]

    # Encounter-specific: Tank swap debuff stack check
    tank_swap_out = None
    if cfg and cfg.get("tank_swap_debuff"):
        ts = cfg["tank_swap_debuff"]
        ts_id = ts["id"]
        max_safe = int(ts.get("max_safe_stacks", 2))
        max_by_pull_player: dict[tuple[int, int], int] = collections.defaultdict(int)
        for ev in debuffs:
            if ev.get("abilityGameID") != ts_id:
                continue
            et = ev.get("type")
            if et == "applydebuff":
                k = (ev.get("fight"), ev.get("targetID"))
                max_by_pull_player[k] = max(max_by_pull_player[k], 1)
            elif et == "applydebuffstack":
                k = (ev.get("fight"), ev.get("targetID"))
                max_by_pull_player[k] = max(max_by_pull_player[k], int(ev.get("stack") or 2))
        over_stacks = []
        non_tank_hits = collections.Counter()
        for (fid, tid), stk in sorted(max_by_pull_player.items()):
            p = players_by_id.get(tid)
            if not p:
                continue
            if p["is_tank"] and stk > max_safe:
                over_stacks.append({"fight": fid, "player": p["name"], "max_stacks": stk})
            elif not p["is_tank"]:
                non_tank_hits[p["name"]] += 1
        tank_swap_out = {
            "ability": ts["name"],
            "max_safe_stacks": max_safe,
            "explanation": ts.get("explanation", ""),
            "over_stack_instances": over_stacks,
            "non_tank_pulls_hit": non_tank_hits.most_common(),
        }

    # Encounter-specific: Dispel discipline check (e.g. Mycosis)
    dispel_out = None
    if cfg and cfg.get("dispel_mechanic"):
        dm = cfg["dispel_mechanic"]
        did = dm["id"]
        too_fast = float(dm.get("too_fast_s", 2.0))
        too_slow = float(dm.get("too_slow_s", 8.0))
        apps_ev = [
            ev for ev in debuffs
            if ev.get("abilityGameID") == did and ev.get("type") in ("applydebuff", "applydebuffstack")
        ]
        dis_ev = [ev for ev in dispels if ev.get("extraAbilityGameID") == did]
        deaths_ev = [ev for ev in deaths if ev.get("killingAbilityGameID") == did]

        app_times: dict[tuple[Any, Any], list[int]] = collections.defaultdict(list)
        for ev in apps_ev:
            app_times[(ev.get("fight"), ev.get("targetID"))].append(ev["timestamp"])
        for ts_list in app_times.values():
            ts_list.sort()

        delays: list[float] = []
        fast_dispellers: collections.Counter = collections.Counter()
        all_dispellers: collections.Counter = collections.Counter()
        self_dispels = 0
        for ev in dis_ev:
            sid = ev.get("sourceID")
            tid = ev.get("targetID")
            sname = players_by_id.get(sid, {}).get("name", str(sid))
            all_dispellers[sname] += 1
            if sid == tid:
                self_dispels += 1
            stamps = app_times.get((ev.get("fight"), tid)) or []
            idx = bisect.bisect_right(stamps, ev["timestamp"]) - 1
            if idx >= 0:
                delay_s = (ev["timestamp"] - stamps[idx]) / 1000.0
                delays.append(delay_s)
                if delay_s < too_fast:
                    fast_dispellers[sname] += 1

        dispel_out = {
            "ability": dm["name"],
            "explanation": dm.get("explanation", ""),
            "applications": len(apps_ev),
            "dispels": len(dis_ev),
            "self_dispels": self_dispels,
            "deaths": len(deaths_ev),
            "too_fast_s": too_fast,
            "too_slow_s": too_slow,
            "median_delay_s": round(statistics.median(delays), 1) if delays else None,
            "too_fast_count": sum(1 for x in delays if x < too_fast),
            "good_window_count": sum(1 for x in delays if too_fast <= x <= too_slow),
            "too_slow_count": sum(1 for x in delays if x > too_slow),
            "dispellers": all_dispellers.most_common(),
            "fast_dispellers": fast_dispellers.most_common(),
        }

    # Encounter-specific: Stacking floor-penalty debuff (e.g. Spore-Scarred)
    penalty_out = None
    if cfg and cfg.get("stacking_penalty_debuff"):
        sp = cfg["stacking_penalty_debuff"]
        sp_id = sp["id"]
        counts = collections.Counter()
        max_stacks = collections.Counter()
        for ev in debuffs:
            if ev.get("abilityGameID") != sp_id:
                continue
            tid = ev.get("targetID")
            if tid not in players_by_id:
                continue
            pname = players_by_id[tid]["name"]
            if ev.get("type") in ("applydebuff", "applydebuffstack"):
                counts[pname] += 1
                stk = int(ev.get("stack") or 1)
                if stk > max_stacks[pname]:
                    max_stacks[pname] = stk
        penalty_out = {
            "ability": sp["name"],
            "explanation": sp.get("explanation", ""),
            "total_applications": sum(counts.values()),
            "by_player": [
                {"name": nm, "applications": cnt, "max_stacks": max_stacks[nm]}
                for nm, cnt in counts.most_common()
            ],
        }

    return {
        "encounter_name": cfg["name"] if cfg else None,
        "has_config": bool(cfg),
        "analysis_notes": (cfg or {}).get("analysis_notes", []),
        "avoidable": avoidable_sections,
        "tank_swap": tank_swap_out,
        "dispel": dispel_out,
        "penalty_debuff": penalty_out,
    }


def render_markdown(res: dict[str, Any]) -> str:
    lines = ["## 5. Avoidable Damage & Boss Mechanics\n"]
    if res.get("analysis_notes"):
        lines.append("**Encounter-specific interpretation notes:**")
        for note in res["analysis_notes"]:
            lines.append(f"- {note}")
        lines.append("")
    for sec in res["avoidable"]:
        lines.append(
            f"### {sec['ability']} (applies to: {sec['applies_to']} · raid total: {fmt_num(sec['total_raid_dmg'])})\n"
        )
        if sec["explanation"]:
            lines.append(f"> {sec['explanation']}\n")
        if not sec["offenders"]:
            lines.append("No hits recorded.\n")
            continue
        lines.append("| Player | Spec | Total Damage | Avg / Pull | Best Pull |")
        lines.append("|---|---|---:|---:|---:|")
        for r in sec["offenders"][:12]:
            lines.append(
                f"| {r['name']} | {r['spec']} | {fmt_num(r['total'])} | {fmt_num(r['per_pull'])} | {fmt_num(r['best_pull'])} |"
            )
        lines.append("")

    if res["tank_swap"]:
        ts = res["tank_swap"]
        lines.append(f"### Tank Swap Discipline: {ts['ability']} (safe <= {ts['max_safe_stacks']} stacks)\n")
        if ts["over_stack_instances"]:
            lines.append(
                f"- **Tank over-stacks (>{ts['max_safe_stacks']}):** {len(ts['over_stack_instances'])} instances: "
                + ", ".join(f"Pull #{x['fight']} {x['player']} ({x['max_stacks']} stacks)" for x in ts["over_stack_instances"][:10])
            )
        else:
            lines.append(f"- **Tank over-stacks (>{ts['max_safe_stacks']}):** 0 (clean tank swaps).")
        if ts["non_tank_pulls_hit"]:
            lines.append(
                "- **Non-tanks hit by frontal (pulls):** "
                + ", ".join(f"{nm} ({cnt})" for nm, cnt in ts["non_tank_pulls_hit"][:10])
            )
        lines.append("")

    if res["dispel"]:
        dm = res["dispel"]
        lines.append(f"### Dispel Discipline: {dm['ability']}\n")
        lines.append(f"> {dm['explanation']}\n")
        lines.append(
            f"- Applications: **{dm['applications']}** · Dispels: **{dm['dispels']}** "
            f"(self-dispels: {dm['self_dispels']}) · Deaths: **{dm['deaths']}**"
        )
        if dm["median_delay_s"] is not None:
            lines.append(
                f"- Timing: median **{dm['median_delay_s']}s** · "
                f"too fast (<{dm['too_fast_s']}s, risks raid puddle): **{dm['too_fast_count']}** · "
                f"ideal ({dm['too_fast_s']}-{dm['too_slow_s']}s): **{dm['good_window_count']}** · "
                f"slow (>{dm['too_slow_s']}s): **{dm['too_slow_count']}**"
            )
        lines.append("- Top dispellers: " + ", ".join(f"{n} ({c})" for n, c in dm["dispellers"][:8]))
        if dm["fast_dispellers"]:
            lines.append(
                f"- Instant (<{dm['too_fast_s']}s) dispellers: "
                + ", ".join(f"{n} ({c})" for n, c in dm["fast_dispellers"][:6])
            )
        lines.append("")

    if res["penalty_debuff"]:
        pd = res["penalty_debuff"]
        lines.append(f"### Floor Awareness: {pd['ability']} ({pd['total_applications']} total applications)\n")
        lines.append(f"> {pd['explanation']}\n")
        lines.append(
            "Top offenders: "
            + ", ".join(
                f"{r['name']} ({r['applications']}x, max {r['max_stacks']} stacks)"
                for r in pd["by_player"][:10]
            )
        )
    return "\n".join(lines)
