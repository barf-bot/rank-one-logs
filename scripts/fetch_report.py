#!/usr/bin/env python3
"""Fetch one Warcraft Logs report into data/<code>/ (schema_version 4).

Multi-boss native: archives both top-level raid-wide data (for readiness,
consumables, buffs, utility, and v3 backward compatibility) AND isolated
per-encounter slices under data/<code>/encounters/<encounter_id>/ including
rankings, best-pull gear/roles, positioning telemetry (x, y, armor, buffs,
mana) for wipe/death encounters, and priority-add target-switch timings.

Usage:
  python3 scripts/fetch_report.py <report-code-or-URL> [--site forever] [--label "..."]
  python3 scripts/fetch_report.py <code-or-URL> --all-positions   # also fetch farm pulls
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import sys
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, SCRIPT_DIR)
import wcl  # noqa: E402

TABLES = [
    ("DamageDone", "Friendlies", "damagedone.json"),
    ("Healing", "Friendlies", "healing.json"),
    ("DamageTaken", "Friendlies", "damagetaken.json"),
    ("Deaths", "Friendlies", "deaths.json"),
    ("Casts", "Friendlies", "casts.json"),
    ("Buffs", "Friendlies", "buffs.json"),
    ("Debuffs", "Friendlies", "debuffs.json"),
    ("Debuffs", "Enemies", "enemy_debuffs.json"),
    ("Interrupts", "Friendlies", "interrupts.json"),
    ("Dispels", "Friendlies", "dispels.json"),
]

EVENTS = ["CombatantInfo", "Deaths", "Dispels", "Debuffs"]

COMPACT_EVENT_KEYS = (
    "timestamp",
    "fight",
    "type",
    "sourceID",
    "sourceInstance",
    "targetID",
    "abilityGameID",
    "amount",
    "mitigated",
    "unmitigatedAmount",
    "absorbed",
    "hitType",
    "tick",
    "x",
    "y",
    "facing",
    "hitPoints",
    "maxHitPoints",
    "armor",
    "buffs",
    "classResources",
    "mapID",
)


def _iso(ms: Any) -> str | None:
    if not isinstance(ms, (int, float)):
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).isoformat(timespec="seconds")


def _compact_event(ev: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k in COMPACT_EVENT_KEYS:
        v = ev.get(k)
        if v is None or v == "":
            continue
        if k == "classResources" and isinstance(v, list):
            # Keep only mana/rage/energy compact summary (type, amount, max)
            slim = [
                {"t": r.get("type"), "a": r.get("amount"), "m": r.get("max")}
                for r in v
                if isinstance(r, dict) and r.get("max")
            ]
            if slim:
                out["res"] = slim
            continue
        out[k] = v
    return out


def _load_combat_consumable_ids(abilities: list[dict[str, Any]]) -> list[int]:
    ref_path = os.path.join(ROOT, "reference", "consumes.json")
    known_ids: set[int] = set()
    patterns: list[str] = []
    if os.path.isfile(ref_path):
        with open(ref_path, encoding="utf-8") as fh:
            ref = json.load(fh)
        for item in ref.get("combat_consumables", []):
            for sid in item.get("ids", []):
                known_ids.add(int(sid))
            for pat in item.get("name_contains", []):
                patterns.append(pat.lower())

    matched: set[int] = set()
    for ab in abilities:
        gid = ab.get("gameID")
        name = (ab.get("name") or "").lower()
        if not isinstance(gid, int):
            continue
        if gid in known_ids or any(p in name for p in patterns):
            matched.add(gid)
    return sorted(matched)


def _merge_players(
    raw_actors: list[dict[str, Any]],
    player_details: dict[str, Any],
    damage_entries: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_id: dict[int, dict[str, Any]] = {}
    for a in raw_actors:
        by_id[a["id"]] = {
            "id": a["id"],
            "name": a["name"],
            "class": a.get("subType"),
            "server": a.get("server"),
            "roles": [],
            "specs": [],
            "primary_role": None,
            "primary_spec": None,
            "item_level": None,
            "min_item_level": None,
            "max_item_level": None,
            "gear": [],
            "stats": {},
        }

    pd = ((player_details.get("data") or {}).get("playerDetails")) or {}
    role_map = {"tanks": "tank", "healers": "healer", "dps": "dps"}
    for role_key in ("tanks", "healers", "dps"):
        role = role_map[role_key]
        for p in pd.get(role_key) or []:
            pid = p.get("id")
            if pid is None:
                continue
            rec = by_id.setdefault(
                pid,
                {
                    "id": pid,
                    "name": p.get("name"),
                    "class": p.get("type"),
                    "server": p.get("server"),
                    "roles": [],
                    "specs": [],
                    "primary_role": None,
                    "primary_spec": None,
                    "item_level": None,
                    "min_item_level": None,
                    "max_item_level": None,
                    "gear": [],
                    "stats": {},
                },
            )
            if role not in rec["roles"]:
                rec["roles"].append(role)
            icon = p.get("icon") or ""
            if icon and icon not in rec["specs"]:
                rec["specs"].append(icon)
            if rec["min_item_level"] is None or (p.get("minItemLevel") or 0) < rec["min_item_level"]:
                rec["min_item_level"] = p.get("minItemLevel")
            if rec["max_item_level"] is None or (p.get("maxItemLevel") or 0) > rec["max_item_level"]:
                rec["max_item_level"] = p.get("maxItemLevel")
            rec["item_level"] = rec["max_item_level"]
            ci = p.get("combatantInfo")
            if isinstance(ci, dict):
                gear = ci.get("gear") or []
                if len(gear) > len(rec["gear"]):
                    rec["gear"] = gear
                if ci.get("stats") and not rec["stats"]:
                    rec["stats"] = ci["stats"]

    for e in damage_entries:
        pid = e.get("id")
        if pid in by_id:
            rec = by_id[pid]
            if not rec["item_level"] and e.get("itemLevel"):
                rec["item_level"] = e["itemLevel"]
            if not rec["specs"] and e.get("icon"):
                rec["specs"].append(e["icon"])

    for rec in by_id.values():
        if rec["roles"]:
            rec["primary_role"] = rec["roles"][0]
        if rec["specs"]:
            rec["primary_spec"] = rec["specs"][0]

    active = [p for p in by_id.values() if p["roles"] or p["gear"]]
    return sorted(active, key=lambda x: x["id"])


def _pick_best_fight(fights: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Trust WCL's kill boolean: shortest kill if any exist, else lowest fightPercentage wipe."""
    kills = [f for f in fights if f.get("kill")]
    if kills:
        return min(kills, key=lambda f: f.get("duration_s") or 10**9)
    wipes = [f for f in fights if f.get("kill") is False]
    if wipes:
        return min(
            wipes,
            key=lambda f: (f.get("fightPercentage") if f.get("fightPercentage") is not None else 100.0),
        )
    return fights[0] if fights else None


def _pick_positioning_fights(enc_fights: list[dict[str, Any]], best_fid: int, max_fights: int = 3) -> list[dict[str, Any]]:
    """Select best pull + up to 2 closest/most-recent wipes for positioning telemetry."""
    by_id = {f["id"]: f for f in enc_fights}
    picked: list[dict[str, Any]] = []
    if best_fid in by_id:
        picked.append(by_id[best_fid])
    others = [f for f in enc_fights if f["id"] != best_fid and not f.get("kill")]
    # Prioritize closest wipes, breaking ties by most recent
    others.sort(key=lambda f: (f.get("fightPercentage") if f.get("fightPercentage") is not None else 100.0, -(f.get("id") or 0)))
    for f in others:
        if len(picked) >= max_fights:
            break
        picked.append(f)
    return sorted(picked, key=lambda f: f["id"])


def _fetch_add_switches(
    cli: wcl.WclClient,
    code: str,
    enc_name: str,
    best_fight: dict[str, Any],
    best_dd_targets: dict[str, Any],
    player_ids: set[int],
    owner_map: dict[int, int] | None = None,
) -> dict[str, Any]:
    """If any non-boss enemy NPC took >=5% of encounter damage on best pull, fetch switch delays."""
    entries = ((best_dd_targets.get("data") or {}).get("entries")) or []
    total_dmg = sum(int(e.get("total") or 0) for e in entries)
    if total_dmg <= 0:
        return {"adds": []}
    enc_low = (enc_name or "").lower()
    add_targets = [
        e for e in entries
        if isinstance(e, dict)
        and (e.get("type") or "") != "Boss"
        and (e.get("name") or "").lower() != enc_low
        and int(e.get("total") or 0) >= total_dmg * 0.05
    ]
    if not add_targets:
        return {"adds": []}

    bfid = best_fight["id"]
    end_ms = float((best_fight.get("endTime") or 0) + 1000)
    start_ms = float(best_fight.get("startTime") or 0)
    adds_out: list[dict[str, Any]] = []
    for add in sorted(add_targets, key=lambda x: -(x.get("total") or 0))[:3]:
        aname = add.get("name") or ""
        aid = add.get("id")
        if not aname:
            continue
        safe_name = aname.replace('"', '\\"')
        try:
            evs = wcl.fetch_events_with_resources(
                cli, code, "DamageDone", [bfid], end_ms,
                hostility="Friendlies",
                filter_expr=f'target.name = "{safe_name}"',
                limit=1000, max_pages=3, start_ms=start_ms,
            )
        except wcl.WclError:
            evs = []
        dmg_evs = [e for e in evs if e.get("type") == "damage" and (e.get("amount") or 0) > 0]
        if not dmg_evs:
            adds_out.append({
                "add_name": aname,
                "add_id": aid,
                "total_dmg": int(add.get("total") or 0),
                "share_pct": round(int(add.get("total") or 0) / total_dmg * 100.0, 1),
                "first_event_ts": None,
                "last_event_ts": None,
                "active_s": None,
                "by_player": {},
            })
            continue
        first_ts = min(int(e["timestamp"]) for e in dmg_evs)
        last_ts = max(int(e["timestamp"]) for e in dmg_evs)
        by_p: dict[int, dict[str, Any]] = {}
        for e in dmg_evs:
            sid = e.get("sourceID")
            if sid not in player_ids and owner_map and sid in owner_map:
                sid = owner_map[sid]
            if sid not in player_ids:
                continue
            ts = int(e["timestamp"])
            rec = by_p.setdefault(sid, {"first_hit_ts": ts, "total_dmg": 0, "hits": 0})
            if ts < rec["first_hit_ts"]:
                rec["first_hit_ts"] = ts
            rec["total_dmg"] += int(e.get("amount") or 0)
            rec["hits"] += 1
        by_p_out = {
            str(pid): {
                "first_hit_ts": r["first_hit_ts"],
                "delay_s": round((r["first_hit_ts"] - first_ts) / 1000.0, 1),
                "total_dmg": r["total_dmg"],
                "hits": r["hits"],
            }
            for pid, r in by_p.items()
        }
        adds_out.append({
            "add_name": aname,
            "add_id": aid,
            "total_dmg": int(add.get("total") or 0),
            "share_pct": round(int(add.get("total") or 0) / total_dmg * 100.0, 1),
            "first_event_ts": first_ts,
            "last_event_ts": last_ts,
            "active_s": round((last_ts - first_ts) / 1000.0, 1),
            "by_player": by_p_out,
        })
    return {"fight": bfid, "adds": adds_out}


def _archive_encounter(
    cli: wcl.WclClient,
    code: str,
    eid: int,
    ename: str,
    enc_fights: list[dict[str, Any]],
    out_root: str,
    player_ids: list[int],
    all_deaths_events: list[dict[str, Any]],
    all_positions: bool = False,
) -> dict[str, Any]:
    enc_dir = os.path.join(out_root, "encounters", str(eid))
    tbl_dir = os.path.join(enc_dir, "tables")
    bp_dir = os.path.join(tbl_dir, "best_pull")
    ev_dir = os.path.join(enc_dir, "events")
    os.makedirs(bp_dir, exist_ok=True)
    os.makedirs(ev_dir, exist_ok=True)

    fids = [f["id"] for f in enc_fights]
    kills = [f for f in enc_fights if f.get("kill")]
    wipes = [f for f in enc_fights if f.get("kill") is False]
    best = _pick_best_fight(enc_fights)
    best_fid = best["id"] if best else fids[0]
    enc_death_count = sum(1 for d in all_deaths_events if d.get("fight") in set(fids))
    is_progression = len(wipes) > 0

    # 1. Batched per-encounter tables
    enc_tables = wcl.fetch_encounter_tables_batch(cli, code, fids, include_player_details=True)
    for key in (
        "damagedone", "damagedone_targets", "healing", "healing_received",
        "damagetaken", "damagetaken_abilities", "deaths", "enemy_debuffs",
        "dispels", "interrupts", "casts",
    ):
        if key in enc_tables:
            wcl.dump_json(os.path.join(tbl_dir, f"{key}.json"), enc_tables[key])
    if "playerDetails" in enc_tables:
        wcl.dump_json(os.path.join(enc_dir, "player_details.json"), enc_tables["playerDetails"])

    # 2. Best-pull isolated tables (avoid re-fetching when single-pull encounter)
    if len(fids) == 1:
        best_tables = enc_tables
    else:
        best_tables = wcl.fetch_encounter_tables_batch(cli, code, [best_fid], include_player_details=True)
    for key in (
        "damagedone", "damagedone_targets", "healing", "healing_received",
        "damagetaken", "deaths", "playerDetails",
    ):
        if key in best_tables:
            fname = "player_details.json" if key == "playerDetails" else f"{key}.json"
            wcl.dump_json(os.path.join(bp_dir, fname), best_tables[key])

    # Best-pull player_buffs for multi-pull progression encounters
    if is_progression or len(fids) > 1:
        bp_buffs = wcl.fetch_player_buffs_batch(cli, code, [best_fid], player_ids)
        wcl.dump_json(os.path.join(bp_dir, "player_buffs.json"), bp_buffs)

    # 3. Rankings (real WCL rankPercent & bracketPercent for kills)
    kill_fids = [f["id"] for f in kills]
    rankings_data: dict[str, Any] = {}
    if kill_fids:
        try:
            rankings_data = wcl.fetch_rankings(cli, code, kill_fids)
        except wcl.WclError as e:
            print(f"    warn rankings {eid}: {e}")
    wcl.dump_json(os.path.join(enc_dir, "rankings.json"), rankings_data)

    # 4. Positioning telemetry ONLY for wipes or deaths (or --all-positions)
    boss_max_hp: int | None = None
    pos_fights_ids: list[int] = []
    if all_positions or is_progression or enc_death_count > 0:
        pos_fights = _pick_positioning_fights(enc_fights, best_fid, max_fights=3)
        pos_fights_ids = [f["id"] for f in pos_fights]
        dt_evs: list[dict[str, Any]] = []
        enemy_cast_evs: list[dict[str, Any]] = []
        friendly_cast_evs: list[dict[str, Any]] = []
        enc_low = (ename or "").lower()
        dd_tgt_entries = (((enc_tables.get("damagedone_targets") or {}).get("data")) or {}).get("entries") or []
        boss_actor_ids: set[int] = {
            int(e["id"])
            for e in dd_tgt_entries
            if isinstance(e, dict)
            and isinstance(e.get("id"), int)
            and ((e.get("type") or "") == "Boss" or (enc_low and (e.get("name") or "").lower() == enc_low))
        }
        for pf in pos_fights:
            pfid = pf["id"]
            pstart = float(pf.get("startTime") or 0)
            pend = float((pf.get("endTime") or 0) + 1000)
            try:
                raw_dt = wcl.fetch_events_with_resources(
                    cli, code, "DamageTaken", [pfid], pend,
                    hostility="Friendlies", limit=1000, max_pages=6, start_ms=pstart,
                )
                dt_evs.extend(_compact_event(e) for e in raw_dt if e.get("type") == "damage")
            except wcl.WclError as e:
                print(f"    warn pos DT {eid} #{pfid}: {e}")
            try:
                raw_ec = wcl.fetch_events_with_resources(
                    cli, code, "Casts", [pfid], pend,
                    hostility="Enemies", limit=1000, max_pages=3, start_ms=pstart,
                )
                for e in raw_ec:
                    if e.get("type") in ("cast", "begincast"):
                        enemy_cast_evs.append(_compact_event(e))
                        mhp = e.get("maxHitPoints")
                        sid = e.get("sourceID")
                        if isinstance(mhp, (int, float)) and mhp > 0:
                            if boss_actor_ids and sid not in boss_actor_ids:
                                continue
                            if boss_max_hp is None or int(mhp) > boss_max_hp:
                                boss_max_hp = int(mhp)
            except wcl.WclError as e:
                print(f"    warn pos EC {eid} #{pfid}: {e}")
            if pfid == best_fid:
                try:
                    raw_fc = wcl.fetch_events_with_resources(
                        cli, code, "Casts", [pfid], pend,
                        hostility="Friendlies", limit=1000, max_pages=4, start_ms=pstart,
                    )
                    friendly_cast_evs.extend(_compact_event(e) for e in raw_fc if e.get("type") == "cast")
                except wcl.WclError as e:
                    print(f"    warn pos FC {eid} #{pfid}: {e}")

        wcl.dump_json(
            os.path.join(ev_dir, "positioning.json"),
            {
                "fights": pos_fights_ids,
                "boss_max_hp": boss_max_hp,
                "boss_actor_ids": sorted(boss_actor_ids),
                "damage_taken": dt_evs,
                "enemy_casts": enemy_cast_evs,
                "friendly_casts": friendly_cast_evs,
            },
            compact=True,
        )
        print(
            f"    positioning (#{','.join(map(str, pos_fights_ids))}): "
            f"{len(dt_evs)} DT, {len(enemy_cast_evs)} EC, {len(friendly_cast_evs)} FC, boss_max_hp={boss_max_hp}"
        )

    # 5. Priority-add target-switch timing (only when non-boss NPC takes >=5% of dmg)
    if best and "damagedone_targets" in best_tables:
        add_sw = _fetch_add_switches(
            cli, code, ename, best, best_tables["damagedone_targets"], set(player_ids),
        )
        if add_sw.get("adds"):
            wcl.dump_json(os.path.join(ev_dir, "add_switches.json"), add_sw)
            names = ", ".join(f"{a['add_name']} ({a['share_pct']}%)" for a in add_sw["adds"])
            print(f"    add_switches: {names}")

    # 6. Encounter meta.json
    bbox = next((f.get("boundingBox") for f in enc_fights if f.get("boundingBox")), None)
    meta = {
        "encounter_id": eid,
        "name": ename,
        "fight_ids": fids,
        "pulls": len(fids),
        "kills": len(kills),
        "wipes": len(wipes),
        "deaths": enc_death_count,
        "is_progression": is_progression,
        "best_fight_id": best_fid,
        "best_kill": bool(best.get("kill")) if best else False,
        "best_hp_left_pct": best.get("fightPercentage") if best else None,
        "best_duration_s": best.get("duration_s") if best else None,
        "bounding_box": bbox,
        "boss_max_hp": boss_max_hp,
        "positioning_fights": pos_fights_ids,
        "has_rankings": bool(rankings_data),
    }
    wcl.dump_json(os.path.join(enc_dir, "meta.json"), meta)
    return meta


def _fetch_trash_tables(
    cli: wcl.WclClient,
    code: str,
    fights: list[dict[str, Any]],
    player_ids: list[int],
    out: str,
) -> tuple[dict[str, list[dict[str, Any]]] | None, int]:
    """Fetch per-player trash Casts and enemy Debuffs tables (best-effort)."""
    trash_fights = [f for f in fights if (f.get("encounterID") or 0) == 0]
    trash_ids = [f["id"] for f in trash_fights]
    meaningful_trash = [
        f for f in trash_fights
        if max(0, (f.get("endTime") or 0) - (f.get("startTime") or 0)) >= 5000
    ] or trash_fights
    if not trash_ids or not player_ids:
        return None, len(meaningful_trash)
    trash_pcasts: dict[str, list[dict[str, Any]]] | None = None
    try:
        trash_pcasts = wcl.fetch_player_casts_batch(cli, code, trash_ids, player_ids)
        wcl.dump_json(os.path.join(out, "tables", "trash_player_casts.json"), trash_pcasts)
        trash_deb = wcl.fetch_table(cli, code, "Debuffs", trash_ids, hostility="Enemies")
        wcl.dump_json(os.path.join(out, "tables", "trash_enemy_debuffs.json"), trash_deb)
        deb_rows = (trash_deb.get("data") or {}).get("auras") or []
        print(
            f"  trash tables ({len(meaningful_trash)}/{len(trash_fights)} pulls >=5s): "
            f"casts={len(trash_pcasts)}, enemy_debuffs={len(deb_rows)}"
        )
    except wcl.WclError as e:
        print(f"    warn trash tables: {e}")
    return trash_pcasts, len(meaningful_trash)


def main() -> None:
    ap = argparse.ArgumentParser(description="Archive a Warcraft Logs report into data/<code>/ (v4 multi-boss).")
    ap.add_argument("report", help="Warcraft Logs report code or URL")
    ap.add_argument("--site", default=None, help="WCL site (default: auto-detect, forever -> vanilla)")
    ap.add_argument("--label", default=None, help="Friendly label for manifest.json")
    ap.add_argument("--include-trash", action="store_true", help="Include trash fights if no boss pulls exist")
    ap.add_argument("--all-positions", action="store_true", help="Fetch positioning telemetry for 0-death farm kills too")
    ap.add_argument("--trash-only", action="store_true", help="Backfill trash casts & enemy debuffs for an existing archive")
    args = ap.parse_args()

    code = wcl.report_code(args.report)
    site = args.site or wcl.detect_site(args.report, default="forever")
    cli = wcl.client(site)

    out = os.path.join(ROOT, "data", code)
    if args.trash_only:
        rep_path = os.path.join(out, "report.json")
        players_path = os.path.join(out, "players.json")
        man_path = os.path.join(out, "manifest.json")
        if not (os.path.isfile(rep_path) and os.path.isfile(players_path) and os.path.isfile(man_path)):
            raise SystemExit(f"Archive {code} missing report.json/players.json/manifest.json in {out}.")
        with open(rep_path, encoding="utf-8") as fh:
            rep_local = json.load(fh)
        with open(players_path, encoding="utf-8") as fh:
            players_local = json.load(fh)
        with open(man_path, encoding="utf-8") as fh:
            manifest = json.load(fh)
        player_ids = [p["id"] for p in players_local if isinstance(p.get("id"), int)]
        os.makedirs(os.path.join(out, "tables"), exist_ok=True)
        print(f"Backfilling trash tables for {code} (site={site}, host={cli.host})...")
        trash_pcasts, trash_pull_cnt = _fetch_trash_tables(
            cli, code, rep_local.get("fights") or [], player_ids, out,
        )
        manifest["trash_pulls"] = trash_pull_cnt
        manifest["has_trash_casts"] = trash_pcasts is not None
        manifest["rate_limit"] = cli.last_rate_limit
        wcl.dump_json(man_path, manifest)
        try:
            import raid_db  # noqa: E402
            db_info = raid_db.build_db(data_dir=os.path.join(ROOT, "data"), ref_dir=os.path.join(ROOT, "reference"), report_code=code)
            print(f"Updated SQLite index -> {db_info['db_path']} ({db_info['mode']}, {db_info['elapsed_s']}s)")
        except Exception as exc:
            print(f"WARNING: failed to update SQLite index: {exc}", file=sys.stderr)
        if cli.last_rate_limit:
            rl = cli.last_rate_limit
            print(f"WCL API points spent this hour: {rl.get('pointsSpentThisHour')} / {rl.get('limitPerHour')}")
        return

    print(f"Fetching report {code} (site={site}, host={cli.host})...")
    raw = wcl.fetch_report_meta(cli, code)
    raw_fights = raw.get("fights") or []
    fights = []
    for f in raw_fights:
        s, e = f.get("startTime"), f.get("endTime")
        dur = round((e - s) / 1000) if isinstance(s, (int, float)) and isinstance(e, (int, float)) else None
        fights.append({**f, "duration_s": dur})

    real_boss_fights = [f for f in fights if (f.get("encounterID") or 0) > 0]
    boss_fights = real_boss_fights
    if not boss_fights:
        if args.include_trash:
            boss_fights = fights
        else:
            raise SystemExit("Report has no boss fights (encounterID > 0). Pass --include-trash to archive trash.")
    boss_ids = [f["id"] for f in boss_fights]

    os.makedirs(os.path.join(out, "tables", "best_pull"), exist_ok=True)
    os.makedirs(os.path.join(out, "events"), exist_ok=True)
    os.makedirs(os.path.join(out, "encounters"), exist_ok=True)

    # 1. Core report metadata + abilities dictionary
    wcl.dump_json(
        os.path.join(out, "report.json"),
        {
            "code": code,
            "title": raw.get("title"),
            "zone": raw.get("zone"),
            "owner": raw.get("owner"),
            "guild": raw.get("guild"),
            "phases": raw.get("phases") or [],
            "start": _iso(raw.get("startTime")),
            "end": _iso(raw.get("endTime")),
            "startTime": raw.get("startTime"),
            "endTime": raw.get("endTime"),
            "fights": fights,
        },
    )
    abilities = (raw.get("masterData") or {}).get("abilities") or []
    wcl.dump_json(os.path.join(out, "abilities.json"), abilities)
    print(f"  metadata: {len(boss_ids)} boss pulls, {len(abilities)} abilities")

    # 2. Full playerDetails (roles, specs, gear, enchants, stats)
    pd = wcl.fetch_player_details(cli, code, boss_ids)
    wcl.dump_json(os.path.join(out, "player_details.json"), pd)

    # 3. Uncompacted raid-wide tables across all boss pulls
    dd_entries: list[dict[str, Any]] = []
    hd_entries: list[dict[str, Any]] = []
    for dtype, hostility, fname in TABLES:
        tbl = wcl.fetch_table(cli, code, dtype, boss_ids, hostility=hostility)
        wcl.dump_json(os.path.join(out, "tables", fname), tbl)
        rows = (tbl.get("data") or {}).get("entries") or (tbl.get("data") or {}).get("auras") or []
        if fname == "damagedone.json":
            dd_entries = rows
        elif fname == "healing.json":
            hd_entries = rows
        print(f"  table {fname:20s}: {len(rows)} rows")

    # 3b. Healing Received by target
    hr_tbl = wcl.fetch_table(cli, code, "Healing", boss_ids, view_by="Target")
    wcl.dump_json(os.path.join(out, "tables", "healing_received.json"), hr_tbl)

    # 4. Players roster merged from actors + playerDetails + DamageDone
    players = _merge_players((raw.get("masterData") or {}).get("actors") or [], pd, dd_entries)
    wcl.dump_json(os.path.join(out, "players.json"), players)
    player_ids = [p["id"] for p in players]
    print(f"  players.json: {len(players)} active raiders")

    # 5. Per-player Buffs, Casts, and Healer Spell tables (batched)
    pbuffs = wcl.fetch_player_buffs_batch(cli, code, boss_ids, player_ids)
    wcl.dump_json(os.path.join(out, "tables", "player_buffs.json"), pbuffs)
    pcasts = wcl.fetch_player_casts_batch(cli, code, boss_ids, player_ids)
    wcl.dump_json(os.path.join(out, "tables", "player_casts.json"), pcasts)
    healer_like_ids = sorted(
        {p["id"] for p in players if "healer" in (p.get("roles") or [])}
        | {e["id"] for e in hd_entries if isinstance(e.get("id"), int) and (e.get("total") or 0) >= 25_000}
    )
    pheal = wcl.fetch_player_healing_batch(cli, code, boss_ids, healer_like_ids)
    wcl.dump_json(os.path.join(out, "tables", "player_healing.json"), pheal)
    print(f"  per-player tables: buffs={len(pbuffs)}, casts={len(pcasts)}, healing={len(pheal)}")

    # 5b. Trash per-player casts & enemy debuffs (when report has real boss fights)
    trash_pcasts: dict[str, list[dict[str, Any]]] | None = None
    trash_pull_cnt = 0
    if real_boss_fights:
        trash_pcasts, trash_pull_cnt = _fetch_trash_tables(cli, code, fights, player_ids, out)

    # 6. Overall best pull snapshot (prefers unresolved progression boss if wipes exist? No, keep shortest kill / best wipe for v3 compat)
    kills = [f for f in boss_fights if f.get("kill")]
    wipes = [f for f in boss_fights if f.get("kill") is False]
    best = _pick_best_fight(boss_fights)
    if best:
        bid = [best["id"]]
        for dtype, fname in [
            ("DamageDone", "damagedone.json"),
            ("Healing", "healing.json"),
            ("DamageTaken", "damagetaken.json"),
            ("Deaths", "deaths.json"),
        ]:
            tbl = wcl.fetch_table(cli, code, dtype, bid)
            wcl.dump_json(os.path.join(out, "tables", "best_pull", fname), tbl)
        best_hr = wcl.fetch_table(cli, code, "Healing", bid, view_by="Target")
        wcl.dump_json(os.path.join(out, "tables", "best_pull", "healing_received.json"), best_hr)
        best_pbuffs = wcl.fetch_player_buffs_batch(cli, code, bid, player_ids)
        wcl.dump_json(os.path.join(out, "tables", "best_pull", "player_buffs.json"), best_pbuffs)
        best_pd = wcl.fetch_player_details(cli, code, bid)
        wcl.dump_json(os.path.join(out, "tables", "best_pull", "player_details.json"), best_pd)
        print(f"  overall best_pull (fight {best['id']}): saved")

    # 7. Paginated raw events (raid-wide)
    end_ms = float(raw.get("endTime") or max(f.get("endTime") or 0 for f in fights) + 1000)
    ev_cache: dict[str, list[dict[str, Any]]] = {}
    for etype in EVENTS:
        evs = wcl.fetch_events(cli, code, etype, boss_ids, end_ms)
        ev_cache[etype] = evs
        fname = etype.lower() + ".json" if etype != "CombatantInfo" else "combatant_info.json"
        wcl.dump_json(os.path.join(out, "events", fname), evs)
        print(f"  events {fname:20s}: {len(evs)} events")

    # 8. In-combat consumable casts
    cons_ids = _load_combat_consumable_ids(abilities)
    cons_casts = wcl.fetch_consumable_casts_batch(cli, code, boss_ids, cons_ids, end_ms)
    wcl.dump_json(os.path.join(out, "events", "consumable_casts.json"), cons_casts)
    print(f"  events consumable_casts.json: {len(cons_casts)} casts ({len(cons_ids)} matched spell IDs)")

    # 9. Per-encounter isolated archives (v4 multi-boss native!)
    by_enc: dict[tuple[int, str], list[dict[str, Any]]] = collections.defaultdict(list)
    for f in boss_fights:
        eid = int(f.get("encounterID") or 0)
        if eid > 0:
            by_enc[(eid, f.get("name") or f"Encounter {eid}")].append(f)

    enc_summaries: list[dict[str, Any]] = []
    for (eid, ename), efights in sorted(by_enc.items(), key=lambda x: min(f.get("startTime") or 0 for f in x[1])):
        print(f"  encounter {eid} ({ename}): {len(efights)} pull(s)")
        emeta = _archive_encounter(
            cli, code, eid, ename, efights, out, player_ids,
            ev_cache.get("Deaths", []), all_positions=args.all_positions,
        )
        enc_summaries.append({
            "id": eid,
            "name": ename,
            "pulls": emeta["pulls"],
            "kills": emeta["kills"],
            "wipes": emeta["wipes"],
            "deaths": emeta["deaths"],
            "is_progression": emeta["is_progression"],
            "best_fight_id": emeta["best_fight_id"],
            "best_kill": emeta["best_kill"],
            "best_hp_left_pct": emeta["best_hp_left_pct"],
            "best_duration_s": emeta["best_duration_s"],
            "has_positioning": bool(emeta["positioning_fights"]),
            "has_rankings": emeta["has_rankings"],
        })

    # 10. Manifest (schema_version 4)
    start_date = (_iso(raw.get("startTime")) or "")[:10]
    default_label = f"{(raw.get('zone') or {}).get('name') or raw.get('title') or code} - {start_date}"
    manifest = {
        "schema_version": 4,
        "code": code,
        "label": args.label or default_label,
        "source_url": f"https://forever.warcraftlogs.com/reports/{code}",
        "site": site,
        "fetched_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "start": _iso(raw.get("startTime")),
        "title": raw.get("title"),
        "zone": (raw.get("zone") or {}).get("name"),
        "zone_id": (raw.get("zone") or {}).get("id"),
        "owner": (raw.get("owner") or {}).get("name"),
        "guild": (raw.get("guild") or {}).get("name"),
        "encounters": enc_summaries,
        "boss_fight_ids": boss_ids,
        "boss_pulls": len(boss_ids),
        "trash_pulls": trash_pull_cnt,
        "has_trash_casts": trash_pcasts is not None,
        "kills": len(kills),
        "wipes": len(wipes),
        "best_pull": {
            "fight": best["id"],
            "encounter_id": best.get("encounterID"),
            "encounter_name": best.get("name"),
            "kill": bool(best.get("kill")),
            "boss_hp_left_pct": best.get("fightPercentage"),
            "duration_s": best.get("duration_s"),
        }
        if best
        else None,
        "rate_limit": cli.last_rate_limit,
    }
    wcl.dump_json(os.path.join(out, "manifest.json"), manifest)
    print(f"Archived v4 {code} -> {out} ({len(boss_ids)} pulls, {len(kills)} kills, {len(wipes)} wipes, {len(enc_summaries)} encounters)")
    try:
        import raid_db  # noqa: E402
        db_info = raid_db.build_db(data_dir=os.path.join(ROOT, "data"), ref_dir=os.path.join(ROOT, "reference"), report_code=code)
        print(f"Updated SQLite index -> {db_info['db_path']} ({db_info['mode']}, {db_info['elapsed_s']}s)")
    except Exception as exc:
        print(f"WARNING: failed to update SQLite index: {exc}", file=sys.stderr)
    if cli.last_rate_limit:
        rl = cli.last_rate_limit
        print(f"WCL API points spent this hour: {rl.get('pointsSpentThisHour')} / {rl.get('limitPerHour')}")


if __name__ == "__main__":
    main()
