"""Empirical + curated mechanics, positioning, priority-add, swap, dispel & interrupt analyzer."""
from __future__ import annotations

import bisect
import collections
import re
import statistics
from typing import Any

from .common import fmt_num
from . import faults as faults_mod

RANK_SUFFIX_RE = re.compile(r"\s*\(rank\s+\d+\)\s*$", re.IGNORECASE)

SELF_DAMAGE_IGNORE = {
    "dark rune",
    "demonic rune",
    "goblin sapper charge",
    "super sapper charge",
    "hellfire",
    "life tap",
    "power infusion",
}

DISPEL_SCHOOLS = {
    "Priest": "Magic/Disease",
    "Paladin": "Magic/Poison/Disease",
    "Druid": "Curse/Poison",
    "Shaman": "Poison/Disease",
    "Mage": "Curse",
}

DISPEL_MODES = ("all_capable", "controlled")

DISPEL_SCHOOL_CLASSES = {
    "Magic": {"Priest", "Paladin"},
    "Curse": {"Mage", "Druid"},
    "Poison": {"Druid", "Paladin", "Shaman"},
    "Disease": {"Priest", "Paladin", "Shaman"},
}

ELEVATED_UNAVOIDABLE_RATIO = 1.65
ELEVATED_SPREAD_RATIO = 1.75

NON_PERSONAL_MECHANIC_KINDS = frozenset({
    "raid_aoe",
    "raid_dot",
    "boss_aura",
    "dispel_drops_hazard",
    "dispel_bomb",
})

RAID_WIDE_MECHANIC_KINDS = frozenset({
    "raid_aoe",
    "raid_dot",
    "boss_aura",
})


def is_personal_avoidable_mechanic(u: dict[str, Any]) -> bool:
    """True when a flagged mechanic can be fairly attributed to individual players."""
    if not u.get("flagged"):
        return False
    if u.get("attribution_mode") == "fault":
        return True
    if u.get("classification") == "unavoidable_raid":
        return False
    if (u.get("mechanic_kind") or "").lower() in NON_PERSONAL_MECHANIC_KINDS:
        return False
    return True


def is_raid_wide_unavoidable_mechanic(u: dict[str, Any]) -> bool:
    """True for unavoidable raid-wide pulses/DoTs/auras (heal/mitigation check, not personal blame)."""
    if u.get("attribution_mode") == "fault":
        return False
    return (
        u.get("classification") == "unavoidable_raid"
        or (u.get("mechanic_kind") or "").lower() in RAID_WIDE_MECHANIC_KINDS
    )

MECHANIC_CLASSIFICATIONS = (
    "strictly_avoidable",
    "tank_only",
    "spread_positioning",
    "spread_or_mitigatable",
    "unavoidable_raid",
)

MECHANIC_KINDS = (
    "frontal_cone",
    "ground_zone",
    "chain",
    "dispel_bomb",
    "dispel_drops_hazard",
    "expire_bomb",
    "fixate_add",
    "shared_soak",
    "tank_swap",
    "interruptible",
    "raid_aoe",
    "raid_dot",
    "boss_aura",
    "targeted_hit",
)

DESCRIPTION_SOURCES = ("in-game", "guide", "inferred")
TRIGGER_EVENTS = ("on_dispel", "on_expire", "on_melee", "on_cast", "on_kill", "on_stack", "on_hit")
TRIGGER_TARGET_KINDS = ("spell", "hazard", "add", "debuff")
DISPEL_SCHOOL_TOKENS = ("Magic", "Curse", "Poison", "Disease", "Enrage")


def _is_self_dmg(name: str) -> bool:
    low = (name or "").strip().lower()
    return low in SELF_DAMAGE_IGNORE or low.startswith("hellfire") or "sapper charge" in low or "dark rune" in low or "demonic rune" in low


def _group_aoe_bursts(events: list[dict[str, Any]], burst_ms: int = 100) -> list[dict[str, Any]]:
    """Group simultaneous applydebuff events by (fight, sourceID) so AoE hits count as 1 trigger."""
    by_fs: dict[tuple[Any, Any], list[dict[str, Any]]] = collections.defaultdict(list)
    for ev in events:
        by_fs[(ev.get("fight"), ev.get("sourceID"))].append(ev)
    bursts: list[dict[str, Any]] = []
    for (fid, sid), evs in by_fs.items():
        evs.sort(key=lambda e: int(e.get("timestamp") or 0))
        cur: list[dict[str, Any]] = []
        for ev in evs:
            ts = int(ev.get("timestamp") or 0)
            if cur and ts - int(cur[-1].get("timestamp") or 0) <= burst_ms:
                cur.append(ev)
            else:
                if cur:
                    bursts.append({
                        "fight": fid,
                        "source_id": sid,
                        "timestamp": int(cur[0].get("timestamp") or 0),
                        "targets_hit": len({e.get("targetID") for e in cur}),
                    })
                cur = [ev]
        if cur:
            bursts.append({
                "fight": fid,
                "source_id": sid,
                "timestamp": int(cur[0].get("timestamp") or 0),
                "targets_hit": len({e.get("targetID") for e in cur}),
            })
    return bursts


def _merged_rules(cfg: dict[str, Any] | None, baseline: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Combine curated v2 mechanics[] (or v1 avoidable_abilities[]) with empirical baseline."""
    by_name: dict[str, dict[str, Any]] = {}
    bl_abs = (baseline or {}).get("abilities") or {}
    ignore_names = {s.strip().lower() for s in ((cfg or {}).get("ignore_abilities") or []) if s}
    ignore_ranked = bool((cfg or {}).get("ignore_ranked_player_spells"))

    # Seed from empirical baseline first
    for nm, info in bl_abs.items():
        if _is_self_dmg(nm) or nm.strip().lower() in ignore_names or (ignore_ranked and RANK_SUFFIX_RE.search(nm)):
            continue
        cls = info.get("classification") or "spread_or_mitigatable"
        by_name[nm.lower()] = {
            "name": nm,
            "ids": set(int(x) for x in (info.get("ids") or [])),
            "classification": cls,
            "applies_to": "non_tanks" if cls == "tank_only" else "all",
            "spread_yards": None,
            "how_to_fix": "",
            "fault_rule": None,
            "mechanic_kind": "",
            "description": "",
            "description_source": "",
            "triggers": [],
            "dispel": None,
            "source": "baseline",
            "base_nt_dpm": float(info.get("non_tank_dmg_per_min") or 0.0),
            "base_nt_pull": float(info.get("non_tank_dmg_per_pull") or 0.0),
            "base_tank_dpm": float(info.get("tank_dmg_per_min") or 0.0),
            "base_hit_pct": float(info.get("non_tank_players_hit_pct") or 0.0),
        }

    # Layer curated v2 mechanics[]
    for m in (cfg or {}).get("mechanics") or []:
        nm = m.get("name") or ""
        if not nm:
            continue
        key = nm.lower()
        existing = by_name.get(key) or {
            "name": nm,
            "ids": set(),
            "classification": m.get("classification", "strictly_avoidable"),
            "applies_to": m.get("applies_to", "all"),
            "spread_yards": None,
            "how_to_fix": "",
            "fault_rule": None,
            "mechanic_kind": "",
            "description": "",
            "description_source": "",
            "triggers": [],
            "dispel": None,
            "source": "curated",
            "base_nt_dpm": 0.0,
            "base_nt_pull": 0.0,
            "base_tank_dpm": 0.0,
            "base_hit_pct": 0.0,
        }
        existing["name"] = nm
        existing["ids"].update(int(x) for x in (m.get("ids") or []))
        if m.get("classification"):
            existing["classification"] = m["classification"]
        if m.get("applies_to"):
            existing["applies_to"] = m["applies_to"]
        if m.get("spread_yards"):
            existing["spread_yards"] = float(m["spread_yards"])
        if m.get("how_to_fix"):
            existing["how_to_fix"] = m["how_to_fix"]
        if isinstance(m.get("fault_rule"), dict) and m["fault_rule"].get("type"):
            existing["fault_rule"] = dict(m["fault_rule"])
        if m.get("mechanic_kind"):
            existing["mechanic_kind"] = str(m["mechanic_kind"])
        if m.get("description"):
            existing["description"] = str(m["description"])
        if m.get("description_source"):
            existing["description_source"] = str(m["description_source"])
        if isinstance(m.get("triggers"), list):
            existing["triggers"] = [dict(t) for t in m["triggers"] if isinstance(t, dict)]
        if isinstance(m.get("dispel"), dict):
            existing["dispel"] = dict(m["dispel"])
        existing["source"] = "curated+baseline" if existing["source"] == "baseline" else "curated"
        by_name[key] = existing

    # Layer legacy v1 avoidable_abilities[]
    for ab in (cfg or {}).get("avoidable_abilities") or []:
        nm = ab.get("name") or ""
        if not nm:
            continue
        key = nm.lower()
        if key in by_name and by_name[key]["source"].startswith("curated"):
            continue
        existing = by_name.get(key) or {
            "name": nm,
            "ids": set(),
            "classification": "strictly_avoidable",
            "applies_to": ab.get("applies_to", "all"),
            "spread_yards": None,
            "how_to_fix": ab.get("explanation", ""),
            "fault_rule": None,
            "mechanic_kind": "",
            "description": "",
            "description_source": "",
            "triggers": [],
            "dispel": None,
            "source": "curated",
            "base_nt_dpm": 0.0,
            "base_nt_pull": 0.0,
            "base_tank_dpm": 0.0,
            "base_hit_pct": 0.0,
        }
        existing["ids"].update(int(x) for x in (ab.get("ids") or []))
        existing["applies_to"] = ab.get("applies_to", existing["applies_to"])
        if ab.get("explanation"):
            existing["how_to_fix"] = ab["explanation"]
        if existing["classification"] not in ("strictly_avoidable", "spread_positioning", "tank_only"):
            existing["classification"] = "strictly_avoidable"
        existing["source"] = "curated+baseline" if existing["source"] == "baseline" else "curated"
        by_name[key] = existing

    return list(by_name.values())


def _compute_encounter_alive_pct(bundle: dict[str, Any]) -> dict[int, float]:
    """Compute alive percentage (0-100) per player ID across boss_fights using death events."""
    players = bundle.get("players") or []
    players_by_id = bundle.get("players_by_id") or {}
    boss_fights = bundle.get("boss_fights") or []
    if not boss_fights:
        return {int(p["id"]): 100.0 for p in players if p.get("id") is not None}
    boss_fights_by_id = {int(f["id"]): f for f in boss_fights if f.get("id") is not None}
    first_death: dict[tuple[int, int], int] = {}
    for ev in (bundle.get("events") or {}).get("deaths") or []:
        fid = ev.get("fight")
        tid = ev.get("targetID")
        if fid is None or tid is None:
            continue
        fid_i, tid_i = int(fid), int(tid)
        if fid_i in boss_fights_by_id and tid_i in players_by_id:
            ts = int(ev.get("timestamp") or 0)
            k = (fid_i, tid_i)
            if k not in first_death or ts < first_death[k]:
                first_death[k] = ts
    total_ms = sum(max(0, int(f.get("endTime") or 0) - int(f.get("startTime") or 0)) for f in boss_fights)
    if total_ms <= 0:
        return {int(p["id"]): 100.0 for p in players if p.get("id") is not None}
    out: dict[int, float] = {}
    for p in players:
        if p.get("id") is None:
            continue
        pid = int(p["id"])
        alive_ms = 0
        for f in boss_fights:
            fid_i = int(f["id"])
            fs = int(f.get("startTime") or 0)
            fe = int(f.get("endTime") or 0)
            fdur = max(0, fe - fs)
            dts = first_death.get((fid_i, pid))
            if dts is not None and fs <= dts <= fe:
                alive_ms += max(0, dts - fs)
            else:
                alive_ms += fdur
        out[pid] = round(min(100.0, max(0.0, (alive_ms / total_ms) * 100.0)), 1)
    return out


def _evaluate_dispel_rule(
    name: str,
    dids: set[int],
    too_fast: float,
    too_slow: float,
    explanation: str,
    school: str,
    on_dispel: str,
    debuffs: list[dict[str, Any]],
    dispels: list[dict[str, Any]],
    deaths: list[dict[str, Any]],
    players_by_id: dict[int, dict[str, Any]],
    *,
    mode: str = "",
    mechanic_kind: str = "",
    exclude_roles: list[str] | set[str] | None = None,
    min_apps_to_flag: int = 8,
    players: list[dict[str, Any]] | None = None,
    alive_pct_by_pid: dict[int, float] | None = None,
) -> dict[str, Any]:
    apps_ev = [
        ev for ev in debuffs
        if ev.get("abilityGameID") in dids and ev.get("type") in ("applydebuff", "applydebuffstack")
    ]
    dis_ev = [ev for ev in dispels if ev.get("extraAbilityGameID") in dids]
    deaths_ev = [ev for ev in deaths if ev.get("killingAbilityGameID") in dids]
    app_times: dict[tuple[Any, Any, Any], list[int]] = collections.defaultdict(list)
    for ev in apps_ev:
        app_times[(ev.get("fight"), ev.get("abilityGameID"), ev.get("targetID"))].append(ev["timestamp"])
    for ts_list in app_times.values():
        ts_list.sort()
    delays: list[float] = []
    fast_dispellers: collections.Counter = collections.Counter()
    all_dispellers: collections.Counter = collections.Counter()
    self_dispellers: collections.Counter = collections.Counter()
    self_dispels = 0
    for ev in dis_ev:
        sid = ev.get("sourceID")
        tid = ev.get("targetID")
        sname = players_by_id.get(sid, {}).get("name", str(sid))
        all_dispellers[sname] += 1
        if sid == tid:
            self_dispels += 1
            self_dispellers[sname] += 1
        stamps = app_times.get((ev.get("fight"), ev.get("extraAbilityGameID"), tid)) or []
        idx = bisect.bisect_right(stamps, ev["timestamp"]) - 1
        if idx >= 0:
            delay_s = (ev["timestamp"] - stamps[idx]) / 1000.0
            delays.append(delay_s)
            if delay_s < too_fast:
                fast_dispellers[sname] += 1

    # Resolve fight-aware dispel mode
    resolved_mode = str(mode or "").strip().lower()
    if resolved_mode not in DISPEL_MODES:
        if too_fast > 0 or str(mechanic_kind or "").strip().lower() in ("dispel_drops_hazard", "dispel_bomb"):
            resolved_mode = "controlled"
        else:
            resolved_mode = "all_capable"

    excl_roles_set = {"tank"} if exclude_roles is None else {str(r).strip().lower() for r in exclude_roles if r}
    elig_classes: set[str] = set()
    for tok in str(school or "").split("/"):
        elig_classes |= DISPEL_SCHOOL_CLASSES.get(tok.strip(), set())

    roster_list = players if players is not None else list(players_by_id.values())
    player_by_name: dict[str, dict[str, Any]] = {
        str(p["name"]): p for p in roster_list if p.get("name")
    }
    alive_map = alive_pct_by_pid or {}

    active_eligible: list[dict[str, Any]] = []
    active_eligible_names: set[str] = set()
    for p in roster_list:
        pname = p.get("name")
        if not pname or not p.get("class"):
            continue
        pid = p.get("id")
        alive_pct = float(alive_map.get(int(pid), 100.0)) if pid is not None else 100.0
        role_low = str(p.get("role") or "").strip().lower()
        if p["class"] in elig_classes and role_low not in excl_roles_set and alive_pct >= 35.0:
            active_eligible.append(p)
            active_eligible_names.add(pname)

    tot_elig_disp = sum(all_dispellers.get(p["name"], 0) for p in active_eligible)
    fair_share = round(tot_elig_disp / max(1, len(active_eligible)), 1) if active_eligible else 0.0
    median_delay_s = round(statistics.median(delays), 1) if delays else None
    too_fast_count = sum(1 for x in delays if x < too_fast)
    good_window_count = sum(1 for x in delays if x >= too_fast and (too_slow <= 0 or x <= too_slow))
    too_slow_count = sum(1 for x in delays if too_slow > 0 and x > too_slow)
    total_apps = len(apps_ev)
    total_disp = len(dis_ev)

    participants: list[dict[str, Any]] = []
    bozo_list: list[dict[str, Any]] = []
    low_list: list[dict[str, Any]] = []
    praise_list: list[dict[str, Any]] = []

    if resolved_mode == "all_capable":
        min_apps = max(int(min_apps_to_flag), len(active_eligible) * 2)
        instant_clean = (
            bool(active_eligible)
            and total_apps < len(active_eligible) * 3
            and total_disp >= total_apps * 0.90
            and too_slow_count == 0
            and (median_delay_s if median_delay_s is not None else 99.0) <= 2.0
        )
        evaluate_bozo = bool(active_eligible) and total_apps >= min_apps and not instant_clean

        seen_names: list[str] = []
        for p in active_eligible:
            if p["name"] not in seen_names:
                seen_names.append(p["name"])
        for nm, _c in all_dispellers.most_common():
            if nm not in seen_names:
                seen_names.append(nm)

        for nm in seen_names:
            p = player_by_name.get(nm) or {}
            pid = p.get("id")
            alive_pct = float(alive_map.get(int(pid), 100.0)) if pid is not None else None
            cnt = int(all_dispellers.get(nm, 0))
            fcnt = int(fast_dispellers.get(nm, 0))
            scnt = int(self_dispellers.get(nm, 0))
            is_elig = nm in active_eligible_names

            status = "ok"
            detail = f"{cnt} dispels" if cnt > 0 else "0 dispels"
            if is_elig and evaluate_bozo and cnt == 0:
                status = "bozo"
                detail = "0 dispels"
            elif is_elig and evaluate_bozo and cnt > 0 and fair_share >= 10.0 and cnt < fair_share * 0.20:
                status = "low"
                detail = f"{cnt} vs {fair_share:.0f} avg"
            elif cnt >= max(5, fair_share * 1.25) or (total_disp >= 8 and cnt >= 5 and (cnt / total_disp) >= 0.35):
                status = "praise"
                if total_disp >= 8 and (cnt / total_disp) >= 0.35:
                    detail = f"{cnt}/{total_disp} ({round(cnt / total_disp * 100)}%)"
                else:
                    detail = f"{cnt} dispels"

            entry = {
                "player_name": nm,
                "class": p.get("class") or "",
                "spec": p.get("spec") or "",
                "role": p.get("role") or "",
                "dispels": cnt,
                "fast_dispels": fcnt,
                "self_dispels": scnt,
                "eligible": is_elig,
                "alive_pct": alive_pct,
                "status": status,
                "detail": detail,
            }
            participants.append(entry)
            if status == "bozo":
                bozo_list.append(entry)
            elif status == "low":
                low_list.append(entry)
            elif status == "praise":
                praise_list.append(entry)
    else:
        # Controlled mode: never flag 0-dispellers; only inspect players who dispelled.
        for nm, cnt_raw in all_dispellers.most_common():
            cnt = int(cnt_raw)
            if cnt <= 0:
                continue
            p = player_by_name.get(nm) or {}
            pid = p.get("id")
            alive_pct = float(alive_map.get(int(pid), 100.0)) if pid is not None else None
            fcnt = int(fast_dispellers.get(nm, 0))
            scnt = int(self_dispellers.get(nm, 0))
            is_elig = nm in active_eligible_names

            status = "ok"
            detail = f"{cnt} dispels"
            if fcnt >= 2 or (fcnt >= 1 and (fcnt / max(1, cnt)) >= 0.20):
                status = "bozo"
                detail = f"{fcnt}x <{too_fast:g}s"
            elif cnt >= 5 and (fcnt == 0 or (cnt >= 15 and (fcnt / cnt) <= 0.05)):
                status = "praise"
                if fcnt == 0:
                    detail = f"{cnt} clean"
                else:
                    detail = f"{cnt} ({round((1.0 - fcnt / cnt) * 100)}% clean)"

            entry = {
                "player_name": nm,
                "class": p.get("class") or "",
                "spec": p.get("spec") or "",
                "role": p.get("role") or "",
                "dispels": cnt,
                "fast_dispels": fcnt,
                "self_dispels": scnt,
                "eligible": is_elig,
                "alive_pct": alive_pct,
                "status": status,
                "detail": detail,
            }
            participants.append(entry)
            if status == "bozo":
                bozo_list.append(entry)
            elif status == "praise":
                praise_list.append(entry)

    # Sort participants: dispels desc, then bozo/low/ok, then name
    status_ord = {"bozo": 0, "low": 1, "praise": 2, "ok": 3}
    participants.sort(key=lambda e: (-e["dispels"], status_ord.get(e["status"], 9), e["player_name"].lower()))
    praise_list.sort(key=lambda e: (-e["dispels"], e["player_name"].lower()))
    bozo_list.sort(key=lambda e: (-e["fast_dispels"], e["player_name"].lower()))
    low_list.sort(key=lambda e: (e["dispels"], e["player_name"].lower()))

    return {
        "ability": name,
        "ids": sorted(dids),
        "school": school,
        "mode": resolved_mode,
        "on_dispel": on_dispel,
        "explanation": explanation,
        "applications": total_apps,
        "dispels": total_disp,
        "self_dispels": self_dispels,
        "deaths": len(deaths_ev),
        "too_fast_s": too_fast,
        "too_slow_s": too_slow,
        "median_delay_s": median_delay_s,
        "too_fast_count": too_fast_count,
        "good_window_count": good_window_count,
        "too_slow_count": too_slow_count,
        "eligible_count": len(active_eligible),
        "fair_share": fair_share,
        "dispellers": all_dispellers.most_common(),
        "fast_dispellers": fast_dispellers.most_common(),
        "participants": participants,
        "bozo_list": bozo_list,
        "low_list": low_list,
        "praise_list": praise_list,
    }


def analyze(bundle: dict[str, Any], pos_res: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = bundle.get("encounter_cfg")
    baseline = bundle.get("encounter_baseline")
    players_by_id = bundle["players_by_id"]
    dt_all = bundle["tables"]["damagetaken"]
    dt_best = {e["id"]: e for e in bundle["best_pull"]["damagetaken"] if "id" in e}
    total_pulls = max(1, len(bundle["boss_fights"]))
    total_boss_min = max(0.1, bundle["total_boss_ms"] / 60_000.0)
    clumps_by_ab = (pos_res or {}).get("clumps_by_ability") or {}
    boss_dist_by_ab = (pos_res or {}).get("boss_distances") or {}

    rules = _merged_rules(cfg, baseline)
    has_rules = bool(cfg or baseline)

    # Index damage taken per ability (split tank vs non-tank)
    ab_dmg: dict[str, dict[str, Any]] = {}
    def _ensure(nm: str) -> dict[str, Any]:
        return ab_dmg.setdefault(nm, {
            "name": nm,
            "ids": set(),
            "tank_dmg": 0,
            "nt_dmg": 0,
            "offenders": {},
            "best_offenders": {},
        })

    ignore_names = {s.strip().lower() for s in ((cfg or {}).get("ignore_abilities") or []) if s}
    ignore_ranked = bool((cfg or {}).get("ignore_ranked_player_spells"))

    for e in dt_all:
        pid = e.get("id")
        p = players_by_id.get(pid)
        if not p:
            continue
        for a in e.get("abilities") or []:
            nm = a.get("name") or "?"
            if nm == "Melee" or _is_self_dmg(nm) or nm.strip().lower() in ignore_names or (ignore_ranked and RANK_SUFFIX_RE.search(nm)):
                continue
            amt = int(a.get("total") or 0)
            if amt <= 0:
                continue
            slot = _ensure(nm)
            if a.get("guid"):
                slot["ids"].add(int(a["guid"]))
            if p["is_tank"]:
                slot["tank_dmg"] += amt
            else:
                slot["nt_dmg"] += amt
                slot["offenders"][pid] = slot["offenders"].get(pid, 0) + amt

    for e in dt_best.values():
        pid = e.get("id")
        p = players_by_id.get(pid)
        if not p or p["is_tank"]:
            continue
        for a in e.get("abilities") or []:
            nm = a.get("name") or "?"
            amt = int(a.get("total") or 0)
            if amt > 0 and nm in ab_dmg:
                ab_dmg[nm]["best_offenders"][pid] = ab_dmg[nm]["best_offenders"].get(pid, 0) + amt

    avoidable_sections: list[dict[str, Any]] = []
    unified_rows: list[dict[str, Any]] = []
    unavoidable_summary: list[dict[str, Any]] = []

    if has_rules:
        seen_names: set[str] = set()
        for r in rules:
            rname = r["name"]
            rids = r["ids"]
            matched_data = None
            for anm, data in ab_dmg.items():
                if anm.lower() == rname.lower() or (rids & data["ids"]):
                    matched_data = data
                    seen_names.add(anm.lower())
                    break
            if not matched_data:
                continue

            nt_dmg = matched_data["nt_dmg"]
            tank_dmg = matched_data["tank_dmg"]
            applies = r["applies_to"]
            cls = r["classification"]
            relevant_dmg = nt_dmg if applies == "non_tanks" else (nt_dmg + tank_dmg)
            our_nt_dpm = nt_dmg / total_boss_min
            base_nt_dpm = r["base_nt_dpm"]
            ratio = (our_nt_dpm / base_nt_dpm) if base_nt_dpm >= 150.0 else (None if nt_dmg < 1000 else float("inf"))

            # Determine objective label
            is_flag = False
            label = "UNAVOIDABLE"
            if cls == "strictly_avoidable":
                label = "AVOIDABLE"
                is_flag = relevant_dmg >= 1000
            elif cls == "tank_only":
                label = "TANK ONLY (NT HIT)" if nt_dmg >= 1000 else "TANK ONLY"
                is_flag = nt_dmg >= 1000
            elif cls == "spread_positioning":
                label = "SPREAD / POS"
                is_flag = nt_dmg >= 2000 or (ratio is not None and ratio >= 1.4)
            elif cls == "unavoidable_raid":
                if ratio is not None and ratio != float("inf") and ratio >= ELEVATED_UNAVOIDABLE_RATIO:
                    label = f"ELEVATED ({ratio:.1f}x)"
                    is_flag = True
                else:
                    label = "UNAVOIDABLE"
                    is_flag = False
            else:  # spread_or_mitigatable
                if ratio is not None and (ratio == float("inf") or ratio >= ELEVATED_SPREAD_RATIO):
                    label = "ELEVATED (NEW)" if ratio == float("inf") else f"ELEVATED ({ratio:.1f}x)"
                    is_flag = True
                elif clumps_by_ab.get(rname):
                    label = "SPREAD / POS"
                    is_flag = True
                else:
                    label = "MITIGATABLE"
                    is_flag = False

            # Fault attribution (optional schema-driven rule, e.g. trigger_unit_melee / chain_jump)
            attribution_mode = "damage_taken"
            fault_type = ""
            fault_unit = ""
            fault_label_singular = ""
            fault_label_plural = ""
            fault_count_total = 0
            attributed_pulls = total_pulls
            fault_events: list[dict[str, Any]] = []
            off_list: list[dict[str, Any]] = []

            if r.get("fault_rule"):
                fault_res = faults_mod.attribute_mechanic_faults(bundle, pos_res, r)
                if fault_res.get("available") and (
                    fault_res.get("total_faults", 0) > 0 or fault_res.get("sampled_pulls", 0) >= total_pulls
                ):
                    attribution_mode = "fault"
                    fault_type = fault_res["fault_type"]
                    fault_unit = fault_res["metric_unit"]
                    fault_label_singular = fault_res["label_singular"]
                    fault_label_plural = fault_res["label_plural"]
                    fault_count_total = int(fault_res["total_faults"])
                    attributed_pulls = int(fault_res["sampled_pulls"])
                    fault_events = list(fault_res["events"])
                    for bp in fault_res["by_player"]:
                        off_list.append({
                            "id": bp["id"],
                            "name": bp["name"],
                            "class": bp["class"],
                            "role": bp["role"],
                            "spec": bp["spec"],
                            "total": int(bp["raid_dmg_caused"]),
                            "per_pull": round(int(bp["raid_dmg_caused"]) / max(1, attributed_pulls)),
                            "best_pull": int(bp["best_pull_faults"]),
                            "attribution_mode": "fault",
                            "fault_count": int(bp["fault_count"]),
                            "per_pull_faults": float(bp["per_pull_faults"]),
                            "best_pull_faults": int(bp["best_pull_faults"]),
                            "raid_dmg_caused": int(bp["raid_dmg_caused"]),
                            "victims_total": int(bp["victims_total"]),
                            "avg_distance_yd": bp["avg_distance_yd"],
                            "metric_label": bp["metric_label"],
                        })
                    if fault_count_total > 0 and not is_flag:
                        is_flag = True
                        if label in ("MITIGATABLE", "UNAVOIDABLE"):
                            label = "FAULT"
                    elif fault_count_total == 0:
                        is_flag = False

            if attribution_mode != "fault":
                # Build offender rows (non-tanks unless applies_to == "all" and strictly_avoidable)
                for pid, amt in sorted(matched_data["offenders"].items(), key=lambda x: -x[1]):
                    p = players_by_id.get(pid)
                    if not p:
                        continue
                    off_list.append({
                        "id": pid,
                        "name": p["name"],
                        "role": p["role"],
                        "spec": p["spec"],
                        "total": amt,
                        "per_pull": round(amt / total_pulls),
                        "best_pull": matched_data["best_offenders"].get(pid, 0),
                        "attribution_mode": "damage_taken",
                        "fault_count": 0,
                        "per_pull_faults": 0.0,
                        "best_pull_faults": 0,
                        "raid_dmg_caused": 0,
                        "victims_total": 0,
                        "avg_distance_yd": None,
                        "metric_label": "",
                    })

            clumps = clumps_by_ab.get(rname) or []
            pos_note = ""
            if clumps:
                worst = clumps[0]
                pos_note = f"{len(clumps)} clump(s), closest {worst['min_dist_yd']} yd (#{worst['fight']}, {worst['player_count']}p @{worst['offset_s']}s)"
            elif rname in boss_dist_by_ab:
                bd = boss_dist_by_ab[rname]
                pos_note = f"boss dist med {bd['median_yd']} yd (min {bd['min_yd']})"

            urow = {
                "ability": rname,
                "label": label,
                "classification": cls,
                "mechanic_kind": r.get("mechanic_kind", ""),
                "dispel": r.get("dispel"),
                "applies_to": applies,
                "spread_yards": r["spread_yards"],
                "base_nt_dpm": round(base_nt_dpm),
                "our_nt_dpm": round(our_nt_dpm),
                "ratio": None if ratio is None else (99.0 if ratio == float("inf") else round(ratio, 2)),
                "ratio_is_inf": ratio == float("inf"),
                "total_raid_dmg": relevant_dmg,
                "nt_dmg": nt_dmg,
                "tank_dmg": tank_dmg,
                "flagged": is_flag,
                "pos_note": pos_note,
                "clumps": clumps[:5],
                "offenders": off_list,
                "how_to_fix": r["how_to_fix"],
                "source": r["source"],
                "attribution_mode": attribution_mode,
                "fault_type": fault_type,
                "fault_unit": fault_unit,
                "fault_label_singular": fault_label_singular,
                "fault_label_plural": fault_label_plural,
                "fault_count_total": fault_count_total,
                "attributed_pulls": attributed_pulls,
                "total_pulls": total_pulls,
                "fault_events": fault_events,
            }
            unified_rows.append(urow)
            if is_flag:
                avoidable_sections.append({
                    "ability": rname,
                    "label": label,
                    "applies_to": applies,
                    "explanation": r["how_to_fix"] or (
                        f"Empirical Top-Clean baseline: {fmt_num(base_nt_dpm)}/min vs our {fmt_num(our_nt_dpm)}/min"
                    ),
                    "total_raid_dmg": relevant_dmg,
                    "ratio": urow["ratio"],
                    "pos_note": pos_note,
                    "offenders": off_list,
                })
            elif cls == "unavoidable_raid":
                unavoidable_summary.append(urow)

        # Also surface any high-damage non-tank abilities NOT in baseline/curated (e.g. new boss spell)
        for anm, data in sorted(ab_dmg.items(), key=lambda x: -x[1]["nt_dmg"]):
            if anm.lower() in seen_names or data["nt_dmg"] < 15_000:
                continue
            off_list = [
                {
                    "id": pid,
                    "name": players_by_id[pid]["name"],
                    "role": players_by_id[pid]["role"],
                    "spec": players_by_id[pid]["spec"],
                    "total": amt,
                    "per_pull": round(amt / total_pulls),
                    "best_pull": data["best_offenders"].get(pid, 0),
                }
                for pid, amt in sorted(data["offenders"].items(), key=lambda x: -x[1])
                if pid in players_by_id
            ]
            unified_rows.append({
                "ability": anm,
                "label": "UNCLASSIFIED",
                "classification": "unclassified",
                "mechanic_kind": "",
                "dispel": None,
                "applies_to": "non_tanks",
                "spread_yards": None,
                "base_nt_dpm": 0,
                "our_nt_dpm": round(data["nt_dmg"] / total_boss_min),
                "ratio": None,
                "ratio_is_inf": False,
                "total_raid_dmg": data["nt_dmg"],
                "nt_dmg": data["nt_dmg"],
                "tank_dmg": data["tank_dmg"],
                "flagged": False,
                "pos_note": "",
                "clumps": [],
                "offenders": off_list,
                "how_to_fix": "",
                "source": "none",
            })

        avoidable_sections.sort(key=lambda x: (0 if "AVOIDABLE" in x["label"] or "TANK ONLY" in x["label"] else (1 if "SPREAD" in x["label"] else 2), -x["total_raid_dmg"]))
        unified_rows.sort(key=lambda x: (0 if x["flagged"] else 1, -(x["ratio"] or 0), -x["nt_dmg"]))
    else:
        # NO curated config AND NO baseline — NEVER call it avoidable!
        for anm, data in sorted(ab_dmg.items(), key=lambda x: -x[1]["nt_dmg"])[:6]:
            if data["nt_dmg"] <= 0:
                continue
            off_list = [
                {
                    "id": pid,
                    "name": players_by_id[pid]["name"],
                    "role": players_by_id[pid]["role"],
                    "spec": players_by_id[pid]["spec"],
                    "total": amt,
                    "per_pull": round(amt / total_pulls),
                    "best_pull": data["best_offenders"].get(pid, 0),
                }
                for pid, amt in sorted(data["offenders"].items(), key=lambda x: -x[1])
                if pid in players_by_id
            ]
            unified_rows.append({
                "ability": anm,
                "label": "UNCLASSIFIED",
                "classification": "unclassified",
                "mechanic_kind": "",
                "dispel": None,
                "applies_to": "non_tanks (unclassified)",
                "spread_yards": None,
                "base_nt_dpm": 0,
                "our_nt_dpm": round(data["nt_dmg"] / total_boss_min),
                "ratio": None,
                "ratio_is_inf": False,
                "total_raid_dmg": data["nt_dmg"],
                "nt_dmg": data["nt_dmg"],
                "tank_dmg": data["tank_dmg"],
                "flagged": False,
                "pos_note": "",
                "clumps": [],
                "offenders": off_list,
                "how_to_fix": "Run discover_encounter.py to classify against top clean kills.",
                "source": "none",
            })

    debuffs = bundle["events"]["debuffs"]
    dispels = bundle["events"]["dispels"]
    deaths = bundle["events"]["deaths"]

    # Tank swap debuff stack check + armor-shred verification from positioning.py
    tank_swap_out = None
    shred_data = (pos_res or {}).get("tank_armor_shred") or []
    shred_flagged = [t for t in shred_data if t.get("shredded_hits", 0) > 0]
    if (cfg and cfg.get("tank_swap_debuff")) or shred_flagged:
        ts = (cfg or {}).get("tank_swap_debuff") or {}
        ts_id = ts.get("id")
        max_safe = int(ts.get("max_safe_stacks", 1))
        over_stacks = []
        non_tank_hits = collections.Counter()
        if ts_id:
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
            for (fid, tid), stk in sorted(max_by_pull_player.items()):
                p = players_by_id.get(tid)
                if not p:
                    continue
                if p["is_tank"] and stk > max_safe:
                    over_stacks.append({"fight": fid, "player": p["name"], "max_stacks": stk})
                elif not p["is_tank"]:
                    non_tank_hits[p["name"]] += 1
        tank_swap_out = {
            "ability": ts.get("name") or "Armor-Shred Swap",
            "max_safe_stacks": max_safe,
            "explanation": ts.get("explanation", "Tanks took boss melee while armor was shredded below 45% of baseline."),
            "over_stack_instances": over_stacks,
            "non_tank_pulls_hit": non_tank_hits.most_common(),
            "armor_shred": shred_flagged,
        }

    # Dispel discipline checks: per-mechanic dispel rules (lifts 1-per-boss cap) + legacy fallback
    alive_pct_by_pid = _compute_encounter_alive_pct(bundle)
    enc_players = bundle.get("players") or list(players_by_id.values())
    dispels_out: list[dict[str, Any]] = []
    covered_dispel_ids: set[int] = set()
    for m in ((cfg or {}).get("mechanics") or []):
        dspec = m.get("dispel")
        if not isinstance(dspec, dict):
            continue
        raw_ids = dspec.get("ids") if dspec.get("ids") is not None else (m.get("ids") or [])
        dids = {int(x) for x in raw_ids}
        if not dids:
            continue
        dispels_out.append(_evaluate_dispel_rule(
            name=str(m.get("name") or ""),
            dids=dids,
            too_fast=float(dspec.get("too_fast_s", 0.0)),
            too_slow=float(dspec.get("too_slow_s", 8.0)),
            explanation=str(dspec.get("on_dispel") or m.get("how_to_fix") or ""),
            school=str(dspec.get("school") or ""),
            on_dispel=str(dspec.get("on_dispel") or ""),
            debuffs=debuffs,
            dispels=dispels,
            deaths=deaths,
            players_by_id=players_by_id,
            mode=str(dspec.get("mode") or ""),
            mechanic_kind=str(m.get("mechanic_kind") or ""),
            exclude_roles=dspec.get("exclude_roles"),
            min_apps_to_flag=int(dspec.get("min_apps_to_flag", 8)),
            players=enc_players,
            alive_pct_by_pid=alive_pct_by_pid,
        ))
        covered_dispel_ids.update(dids)

    legacy_dispel = None
    if cfg and cfg.get("dispel_mechanic"):
        dm = cfg["dispel_mechanic"]
        dids = {int(x) for x in (dm.get("ids") or [])}
        if dm.get("id") is not None:
            dids.add(int(dm["id"]))
        legacy_dispel = _evaluate_dispel_rule(
            name=str(dm["name"]),
            dids=dids,
            too_fast=float(dm.get("too_fast_s", 2.0)),
            too_slow=float(dm.get("too_slow_s", 8.0)),
            explanation=str(dm.get("explanation", "")),
            school=str(dm.get("school") or ""),
            on_dispel=str(dm.get("on_dispel") or ""),
            debuffs=debuffs,
            dispels=dispels,
            deaths=deaths,
            players_by_id=players_by_id,
            mode=str(dm.get("mode") or ""),
            exclude_roles=dm.get("exclude_roles"),
            min_apps_to_flag=int(dm.get("min_apps_to_flag", 8)),
            players=enc_players,
            alive_pct_by_pid=alive_pct_by_pid,
        )
        if dids - covered_dispel_ids:
            dispels_out.append(legacy_dispel)

    dispel_out = legacy_dispel
    if dispel_out is None and dispels_out:
        dispel_out = next(
            (d for d in dispels_out if d["applications"] > 0 or d["dispels"] > 0),
            dispels_out[0],
        )

    # Stacking penalty debuff (with AoE burst grouping)
    penalty_out = None
    if cfg and cfg.get("stacking_penalty_debuff"):
        sp = cfg["stacking_penalty_debuff"]
        sp_id = sp["id"]
        counts = collections.Counter()
        max_stacks = collections.Counter()
        apply_evs = []
        for ev in debuffs:
            if ev.get("abilityGameID") != sp_id:
                continue
            tid = ev.get("targetID")
            if tid not in players_by_id:
                continue
            pname = players_by_id[tid]["name"]
            if ev.get("type") in ("applydebuff", "applydebuffstack"):
                counts[pname] += 1
                apply_evs.append(ev)
                stk = int(ev.get("stack") or 1)
                if stk > max_stacks[pname]:
                    max_stacks[pname] = stk
        bursts = _group_aoe_bursts(apply_evs, burst_ms=100)
        penalty_out = {
            "ability": sp["name"],
            "explanation": sp.get("explanation", ""),
            "total_applications": sum(counts.values()),
            "trigger_bursts": len(bursts),
            "by_player": [
                {"name": nm, "applications": cnt, "max_stacks": max_stacks[nm]}
                for nm, cnt in counts.most_common()
            ],
        }

    # Priority-Add Target-Switch summary
    priority_adds_out: list[dict[str, Any]] = []
    add_sw = bundle.get("add_switches") or {}
    for add in add_sw.get("adds") or []:
        rows_p = []
        for pid_s, info in (add.get("by_player") or {}).items():
            pid = int(pid_s)
            p = players_by_id.get(pid)
            if not p:
                continue
            rows_p.append({
                "id": pid,
                "name": p["name"],
                "role": p["role"],
                "spec": p["spec"],
                "delay_s": info.get("delay_s"),
                "total_dmg": int(info.get("total_dmg") or 0),
                "hits": int(info.get("hits") or 0),
            })
        rows_p.sort(key=lambda x: (-x["total_dmg"], x["delay_s"] or 999))
        priority_adds_out.append({
            "add_name": add.get("add_name"),
            "share_pct": add.get("share_pct"),
            "active_s": add.get("active_s"),
            "total_dmg": add.get("total_dmg"),
            "fight": add_sw.get("fight"),
            "players": rows_p,
        })

    # Expected interrupts summary
    interrupts_out: list[dict[str, Any]] = []
    exp_int = (cfg or {}).get("expected_interrupts") or (baseline or {}).get("interrupted_abilities") or []
    int_tbl = bundle["tables"].get("interrupts") or []
    int_counts: collections.Counter = collections.Counter()
    for e in int_tbl:
        for ab in e.get("abilities") or []:
            int_counts[ab.get("name") or "?"] += int(ab.get("total") or 0)
    for ei in exp_int:
        nm = ei.get("name") or ""
        if not nm:
            continue
        base_avg = float(ei.get("avg_per_pull") or 0.0)
        our_avg = int_counts[nm] / total_pulls
        interrupts_out.append({
            "name": nm,
            "base_per_pull": round(base_avg, 1),
            "our_per_pull": round(our_avg, 1),
            "total": int_counts[nm],
        })

    return {
        "encounter_name": (cfg or baseline or {}).get("name") or (baseline or {}).get("encounter_name"),
        "has_config": bool(cfg),
        "has_baseline": bool(baseline),
        "baseline_samples": (baseline or {}).get("sample_count", 0),
        "analysis_notes": (cfg or {}).get("analysis_notes", []),
        "unified": unified_rows,
        "avoidable": avoidable_sections,
        "unavoidable_summary": unavoidable_summary,
        "tank_swap": tank_swap_out,
        "dispel": dispel_out,
        "dispels": dispels_out,
        "penalty_debuff": penalty_out,
        "priority_adds": priority_adds_out,
        "interrupts": interrupts_out,
        "has_positioning": bool((pos_res or {}).get("available")),
    }


def render_markdown(res: dict[str, Any]) -> str:
    lines = ["### Mechanics & Positioning\n"]
    if res.get("analysis_notes"):
        for note in res["analysis_notes"]:
            lines.append(f"- {note}")
        lines.append("")

    if not res["has_baseline"] and not res["has_config"]:
        lines.append("> No curated config or empirical baseline yet — table shows **unclassified** non-melee damage taken (not confirmed avoidable).\n")

    if res["unified"]:
        lines.append("| Mechanic | Type | Clean NT/m | Our NT/m | Ratio | Total Dmg | Top Non-Tank Offenders / Pos |")
        lines.append("|---|---|---:|---:|---:|---:|---|")
        for r in res["unified"]:
            if not r["flagged"] and r["classification"] == "unavoidable_raid":
                continue
            b_s = fmt_num(r["base_nt_dpm"]) if r["base_nt_dpm"] else "-"
            ratio_s = "NEW!" if r["ratio_is_inf"] else (f"{r['ratio']:.1f}x" if r["ratio"] is not None else "-")
            if r.get("attribution_mode") == "fault":
                total_s = faults_mod.format_fault_count(
                    int(r.get("fault_count_total") or 0),
                    r.get("fault_label_singular") or "",
                    r.get("fault_label_plural") or "",
                )
                ap = int(r.get("attributed_pulls") or 0)
                tp = int(r.get("total_pulls") or 0)
                if ap and tp and ap < tp:
                    total_s = f"{total_s} ({ap}/{tp}p)"
                top3 = ", ".join(
                    f"{o['name']} ({o['metric_label']})" if o.get("metric_label") else f"{o['name']} ({fmt_num(o['total'])})"
                    for o in r["offenders"][:3]
                )
            else:
                total_s = fmt_num(r["total_raid_dmg"])
                top3 = ", ".join(f"{o['name']} ({fmt_num(o['total'])})" for o in r["offenders"][:3])
            if r["pos_note"]:
                top3 = f"{r['pos_note']}" + (f" · {top3}" if top3 else "")
            lines.append(
                f"| {r['ability']} | {r['label']} | {b_s} | {fmt_num(r['our_nt_dpm'])} | {ratio_s} | {total_s} | {top3 or '-'} |"
            )
        if res["unavoidable_summary"]:
            un_bits = ", ".join(
                f"{u['ability']} ({u['ratio']:.1f}x)" if u["ratio"] is not None else u["ability"]
                for u in res["unavoidable_summary"]
            )
            lines.append(f"\n*Normal raid-wide unavoidable (within Top-Clean baseline):* {un_bits}")
        lines.append("")

    # Priority Add target-switch table
    for add in res.get("priority_adds") or []:
        lines.append(f"#### Priority Add Switch: {add['add_name']} (Fight #{add['fight']} · {add['share_pct']}% dmg · {add['active_s']}s active)\n")
        lines.append("| Player | Spec | Switch Delay | Damage | Hits |")
        lines.append("|---|---|---:|---:|---:|")
        for p in add["players"][:10]:
            d_s = f"{p['delay_s']:.1f}s" if p["delay_s"] is not None else "-"
            lines.append(f"| {p['name']} | {p['spec']} | {d_s} | {fmt_num(p['total_dmg'])} | {p['hits']} |")
        lines.append("")

    # Tank swap / armor shred verification
    if res.get("tank_swap"):
        ts = res["tank_swap"]
        lines.append(f"#### Tank Swap & Armor Shred: {ts['ability']}\n")
        if ts.get("armor_shred"):
            lines.append("| Tank | Base Armor | Shredded Melee Hits | Shredded Dmg | Min Armor | Fights |")
            lines.append("|---|---:|---:|---:|---:|---|")
            for t in ts["armor_shred"]:
                f_s = ", ".join(f"#{fid}({d['hits']}x)" for fid, d in list(t["by_fight"].items())[:5])
                lines.append(
                    f"| {t['name']} | {fmt_num(t['baseline_armor'])} | **{t['shredded_hits']}/{t['total_melee_hits']}** | "
                    f"{fmt_num(t['shredded_dmg'])} | {fmt_num(t['worst_armor'] or 0)} | {f_s} |"
                )
            lines.append("")
        if ts["over_stack_instances"]:
            lines.append(
                f"- **Over-stacks (>{ts['max_safe_stacks']}):** "
                + ", ".join(f"#{x['fight']} {x['player']} ({x['max_stacks']})" for x in ts["over_stack_instances"][:8])
            )
        if ts["non_tank_pulls_hit"]:
            lines.append(
                "- **Non-tanks hit:** "
                + ", ".join(f"{nm} ({cnt} pulls)" for nm, cnt in ts["non_tank_pulls_hit"][:8])
            )
        if not ts.get("armor_shred") and not ts["over_stack_instances"] and not ts["non_tank_pulls_hit"]:
            lines.append(f"- Clean tank swaps (0 over-stacks >{ts['max_safe_stacks']}).")
        lines.append("")

    active_dispels = [
        d for d in (res.get("dispels") or [])
        if d.get("applications", 0) > 0 or d.get("dispels", 0) > 0
    ]
    if not active_dispels and res.get("dispel"):
        active_dispels = [res["dispel"]]
    for dm in active_dispels:
        hdr_extra = f" [{dm['school']}]" if dm.get("school") else ""
        mode_lbl = "Controlled" if dm.get("mode") == "controlled" else "All Capable"
        lines.append(f"#### Dispel Discipline: {dm['ability']}{hdr_extra} ({mode_lbl})\n")
        if dm.get("on_dispel"):
            lines.append(f"- On dispel: {dm['on_dispel']}")
        lines.append(f"- Apps: **{dm['applications']}** · Dispels: **{dm['dispels']}** (self: {dm['self_dispels']}) · Deaths: **{dm['deaths']}**")
        if dm["median_delay_s"] is not None:
            lines.append(
                f"- Timing: median **{dm['median_delay_s']}s** · too fast (<{dm['too_fast_s']}s): **{dm['too_fast_count']}** · "
                f"ideal: **{dm['good_window_count']}** · slow (>{dm['too_slow_s']}s): **{dm['too_slow_count']}**"
            )
        if dm.get("praise_list"):
            lines.append("- Standout dispellers: " + ", ".join(f"{e['player_name']} ({e['detail']})" for e in dm["praise_list"][:6]))
        if dm.get("bozo_list"):
            lines.append("- Bozo list: " + ", ".join(f"{e['player_name']} ({e['detail']})" for e in dm["bozo_list"][:8]))
        if dm.get("low_list"):
            lines.append("- Low participation: " + ", ".join(f"{e['player_name']} ({e['detail']})" for e in dm["low_list"][:6]))
        if dm["fast_dispellers"] and not dm.get("bozo_list"):
            lines.append("- Instant dispellers: " + ", ".join(f"{n} ({c})" for n, c in dm["fast_dispellers"][:6]))
        lines.append("")

    if res.get("penalty_debuff"):
        pd = res["penalty_debuff"]
        lines.append(f"#### Floor Penalty: {pd['ability']} ({pd['total_applications']} apps, {pd.get('trigger_bursts', 0)} bursts)\n")
        lines.append(
            "- Top: " + ", ".join(f"{r['name']} ({r['applications']}x, max {r['max_stacks']})" for r in pd["by_player"][:8])
        )
        lines.append("")

    if res.get("interrupts"):
        lines.append("| Interruptible | Clean Avg/Pull | Our Avg/Pull | Total |")
        lines.append("|---|---:|---:|---:|")
        for it in res["interrupts"]:
            lines.append(f"| {it['name']} | {it['base_per_pull']:.1f} | {it['our_per_pull']:.1f} | {it['total']} |")
        lines.append("")

    return "\n".join(lines)
