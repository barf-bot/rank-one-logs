"""Wipe progression and early (wipe-trigger) death analysis."""
from __future__ import annotations

import collections
from typing import Any

from .common import fmt_dur


def analyze(bundle: dict[str, Any], early_death_n: int = 3) -> dict[str, Any]:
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

    for f in boss_fights:
        fid = f["id"]
        f_deaths = deaths_by_fight.get(fid, [])
        early = f_deaths[:early_death_n]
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
    }


def render_markdown(res: dict[str, Any]) -> str:
    n = res["early_death_n"]
    lines = ["## 1. Pull Progression & Wipe Causes\n"]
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
