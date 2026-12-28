#!/usr/bin/env python3
"""Empirically discover encounter baselines from top clean WCL kills.

Compares top 0-death execution-ranked kills on forever.warcraftlogs.com to
objectively classify every boss ability as tank_only, strictly_avoidable,
unavoidable_raid, or spread_or_mitigatable — plus priority adds, dispels, and
interrupts — so reports never guess what "avoidable" means.

Usage:
  python3 scripts/discover_encounter.py --report ZwGK8Ba6CNmJxYWv [--samples 6] [--write-stub]
  python3 scripts/discover_encounter.py --encounter 3490,3491 [--samples 6]
  python3 scripts/discover_encounter.py --probe-links --report LaRBjCkPzcYJXM43 [--encounter 3341] [--window-ms 5000]
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import glob
import json
import os
import re
import statistics
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
import wcl  # noqa: E402

IGNORE_ABILITIES = {
    "melee",
    "dark rune",
    "demonic rune",
    "goblin sapper charge",
    "super sapper charge",
    "hellfire",
    "life tap",
    "power infusion",
    "sacrifice",
    "bloodrage",
    "shadow word: death",
    "unknown",
}

SAMPLE_Q = """query($c: String!, $f: [Int]) {
  reportData {
    report(code: $c) {
      pd: playerDetails(fightIDs: $f, includeCombatantInfo: false)
      dt_src: table(dataType: DamageTaken, fightIDs: $f, hostilityType: Friendlies)
      dt_ab: table(dataType: DamageTaken, fightIDs: $f, hostilityType: Friendlies, viewBy: Ability)
      dd_tgt: table(dataType: DamageDone, fightIDs: $f, hostilityType: Friendlies, viewBy: Target)
      dispels: table(dataType: Dispels, fightIDs: $f, hostilityType: Friendlies)
      interrupts: table(dataType: Interrupts, fightIDs: $f, hostilityType: Friendlies)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""


def classify_ability(
    tank_share_pct: float,
    non_tank_dmg_per_pull: float,
    non_tank_players_hit_pct: float,
) -> str:
    """Pure classification rule used both live and in unit tests."""
    if tank_share_pct >= 88.0 and non_tank_dmg_per_pull < 2000.0:
        return "tank_only"
    if non_tank_dmg_per_pull < 1800.0 and non_tank_players_hit_pct < 25.0:
        return "strictly_avoidable"
    if non_tank_players_hit_pct >= 70.0:
        return "unavoidable_raid"
    return "spread_or_mitigatable"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (name or "encounter").lower()).strip("-") or "encounter"


def _encounters_from_report(code: str) -> list[int]:
    mpath = os.path.join(ROOT, "data", code, "manifest.json")
    with open(mpath, encoding="utf-8") as fh:
        m = json.load(fh)
    return sorted({int(e["id"]) for e in m.get("encounters", []) if e.get("id")})


def _ignored(name: str) -> bool:
    low = (name or "").strip().lower()
    return low in IGNORE_ABILITIES or low.startswith("hellfire") or "sapper charge" in low


def _aggregate_samples(
    encounter_id: int,
    encounter_name: str,
    samples: list[dict[str, Any]],
) -> dict[str, Any]:
    """Aggregate fetched sample kills into an empirical baseline JSON document."""
    n = max(1, len(samples))
    durations_s = [s["duration_s"] for s in samples if s["duration_s"] > 0]
    med_dur_s = round(statistics.median(durations_s), 1) if durations_s else 0.0

    # Per-ability accumulators
    ab_ids: dict[str, set[int]] = collections.defaultdict(set)
    ab_schools: dict[str, set[Any]] = collections.defaultdict(set)
    ab_tank_dmg: dict[str, list[float]] = collections.defaultdict(list)
    ab_nt_dmg: dict[str, list[float]] = collections.defaultdict(list)
    ab_nt_dpm: dict[str, list[float]] = collections.defaultdict(list)
    ab_tank_dpm: dict[str, list[float]] = collections.defaultdict(list)
    ab_hits_pm: dict[str, list[float]] = collections.defaultdict(list)
    ab_nt_hit_pcts: dict[str, list[float]] = collections.defaultdict(list)
    ab_pulls_seen: collections.Counter = collections.Counter()

    # Non-tank total damage per minute per kill
    nt_total_dpm_list: list[float] = []

    # Priority adds, dispels, interrupts
    add_shares: dict[str, list[float]] = collections.defaultdict(list)
    dispel_counts: collections.Counter = collections.Counter()
    interrupt_counts: collections.Counter = collections.Counter()

    for s in samples:
        dur_min = max(0.1, s["duration_s"] / 60.0)
        tank_ids: set[int] = s["tank_ids"]
        all_player_ids: set[int] = s["all_player_ids"]
        nt_count = max(1, len(all_player_ids - tank_ids))

        # Per-ability hits+ticks from viewBy: Ability (handles DoT hitCount=0 quirk!)
        ab_total_hits: dict[str, int] = {}
        for e in s.get("dt_ab") or []:
            nm = e.get("name") or ""
            if not nm or _ignored(nm):
                continue
            ab_total_hits[nm] = int(e.get("hitCount") or 0) + int(e.get("tickCount") or 0)
            if e.get("guid"):
                ab_ids[nm].add(int(e["guid"]))
            if e.get("type") is not None:
                ab_schools[nm].add(e.get("type"))

        # Split damage taken into tank vs non-tank per ability
        per_ab_tank: collections.Counter = collections.Counter()
        per_ab_nt: collections.Counter = collections.Counter()
        per_ab_nt_players: dict[str, set[int]] = collections.defaultdict(set)
        seen_this_pull: set[str] = set()
        nt_total_pull = 0.0

        for p_entry in s.get("dt_src") or []:
            pid = p_entry.get("id")
            is_tank = pid in tank_ids
            for a in p_entry.get("abilities") or []:
                nm = a.get("name") or ""
                if not nm or _ignored(nm):
                    continue
                dmg = float(a.get("total") or 0)
                if dmg <= 0:
                    continue
                seen_this_pull.add(nm)
                if a.get("guid"):
                    ab_ids[nm].add(int(a["guid"]))
                if a.get("type") is not None:
                    ab_schools[nm].add(a.get("type"))
                if is_tank:
                    per_ab_tank[nm] += dmg
                else:
                    per_ab_nt[nm] += dmg
                    per_ab_nt_players[nm].add(pid)
                    nt_total_pull += dmg

        nt_total_dpm_list.append(nt_total_pull / dur_min)
        for nm in set(ab_total_hits) | seen_this_pull:
            if nm in seen_this_pull:
                ab_pulls_seen[nm] += 1
            t_dmg = per_ab_tank[nm]
            nt_dmg = per_ab_nt[nm]
            ab_tank_dmg[nm].append(t_dmg)
            ab_nt_dmg[nm].append(nt_dmg)
            ab_tank_dpm[nm].append(t_dmg / dur_min)
            ab_nt_dpm[nm].append(nt_dmg / dur_min)
            ab_hits_pm[nm].append(ab_total_hits.get(nm, 0) / dur_min)
            ab_nt_hit_pcts[nm].append(len(per_ab_nt_players[nm]) / nt_count * 100.0)

        # Priority adds (>= 5% of total raid damage in clean kill)
        dd_tgt = s.get("dd_tgt") or []
        tot_dmg = sum(float(e.get("total") or 0) for e in dd_tgt)
        enc_low = (encounter_name or "").lower()
        if tot_dmg > 0:
            for e in dd_tgt:
                nm = e.get("name") or ""
                if (e.get("type") or "") == "Boss" or nm.lower() == enc_low:
                    continue
                sh = float(e.get("total") or 0) / tot_dmg * 100.0
                if sh >= 5.0:
                    add_shares[nm].append(sh)

        # Dispels
        for e in s.get("dispels") or []:
            nm = e.get("name") or ""
            if nm:
                dispel_counts[nm] += int(e.get("total") or 0)
            for ab in e.get("abilities") or []:
                an = ab.get("name") or ""
                if an:
                    dispel_counts[an] += int(ab.get("total") or 0)

        # Interrupts
        for e in s.get("interrupts") or []:
            for ab in e.get("abilities") or []:
                an = ab.get("name") or ""
                if an:
                    interrupt_counts[an] += int(ab.get("total") or 0)

    abilities_out: dict[str, Any] = {}
    all_names = sorted(set(ab_pulls_seen) | set(ab_ids), key=lambda nm: -(sum(ab_nt_dmg[nm]) + sum(ab_tank_dmg[nm])))
    for nm in all_names:
        # Pad zeroes for kills where this ability did 0 damage (important for avoidable spells!)
        t_list = ab_tank_dmg[nm] + [0.0] * max(0, n - len(ab_tank_dmg[nm]))
        nt_list = ab_nt_dmg[nm] + [0.0] * max(0, n - len(ab_nt_dmg[nm]))
        nt_dpm_list = ab_nt_dpm[nm] + [0.0] * max(0, n - len(ab_nt_dpm[nm]))
        t_dpm_list = ab_tank_dpm[nm] + [0.0] * max(0, n - len(ab_tank_dpm[nm]))
        hpm_list = ab_hits_pm[nm] + [0.0] * max(0, n - len(ab_hits_pm[nm]))
        hpct_list = ab_nt_hit_pcts[nm] + [0.0] * max(0, n - len(ab_nt_hit_pcts[nm]))

        avg_t = sum(t_list) / n
        avg_nt = sum(nt_list) / n
        if avg_t + avg_nt < 250:
            continue
        tank_share = (avg_t / (avg_t + avg_nt) * 100.0) if (avg_t + avg_nt) > 0 else 0.0
        avg_hpct = sum(hpct_list) / n
        classification = classify_ability(tank_share, avg_nt, avg_hpct)

        abilities_out[nm] = {
            "ids": sorted(ab_ids[nm]),
            "school": sorted(ab_schools[nm])[0] if ab_schools[nm] else None,
            "classification": classification,
            "pulls_seen": ab_pulls_seen[nm],
            "tank_share_pct": round(tank_share, 1),
            "tank_dmg_per_min": round(sum(t_dpm_list) / n, 1),
            "non_tank_dmg_per_pull": round(avg_nt, 1),
            "non_tank_dmg_per_min": round(sum(nt_dpm_list) / n, 1),
            "hits_per_min": round(sum(hpm_list) / n, 2),
            "non_tank_players_hit_pct": round(avg_hpct, 1),
        }

    priority_adds = [
        {
            "name": nm,
            "kills_seen": len(shs),
            "avg_dmg_share_pct": round(sum(shs) / len(shs), 1),
        }
        for nm, shs in sorted(add_shares.items(), key=lambda x: (-len(x[1]), -sum(x[1])))
        if len(shs) >= max(1, n // 2)
    ]

    return {
        "schema_version": 1,
        "encounter_id": encounter_id,
        "encounter_name": encounter_name,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "sample_count": len(samples),
        "sample_reports": [{"code": s["code"], "fight": s["fight"], "deaths": s["deaths"], "duration_s": s["duration_s"]} for s in samples],
        "median_kill_duration_s": med_dur_s,
        "median_clean_non_tank_dmg_per_min": round(statistics.median(nt_total_dpm_list), 1) if nt_total_dpm_list else 0.0,
        "abilities": abilities_out,
        "priority_adds": priority_adds,
        "dispelled_abilities": [
            {"name": nm, "avg_per_pull": round(cnt / n, 1)}
            for nm, cnt in dispel_counts.most_common(8)
            if cnt / n >= 0.5
        ],
        "interrupted_abilities": [
            {"name": nm, "avg_per_pull": round(cnt / n, 1)}
            for nm, cnt in interrupt_counts.most_common(8)
            if cnt / n >= 0.5
        ],
    }


def _discover_one(cli: wcl.WclClient, eid: int, sample_limit: int = 6) -> dict[str, Any] | None:
    enc = wcl.fetch_encounter_fight_rankings(cli, eid, metric="execution", page=1)
    ename = enc.get("name") or f"Encounter {eid}"
    rankings = ((enc.get("fightRankings") or {}).get("rankings")) or []
    if not rankings:
        print(f"  {eid} ({ename}): no fightRankings")
        return None
    # Prefer 0-death kills, then lowest deaths, then fastest
    rankings.sort(key=lambda r: (int(r.get("deaths") or 0), float(r.get("duration") or 1e12)))

    samples: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    for r in rankings:
        if len(samples) >= sample_limit:
            break
        rep = r.get("report") or {}
        rcode, fid = rep.get("code"), rep.get("fightID")
        if not (rcode and fid) or rcode in seen_codes:
            continue
        seen_codes.add(rcode)
        try:
            data = cli.query(SAMPLE_Q, {"c": rcode, "f": [int(fid)]})
        except wcl.WclError as e:
            print(f"    skip {rcode}#{fid}: {e}")
            continue
        rep_d = (data.get("reportData") or {}).get("report") or {}
        pd = ((rep_d.get("pd") or {}).get("data") or {}).get("playerDetails") or {}
        tank_ids = {int(p["id"]) for p in (pd.get("tanks") or []) if isinstance(p.get("id"), int)}
        all_pids = {
            int(p["id"])
            for grp in ("tanks", "healers", "dps")
            for p in (pd.get(grp) or [])
            if isinstance(p.get("id"), int)
        }
        dt_src = (((rep_d.get("dt_src") or {}).get("data")) or {}).get("entries") or []
        dt_ab = (((rep_d.get("dt_ab") or {}).get("data")) or {}).get("entries") or []
        dd_tgt = (((rep_d.get("dd_tgt") or {}).get("data")) or {}).get("entries") or []
        dispels = (((rep_d.get("dispels") or {}).get("data")) or {}).get("entries") or []
        interrupts = (((rep_d.get("interrupts") or {}).get("data")) or {}).get("entries") or []
        if not all_pids:
            all_pids = {int(e["id"]) for e in dt_src if isinstance(e.get("id"), int)}
        samples.append({
            "code": rcode,
            "fight": int(fid),
            "deaths": int(r.get("deaths") or 0),
            "duration_s": round(float(r.get("duration") or 0) / 1000.0, 1),
            "tank_ids": tank_ids,
            "all_player_ids": all_pids,
            "dt_src": dt_src,
            "dt_ab": dt_ab,
            "dd_tgt": dd_tgt,
            "dispels": dispels,
            "interrupts": interrupts,
        })

    if not samples:
        print(f"  {eid} ({ename}): no accessible sample kills")
        return None
    baseline = _aggregate_samples(eid, ename, samples)
    print(
        f"  {eid} ({ename}): {baseline['sample_count']} clean kills, "
        f"med {baseline['median_kill_duration_s']}s, "
        f"{len(baseline['abilities'])} abilities, "
        f"{len(baseline['priority_adds'])} priority add(s)"
    )
    return baseline


def _maybe_write_stub(baseline: dict[str, Any]) -> None:
    eid = baseline["encounter_id"]
    enc_dir = os.path.join(ROOT, "reference", "encounters")
    if glob.glob(os.path.join(enc_dir, f"{eid}-*.json")):
        return
    slug = _slug(baseline["encounter_name"])
    path = os.path.join(enc_dir, f"{eid}-{slug}.json")
    mechanics = []
    for nm, info in list(baseline["abilities"].items())[:10]:
        if info["classification"] in ("strictly_avoidable", "spread_or_mitigatable", "tank_only", "unavoidable_raid"):
            mechanics.append({
                "name": nm,
                "ids": info["ids"],
                "classification": info["classification"],
                "applies_to": "non_tanks" if info["classification"] == "tank_only" else "all",
                "school": info["school"],
                "how_to_fix": f"Auto-discovered from {baseline['sample_count']} clean kills (refine after reviewing fight guide).",
            })
    stub = {
        "schema_version": 2,
        "encounter_id": eid,
        "name": baseline["encounter_name"],
        "target_kill_duration_s": round(baseline["median_kill_duration_s"]),
        "summary": f"Auto-generated stub from {baseline['sample_count']} top clean kills. Add verified WoW: Forever guide notes.",
        "mechanics": mechanics,
        "priority_adds": [
            {"name": a["name"], "avg_dmg_share_pct": a["avg_dmg_share_pct"], "notes": "Switch DPS quickly."}
            for a in baseline["priority_adds"]
        ],
        "expected_dispels": baseline["dispelled_abilities"],
        "expected_interrupts": baseline["interrupted_abilities"],
        "analysis_notes": [],
    }
    wcl.dump_json(path, stub)
    print(f"    -> wrote stub {path}")


def probe_causal_links(
    bundle: dict[str, Any],
    window_ms: int = 5000,
    min_samples: int = 2,
    min_rate: float = 0.5,
) -> list[dict[str, Any]]:
    """Unfiltered offline 0..window_ms causal-link probe across enemy_casts + damage_taken.

    NO hardcoded spell-ID whitelist: checks every enemy cast and every non-melee,
    non-self-damage hit on a player within [-20, window_ms] of each dispel or
    non-dispelled debuff expiration inside sampled positioning fights.
    """
    pos = bundle.get("positioning") or {}
    ecasts = pos.get("enemy_casts") or []
    dt_evs = pos.get("damage_taken") or []
    ev_blk = bundle.get("events") or {}
    dispels = ev_blk.get("dispels") or []
    debuffs = ev_blk.get("debuffs") or []
    players_by_id = bundle.get("players_by_id") or {}
    pids = set(players_by_id.keys())

    sampled_fights = {
        ev.get("fight")
        for ev in (ecasts + dt_evs)
        if ev.get("fight") is not None
    }
    if not sampled_fights:
        return []

    cfg = bundle.get("encounter_cfg") or {}
    bl = bundle.get("encounter_baseline") or {}
    id_to_name: dict[int, str] = {}
    for m in cfg.get("mechanics") or []:
        mnm = m.get("name")
        if mnm:
            for sid in m.get("ids") or []:
                id_to_name[int(sid)] = str(mnm)
    for nm, info in (bl.get("abilities") or {}).items():
        for sid in (info or {}).get("ids") or []:
            id_to_name.setdefault(int(sid), str(nm))
    tables = bundle.get("tables") or {}
    for ent in tables.get("damagetaken") or []:
        for ab in ent.get("abilities") or []:
            if ab.get("guid") and ab.get("name"):
                id_to_name.setdefault(int(ab["guid"]), str(ab["name"]))
    for ent in tables.get("dispels") or []:
        for ab in ent.get("abilities") or []:
            if ab.get("guid") and ab.get("name"):
                id_to_name.setdefault(int(ab["guid"]), str(ab["name"]))

    # Declared causal links from encounter config (for [LINKED] vs [UNLINKED] check)
    declared_links: set[tuple[str, str, str]] = set()
    for m in cfg.get("mechanics") or []:
        src_low = str(m.get("name") or "").strip().lower()
        for tr in m.get("triggers") or []:
            if not isinstance(tr, dict):
                continue
            tev = str(tr.get("event") or "").strip()
            tgt_low = str(tr.get("target") or "").strip().lower()
            if src_low and tev and tgt_low:
                declared_links.add((src_low, tev, tgt_low))

    ec_by_f: dict[Any, list[dict[str, Any]]] = collections.defaultdict(list)
    for ev in ecasts:
        if ev.get("type") in ("cast", "begincast") and ev.get("fight") in sampled_fights:
            ec_by_f[ev["fight"]].append(ev)

    dt_by_f: dict[Any, list[dict[str, Any]]] = collections.defaultdict(list)
    for ev in dt_evs:
        fid = ev.get("fight")
        aid = ev.get("abilityGameID")
        if fid not in sampled_fights or aid == 1 or ev.get("targetID") not in pids:
            continue
        aname = id_to_name.get(int(aid or 0), "")
        if aname and _ignored(aname):
            continue
        dt_by_f[fid].append(ev)

    # Collect dispel triggers + index them to separate pure expirations from dispels
    triggers: dict[tuple[str, int], list[dict[str, Any]]] = collections.defaultdict(list)
    disp_keys: dict[tuple[Any, int, Any], list[int]] = collections.defaultdict(list)
    for ev in dispels:
        fid = ev.get("fight")
        tid = ev.get("targetID")
        did = ev.get("extraAbilityGameID")
        if fid not in sampled_fights or tid not in pids or not did:
            continue
        ts = int(ev.get("timestamp") or 0)
        did_i = int(did)
        dname = id_to_name.get(did_i, "")
        if dname and _ignored(dname):
            continue
        triggers[("on_dispel", did_i)].append(ev)
        disp_keys[(fid, did_i, tid)].append(ts)

    for ev in debuffs:
        if ev.get("type") != "removedebuff":
            continue
        fid = ev.get("fight")
        tid = ev.get("targetID")
        aid = ev.get("abilityGameID")
        if fid not in sampled_fights or tid not in pids or not aid:
            continue
        ts = int(ev.get("timestamp") or 0)
        aid_i = int(aid)
        aname = id_to_name.get(aid_i, "")
        if aname and _ignored(aname):
            continue
        if any(abs(ts - dts) <= 100 for dts in disp_keys.get((fid, aid_i, tid), ())):
            continue
        triggers[("on_expire", aid_i)].append(ev)

    def _iqr(vals: list[int]) -> int:
        if len(vals) < 2:
            return 0
        s = sorted(vals)
        q1 = s[len(s) // 4]
        q3 = s[(3 * len(s)) // 4]
        return q3 - q1

    findings: list[dict[str, Any]] = []
    for (tev, src_id), tevs in sorted(triggers.items()):
        total = len(tevs)
        if total < min_samples:
            continue
        src_name = id_to_name.get(src_id, str(src_id))
        src_low = src_name.strip().lower()

        for channel, by_fight in (("enemy_cast", ec_by_f), ("damage_taken", dt_by_f)):
            deltas_by_tgt: dict[int, list[int]] = collections.defaultdict(list)
            for tev_row in tevs:
                fid = tev_row.get("fight")
                ts = int(tev_row.get("timestamp") or 0)
                earliest: dict[int, int] = {}
                for cand in by_fight.get(fid, ()):
                    dt_ms = int(cand.get("timestamp") or 0) - ts
                    if not (-20 <= dt_ms <= window_ms):
                        continue
                    cid = int(cand.get("abilityGameID") or 0)
                    if not cid or cid == src_id:
                        continue
                    if cid not in earliest or dt_ms < earliest[cid]:
                        earliest[cid] = dt_ms
                for cid, dt_ms in earliest.items():
                    deltas_by_tgt[cid].append(dt_ms)

            for cid, deltas in deltas_by_tgt.items():
                hits = len(deltas)
                rate = hits / total
                if rate < min_rate:
                    continue
                med_ms = int(statistics.median(deltas))
                iqr_ms = _iqr(deltas)
                # Catch both +0ms spawns/explosions AND tightly timed delayed ticks
                if not (med_ms <= 300 or iqr_ms <= 600):
                    continue
                tgt_name = id_to_name.get(cid, str(cid))
                tgt_low = tgt_name.strip().lower()
                findings.append({
                    "trigger_event": tev,
                    "source_id": src_id,
                    "source_name": src_name,
                    "channel": channel,
                    "target_id": cid,
                    "target_name": tgt_name,
                    "hits": hits,
                    "total": total,
                    "rate": round(rate, 3),
                    "median_ms": med_ms,
                    "iqr_ms": iqr_ms,
                    "in_config": (src_low, tev, tgt_low) in declared_links,
                })

    findings.sort(key=lambda x: (-x["rate"], x["median_ms"], x["source_name"], x["target_name"]))
    return findings


def main() -> None:
    ap = argparse.ArgumentParser(description="Discover empirical clean-kill baselines for WCL encounters.")
    ap.add_argument("--report", help="Archived report code in data/<code>/ to discover all encounters from")
    ap.add_argument("--encounter", help="Comma-separated encounter IDs")
    ap.add_argument("--samples", type=int, default=6, help="Clean kills to sample per encounter (default 6)")
    ap.add_argument("--site", default="forever")
    ap.add_argument("--write-stub", action="store_true", help="Write curated v2 config stub if missing")
    ap.add_argument("--probe-links", action="store_true", help="Offline unfiltered 0..5s causal-link probe on archived report")
    ap.add_argument("--window-ms", type=int, default=5000, help="Causal probe lookahead window in ms (default 5000)")
    args = ap.parse_args()

    eids: list[int] = []
    if args.report:
        eids.extend(_encounters_from_report(wcl.report_code(args.report)))
    if args.encounter:
        req_eids = {int(x.strip()) for x in args.encounter.split(",") if x.strip()}
        eids = [e for e in eids if e in req_eids] if (args.probe_links and args.report) else (eids + list(req_eids))
    eids = sorted(set(eids))
    if not eids:
        raise SystemExit("Provide --report <code> or --encounter <id[,id...]>")

    if args.probe_links:
        if not args.report:
            raise SystemExit("--probe-links requires --report <code>")
        from analyzers import common as common_mod  # noqa: E402
        rcode = wcl.report_code(args.report)
        for eid in eids:
            bundle = common_mod.load_encounter_bundle(rcode, eid)
            links = probe_causal_links(bundle, window_ms=args.window_ms)
            ename = bundle.get("encounter_name") or f"Encounter {eid}"
            print(f"=== {rcode} [{eid}] {ename} ({len(links)} candidate link(s)) ===")
            for lk in links:
                tag = "[LINKED]" if lk["in_config"] else "[UNLINKED]"
                print(
                    f"  {tag:10s} {lk['trigger_event']:10s} {lk['source_name']} ({lk['source_id']}) "
                    f"-> {lk['channel']:12s} {lk['target_name']} ({lk['target_id']}) "
                    f"{lk['hits']}/{lk['total']} ({lk['rate']*100:.0f}%) med={lk['median_ms']}ms iqr={lk['iqr_ms']}ms"
                )
        return

    cli = wcl.client(args.site)
    base_dir = os.path.join(ROOT, "reference", "encounters", "baselines")
    os.makedirs(base_dir, exist_ok=True)
    for eid in eids:
        try:
            bl = _discover_one(cli, eid, sample_limit=args.samples)
        except wcl.WclError as e:
            print(f"  warn {eid}: {e}")
            continue
        if not bl:
            continue
        out_path = os.path.join(base_dir, f"{eid}.json")
        wcl.dump_json(out_path, bl)
        print(f"    -> saved {out_path}")
        if args.write_stub:
            _maybe_write_stub(bl)
    if cli.last_rate_limit:
        rl = cli.last_rate_limit
        print(f"WCL API points spent this hour: {rl.get('pointsSpentThisHour')} / {rl.get('limitPerHour')}")


if __name__ == "__main__":
    main()
