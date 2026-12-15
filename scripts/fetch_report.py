#!/usr/bin/env python3
"""Fetch one Warcraft Logs report into data/<code>/ with full uncompacted detail.

Usage:
  python3 scripts/fetch_report.py <report-code-or-URL> [--site forever] [--label "..."]

Captures:
  - report.json              metadata, zone, fights with duration_s
  - players.json             roles, specs, itemLevel, stats, full equipped gear + enchants
  - abilities.json           masterData.abilities spell ID -> name map
  - tables/*.json            UNCOMPACTED boss-pull tables (DamageDone, Healing, DamageTaken,
                             Deaths, Casts, Buffs, Debuffs, EnemyDebuffs, Interrupts, Dispels)
  - tables/player_buffs.json   per-player Buffs tables (catches all Forever elixirs & raid buffs)
  - tables/player_casts.json   per-player complete Casts (cooldowns, defensives, utility, CPM)
  - tables/player_healing.json per-healer complete spell healing & overheal breakdown
  - tables/healing_received.json  Healing viewBy:Target (exact healing received per player/tank)
  - tables/best_pull/*.json  uncompacted DamageDone/Healing/HealingReceived/DamageTaken/Deaths/PlayerBuffs for best pull
  - events/combatant_info.json  per-pull CombatantInfo (pull-by-pull auras, gear, temp enchants)
  - events/deaths.json       raw death events with timestamps
  - events/dispels.json      raw dispel events
  - events/debuffs.json      raw debuff events (mechanics, stacks, hold times)
  - events/consumable_casts.json  in-combat potion/rune/healthstone/sapper/prot-pot casts
  - manifest.json            summary index of the archived report
"""
from __future__ import annotations

import argparse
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


def _iso(ms: Any) -> str | None:
    if not isinstance(ms, (int, float)):
        return None
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).isoformat(timespec="seconds")


def _load_combat_consumable_ids(abilities: list[dict[str, Any]]) -> list[int]:
    """Intersect report abilities with known combat consumable IDs/patterns."""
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
    """Combine masterData actors + playerDetails (roles, gear, enchants, stats) into players.json."""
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

    # Attach spec/ilvl hints from DamageDone if any player wasn't in playerDetails
    for e in damage_entries:
        pid = e.get("id")
        if pid in by_id:
            rec = by_id[pid]
            if not rec["item_level"] and e.get("itemLevel"):
                rec["item_level"] = e["itemLevel"]
            if not rec["specs"] and e.get("icon"):
                rec["specs"].append(e["icon"])

    # Determine primary role/spec (will be refined by analyzer using actual pull counts)
    for rec in by_id.values():
        if rec["roles"]:
            rec["primary_role"] = rec["roles"][0]
        if rec["specs"]:
            rec["primary_spec"] = rec["specs"][0]

    # Only keep players who appeared in boss pulls (have at least one role or gear)
    active = [p for p in by_id.values() if p["roles"] or p["gear"]]
    return sorted(active, key=lambda x: x["id"])


def main() -> None:
    ap = argparse.ArgumentParser(description="Archive a Warcraft Logs report into data/<code>/.")
    ap.add_argument("report", help="Warcraft Logs report code or URL")
    ap.add_argument("--site", default=None, help="WCL site (default: auto-detect, forever -> vanilla)")
    ap.add_argument("--label", default=None, help="Friendly label for manifest.json")
    ap.add_argument("--include-trash", action="store_true", help="Include trash fights if no boss pulls exist")
    args = ap.parse_args()

    code = wcl.report_code(args.report)
    site = args.site or wcl.detect_site(args.report, default="forever")
    cli = wcl.client(site)

    print(f"Fetching report {code} (site={site}, host={cli.host})...")
    raw = wcl.fetch_report_meta(cli, code)
    raw_fights = raw.get("fights") or []
    fights = []
    for f in raw_fights:
        s, e = f.get("startTime"), f.get("endTime")
        dur = round((e - s) / 1000) if isinstance(s, (int, float)) and isinstance(e, (int, float)) else None
        fights.append({**f, "duration_s": dur})

    boss_fights = [f for f in fights if (f.get("encounterID") or 0) > 0]
    if not boss_fights:
        if args.include_trash:
            boss_fights = fights
        else:
            raise SystemExit("Report has no boss fights (encounterID > 0). Pass --include-trash to archive trash.")
    boss_ids = [f["id"] for f in boss_fights]

    out = os.path.join(ROOT, "data", code)
    os.makedirs(os.path.join(out, "tables", "best_pull"), exist_ok=True)
    os.makedirs(os.path.join(out, "events"), exist_ok=True)

    # 1. Core report metadata + abilities dictionary
    wcl.dump_json(
        os.path.join(out, "report.json"),
        {
            "code": code,
            "title": raw.get("title"),
            "zone": raw.get("zone"),
            "owner": raw.get("owner"),
            "guild": raw.get("guild"),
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

    # 3. Uncompacted tables across all boss pulls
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

    # 3b. Healing Received by target (exposes tank/raid healing coverage gaps)
    hr_tbl = wcl.fetch_table(cli, code, "Healing", boss_ids, view_by="Target")
    wcl.dump_json(os.path.join(out, "tables", "healing_received.json"), hr_tbl)
    hr_rows = (hr_tbl.get("data") or {}).get("entries") or []
    print(f"  table healing_received.json: {len(hr_rows)} rows")

    # 4. Players roster merged from actors + playerDetails + DamageDone
    players = _merge_players((raw.get("masterData") or {}).get("actors") or [], pd, dd_entries)
    wcl.dump_json(os.path.join(out, "players.json"), players)
    player_ids = [p["id"] for p in players]
    print(f"  players.json: {len(players)} active raiders")

    # 5. Per-player Buffs, Casts, and Healer Spell tables (batched)
    pbuffs = wcl.fetch_player_buffs_batch(cli, code, boss_ids, player_ids)
    wcl.dump_json(os.path.join(out, "tables", "player_buffs.json"), pbuffs)
    print(f"  table player_buffs.json   : {len(pbuffs)} players")

    pcasts = wcl.fetch_player_casts_batch(cli, code, boss_ids, player_ids)
    wcl.dump_json(os.path.join(out, "tables", "player_casts.json"), pcasts)
    print(f"  table player_casts.json   : {len(pcasts)} players")

    healer_like_ids = sorted(
        {
            p["id"]
            for p in players
            if "healer" in (p.get("roles") or [])
        }
        | {
            e["id"]
            for e in hd_entries
            if isinstance(e.get("id"), int) and (e.get("total") or 0) >= 25_000
        }
    )
    pheal = wcl.fetch_player_healing_batch(cli, code, boss_ids, healer_like_ids)
    wcl.dump_json(os.path.join(out, "tables", "player_healing.json"), pheal)
    print(f"  table player_healing.json : {len(pheal)} players")

    # 6. Identify best pull (or last kill) per encounter and snapshot clean tables + buffs for overall best pull
    kills = [f for f in boss_fights if f.get("kill")]
    wipes = [f for f in boss_fights if f.get("kill") is False]
    best = None
    if kills:
        best = min(kills, key=lambda f: f.get("duration_s") or 10**9)
    elif wipes:
        best = min(wipes, key=lambda f: (f.get("fightPercentage") if f.get("fightPercentage") is not None else 100.0))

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
        print(f"  best_pull (fight {best['id']}): tables + player_buffs + player_details saved")

    # 7. Paginated raw events (CombatantInfo, Deaths, Dispels, Debuffs)
    end_ms = float(raw.get("endTime") or max(f.get("endTime") or 0 for f in fights) + 1000)
    for etype in EVENTS:
        evs = wcl.fetch_events(cli, code, etype, boss_ids, end_ms)
        fname = etype.lower() + ".json" if etype != "CombatantInfo" else "combatant_info.json"
        wcl.dump_json(os.path.join(out, "events", fname), evs)
        print(f"  events {fname:20s}: {len(evs)} events")

    # 8. In-combat consumable casts (batched by abilityID)
    cons_ids = _load_combat_consumable_ids(abilities)
    cons_casts = wcl.fetch_consumable_casts_batch(cli, code, boss_ids, cons_ids, end_ms)
    wcl.dump_json(os.path.join(out, "events", "consumable_casts.json"), cons_casts)
    print(f"  events consumable_casts.json: {len(cons_casts)} casts ({len(cons_ids)} matched spell IDs)")

    # 9. Manifest
    encounters = sorted(
        {(f.get("encounterID"), f.get("name")) for f in boss_fights if (f.get("encounterID") or 0) > 0}
    )
    start_date = (_iso(raw.get("startTime")) or "")[:10]
    default_label = f"{(raw.get('zone') or {}).get('name') or raw.get('title') or code} - {start_date}"
    manifest = {
        "schema_version": 3,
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
        "encounters": [{"id": eid, "name": ename} for eid, ename in encounters],
        "boss_fight_ids": boss_ids,
        "boss_pulls": len(boss_ids),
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
    print(f"Archived {code} -> {out} ({len(boss_ids)} pulls, {len(kills)} kills, {len(wipes)} wipes)")
    if cli.last_rate_limit:
        rl = cli.last_rate_limit
        print(f"WCL API points spent this hour: {rl.get('pointsSpentThisHour')} / {rl.get('limitPerHour')}")


if __name__ == "__main__":
    main()
