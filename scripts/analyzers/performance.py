"""Performance, WCL parse/iLvl rankings, Boss/Add DPS split, and merged raid-debuff uptime."""
from __future__ import annotations

import collections
import statistics
from typing import Any

from .common import fmt_num


def _merge_bands_ms(bands: list[tuple[int, int]]) -> int:
    """Merge overlapping [start, end] intervals and return total covered ms."""
    if not bands:
        return 0
    s = sorted(bands)
    cur_s, cur_e = s[0]
    total = 0
    for st, en in s[1:]:
        if st <= cur_e:
            if en > cur_e:
                cur_e = en
        else:
            total += max(0, cur_e - cur_s)
            cur_s, cur_e = st, en
    total += max(0, cur_e - cur_s)
    return total


def _extract_rankings_map(rankings_raw: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Map player name -> best {rank_pct, bracket_pct, amount} from WCL report.rankings."""
    out: dict[str, dict[str, Any]] = {}
    for fight_r in (rankings_raw or {}).get("data") or []:
        roles = fight_r.get("roles") or {}
        for rgroup in roles.values():
            for ch in (rgroup or {}).get("characters") or []:
                nm = ch.get("name")
                if not nm:
                    continue
                rp = ch.get("rankPercent")
                bp = ch.get("bracketPercent")
                if rp is None and bp is None:
                    continue
                prev = out.get(nm)
                if prev is None or (rp or 0) > (prev.get("rank_pct") or 0):
                    out[nm] = {
                        "rank_pct": rp,
                        "bracket_pct": bp,
                        "amount": ch.get("amount"),
                        "ilvl": ch.get("bracketData"),
                    }
    return out


def analyze(bundle: dict[str, Any]) -> dict[str, Any]:
    players_by_id = bundle["players_by_id"]
    total_boss_ms = max(1, bundle["total_boss_ms"])
    best_meta = bundle["manifest"].get("best_pull") or {}
    best_fid = best_meta.get("fight")
    best_fight = bundle["boss_fights_by_id"].get(best_fid) if best_fid else None
    best_dur_ms = max(
        1,
        (best_fight.get("endTime", 0) - best_fight.get("startTime", 0)) if best_fight else 1,
    )

    dd_all = {e["id"]: e for e in bundle["tables"]["damagedone"] if "id" in e}
    hd_all = {e["id"]: e for e in bundle["tables"]["healing"] if "id" in e}
    dd_best = {e["id"]: e for e in bundle["best_pull"]["damagedone"] if "id" in e}
    hd_best = {e["id"]: e for e in bundle["best_pull"]["healing"] if "id" in e}
    pcasts = bundle["tables"].get("player_casts") or {}
    enc_casts_map = {e["id"]: int(e.get("total") or 0) for e in (bundle["tables"].get("casts") or []) if "id" in e}
    is_enc_scoped = bool(bundle.get("is_encounter_scoped"))
    total_boss_min = total_boss_ms / 60_000.0
    rankings_map = _extract_rankings_map(bundle.get("rankings") or {})

    # Estimate alive time across boss pulls
    alive_ms_by_pid: dict[int, int] = {p["id"]: 0 for p in bundle["players"]}
    first_death_by_fight_pid: dict[tuple[int, int], int] = {}
    for ev in bundle["events"].get("deaths") or []:
        fid = ev.get("fight")
        tid = ev.get("targetID")
        ts = int(ev.get("timestamp") or 0)
        if fid in bundle["boss_fights_by_id"] and tid in players_by_id:
            k = (fid, tid)
            if k not in first_death_by_fight_pid or ts < first_death_by_fight_pid[k]:
                first_death_by_fight_pid[k] = ts
    for f in bundle["boss_fights"]:
        fid = f["id"]
        fs = int(f.get("startTime") or 0)
        fe = int(f.get("endTime") or 0)
        fdur = max(0, fe - fs)
        for pid in alive_ms_by_pid:
            dts = first_death_by_fight_pid.get((fid, pid))
            if dts is not None and fs <= dts <= fe:
                alive_ms_by_pid[pid] += max(0, dts - fs)
            else:
                alive_ms_by_pid[pid] += fdur

    dispels_by_player: collections.Counter = collections.Counter()
    for ev in bundle["events"]["dispels"]:
        sid = ev.get("sourceID")
        if sid in players_by_id:
            dispels_by_player[sid] += 1

    bench_specs = (bundle.get("benchmark") or {}).get("specs") or {}

    dps_rows = []
    tank_rows = []
    healer_rows = []

    for p in bundle["players"]:
        pid = p["id"]
        spec = p["spec"]
        da = dd_all.get(pid) or {}
        db = dd_best.get(pid) or {}
        ha = hd_all.get(pid) or {}
        hb = hd_best.get(pid) or {}

        all_dmg = da.get("total", 0)
        all_dps_fight = all_dmg / total_boss_ms * 1000.0
        all_active_ms = da.get("activeTime") or 0
        all_dps_active = (all_dmg / all_active_ms * 1000.0) if all_active_ms > 0 else 0.0
        active_pct = min(100.0, all_active_ms / total_boss_ms * 100.0)
        alive_ms = max(1, alive_ms_by_pid.get(pid, total_boss_ms))
        alive_pct = min(100.0, alive_ms / total_boss_ms * 100.0)
        active_while_alive_pct = min(100.0, all_active_ms / alive_ms * 100.0)
        if is_enc_scoped:
            ctot = enc_casts_map.get(pid)
            cpm = round(ctot / total_boss_min, 1) if (ctot and total_boss_min > 0) else None
        else:
            pc = pcasts.get(str(pid)) or []
            cpm = round(sum(int(x.get("total") or 0) for x in pc) / total_boss_min, 1) if (pc and total_boss_min > 0) else None

        best_dmg = db.get("total", 0)
        best_dps = best_dmg / best_dur_ms * 1000.0 if best_fight else 0.0

        # Boss vs Add damage split (prefer best pull if targets exist)
        src_for_tgt = db if db.get("targets") else da
        denom_ms = best_dur_ms if (db.get("targets") and best_fight) else total_boss_ms
        boss_dmg = 0
        add_dmg = 0
        for t in src_for_tgt.get("targets") or []:
            if t.get("type") == "Boss":
                boss_dmg += int(t.get("total") or 0)
            else:
                add_dmg += int(t.get("total") or 0)
        boss_dps = boss_dmg / denom_ms * 1000.0 if (boss_dmg + add_dmg) > 0 else best_dps
        add_dps = add_dmg / denom_ms * 1000.0 if (boss_dmg + add_dmg) > 0 else 0.0
        tot_tgt = boss_dmg + add_dmg
        boss_pct = (boss_dmg / tot_tgt * 100.0) if tot_tgt > 0 else 100.0

        all_heal = ha.get("total", 0)
        all_oh = ha.get("overheal", 0)
        oh_pct = (all_oh / (all_heal + all_oh) * 100.0) if (all_heal + all_oh) > 0 else 0.0
        all_hps_fight = all_heal / total_boss_ms * 1000.0
        best_heal = hb.get("total", 0)
        best_hps = best_heal / best_dur_ms * 1000.0 if best_fight else 0.0
        h_active_pct = min(100.0, (ha.get("activeTime") or 0) / total_boss_ms * 100.0)

        rk = rankings_map.get(p["name"]) or {}
        rank_pct = rk.get("rank_pct")
        bracket_pct = rk.get("bracket_pct")

        binfo = bench_specs.get(spec)
        bench_top50 = binfo.get("top50") if binfo else None
        bench_top10 = binfo.get("top10") if binfo else None

        if p["is_healer"]:
            bench_pct = (best_hps / bench_top50 * 100.0) if (bench_top50 and best_hps > 0) else None
            healer_rows.append({
                "id": pid,
                "name": p["name"],
                "spec": spec,
                "ilvl": p.get("item_level"),
                "best_hps": round(best_hps, 1),
                "overall_hps": round(all_hps_fight, 1),
                "total_heal": all_heal,
                "overheal_pct": round(oh_pct, 1),
                "active_pct": round(h_active_pct, 1),
                "dispels": dispels_by_player[pid],
                "rank_pct": rank_pct,
                "bracket_pct": bracket_pct,
                "bench_top50": bench_top50,
                "bench_pct": round(bench_pct, 1) if bench_pct is not None else None,
                "flags": [],
            })
        elif p["is_tank"]:
            bench_pct = (best_dps / bench_top50 * 100.0) if (bench_top50 and best_dps > 0) else None
            tank_rows.append({
                "id": pid,
                "name": p["name"],
                "spec": spec,
                "ilvl": p.get("item_level"),
                "best_dps": round(best_dps, 1),
                "overall_dps": round(all_dps_fight, 1),
                "active_dps": round(all_dps_active, 1),
                "boss_dps": round(boss_dps, 1),
                "add_dps": round(add_dps, 1),
                "total_dmg": all_dmg,
                "active_pct": round(active_pct, 1),
                "rank_pct": rank_pct,
                "bracket_pct": bracket_pct,
                "bench_top50": bench_top50,
                "bench_pct": round(bench_pct, 1) if bench_pct is not None else None,
                "flags": [],
            })
        else:
            bench_pct = (best_dps / bench_top50 * 100.0) if (bench_top50 and best_dps > 0) else None
            healed_best = (best_hps > best_dps * 2 and best_hps > 60) or (
                dispels_by_player[pid] >= 80 and best_hps > best_dps * 2
            )
            dps_rows.append({
                "id": pid,
                "name": p["name"],
                "spec": spec,
                "subrole": p["subrole"],
                "ilvl": p.get("item_level"),
                "best_dps": round(best_dps, 1),
                "overall_dps": round(all_dps_fight, 1),
                "active_dps": round(all_dps_active, 1),
                "boss_dps": round(boss_dps, 1),
                "add_dps": round(add_dps, 1),
                "total_dmg": all_dmg,
                "boss_pct": round(boss_pct, 1),
                "active_pct": round(active_pct, 1),
                "alive_pct": round(alive_pct, 1),
                "active_while_alive_pct": round(active_while_alive_pct, 1),
                "cpm": cpm,
                "dispels": dispels_by_player[pid],
                "best_hps": round(best_hps, 1),
                "healed_best_pull": healed_best,
                "rank_pct": rank_pct,
                "bracket_pct": bracket_pct,
                "bench_top50": bench_top50,
                "bench_top10": bench_top10,
                "bench_pct": round(bench_pct, 1) if bench_pct is not None else None,
                "flags": [],
            })

    dps_rows.sort(key=lambda r: (r["best_dps"], r["overall_dps"]), reverse=True)
    tank_rows.sort(key=lambda r: r["overall_dps"], reverse=True)
    healer_rows.sort(key=lambda r: (r["best_hps"], r["overall_hps"]), reverse=True)

    dps_vals = [r["best_dps"] for r in dps_rows if r["best_dps"] > 0 and not r["healed_best_pull"]]
    median_best_dps = statistics.median(dps_vals) if dps_vals else 0.0
    for r in dps_rows:
        if r["healed_best_pull"]:
            r["flags"].append(f"flexed heal/dispel ({r['best_hps']:.0f} HPS, {r['dispels']} disp)")
            continue
        if r["rank_pct"] is not None and r["rank_pct"] < 25:
            r["flags"].append(f"parse {r['rank_pct']}")
        elif r["bench_pct"] is not None and r["bench_pct"] < 55.0:
            r["flags"].append(f"{r['bench_pct']:.0f}% of Top-50")
        elif median_best_dps > 0 and r["best_dps"] < median_best_dps * 0.72:
            r["flags"].append(f"<{median_best_dps*0.72:.0f} (72% med)")
        if r["active_pct"] < 75.0:
            if r["alive_pct"] < 78.0 and r["active_while_alive_pct"] >= 82.0:
                r["flags"].append(f"died early ({r['alive_pct']:.0f}% alive)")
            else:
                r["flags"].append(f"idle while alive ({r['active_while_alive_pct']:.0f}%)")
        if r["ilvl"] and r["ilvl"] < 55:
            r["flags"].append(f"i{r['ilvl']}")

    hps_vals = [r["best_hps"] for r in healer_rows if r["best_hps"] > 0]
    median_best_hps = statistics.median(hps_vals) if hps_vals else 0.0
    for r in healer_rows:
        if median_best_hps > 0 and r["best_hps"] < median_best_hps * 0.65:
            r["flags"].append(f"low HPS vs med ({median_best_hps:.0f})")
        if r["overheal_pct"] > 50.0:
            r["flags"].append(f"{r['overheal_pct']:.0f}% OH")

    # Equivalent Raid-Debuff Uptime using merged overlapping bands!
    classes_present = {p["class"] for p in bundle["players"] if p.get("class")}
    specs_present = {p["spec"] for p in bundle["players"] if p.get("spec")}
    enemy_auras = bundle["tables"]["enemy_debuffs"]
    fight_intervals = [(int(f.get("startTime") or 0), int(f.get("endTime") or 0)) for f in bundle["boss_fights"]]
    raid_debuffs_out = []
    for rd in (bundle.get("ref_raid_debuffs") or {}).get("debuffs", []):
        req = set(rd.get("required_classes", []))
        if req and not (req & classes_present):
            continue
        req_specs = set(rd.get("required_specs", []))
        if rd.get("optional_if_absent_spec") and req_specs and not (req_specs & specs_present):
            continue
        ids = set(rd.get("ids", []))
        match_low = {n.lower() for n in (rd.get("match_names") or [rd["name"]])}
        bands: list[tuple[int, int]] = []
        fallback_ms = 0
        uses = 0
        for a in enemy_auras:
            if a.get("guid") in ids or (a.get("name") or "").lower() in match_low:
                uses += int(a.get("totalUses") or 0)
                fallback_ms = max(fallback_ms, int(a.get("totalUptime") or 0))
                for b in a.get("bands") or []:
                    bs, be = b.get("startTime"), b.get("endTime")
                    if isinstance(bs, (int, float)) and isinstance(be, (int, float)) and be > bs:
                        # Clip to active boss fight intervals
                        for fs, fe in fight_intervals:
                            cs, ce = max(int(bs), fs), min(int(be), fe)
                            if ce > cs:
                                bands.append((cs, ce))
        uptime_ms = _merge_bands_ms(bands) if bands else fallback_ms
        pct = min(100.0, uptime_ms / total_boss_ms * 100.0)
        target = rd.get("target_uptime_pct", 80)
        raid_debuffs_out.append({
            "name": rd["name"],
            "uptime_pct": round(pct, 1),
            "target_pct": target,
            "uses": uses,
            "merged_bands": bool(bands),
            "low": pct < target and not rd.get("optional_if_other_curse"),
            "impact": rd.get("impact", ""),
        })

    underperformers = [r for r in dps_rows + healer_rows if r["flags"]]
    return {
        "best_fight_id": best_fid,
        "best_duration_s": best_meta.get("duration_s"),
        "median_kill_duration_s": (bundle.get("benchmark") or {}).get("median_kill_duration_s")
        or (bundle.get("encounter_baseline") or {}).get("median_kill_duration_s"),
        "median_best_dps": round(median_best_dps, 1),
        "median_best_hps": round(median_best_hps, 1),
        "has_rankings": bool(rankings_map),
        "dps": dps_rows,
        "tanks": tank_rows,
        "healers": healer_rows,
        "underperformers": underperformers,
        "raid_debuffs": raid_debuffs_out,
    }


def _fmt_parse(r: dict[str, Any]) -> str:
    if r.get("rank_pct") is not None:
        bp = f" ({r['bracket_pct']})" if r.get("bracket_pct") is not None else ""
        return f"{r['rank_pct']}{bp}"
    if r.get("bench_pct") is not None:
        return f"{r['bench_pct']:.0f}% T50"
    return "-"


def render_markdown(res: dict[str, Any]) -> str:
    bf = res["best_fight_id"]
    lines = [f"### Performance (Best Pull #{bf})\n"]
    if res["median_kill_duration_s"] and res["best_duration_s"]:
        lines.append(
            f"- Kill pace: **{res['best_duration_s']}s** vs clean median **{res['median_kill_duration_s']:.0f}s**.\n"
        )

    parse_hdr = "Parse (iLvl%)" if res.get("has_rankings") else "vs Top-50"
    lines.append(f"| Player | Spec | iLvl | {parse_hdr} | Boss DPS | Add DPS | Active (Alive) | CPM | Notes |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---|")
    for r in res["dps"]:
        cpm_s = f"{r['cpm']:.1f}" if r.get("cpm") is not None else "-"
        flags = "; ".join(r["flags"]) or "-"
        lines.append(
            f"| {r['name']} | {r['spec']} | {r['ilvl'] or '-'} | {_fmt_parse(r)} | "
            f"{r['boss_dps']:.0f} | {r['add_dps']:.0f} | {r['active_pct']:.0f}% ({r['alive_pct']:.0f}%) | {cpm_s} | {flags} |"
        )
    if res["tanks"]:
        lines.append("\n| Tank | Spec | iLvl | Parse | Best DPS | Avg DPS | Active% |")
        lines.append("|---|---|---:|---:|---:|---:|---:|")
        for r in res["tanks"]:
            lines.append(
                f"| {r['name']} | {r['spec']} | {r['ilvl'] or '-'} | {_fmt_parse(r)} | "
                f"{r['best_dps']:.0f} | {r['overall_dps']:.0f} | {r['active_pct']:.0f}% |"
            )
    if res["healers"]:
        lines.append(f"\n| Healer | Spec | iLvl | {parse_hdr} | Best HPS | Avg HPS | OH% | Dispels | Notes |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|---|")
        for r in res["healers"]:
            flags = "; ".join(r["flags"]) or "-"
            lines.append(
                f"| {r['name']} | {r['spec']} | {r['ilvl'] or '-'} | {_fmt_parse(r)} | "
                f"{r['best_hps']:.0f} | {r['overall_hps']:.0f} | {r['overheal_pct']:.0f}% | {r['dispels']} | {flags} |"
            )
    if res["raid_debuffs"]:
        lines.append("\n| Raid Debuff | Uptime | Target | Status | Impact |")
        lines.append("|---|---:|---:|---|---|")
        for rd in res["raid_debuffs"]:
            st = "LOW" if rd["low"] else "OK"
            lines.append(f"| {rd['name']} | {rd['uptime_pct']:.0f}% | {rd['target_pct']}% | {st} | {rd['impact']} |")
    return "\n".join(lines)
