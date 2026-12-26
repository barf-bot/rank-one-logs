"""Offline positioning, spacing, armor-shred, and resource telemetry analyzer.

Reads compact event samples from encounters/<eid>/events/positioning.json
(captured via WCL v2 includeResources=true). Never interpolates across stale
gaps: distance checks require both actors on the same mapID within <=2000 ms.
WCL coordinate scale: 100 units = 1.0 yard.
"""
from __future__ import annotations

import bisect
import collections
import math
import statistics
from typing import Any

UNITS_PER_YARD = 100.0
MAX_POS_GAP_MS = 2000
MAX_STATE_GAP_MS = 5000
DEFAULT_SPREAD_YARDS = 8.0


def _dist_yd(x1: float, y1: float, x2: float, y2: float) -> float:
    return math.hypot(x2 - x1, y2 - y1) / UNITS_PER_YARD


def _mana_pct(ev: dict[str, Any]) -> float | None:
    for r in ev.get("res") or []:
        if r.get("t") == 0 and r.get("m"):
            return round(float(r.get("a") or 0) / float(r["m"]) * 100.0, 1)
    return None


def _parse_buffs(raw: Any) -> set[int]:
    if not raw or not isinstance(raw, str):
        return set()
    out: set[int] = set()
    for tok in raw.split("."):
        if tok.isdigit():
            out.add(int(tok))
    return out


class PositionIndex:
    """Sorted per-(fight, actorID) timeline for fast nearest-sample lookups."""

    def __init__(self, pos_data: dict[str, Any]):
        self._by_key: dict[tuple[int, int], tuple[list[int], list[dict[str, Any]]]] = {}
        raw: dict[tuple[int, int], list[dict[str, Any]]] = collections.defaultdict(list)

        def _add(fid: Any, aid: Any, ev: dict[str, Any]) -> None:
            if not isinstance(fid, int) or not isinstance(aid, int):
                return
            if ev.get("x") is None and ev.get("armor") is None and ev.get("hitPoints") is None and not ev.get("res"):
                return
            raw[(fid, aid)].append(ev)

        for ev in pos_data.get("damage_taken") or []:
            _add(ev.get("fight"), ev.get("targetID"), ev)
        for ev in pos_data.get("enemy_casts") or []:
            _add(ev.get("fight"), ev.get("sourceID"), ev)
        for ev in pos_data.get("friendly_casts") or []:
            _add(ev.get("fight"), ev.get("sourceID"), ev)

        for key, evs in raw.items():
            evs.sort(key=lambda e: e.get("timestamp") or 0)
            self._by_key[key] = ([int(e.get("timestamp") or 0) for e in evs], evs)

    def nearest(
        self,
        fight: int,
        actor_id: int,
        ts: int,
        max_gap_ms: int = MAX_POS_GAP_MS,
        require_xy: bool = False,
        require_mana: bool = False,
    ) -> dict[str, Any] | None:
        bucket = self._by_key.get((fight, actor_id))
        if not bucket:
            return None
        stamps, evs = bucket
        idx = bisect.bisect_left(stamps, ts)
        # Scan outward a few entries if requiring xy/mana
        best_ev = None
        best_gap = max_gap_ms + 1
        lo = max(0, idx - 8)
        hi = min(len(evs), idx + 8)
        for i in range(lo, hi):
            gap = abs(stamps[i] - ts)
            if gap > max_gap_ms or gap >= best_gap:
                continue
            ev = evs[i]
            if require_xy and (ev.get("x") is None or ev.get("y") is None):
                continue
            if require_mana and _mana_pct(ev) is None:
                continue
            best_ev = ev
            best_gap = gap
        if best_ev is None:
            return None
        return {**best_ev, "_gap_ms": best_gap}

    def distance_between(self, fight: int, a: int, b: int, ts: int, max_gap_ms: int = MAX_POS_GAP_MS) -> float | None:
        sa = self.nearest(fight, a, ts, max_gap_ms=max_gap_ms, require_xy=True)
        sb = self.nearest(fight, b, ts, max_gap_ms=max_gap_ms, require_xy=True)
        if not sa or not sb:
            return None
        if sa.get("mapID", 0) != sb.get("mapID", 0):
            return None
        return round(_dist_yd(sa["x"], sa["y"], sb["x"], sb["y"]), 1)

    def state_at(self, fight: int, actor_id: int, ts: int, max_gap_ms: int = MAX_STATE_GAP_MS) -> dict[str, Any] | None:
        ev = self.nearest(fight, actor_id, ts, max_gap_ms=max_gap_ms)
        if not ev:
            return None
        hp, mhp = ev.get("hitPoints"), ev.get("maxHitPoints")
        hp_pct = round(hp / mhp * 100.0, 1) if (hp is not None and mhp) else None
        return {
            "hp_pct": hp_pct,
            "max_hp": mhp,
            "armor": ev.get("armor"),
            "buffs": _parse_buffs(ev.get("buffs")),
            "mana_pct": _mana_pct(ev),
            "x": ev.get("x"),
            "y": ev.get("y"),
            "map_id": ev.get("mapID", 0),
            "gap_ms": ev["_gap_ms"],
        }


def _collect_spread_specs(bundle: dict[str, Any]) -> dict[int, tuple[str, float]]:
    """Map ability ID -> (name, spread_yards) from curated v2 mechanics."""
    out: dict[int, tuple[str, float]] = {}
    cfg = bundle.get("encounter_cfg") or {}
    for m in cfg.get("mechanics") or []:
        if m.get("spread_yards"):
            yds = float(m["spread_yards"])
            for aid in m.get("ids") or []:
                out[int(aid)] = (m["name"], yds)
    return out


def _collect_unavoidable_ids(bundle: dict[str, Any]) -> set[int]:
    """Abilities known to be raid-wide unavoidable (don't report them as clumps)."""
    out: set[int] = set()
    cfg = bundle.get("encounter_cfg") or {}
    for m in cfg.get("mechanics") or []:
        if m.get("classification") == "unavoidable_raid":
            out.update(int(x) for x in m.get("ids") or [])
    bl = bundle.get("encounter_baseline") or {}
    for info in (bl.get("abilities") or {}).values():
        if info.get("classification") == "unavoidable_raid":
            out.update(int(x) for x in info.get("ids") or [])
    return out


def _collect_boss_distance_ids(bundle: dict[str, Any]) -> dict[int, str]:
    out: dict[int, str] = {}
    cfg = bundle.get("encounter_cfg") or {}
    for m in cfg.get("mechanics") or []:
        if m.get("boss_distance_check") or m.get("classification") == "spread_positioning":
            for aid in m.get("ids") or []:
                out[int(aid)] = m["name"]
    return out


def analyze(bundle: dict[str, Any]) -> dict[str, Any]:
    pos = bundle.get("positioning") or {}
    dt_evs = pos.get("damage_taken") or []
    if not pos or not dt_evs:
        return {"available": False, "index": None}

    players_by_id = bundle["players_by_id"]
    abilities = bundle["abilities_by_id"]
    fights_by_id = bundle["boss_fights_by_id"]
    idx = PositionIndex(pos)

    # Resolve TRUE boss actor IDs (avoid invisible high-HP controller NPCs shadowing the boss!)
    tank_ids = {p["id"] for p in bundle["players"] if p["is_tank"]}
    dd_targets = (bundle.get("tables") or {}).get("damagedone_targets") or []
    enc_low = (bundle.get("encounter_name") or "").lower()
    resolved_boss_ids: set[int] = {
        int(e["id"])
        for e in dd_targets
        if isinstance(e, dict)
        and isinstance(e.get("id"), int)
        and ((e.get("type") or "") == "Boss" or (enc_low and (e.get("name") or "").lower() == enc_low))
    }
    if not resolved_boss_ids:
        melee_src: collections.Counter = collections.Counter()
        for ev in dt_evs:
            if ev.get("abilityGameID") == 1 and ev.get("targetID") in tank_ids and isinstance(ev.get("sourceID"), int):
                melee_src[int(ev["sourceID"])] += 1
        if melee_src:
            resolved_boss_ids = {melee_src.most_common(1)[0][0]}
    boss_actor_ids = resolved_boss_ids or set(pos.get("boss_actor_ids") or [])

    # 1. Exact boss max HP (restricted to resolved true boss actor IDs)
    boss_max_hp: int | None = None
    for ev in pos.get("enemy_casts") or []:
        sid = ev.get("sourceID")
        mhp = ev.get("maxHitPoints")
        if boss_actor_ids and sid not in boss_actor_ids:
            continue
        if isinstance(mhp, (int, float)) and mhp > 0:
            if boss_max_hp is None or int(mhp) > boss_max_hp:
                boss_max_hp = int(mhp)
    if boss_max_hp is None:
        boss_max_hp = pos.get("boss_max_hp")

    # 2. Tank armor-shred / missed tank-swap detection
    tank_armors: dict[int, list[int]] = collections.defaultdict(list)
    for ev in dt_evs:
        tid = ev.get("targetID")
        if tid in tank_ids and isinstance(ev.get("armor"), (int, float)) and ev["armor"] > 0:
            tank_armors[tid].append(int(ev["armor"]))

    tank_baselines: dict[int, float] = {
        tid: float(statistics.median(vals))
        for tid, vals in tank_armors.items()
        if vals
    }
    shred_by_tank: dict[int, dict[str, Any]] = {}
    for tid in sorted(tank_ids):
        base = tank_baselines.get(tid, 0.0)
        if base < 1500:
            continue
        thresh = base * 0.45
        by_fight: dict[int, dict[str, Any]] = collections.defaultdict(lambda: {"hits": 0, "dmg": 0, "min_armor": 10**9})
        total_melee = 0
        shred_hits = 0
        shred_dmg = 0
        worst_armor = None
        for ev in dt_evs:
            if ev.get("targetID") != tid or ev.get("abilityGameID") != 1:
                continue
            sid = ev.get("sourceID")
            if boss_actor_ids and sid not in boss_actor_ids:
                continue
            amt = int(ev.get("amount") or 0)
            total_melee += 1
            ar = ev.get("armor")
            if not isinstance(ar, (int, float)) or amt <= 0:
                continue
            if ar <= thresh:
                shred_hits += 1
                shred_dmg += amt
                fid = int(ev.get("fight") or 0)
                by_fight[fid]["hits"] += 1
                by_fight[fid]["dmg"] += amt
                by_fight[fid]["min_armor"] = min(by_fight[fid]["min_armor"], int(ar))
                if worst_armor is None or int(ar) < worst_armor:
                    worst_armor = int(ar)
        shred_by_tank[tid] = {
            "id": tid,
            "name": players_by_id[tid]["name"],
            "baseline_armor": round(base),
            "threshold_armor": round(thresh),
            "total_melee_hits": total_melee,
            "shredded_hits": shred_hits,
            "shredded_dmg": shred_dmg,
            "worst_armor": worst_armor,
            "by_fight": {
                fid: {"hits": d["hits"], "dmg": d["dmg"], "min_armor": d["min_armor"]}
                for fid, d in sorted(by_fight.items())
            },
        }

    # 3. Spread / Clump Violations (<= 300 ms co-hit clusters + fresh x/y distance)
    spread_specs = _collect_spread_specs(bundle)
    unavoidable_ids = _collect_unavoidable_ids(bundle)
    non_tank_ids = [p["id"] for p in bundle["players"] if not p["is_tank"]]
    by_fight_ab: dict[tuple[int, int], list[dict[str, Any]]] = collections.defaultdict(list)
    for ev in dt_evs:
        aid = ev.get("abilityGameID")
        tid = ev.get("targetID")
        fid = ev.get("fight")
        if not isinstance(aid, int) or aid == 1 or tid not in players_by_id or not isinstance(fid, int):
            continue
        if ev.get("tick"):  # group initial hits, not periodic DoT ticks
            continue
        if aid in unavoidable_ids:
            continue
        if players_by_id[tid]["is_tank"]:
            continue
        if (ev.get("amount") or 0) <= 0:
            continue
        by_fight_ab[(fid, aid)].append(ev)

    # Also detect DoT-only spread specs (e.g. Mark of the Raven where tick=True)
    for aid, (aname, _) in spread_specs.items():
        if any(k[1] == aid for k in by_fight_ab):
            continue
        for ev in dt_evs:
            if ev.get("abilityGameID") == aid and ev.get("targetID") in players_by_id and not players_by_id[ev["targetID"]]["is_tank"]:
                if (ev.get("amount") or 0) > 0 and isinstance(ev.get("fight"), int):
                    by_fight_ab[(ev["fight"], aid)].append(ev)

    clump_violations: list[dict[str, Any]] = []
    clumps_by_ability: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    for (fid, aid), evs in by_fight_ab.items():
        evs.sort(key=lambda e: int(e.get("timestamp") or 0))
        fstart = int((fights_by_id.get(fid) or {}).get("startTime") or 0)
        aname = spread_specs[aid][0] if aid in spread_specs else abilities.get(aid, f"Spell #{aid}")
        target_yd = spread_specs[aid][1] if aid in spread_specs else DEFAULT_SPREAD_YARDS

        # Group events within 300 ms burst window
        clusters: list[list[dict[str, Any]]] = []
        for ev in evs:
            ts = int(ev.get("timestamp") or 0)
            if clusters and ts - int(clusters[-1][-1].get("timestamp") or 0) <= 300:
                clusters[-1].append(ev)
            else:
                clusters.append([ev])

        for cl in clusters:
            hit_pids = sorted({int(e["targetID"]) for e in cl})
            if len(hit_pids) < 2:
                continue
            cts = int(cl[0]["timestamp"])
            # Pairwise yard distances using fresh samples only (<= 2000 ms, same mapID)
            dists: list[float] = []
            close_pairs: list[tuple[str, str, float]] = []
            for i in range(len(hit_pids)):
                for j in range(i + 1, len(hit_pids)):
                    d = idx.distance_between(fid, hit_pids[i], hit_pids[j], cts)
                    if d is not None:
                        dists.append(d)
                        if d < target_yd:
                            close_pairs.append((
                                players_by_id[hit_pids[i]]["name"],
                                players_by_id[hit_pids[j]]["name"],
                                d,
                            ))
            if not dists:
                continue
            min_d = min(dists)
            if min_d >= target_yd:
                continue
            # Build compact actor snapshot in yards relative to hit-players centroid
            # (strictly fresh <= MAX_POS_GAP_MS samples on the exact same mapID).
            hit_samples: dict[int, dict[str, Any]] = {}
            map_counts: collections.Counter = collections.Counter()
            for pid in hit_pids:
                sp = idx.nearest(fid, pid, cts, max_gap_ms=MAX_POS_GAP_MS, require_xy=True)
                if sp is not None:
                    hit_samples[pid] = sp
                    map_counts[sp.get("mapID", 0)] += 1
            actors_snapshot: list[dict[str, Any]] = []
            if hit_samples:
                target_map = map_counts.most_common(1)[0][0]
                same_map_hits = {
                    pid: sp for pid, sp in hit_samples.items() if sp.get("mapID", 0) == target_map
                }
                if same_map_hits:
                    cx = sum(float(sp["x"]) for sp in same_map_hits.values()) / len(same_map_hits)
                    cy = sum(float(sp["y"]) for sp in same_map_hits.values()) / len(same_map_hits)
                    dmg_by_pid: collections.Counter = collections.Counter()
                    for ev in cl:
                        tid = ev.get("targetID")
                        if isinstance(tid, int):
                            dmg_by_pid[tid] += int(ev.get("amount") or 0)
                    hit_set = set(hit_pids)
                    for pid, pinfo in sorted(players_by_id.items()):
                        sp = same_map_hits.get(pid) if pid in hit_set else idx.nearest(
                            fid, pid, cts, max_gap_ms=MAX_POS_GAP_MS, require_xy=True
                        )
                        if not sp or sp.get("mapID", 0) != target_map:
                            continue
                        rel_x = round((float(sp["x"]) - cx) / UNITS_PER_YARD, 1)
                        rel_y = round((float(sp["y"]) - cy) / UNITS_PER_YARD, 1)
                        actors_snapshot.append({
                            "name": pinfo["name"],
                            "class": pinfo.get("class") or "",
                            "role": pinfo.get("role") or "",
                            "x": rel_x,
                            "y": rel_y,
                            "is_hit": pid in hit_set,
                            "dmg": int(dmg_by_pid.get(pid, 0)),
                            "is_boss": False,
                        })
                    for baid in sorted(boss_actor_ids):
                        bs = idx.nearest(fid, baid, cts, max_gap_ms=MAX_POS_GAP_MS, require_xy=True)
                        if not bs or bs.get("mapID", 0) != target_map:
                            continue
                        actors_snapshot.append({
                            "name": bundle.get("encounter_name") or "Boss",
                            "class": "",
                            "role": "boss",
                            "x": round((float(bs["x"]) - cx) / UNITS_PER_YARD, 1),
                            "y": round((float(bs["y"]) - cy) / UNITS_PER_YARD, 1),
                            "is_hit": False,
                            "dmg": 0,
                            "is_boss": True,
                        })
            rec = {
                "fight": fid,
                "offset_s": round((cts - fstart) / 1000.0, 1),
                "ability_id": aid,
                "ability": aname,
                "target_spread_yd": target_yd,
                "players_hit": [players_by_id[pid]["name"] for pid in hit_pids],
                "player_count": len(hit_pids),
                "min_dist_yd": min_d,
                "avg_dist_yd": round(sum(dists) / len(dists), 1),
                "total_dmg": sum(int(e.get("amount") or 0) for e in cl),
                "close_pairs": sorted(close_pairs, key=lambda x: x[2])[:4],
                "actors": actors_snapshot,
            }
            clump_violations.append(rec)
            clumps_by_ability[aname].append(rec)

    clump_violations.sort(key=lambda r: (r["min_dist_yd"], -r["player_count"], -r["total_dmg"]))

    # 4. Boss-distance checks (e.g. ranged standing close to blink/frontal boss)
    dist_check_ids = _collect_boss_distance_ids(bundle)
    boss_dist_summary: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    if boss_actor_ids and dist_check_ids:
        boss_id = next(iter(boss_actor_ids))
        for ev in dt_evs:
            aid = ev.get("abilityGameID")
            tid = ev.get("targetID")
            fid = ev.get("fight")
            if aid not in dist_check_ids or ev.get("tick") or tid not in players_by_id or players_by_id[tid]["is_tank"]:
                continue
            if not isinstance(fid, int) or (ev.get("amount") or 0) <= 0:
                continue
            d = idx.distance_between(fid, tid, boss_id, int(ev.get("timestamp") or 0))
            if d is not None:
                boss_dist_summary[dist_check_ids[aid]].append({
                    "fight": fid,
                    "player": players_by_id[tid]["name"],
                    "dist_yd": d,
                    "amount": int(ev.get("amount") or 0),
                })

    # 5. Healer mana summary from friendly casts (best pull)
    healer_ids = [p["id"] for p in bundle["players"] if p["is_healer"]]
    healer_mana: list[dict[str, Any]] = []
    for hid in healer_ids:
        vals = [
            mp for ev in (pos.get("friendly_casts") or [])
            if ev.get("sourceID") == hid and (mp := _mana_pct(ev)) is not None
        ]
        if vals:
            healer_mana.append({
                "id": hid,
                "name": players_by_id[hid]["name"],
                "min_mana_pct": round(min(vals), 1),
                "median_mana_pct": round(statistics.median(vals), 1),
                "samples": len(vals),
            })

    return {
        "available": True,
        "fights": pos.get("fights") or [],
        "boss_max_hp": boss_max_hp,
        "boss_actor_ids": sorted(boss_actor_ids),
        "tank_armor_shred": list(shred_by_tank.values()),
        "clump_violations": clump_violations[:25],
        "clumps_by_ability": {k: sorted(v, key=lambda r: (r["min_dist_yd"], -r["player_count"])) for k, v in clumps_by_ability.items()},
        "boss_distances": {
            k: {
                "samples": len(v),
                "min_yd": min(x["dist_yd"] for x in v),
                "median_yd": round(statistics.median(x["dist_yd"] for x in v), 1),
                "max_yd": max(x["dist_yd"] for x in v),
            }
            for k, v in boss_dist_summary.items()
            if v
        },
        "healer_mana": healer_mana,
        "index": idx,
        "healer_ids": healer_ids,
        "non_tank_ids": non_tank_ids,
    }


def healer_mana_snapshot(pos_res: dict[str, Any], players_by_id: dict[int, dict[str, Any]], fight: int, ts: int) -> list[dict[str, Any]]:
    """Sample each healer's nearest mana% around a death timestamp (<=5000 ms)."""
    idx: PositionIndex | None = pos_res.get("index") if pos_res else None
    if not idx:
        return []
    out: list[dict[str, Any]] = []
    for hid in pos_res.get("healer_ids") or []:
        ev = idx.nearest(fight, hid, ts, max_gap_ms=MAX_STATE_GAP_MS, require_mana=True)
        if not ev:
            continue
        mp = _mana_pct(ev)
        if mp is not None:
            out.append({"name": players_by_id[hid]["name"], "mana_pct": mp})
    return out
