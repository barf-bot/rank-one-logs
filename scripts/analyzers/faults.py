"""Schema-driven mechanic fault attribution analyzer.

Attributes blame for mechanics where raw damage taken misidentifies who caused
the raid damage (e.g., fixated adds detonating on melee contact, or tank-targeted
chain lightnings jumping through a nearby player).

Pure Python 3.10+ stdlib. Requires positioning telemetry (`positioning.json`)
already indexed by `scripts/analyzers/positioning.py`.
"""
from __future__ import annotations

import collections
from typing import Any

from .common import fmt_num


def format_fault_count(count: int, singular: str = "", plural: str = "") -> str:
    """Format a fault count with proper singular/plural label."""
    n = int(count or 0)
    s_lbl = (singular or "").strip() or "fault"
    p_lbl = (plural or "").strip() or f"{s_lbl}s"
    return f"{n} {s_lbl if n == 1 else p_lbl}"


def _resolve_xy(
    ev: dict[str, Any],
    idx: Any,
    fid: int,
    actor_id: int,
    ts: int,
) -> tuple[float, float, int] | None:
    """Return (x, y, map_id) from the event itself or a fresh PositionIndex sample."""
    if ev.get("x") is not None and ev.get("y") is not None:
        return (float(ev["x"]), float(ev["y"]), int(ev.get("mapID", 0)))
    if idx is None:
        return None
    sp = idx.nearest(fid, actor_id, ts, require_xy=True)
    if not sp or sp.get("x") is None or sp.get("y") is None:
        return None
    return (float(sp["x"]), float(sp["y"]), int(sp.get("mapID", 0)))


def _xy_dist_yd(a: tuple[float, float, int] | None, b: tuple[float, float, int] | None) -> float | None:
    if a is None or b is None or a[2] != b[2]:
        return None
    return round(((b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2) ** 0.5 / 100.0, 1)


def _pos_unmit(ev: dict[str, Any]) -> int:
    return int(ev.get("unmitigatedAmount") or ev.get("amount") or 0)


def _group_bursts_by_fight(
    events: list[dict[str, Any]],
    window_ms: int,
    key_source: bool = False,
) -> list[tuple[int, Any, int, list[dict[str, Any]]]]:
    """Group sorted events into (fight_id, source_id_or_None, burst_ts, evs) bursts."""
    ordered = sorted(
        events,
        key=lambda e: (
            int(e.get("fight") or 0),
            int(e.get("sourceID") or 0) if key_source else 0,
            int(e.get("timestamp") or 0),
        ),
    )
    bursts: list[tuple[int, Any, int, list[dict[str, Any]]]] = []
    for ev in ordered:
        fid = int(ev.get("fight") or 0)
        src = ev.get("sourceID") if key_source else None
        ts = int(ev.get("timestamp") or 0)
        if bursts:
            prev_fid, prev_src, prev_ts, prev_evs = bursts[-1]
            if prev_fid == fid and prev_src == src and abs(ts - prev_ts) <= window_ms:
                prev_evs.append(ev)
                continue
        bursts.append((fid, src, ts, [ev]))
    return bursts


def _attribute_trigger_unit_melee(
    bundle: dict[str, Any],
    rule: dict[str, Any],
    fault_rule: dict[str, Any],
) -> list[dict[str, Any]]:
    pos = bundle.get("positioning") or {}
    dt_evs = pos.get("damage_taken") or []
    players_by_id = bundle["players_by_id"]
    fights_by_id = bundle["boss_fights_by_id"]
    rule_ids = {int(x) for x in (rule.get("ids") or [])}
    window_ms = int(fault_rule.get("window_ms") or 500)
    include_tanks = bool(fault_rule.get("include_tanks", True))
    npc_name = (fault_rule.get("trigger_npc_name") or "").strip() or "Add"
    fixate_id = fault_rule.get("fixate_spell_id")
    fixate_id = int(fixate_id) if fixate_id is not None else None

    # Resolve trigger NPC IDs from ability damage sources + damagedone_targets name match
    trigger_npc_ids: set[int] = set()
    burst_src_evs: list[dict[str, Any]] = []
    for ev in dt_evs:
        aid = ev.get("abilityGameID")
        tid = ev.get("targetID")
        if aid in rule_ids and tid in players_by_id and isinstance(ev.get("fight"), int):
            burst_src_evs.append(ev)
            if isinstance(ev.get("sourceID"), int):
                trigger_npc_ids.add(int(ev["sourceID"]))

    npc_low = npc_name.lower()
    if fault_rule.get("trigger_npc_name"):
        for tgt in (bundle.get("tables") or {}).get("damagedone_targets") or []:
            if isinstance(tgt, dict) and isinstance(tgt.get("id"), int):
                if (tgt.get("name") or "").strip().lower() == npc_low:
                    trigger_npc_ids.add(int(tgt["id"]))

    # Collect ALL trigger-unit melee swings (including 0-dmg dodges/parries/misses!)
    melee_evs = [
        ev for ev in dt_evs
        if ev.get("abilityGameID") == 1
        and ev.get("sourceID") in trigger_npc_ids
        and ev.get("targetID") in players_by_id
        and isinstance(ev.get("fight"), int)
    ]

    # Index fixate debuff events by fight if configured
    fix_by_fight: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    if fixate_id is not None:
        for ev in (bundle.get("events") or {}).get("debuffs") or []:
            if ev.get("abilityGameID") == fixate_id and isinstance(ev.get("fight"), int):
                fix_by_fight[int(ev["fight"])].append(ev)
        for evs in fix_by_fight.values():
            evs.sort(key=lambda e: int(e.get("timestamp") or 0))

    def _has_fixate_removed(fid: int, tid: int, ts: int) -> bool:
        for fev in fix_by_fight.get(fid) or []:
            if fev.get("type") != "removedebuff" or fev.get("targetID") != tid:
                continue
            if abs(int(fev.get("timestamp") or 0) - ts) <= 200:
                return True
        return False

    def _find_fixate_fallback(fid: int, ts: int, victim_ids: set[int]) -> tuple[int | None, str]:
        if fixate_id is None:
            return None, ""
        fevs = fix_by_fight.get(fid) or []
        # 1) removedebuff within +-200ms
        rem_cands = [
            fev for fev in fevs
            if fev.get("type") == "removedebuff"
            and fev.get("targetID") in players_by_id
            and abs(int(fev.get("timestamp") or 0) - ts) <= 200
        ]
        if rem_cands:
            best = min(rem_cands, key=lambda e: abs(int(e.get("timestamp") or 0) - ts))
            return int(best["targetID"]), "fixate_removed"
        # 2) active fixate on any burst victim
        active: dict[tuple[Any, Any, int], int] = {}
        for fev in fevs:
            fts = int(fev.get("timestamp") or 0)
            if fts > ts + 100:
                break
            tid = fev.get("targetID")
            if not isinstance(tid, int) or tid not in players_by_id:
                continue
            key = (fev.get("sourceID"), fev.get("sourceInstance"), tid)
            if fev.get("type") == "applydebuff":
                active[key] = fts
            elif fev.get("type") == "removedebuff" and fts < ts - 200:
                active.pop(key, None)
        vic_active = [(key[2], ats) for key, ats in active.items() if key[2] in victim_ids]
        if vic_active:
            best_tid = max(vic_active, key=lambda x: x[1])[0]
            return int(best_tid), "fixate_active"
        return None, ""

    bursts = _group_bursts_by_fight(burst_src_evs, window_ms=window_ms, key_source=True)
    used_melee: set[int] = set()
    out_events: list[dict[str, Any]] = []

    for fid, src_id, burst_ts, b_evs in bursts:
        fstart = int((fights_by_id.get(fid) or {}).get("startTime") or 0)
        victim_ids = {int(e["targetID"]) for e in b_evs if e.get("targetID") in players_by_id}
        victims_names = [players_by_id[vid]["name"] for vid in sorted(victim_ids)]
        raid_dmg = sum(int(e.get("amount") or 0) for e in b_evs)

        # Match closest unpaired melee swing in same fight within [burst_ts - window_ms, burst_ts + 100]
        cands = [
            (i, m)
            for i, m in enumerate(melee_evs)
            if i not in used_melee
            and int(m.get("fight") or 0) == fid
            and (src_id is None or m.get("sourceID") == src_id)
            and (burst_ts - window_ms) <= int(m.get("timestamp") or 0) <= (burst_ts + 100)
        ]
        if not cands and src_id is not None:
            cands = [
                (i, m)
                for i, m in enumerate(melee_evs)
                if i not in used_melee
                and int(m.get("fight") or 0) == fid
                and (burst_ts - window_ms) <= int(m.get("timestamp") or 0) <= (burst_ts + 100)
            ]

        culprit_tid: int | None = None
        evidence = ""
        if cands:
            mi, m_ev = min(cands, key=lambda x: abs(int(x[1].get("timestamp") or 0) - burst_ts))
            used_melee.add(mi)
            culprit_tid = int(m_ev["targetID"])
            evidence = "melee+fixate" if (fixate_id is not None and _has_fixate_removed(fid, culprit_tid, burst_ts)) else "melee"
        else:
            culprit_tid, evidence = _find_fixate_fallback(fid, burst_ts, victim_ids)

        if culprit_tid is None or culprit_tid not in players_by_id:
            continue
        p = players_by_id[culprit_tid]
        if not include_tanks and p.get("is_tank"):
            continue
        dmg_txt = f"{fmt_num(raid_dmg)} dmg" if raid_dmg > 0 else "0 dmg (absorbed/resisted)"
        detail = f"{npc_name} hit {p['name']} -> {len(victim_ids)}p hit ({dmg_txt})"
        out_events.append({
            "fight_id": fid,
            "offset_s": round((burst_ts - fstart) / 1000.0, 1),
            "ability_name": rule["name"],
            "fault_type": "trigger_unit_melee",
            "player_id": culprit_tid,
            "player_name": p["name"],
            "player_class": p.get("class") or "",
            "role": p.get("role") or "",
            "spec": p.get("spec") or "",
            "evidence": evidence,
            "primary_target": "",
            "distance_yd": None,
            "victims_count": len(victim_ids),
            "raid_dmg_caused": raid_dmg,
            "victims": victims_names,
            "detail": detail,
        })

    # Remaining unpaired trigger-unit melee swings (e.g., lethal hit with no logged Detonate)
    for i, m_ev in enumerate(melee_evs):
        if i in used_melee:
            continue
        tid = int(m_ev["targetID"])
        p = players_by_id.get(tid)
        if not p:
            continue
        if not include_tanks and p.get("is_tank"):
            continue
        fid = int(m_ev.get("fight") or 0)
        fstart = int((fights_by_id.get(fid) or {}).get("startTime") or 0)
        mts = int(m_ev.get("timestamp") or 0)
        amt = int(m_ev.get("amount") or 0)
        detail = f"{npc_name} hit {p['name']} ({fmt_num(amt)} melee)" if amt > 0 else f"{npc_name} hit {p['name']} (0 melee dmg)"
        out_events.append({
            "fight_id": fid,
            "offset_s": round((mts - fstart) / 1000.0, 1),
            "ability_name": rule["name"],
            "fault_type": "trigger_unit_melee",
            "player_id": tid,
            "player_name": p["name"],
            "player_class": p.get("class") or "",
            "role": p.get("role") or "",
            "spec": p.get("spec") or "",
            "evidence": "melee_only",
            "primary_target": "",
            "distance_yd": None,
            "victims_count": 1,
            "raid_dmg_caused": amt,
            "victims": [p["name"]],
            "detail": detail,
        })

    out_events.sort(key=lambda e: (e["fight_id"], e["offset_s"]))
    return out_events


def _attribute_chain_jump(
    bundle: dict[str, Any],
    pos_res: dict[str, Any],
    rule: dict[str, Any],
    fault_rule: dict[str, Any],
) -> list[dict[str, Any]]:
    pos = bundle.get("positioning") or {}
    dt_evs = pos.get("damage_taken") or []
    ec_evs = pos.get("enemy_casts") or []
    players_by_id = bundle["players_by_id"]
    fights_by_id = bundle["boss_fights_by_id"]
    idx = pos_res.get("index")
    rule_ids = {int(x) for x in (rule.get("ids") or [])}
    dmg_ids = {int(x) for x in (fault_rule.get("damage_ids") or [])} or rule_ids
    burst_window_ms = int(fault_rule.get("burst_window_ms") or fault_rule.get("window_ms") or 500)
    key_source = bool(fault_rule.get("key_source", False))
    include_tanks = bool(fault_rule.get("include_tanks", True))

    # Keep ALL damage_taken events (including 0-dmg resists/immunes!)
    cl_evs = [
        ev for ev in dt_evs
        if ev.get("abilityGameID") in dmg_ids
        and ev.get("targetID") in players_by_id
        and isinstance(ev.get("fight"), int)
    ]
    cl_casts = [
        ev for ev in ec_evs
        if ev.get("abilityGameID") in rule_ids
        and ev.get("type") == "cast"
        and isinstance(ev.get("fight"), int)
    ]

    bursts = _group_bursts_by_fight(cl_evs, window_ms=burst_window_ms, key_source=key_source)
    out_events: list[dict[str, Any]] = []

    for fid, src_id, burst_ts, b_evs in bursts:
        fstart = int((fights_by_id.get(fid) or {}).get("startTime") or 0)
        # Deduplicate by targetID (keep highest amount/unmitigated, preferring events with x/y)
        by_tid: dict[int, dict[str, Any]] = {}
        for ev in b_evs:
            tid = int(ev["targetID"])
            prev = by_tid.get(tid)
            if prev is None:
                by_tid[tid] = ev
                continue
            cur_score = (int(ev.get("amount") or 0), _pos_unmit(ev), 1 if ev.get("x") is not None else 0)
            prev_score = (int(prev.get("amount") or 0), _pos_unmit(prev), 1 if prev.get("x") is not None else 0)
            if cur_score > prev_score:
                by_tid[tid] = ev

        uniq = list(by_tid.values())
        if len(uniq) < 2:
            continue

        # Nearest cast event in [burst_ts - cast_win, burst_ts + 100]; prefer player targetIDs
        # (handles multi-ID spells like Nythus 1270262/1296416 where one ID logs targetID=-1).
        cast_win = max(500, burst_window_ms)
        cast_cands = [
            c for c in cl_casts
            if int(c.get("fight") or 0) == fid
            and (not key_source or src_id is None or c.get("sourceID") == src_id)
            and (burst_ts - cast_win) <= int(c.get("timestamp") or 0) <= (burst_ts + 100)
        ]
        cast_tid = None
        if cast_cands:
            player_cands = [c for c in cast_cands if c.get("targetID") in players_by_id]
            pool = player_cands if player_cands else cast_cands
            best_cast = min(pool, key=lambda c: abs(int(c.get("timestamp") or 0) - burst_ts))
            ct = best_cast.get("targetID")
            cast_tid = int(ct) if isinstance(ct, int) else None

        anchor_tid: int | None = None
        if cast_tid in players_by_id:
            anchor_tid = cast_tid
        else:
            ordered = sorted(uniq, key=lambda e: (0 if _pos_unmit(e) > 0 else 1, _pos_unmit(e) or 999999))
            first_tid = int(ordered[0]["targetID"])
            if players_by_id[first_tid].get("is_tank"):
                anchor_tid = first_tid

        others = [e for e in uniq if int(e["targetID"]) != anchor_tid]
        if not others:
            continue

        if not include_tanks:
            others_nt = [e for e in others if not players_by_id[int(e["targetID"])].get("is_tank")]
            if not others_nt:
                continue
            cand_others = others_nt
        else:
            cand_others = others

        dist_yd: float | None = None
        if anchor_tid is not None:
            anchor_ev = by_tid.get(anchor_tid) or {}
            axy = _resolve_xy(anchor_ev, idx, fid, anchor_tid, burst_ts)
            scored: list[tuple[tuple[float, int], dict[str, Any], float | None]] = []
            for e in cand_others:
                tid = int(e["targetID"])
                exy = _resolve_xy(e, idx, fid, tid, burst_ts)
                d = _xy_dist_yd(axy, exy)
                pu = _pos_unmit(e)
                scored.append(((d if d is not None else 999.0, pu if pu > 0 else 999999), e, d))
            scored.sort(key=lambda x: x[0])
            _, culprit_ev, dist_yd = scored[0]
            evidence = "cast_target+distance" if dist_yd is not None else "cast_target+jump_order"
            primary_name = players_by_id[anchor_tid]["name"]
        else:
            scored_no_anchor = sorted(
                cand_others,
                key=lambda e: (0 if _pos_unmit(e) > 0 else 1, _pos_unmit(e) if _pos_unmit(e) > 0 else 999999),
            )
            culprit_ev = scored_no_anchor[0]
            evidence = "jump_order"
            primary_name = "Totem/Pet"

        culprit_tid = int(culprit_ev["targetID"])
        p = players_by_id[culprit_tid]
        jump_dmg = sum(int(e.get("amount") or 0) for e in others)
        victims_names = [players_by_id[int(e["targetID"])]["name"] for e in others]
        if dist_yd is not None:
            detail = f"{dist_yd} yd from {primary_name} -> chained {len(others)}p ({fmt_num(jump_dmg)} dmg)"
        else:
            detail = f"first jump off {primary_name} -> chained {len(others)}p ({fmt_num(jump_dmg)} dmg)"

        out_events.append({
            "fight_id": fid,
            "offset_s": round((burst_ts - fstart) / 1000.0, 1),
            "ability_name": rule["name"],
            "fault_type": "chain_jump",
            "player_id": culprit_tid,
            "player_name": p["name"],
            "player_class": p.get("class") or "",
            "role": p.get("role") or "",
            "spec": p.get("spec") or "",
            "evidence": evidence,
            "primary_target": primary_name,
            "distance_yd": dist_yd,
            "victims_count": len(others),
            "raid_dmg_caused": jump_dmg,
            "victims": victims_names,
            "detail": detail,
        })

    out_events.sort(key=lambda e: (e["fight_id"], e["offset_s"]))
    return out_events


def _min_ally_dist_yd(
    carrier_tid: int,
    carrier_ev: dict[str, Any],
    ally_ids: set[int],
    ev_by_tid: dict[int, dict[str, Any]],
    idx: Any,
    fid: int,
    burst_ts: int,
) -> float | None:
    cxy = _resolve_xy(carrier_ev, idx, fid, carrier_tid, burst_ts)
    if cxy is None:
        return None
    dists: list[float] = []
    for aid in ally_ids:
        axy = _resolve_xy(ev_by_tid.get(aid) or {}, idx, fid, aid, burst_ts)
        d = _xy_dist_yd(cxy, axy)
        if d is not None:
            dists.append(d)
    return min(dists) if dists else None


def _attribute_debuff_splash(
    bundle: dict[str, Any],
    pos_res: dict[str, Any],
    rule: dict[str, Any],
    fault_rule: dict[str, Any],
) -> list[dict[str, Any]]:
    pos = bundle.get("positioning") or {}
    dt_evs = pos.get("damage_taken") or []
    players_by_id = bundle["players_by_id"]
    fights_by_id = bundle["boss_fights_by_id"]
    idx = pos_res.get("index")

    rule_ids = {int(x) for x in (rule.get("ids") or [])}
    dmg_ids = {int(x) for x in (fault_rule.get("damage_ids") or [])} or rule_ids
    debuff_ids = {int(x) for x in (fault_rule.get("debuff_ids") or [])}
    blame = (fault_rule.get("blame") or "carrier").strip()
    carrier_from_source = bool(fault_rule.get("carrier_from_source", False))
    match_source = bool(fault_rule.get("match_source", False))
    window_ms = int(fault_rule.get("window_ms") or 500)
    burst_ms = min(window_ms, 300)
    include_tanks = bool(fault_rule.get("include_tanks", True))
    debuff_lbl = (fault_rule.get("debuff_name") or rule["name"]).strip()

    out_events: list[dict[str, Any]] = []

    if carrier_from_source:
        splash_evs = [
            ev for ev in dt_evs
            if ev.get("abilityGameID") in dmg_ids
            and ev.get("targetID") in players_by_id
            and ev.get("sourceID") in players_by_id
            and isinstance(ev.get("fight"), int)
        ]
        bursts = _group_bursts_by_fight(splash_evs, window_ms=burst_ms, key_source=True)
        for fid, carrier_tid, burst_ts, b_evs in bursts:
            if not isinstance(carrier_tid, int) or carrier_tid not in players_by_id:
                continue
            victim_ids = {int(e["targetID"]) for e in b_evs}
            ally_ids = victim_ids - {carrier_tid}
            if not ally_ids:
                continue
            p = players_by_id[carrier_tid]
            if not include_tanks and p.get("is_tank"):
                continue
            fstart = int((fights_by_id.get(fid) or {}).get("startTime") or 0)
            ev_by_tid: dict[int, dict[str, Any]] = {}
            for e in b_evs:
                tid = int(e["targetID"])
                if tid not in ev_by_tid or (ev_by_tid[tid].get("x") is None and e.get("x") is not None):
                    ev_by_tid[tid] = e
            ally_dmg = sum(int(e.get("amount") or 0) for e in b_evs if int(e["targetID"]) != carrier_tid)
            dmg_txt = f"{fmt_num(ally_dmg)} dmg" if ally_dmg > 0 else "0 dmg (absorbed/resisted)"
            dist_yd = _min_ally_dist_yd(carrier_tid, ev_by_tid.get(carrier_tid) or {}, ally_ids, ev_by_tid, idx, fid, burst_ts)
            detail = f"{p['name']} splashed {len(ally_ids)}p ({dmg_txt})"
            out_events.append({
                "fight_id": fid,
                "offset_s": round((burst_ts - fstart) / 1000.0, 1),
                "ability_name": rule["name"],
                "fault_type": "debuff_splash",
                "player_id": carrier_tid,
                "player_name": p["name"],
                "player_class": p.get("class") or "",
                "role": p.get("role") or "",
                "spec": p.get("spec") or "",
                "evidence": "carrier_source",
                "primary_target": p["name"],
                "distance_yd": dist_yd,
                "victims_count": len(ally_ids),
                "raid_dmg_caused": ally_dmg,
                "victims": [players_by_id[v]["name"] for v in sorted(ally_ids)],
                "detail": detail,
            })
        out_events.sort(key=lambda e: (e["fight_id"], e["offset_s"]))
        return out_events

    if not debuff_ids:
        return []

    splash_evs = [
        ev for ev in dt_evs
        if ev.get("abilityGameID") in dmg_ids
        and ev.get("targetID") in players_by_id
        and isinstance(ev.get("fight"), int)
    ]

    # Index debuff apply -> remove durations and removedebuff events by fight
    deb_raw = [
        ev for ev in (bundle.get("events") or {}).get("debuffs") or []
        if ev.get("abilityGameID") in debuff_ids and isinstance(ev.get("fight"), int)
    ]
    deb_raw.sort(key=lambda e: (int(e["fight"]), int(e.get("timestamp") or 0)))
    last_apply: dict[tuple[int, int, int], int] = {}
    rem_by_fight: dict[int, list[tuple[dict[str, Any], float | None]]] = collections.defaultdict(list)
    for ev in deb_raw:
        fid = int(ev["fight"])
        aid = int(ev["abilityGameID"])
        tid = ev.get("targetID")
        if not isinstance(tid, int):
            continue
        ts = int(ev.get("timestamp") or 0)
        et = ev.get("type")
        if et == "applydebuff":
            last_apply[(fid, aid, tid)] = ts
        elif et == "removedebuff":
            t0 = last_apply.pop((fid, aid, tid), None)
            dur_s = round((ts - t0) / 1000.0, 1) if (t0 is not None and ts >= t0) else None
            rem_by_fight[fid].append((ev, dur_s))

    dis_by_fight: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    for ev in (bundle.get("events") or {}).get("dispels") or []:
        if ev.get("extraAbilityGameID") in debuff_ids and isinstance(ev.get("fight"), int):
            dis_by_fight[int(ev["fight"])].append(ev)

    bursts = _group_bursts_by_fight(splash_evs, window_ms=burst_ms, key_source=match_source)
    for fid, src_id, burst_ts, b_evs in bursts:
        victim_ids = {int(e["targetID"]) for e in b_evs}

        rem_cands = [
            pair for pair in (rem_by_fight.get(fid) or [])
            if (burst_ts - window_ms) <= int(pair[0].get("timestamp") or 0) <= (burst_ts + 150)
        ]
        if match_source and src_id is not None:
            src_rems = [pair for pair in rem_cands if pair[0].get("sourceID") == src_id]
            if src_rems:
                rem_cands = src_rems

        matched_rem: tuple[dict[str, Any], float | None] | None = None
        if rem_cands:
            matched_rem = min(
                rem_cands,
                key=lambda pair: (
                    0 if pair[0].get("targetID") in victim_ids else 1,
                    abs(int(pair[0].get("timestamp") or 0) - burst_ts),
                ),
            )

        dis_cands = [
            d for d in (dis_by_fight.get(fid) or [])
            if (burst_ts - window_ms) <= int(d.get("timestamp") or 0) <= (burst_ts + 150)
        ]
        matched_dis: dict[str, Any] | None = None
        if dis_cands:
            if matched_rem is not None:
                rem_tid = matched_rem[0].get("targetID")
                same_tgt = [d for d in dis_cands if d.get("targetID") == rem_tid]
                if same_tgt:
                    matched_dis = min(same_tgt, key=lambda d: abs(int(d.get("timestamp") or 0) - burst_ts))
            else:
                matched_dis = min(
                    dis_cands,
                    key=lambda d: (
                        0 if d.get("targetID") in victim_ids else 1,
                        abs(int(d.get("timestamp") or 0) - burst_ts),
                    ),
                )

        carrier_tid: int | None = None
        if matched_dis and matched_dis.get("targetID") in players_by_id:
            carrier_tid = int(matched_dis["targetID"])
        elif matched_rem and matched_rem[0].get("targetID") in players_by_id:
            carrier_tid = int(matched_rem[0]["targetID"])
        if carrier_tid is None:
            continue

        ally_ids = victim_ids - {carrier_tid}
        if not ally_ids:
            continue

        ally_dmg = sum(int(e.get("amount") or 0) for e in b_evs if int(e["targetID"]) != carrier_tid)
        dmg_txt = f"{fmt_num(ally_dmg)} dmg" if ally_dmg > 0 else "0 dmg (absorbed/resisted)"
        carrier_name = players_by_id[carrier_tid]["name"]
        dur_s = matched_rem[1] if matched_rem else None
        dur_txt = f" ({dur_s:.1f}s)" if dur_s is not None else ""

        if blame == "dispeller_or_carrier" and matched_dis and matched_dis.get("sourceID") in players_by_id:
            culprit_tid = int(matched_dis["sourceID"])
            evidence = "dispel_in_raid"
            culprit_name = players_by_id[culprit_tid]["name"]
            detail = f"{culprit_name} dispelled {debuff_lbl} on {carrier_name}{dur_txt} -> splashed {len(ally_ids)}p ({dmg_txt})"
        else:
            culprit_tid = carrier_tid
            if blame == "dispeller_or_carrier":
                evidence = "expired_in_raid"
                detail = f"{debuff_lbl} expired on {carrier_name}{dur_txt} -> splashed {len(ally_ids)}p ({dmg_txt})"
            else:
                evidence = "debuff_splash"
                detail = f"{carrier_name} splashed {len(ally_ids)}p ({dmg_txt})"

        p = players_by_id.get(culprit_tid)
        if not p:
            continue
        if not include_tanks and p.get("is_tank"):
            continue

        fstart = int((fights_by_id.get(fid) or {}).get("startTime") or 0)
        ev_by_tid = {}
        for e in b_evs:
            tid = int(e["targetID"])
            if tid not in ev_by_tid or (ev_by_tid[tid].get("x") is None and e.get("x") is not None):
                ev_by_tid[tid] = e
        dist_yd = _min_ally_dist_yd(carrier_tid, ev_by_tid.get(carrier_tid) or {}, ally_ids, ev_by_tid, idx, fid, burst_ts)

        out_events.append({
            "fight_id": fid,
            "offset_s": round((burst_ts - fstart) / 1000.0, 1),
            "ability_name": rule["name"],
            "fault_type": "debuff_splash",
            "player_id": culprit_tid,
            "player_name": p["name"],
            "player_class": p.get("class") or "",
            "role": p.get("role") or "",
            "spec": p.get("spec") or "",
            "evidence": evidence,
            "primary_target": carrier_name,
            "distance_yd": dist_yd,
            "victims_count": len(ally_ids),
            "raid_dmg_caused": ally_dmg,
            "victims": [players_by_id[v]["name"] for v in sorted(ally_ids)],
            "detail": detail,
        })

    out_events.sort(key=lambda e: (e["fight_id"], e["offset_s"]))
    return out_events


def attribute_mechanic_faults(
    bundle: dict[str, Any],
    pos_res: dict[str, Any] | None,
    rule: dict[str, Any],
) -> dict[str, Any]:
    """Run fault attribution for a single mechanic rule that carries `fault_rule`."""
    fault_rule = rule.get("fault_rule") or {}
    if not fault_rule or not pos_res or not pos_res.get("available"):
        return {"available": False}
    pos = bundle.get("positioning") or {}
    if not (pos.get("damage_taken") or []):
        return {"available": False}

    ftype = (fault_rule.get("type") or "").strip()
    if ftype == "trigger_unit_melee":
        events = _attribute_trigger_unit_melee(bundle, rule, fault_rule)
    elif ftype == "chain_jump":
        events = _attribute_chain_jump(bundle, pos_res, rule, fault_rule)
    elif ftype == "debuff_splash":
        events = _attribute_debuff_splash(bundle, pos_res, rule, fault_rule)
    else:
        return {"available": False}

    pos_fights = sorted({int(f) for f in (pos.get("fights") or [])})
    if not pos_fights:
        pos_fights = sorted({int(e["fight_id"]) for e in events})
    sampled_pulls = len(pos_fights)
    total_pulls = max(1, len(bundle.get("boss_fights") or []))
    best_fid = (
        ((bundle.get("manifest") or {}).get("best_pull") or {}).get("fight")
        or (bundle.get("encounter_meta") or {}).get("best_fight_id")
        or bundle.get("best_fight_id")
    )
    if best_fid is None:
        bf = bundle.get("best_fight")
        if isinstance(bf, dict):
            best_fid = bf.get("id")

    label_singular = (fault_rule.get("label_singular") or "").strip() or "fault"
    label_plural = (fault_rule.get("label_plural") or "").strip() or f"{label_singular}s"
    metric_unit = (fault_rule.get("metric_unit") or "").strip() or ftype
    column_label = (fault_rule.get("column_label") or "").strip() or "Faults"

    by_pid: dict[int, dict[str, Any]] = {}
    for ev in events:
        pid = int(ev["player_id"])
        rec = by_pid.get(pid)
        if rec is None:
            rec = {
                "id": pid,
                "name": ev["player_name"],
                "class": ev["player_class"],
                "role": ev["role"],
                "spec": ev["spec"],
                "fault_count": 0,
                "best_pull_faults": 0,
                "raid_dmg_caused": 0,
                "victims_total": 0,
                "_dists": [],
            }
            by_pid[pid] = rec
        rec["fault_count"] += 1
        if best_fid is not None and int(ev["fight_id"]) == int(best_fid):
            rec["best_pull_faults"] += 1
        rec["raid_dmg_caused"] += int(ev.get("raid_dmg_caused") or 0)
        rec["victims_total"] += int(ev.get("victims_count") or 0)
        if ev.get("distance_yd") is not None:
            rec["_dists"].append(float(ev["distance_yd"]))

    by_player: list[dict[str, Any]] = []
    for rec in by_pid.values():
        dists = rec.pop("_dists")
        rec["per_pull_faults"] = round(rec["fault_count"] / max(1, sampled_pulls), 2)
        rec["avg_distance_yd"] = round(sum(dists) / len(dists), 1) if dists else None
        rec["metric_label"] = format_fault_count(rec["fault_count"], label_singular, label_plural)
        by_player.append(rec)

    by_player.sort(key=lambda r: (-r["fault_count"], -r["raid_dmg_caused"], r["name"]))

    return {
        "available": True,
        "fault_type": ftype,
        "metric_unit": metric_unit,
        "label_singular": label_singular,
        "label_plural": label_plural,
        "column_label": column_label,
        "sampled_fights": pos_fights,
        "sampled_pulls": sampled_pulls,
        "total_pulls": total_pulls,
        "total_faults": len(events),
        "total_raid_dmg_caused": sum(int(e.get("raid_dmg_caused") or 0) for e in events),
        "events": events,
        "by_player": by_player,
    }
