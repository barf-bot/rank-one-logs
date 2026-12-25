"""Wipe progression, kill-gap math, raid pacing/downtime, and first-death cascade analysis."""
from __future__ import annotations

import collections
from typing import Any

from .common import fmt_dur, fmt_num


def analyze(
    bundle: dict[str, Any],
    early_death_n: int = 3,
    pos_res: dict[str, Any] | None = None,
) -> dict[str, Any]:
    boss_fights = bundle["boss_fights"]
    fights_by_id = bundle["boss_fights_by_id"]
    players_by_id = bundle["players_by_id"]
    abilities = bundle["abilities_by_id"]

    # Group raw death events by fight and sort chronologically so we can
    # separate the first N deaths (wipe triggers) from post-wipe cleanup deaths.
    deaths_by_fight: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    for ev in bundle["events"]["deaths"]:
        fid = ev.get("fight")
        if fid not in fights_by_id:
            continue
        tid = ev.get("targetID")
        if tid not in players_by_id:
            continue
        fstart = fights_by_id[fid].get("startTime") or 0
        kaid = ev.get("killingAbilityGameID")
        deaths_by_fight[fid].append(
            {
                "fight": fid,
                "timestamp": ev.get("timestamp", 0),
                "offset_s": round((ev.get("timestamp", 0) - fstart) / 1000.0, 1),
                "player_id": tid,
                "player": players_by_id[tid]["name"],
                "role": players_by_id[tid]["role"],
                "ability_id": kaid,
                "ability": abilities.get(kaid, f"Spell #{kaid}") if kaid else "Unknown",
            }
        )

    for evs in deaths_by_fight.values():
        evs.sort(key=lambda x: x["timestamp"])

    pulls = []
    early_by_player: collections.Counter = collections.Counter()
    first_by_player: collections.Counter = collections.Counter()
    all_by_player: collections.Counter = collections.Counter()
    early_by_ability: collections.Counter = collections.Counter()
    all_by_ability: collections.Counter = collections.Counter()
    early_tank_deaths = 0
    early_healer_deaths = 0

    # Cascade tracking: how long does the pull last after the 1st death, grouped by 1st victim's role?
    cascade_by_role: dict[str, list[float]] = collections.defaultdict(list)

    for f in boss_fights:
        fid = f["id"]
        f_deaths = deaths_by_fight.get(fid, [])
        early = f_deaths[:early_death_n]
        dur_s = f.get("duration_s") or 0
        for idx, d in enumerate(f_deaths):
            all_by_player[d["player"]] += 1
            all_by_ability[d["ability"]] += 1
            if idx < early_death_n:
                early_by_player[d["player"]] += 1
                early_by_ability[d["ability"]] += 1
                if d["role"] == "tank":
                    early_tank_deaths += 1
                elif d["role"] == "healer":
                    early_healer_deaths += 1
            if idx == 0:
                first_by_player[d["player"]] += 1
                if not f.get("kill") and dur_s > 0:
                    surv_after = max(0.0, dur_s - d["offset_s"])
                    cascade_by_role[d["role"]].append(surv_after)

        pulls.append(
            {
                "fight": fid,
                "name": f.get("name"),
                "kill": bool(f.get("kill")),
                "hp_left_pct": f.get("fightPercentage"),
                "duration_s": f.get("duration_s"),
                "total_deaths": len(f_deaths),
                "early_deaths": early,
            }
        )

    # Raid pacing & downtime between boss pulls
    pacing = None
    sorted_boss = sorted(boss_fights, key=lambda x: x.get("startTime") or 0)
    if len(sorted_boss) >= 2:
        total_span_s = max(1.0, ((sorted_boss[-1].get("endTime") or 0) - (sorted_boss[0].get("startTime") or 0)) / 1000.0)
        combat_s = sum(max(0.0, ((f.get("endTime") or 0) - (f.get("startTime") or 0)) / 1000.0) for f in sorted_boss)
        gaps = []
        for i in range(1, len(sorted_boss)):
            g = max(0.0, ((sorted_boss[i].get("startTime") or 0) - (sorted_boss[i - 1].get("endTime") or 0)) / 1000.0)
            gaps.append({"gap_s": round(g), "after_fight": sorted_boss[i - 1]["id"], "before_fight": sorted_boss[i]["id"]})
        avg_gap_s = round(sum(x["gap_s"] for x in gaps) / len(gaps)) if gaps else 0
        longest_gaps = sorted(gaps, key=lambda x: -x["gap_s"])[:3]

        # First-half vs second-half trend ONLY within a single encounter (>=4 pulls)
        # Never compute session trend across mixed bosses in a multi-boss raid!
        trend = None
        enc_ids = {int(f.get("encounterID") or 0) for f in sorted_boss if f.get("encounterID")}
        if len(enc_ids) == 1 and len(pulls) >= 4:
            mid = len(pulls) // 2
            first_half = [p for p in pulls[:mid] if p["hp_left_pct"] is not None]
            second_half = [p for p in pulls[mid:] if p["hp_left_pct"] is not None]
            if first_half and second_half:
                fh_hp = sum(p["hp_left_pct"] for p in first_half) / len(first_half)
                sh_hp = sum(p["hp_left_pct"] for p in second_half) / len(second_half)
                fh_dur = sum(p["duration_s"] or 0 for p in first_half) / len(first_half)
                sh_dur = sum(p["duration_s"] or 0 for p in second_half) / len(second_half)
                trend = {
                    "first_half_avg_hp_pct": round(fh_hp, 1),
                    "second_half_avg_hp_pct": round(sh_hp, 1),
                    "first_half_avg_dur_s": round(fh_dur),
                    "second_half_avg_dur_s": round(sh_dur),
                    "improving": sh_hp < fh_hp - 3.0,
                }

        pacing = {
            "total_span_s": round(total_span_s),
            "combat_s": round(combat_s),
            "combat_pct": round(combat_s / total_span_s * 100.0, 1),
            "avg_gap_s": avg_gap_s,
            "longest_gaps": longest_gaps,
            "trend": trend,
        }

    # Cascade summary
    cascade_summary = {}
    for role, vals in cascade_by_role.items():
        if vals:
            cascade_summary[role] = {
                "pulls": len(vals),
                "avg_survival_after_s": round(sum(vals) / len(vals)),
            }

    # Close-wipe Kill-Gap Math on best pull (use exact boss_max_hp when positioning captured it!)
    kill_gap = None
    best_meta = bundle["manifest"].get("best_pull") or {}
    if best_meta and not best_meta.get("kill") and best_meta.get("boss_hp_left_pct") is not None:
        hp_left = float(best_meta["boss_hp_left_pct"])
        dur_s = float(best_meta.get("duration_s") or 0)
        if 0 < hp_left <= 20.0 and dur_s > 0:
            boss_dmg = 0
            for e in bundle["best_pull"].get("damagedone") or []:
                for t in e.get("targets") or []:
                    if t.get("type") == "Boss":
                        boss_dmg += int(t.get("total") or 0)
            if boss_dmg <= 0:
                boss_dmg = sum(int(e.get("total") or 0) for e in bundle["best_pull"].get("damagedone") or [])
            exact_max = (pos_res or {}).get("boss_max_hp") or (bundle.get("encounter_meta") or {}).get("boss_max_hp") or (bundle.get("positioning") or {}).get("boss_max_hp")
            if exact_max and exact_max > 0:
                est_max_hp = float(exact_max)
                est_rem_hp = est_max_hp * (hp_left / 100.0)
                raid_dps = (boss_dmg / dur_s) if boss_dmg > 0 else 0.0
                exact_flag = True
            elif boss_dmg > 0:
                est_max_hp = boss_dmg / (1.0 - hp_left / 100.0)
                est_rem_hp = est_max_hp * (hp_left / 100.0)
                raid_dps = boss_dmg / dur_s
                exact_flag = False
            else:
                est_max_hp = 0.0
                est_rem_hp = 0.0
                raid_dps = 0.0
                exact_flag = False
            if est_max_hp > 0:
                kill_gap = {
                    "fight": best_meta["fight"],
                    "hp_left_pct": hp_left,
                    "boss_dmg_dealt": boss_dmg,
                    "est_boss_max_hp": round(est_max_hp),
                    "est_remaining_hp": round(est_rem_hp),
                    "raid_boss_dps": round(raid_dps),
                    "seconds_short": round(est_rem_hp / raid_dps, 1) if raid_dps > 0 else None,
                    "exact_hp": exact_flag,
                }

    deep_pulls = [p for p in pulls if not p["kill"] and (p["hp_left_pct"] or 100) <= 25.0]
    return {
        "early_death_n": early_death_n,
        "pulls": pulls,
        "deep_pulls": deep_pulls,
        "early_by_player": early_by_player.most_common(),
        "first_by_player": first_by_player.most_common(),
        "all_by_player": all_by_player.most_common(),
        "early_by_ability": early_by_ability.most_common(),
        "all_by_ability": all_by_ability.most_common(),
        "early_tank_deaths": early_tank_deaths,
        "early_healer_deaths": early_healer_deaths,
        "pacing": pacing,
        "cascade": cascade_summary,
        "kill_gap": kill_gap,
    }


def render_markdown(res: dict[str, Any]) -> str:
    n = res["early_death_n"]
    lines = ["## 1. Pull Progression, Pacing & Wipe Causes\n"]

    kg = res.get("kill_gap")
    if kg:
        lines.append(
            f"> **Kill-Gap Math (Fight #{kg['fight']}, {kg['hp_left_pct']:.2f}% left):** "
            f"The boss survived with an estimated **~{fmt_num(kg['est_remaining_hp'])} HP** left — "
            f"only **~{kg['seconds_short']}s** of raid boss DPS ({fmt_num(kg['raid_boss_dps'])} DPS).\n"
        )

    pc = res.get("pacing")
    if pc:
        lg = pc["longest_gaps"][0] if pc["longest_gaps"] else None
        lg_s = f" · Longest break: {fmt_dur(lg['gap_s'])} (between #{lg['after_fight']} and #{lg['before_fight']})" if lg else ""
        lines.append(
            f"- **Raid Pacing:** {fmt_dur(pc['combat_s'])} active boss combat out of {fmt_dur(pc['total_span_s'])} "
            f"(**{pc['combat_pct']:.0f}%** combat uptime) · Avg reset between wipes: **{fmt_dur(pc['avg_gap_s'])}**{lg_s}"
        )
        tr = pc.get("trend")
        if tr:
            direction = "improving" if tr["improving"] else "flat/fatiguing"
            lines.append(
                f"- **Session Trend ({direction}):** 1st half avg **{tr['first_half_avg_hp_pct']:.1f}%** left "
                f"({fmt_dur(tr['first_half_avg_dur_s'])}) -> 2nd half avg **{tr['second_half_avg_hp_pct']:.1f}%** left "
                f"({fmt_dur(tr['second_half_avg_dur_s'])})"
            )

    cas = res.get("cascade") or {}
    if cas:
        bits = [
            f"{role} dies 1st ({v['pulls']} pulls -> wipe in avg {fmt_dur(v['avg_survival_after_s'])})"
            for role, v in sorted(cas.items())
        ]
        lines.append("- **First-Death Cascade Impact:** " + " · ".join(bits))
    lines.append("")

    lines.append(
        f"Separating the **first {n} deaths per pull** (actual wipe triggers) from post-wipe cleanup deaths.\n"
    )
    lines.append("| Pull | Result | Boss HP Left | Duration | First Deaths (Wipe Triggers) |")
    lines.append("|---:|---|---:|---:|---|")
    for p in res["pulls"]:
        res_str = "KILL" if p["kill"] else "wipe"
        hp = "0%" if p["kill"] else (f"{p['hp_left_pct']:.2f}%" if p["hp_left_pct"] is not None else "-")
        ed = "; ".join(
            f"{d['player']} ({d['ability']} @{fmt_dur(d['offset_s'])})"
            for d in p["early_deaths"][:2]
        ) or "-"
        lines.append(f"| #{p['fight']} | {res_str} | {hp} | {fmt_dur(p['duration_s'])} | {ed} |")

    lines.append(f"\n**Wipe-trigger deaths (first {n}/pull) by ability:** " + (
        ", ".join(f"{ab} ({cnt})" for ab, cnt in res["early_by_ability"][:8]) or "none"
    ))
    lines.append(f"\n**Most frequent first-{n} deaths:** " + (
        ", ".join(f"{pl} ({cnt})" for pl, cnt in res["early_by_player"][:10]) or "none"
    ))
    lines.append(f"\n**First to die on a pull:** " + (
        ", ".join(f"{pl} ({cnt})" for pl, cnt in res["first_by_player"][:8]) or "none"
    ))
    lines.append(
        f"\n**Early role losses:** {res['early_tank_deaths']} tank deaths, "
        f"{res['early_healer_deaths']} healer deaths inside first {n} deaths."
    )
    return "\n".join(lines)
