#!/usr/bin/env python3
"""SQLite query index builder and read-only CLI for archived Rank One raid logs.

Pure Python 3.10+ stdlib. Reuses analyze.run_multi() so every row in data/raids.sqlite
matches the canonical Markdown reports with zero duplicate calculation logic.

Usage:
  python3 scripts/raid_db.py build [--report CODE] [--db PATH]
  python3 scripts/raid_db.py raids
  python3 scripts/raid_db.py boss --encounter X [--report CODE]
  python3 scripts/raid_db.py player --name X [--report CODE] [--encounter X]
  python3 scripts/raid_db.py deaths [--report CODE] [--encounter X] [--player X] [--fight N] [--all] [--category X] [--limit N]
  python3 scripts/raid_db.py mechanics [--report CODE] [--encounter X] [--player X] [--classification X] [--all]
  python3 scripts/raid_db.py gear [--report CODE] [--encounter X] [--player X]
  python3 scripts/raid_db.py casts [--report CODE] [--encounter X] [--player X] [--ability X] [--limit N]
  python3 scripts/raid_db.py compare [--encounter X] [--player X]
  python3 scripts/raid_db.py schema
  python3 scripts/raid_db.py sql "SELECT ..." [--limit N]
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import re
import sqlite3
import sys
import time
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import analyze  # noqa: E402
from analyzers import common  # noqa: E402

SCHEMA_VERSION = "1"
DEFAULT_DB_PATH = os.path.join(common.DATA_DIR, "raids.sqlite")
MAX_RESULT_CHARS = 8000
MAX_SQL_LIMIT = 100
DEFAULT_SQL_LIMIT = 50
QUERY_TIMEOUT_S = 2.0

TABLES = (
    "reports",
    "encounters",
    "fights",
    "player_performance",
    "player_readiness",
    "player_gear",
    "deaths",
    "mechanics",
    "mechanic_offenders",
    "clump_events",
    "tank_armor_shred",
    "add_switches",
    "raid_debuffs",
    "ability_casts",
    "healer_details",
)

SCHEMA_SQL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE reports (
    code TEXT PRIMARY KEY,
    label TEXT,
    zone TEXT,
    zone_id INTEGER,
    raid_date TEXT,
    start_iso TEXT,
    owner TEXT,
    guild TEXT,
    source_url TEXT,
    pulls INTEGER,
    kills INTEGER,
    wipes INTEGER,
    schema_version INTEGER,
    fetched_at TEXT
);

CREATE TABLE encounters (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    pulls INTEGER,
    kills INTEGER,
    wipes INTEGER,
    deaths INTEGER,
    is_progression INTEGER,
    best_fight_id INTEGER,
    best_kill INTEGER,
    best_hp_left_pct REAL,
    best_duration_s INTEGER,
    median_kill_duration_s REAL,
    boss_max_hp INTEGER,
    kill_gap_hp INTEGER,
    kill_gap_s REAL,
    has_positioning INTEGER,
    has_rankings INTEGER,
    PRIMARY KEY (report_code, encounter_id)
);

CREATE TABLE fights (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    pull_num INTEGER,
    kill INTEGER,
    duration_s INTEGER,
    hp_left_pct REAL,
    total_deaths INTEGER,
    first_death_s REAL,
    first_death_player TEXT,
    first_death_role TEXT,
    PRIMARY KEY (report_code, fight_id)
);

CREATE TABLE player_performance (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    ilvl INTEGER,
    overall_dps REAL,
    best_dps REAL,
    boss_dps REAL,
    add_dps REAL,
    overall_hps REAL,
    best_hps REAL,
    overheal_pct REAL,
    active_pct REAL,
    alive_pct REAL,
    active_while_alive_pct REAL,
    cpm REAL,
    dispels INTEGER,
    interrupts INTEGER,
    rank_pct INTEGER,
    bracket_pct INTEGER,
    bench_pct REAL,
    deaths INTEGER,
    early_deaths INTEGER,
    avoidable_dmg INTEGER,
    flags TEXT,
    PRIMARY KEY (report_code, encounter_id, player_name)
);

CREATE TABLE player_readiness (
    report_code TEXT,
    raid_date TEXT,
    player_name TEXT,
    class TEXT,
    spec TEXT,
    role TEXT,
    subrole TEXT,
    ilvl INTEGER,
    missing_std_enchants_count INTEGER,
    missing_std_enchants TEXT,
    missing_rep_enchants TEXT,
    weak_items_count INTEGER,
    weak_items TEXT,
    prebis_matches INTEGER,
    prebis_checked INTEGER,
    prebis_pct REAL,
    consume_score INTEGER,
    flasks TEXT,
    elixirs TEXT,
    elixir_uptime_pct REAL,
    food_uptime_pct REAL,
    weapon_enchants TEXT,
    weapon_enchant_pct REAL,
    combat_consumes_total INTEGER,
    combat_consumes TEXT,
    missing_consumes TEXT,
    PRIMARY KEY (report_code, player_name)
);

CREATE TABLE player_gear (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    spec TEXT,
    slot TEXT,
    item_id INTEGER,
    item_name TEXT,
    ilvl INTEGER,
    quality INTEGER,
    enchant_name TEXT,
    enchant_tier TEXT,
    enchant_missing INTEGER,
    match_status TEXT,
    is_weak INTEGER,
    weak_reason TEXT,
    upgrade_target TEXT,
    PRIMARY KEY (report_code, encounter_id, player_name, slot)
);

CREATE TABLE deaths (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    death_order INTEGER,
    is_early INTEGER,
    offset_s REAL,
    danger_s REAL,
    player_name TEXT,
    role TEXT,
    spec TEXT,
    killing_blow TEXT,
    fatal_chain TEXT,
    damage_total INTEGER,
    healing_total INTEGER,
    heal_ratio_pct REAL,
    max_hp INTEGER,
    overkill INTEGER,
    is_close_call INTEGER,
    armor_shred_hit INTEGER,
    healer_mana_summary TEXT,
    survival_consume TEXT,
    avoidable_dmg INTEGER,
    category TEXT,
    tags TEXT
);

CREATE TABLE mechanics (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    ability_name TEXT,
    classification TEXT,
    label TEXT,
    applies_to TEXT,
    flagged INTEGER,
    our_nt_dpm INTEGER,
    base_nt_dpm INTEGER,
    baseline_ratio REAL,
    total_raid_dmg INTEGER,
    nt_dmg INTEGER,
    tank_dmg INTEGER,
    clumps_count INTEGER,
    closest_yd REAL,
    pos_note TEXT,
    how_to_fix TEXT,
    PRIMARY KEY (report_code, encounter_id, ability_name)
);

CREATE TABLE mechanic_offenders (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    ability_name TEXT,
    classification TEXT,
    flagged INTEGER,
    player_name TEXT,
    role TEXT,
    spec TEXT,
    total_dmg INTEGER,
    per_pull_dmg INTEGER,
    best_pull_dmg INTEGER,
    PRIMARY KEY (report_code, encounter_id, ability_name, player_name)
);

CREATE TABLE clump_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    offset_s REAL,
    ability_name TEXT,
    target_spread_yd REAL,
    player_count INTEGER,
    min_dist_yd REAL,
    avg_dist_yd REAL,
    total_dmg INTEGER,
    players_hit TEXT,
    close_pairs TEXT
);

CREATE TABLE tank_armor_shred (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    tank_name TEXT,
    baseline_armor INTEGER,
    threshold_armor INTEGER,
    shredded_hits INTEGER,
    shredded_dmg INTEGER,
    min_armor INTEGER,
    total_melee_hits INTEGER,
    PRIMARY KEY (report_code, encounter_id, fight_id, tank_name)
);

CREATE TABLE add_switches (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    fight_id INTEGER,
    add_name TEXT,
    add_share_pct REAL,
    player_name TEXT,
    role TEXT,
    spec TEXT,
    delay_s REAL,
    total_dmg INTEGER,
    hits INTEGER,
    PRIMARY KEY (report_code, encounter_id, fight_id, add_name, player_name)
);

CREATE TABLE raid_debuffs (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    debuff_name TEXT,
    uptime_pct REAL,
    target_pct REAL,
    uses INTEGER,
    is_low INTEGER,
    impact TEXT,
    PRIMARY KEY (report_code, encounter_id, debuff_name)
);

CREATE TABLE ability_casts (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    role TEXT,
    spec TEXT,
    ability_name TEXT,
    casts INTEGER,
    cpm REAL,
    PRIMARY KEY (report_code, encounter_id, player_name, ability_name)
);

CREATE TABLE healer_details (
    report_code TEXT,
    raid_date TEXT,
    encounter_id INTEGER,
    encounter_name TEXT,
    player_name TEXT,
    spec TEXT,
    overall_hps REAL,
    raw_hps REAL,
    best_hps REAL,
    overheal_pct REAL,
    active_pct REAL,
    cpm REAL,
    dispels INTEGER,
    mana_min_pct REAL,
    mana_med_pct REAL,
    tank_share_pct REAL,
    triage_attempts INTEGER,
    triage_healing INTEGER,
    mana_recovery TEXT,
    top_spells TEXT,
    PRIMARY KEY (report_code, encounter_id, player_name)
);

CREATE INDEX idx_perf_player_date ON player_performance(player_name, raid_date);
CREATE INDEX idx_deaths_player_date ON deaths(player_name, raid_date);
CREATE INDEX idx_deaths_enc_fight ON deaths(report_code, encounter_id, fight_id);
CREATE INDEX idx_offenders_player_flag ON mechanic_offenders(player_name, flagged);
CREATE INDEX idx_casts_player_ability ON ability_casts(player_name, ability_name);
CREATE INDEX idx_gear_player_report ON player_gear(player_name, report_code);
CREATE INDEX idx_clumps_enc ON clump_events(report_code, encounter_id);
"""


# --- Builder helpers -------------------------------------------------------------------------

def _list_report_codes(data_dir: str) -> list[str]:
    if not os.path.isdir(data_dir):
        return []
    codes = [
        d
        for d in os.listdir(data_dir)
        if os.path.isdir(os.path.join(data_dir, d))
        and os.path.isfile(os.path.join(data_dir, d, "manifest.json"))
    ]
    return sorted(codes)


def _raid_date(manifest: dict[str, Any]) -> str:
    start = str(manifest.get("start") or "")
    if len(start) >= 10 and start[4] == "-" and start[7] == "-":
        return start[:10]
    m = re.search(r"(\d{4}-\d{2}-\d{2})", str(manifest.get("label") or ""))
    if m:
        return m.group(1)
    fetched = str(manifest.get("fetched_at") or "")
    return fetched[:10] if len(fetched) >= 10 else ""


def _fmt_fatal_chain(dmg_abs: list[dict[str, Any]]) -> str:
    return " + ".join(
        f"{a.get('name', '?')} {int(a.get('total') or 0):,}"
        for a in (dmg_abs or [])[:3]
        if int(a.get("total") or 0) > 0
    )


def _fmt_healer_mana(hm: list[dict[str, Any]]) -> str:
    if not hm:
        return ""
    return " / ".join(
        f"{str(h.get('name', '?')).split()[0]} {float(h.get('mana_pct') or 0):.0f}%"
        for h in hm[:4]
    )


def _insert_gear_rows(
    cur: sqlite3.Cursor,
    report_code: str,
    raid_date: str,
    encounter_id: int,
    encounter_name: str,
    gear_res: dict[str, Any],
) -> None:
    rows = []
    for p in gear_res.get("players") or []:
        pname = p.get("name") or ""
        spec = p.get("spec") or ""
        missing_std = set(p.get("missing_standard") or [])
        missing_rep = set(p.get("missing_rep") or [])
        weak_by_slot = {
            w.get("slot"): w.get("reason") or ""
            for w in (p.get("weak_items") or [])
            if w.get("slot")
        }
        up_by_slot = {
            u.get("slot"): u.get("target") or ""
            for u in (p.get("upgrade_suggestions") or [])
            if u.get("slot")
        }
        seen_slots: set[str] = set()
        for sl in p.get("slots") or []:
            sname = sl.get("slot") or ""
            if not sname:
                continue
            seen_slots.add(sname)
            ench_missing = 1 if (sname in missing_std or sname in missing_rep) else 0
            is_weak = 1 if sname in weak_by_slot else 0
            rows.append((
                report_code,
                raid_date,
                encounter_id,
                encounter_name,
                pname,
                spec,
                sname,
                sl.get("item_id"),
                sl.get("name") or "",
                sl.get("ilvl"),
                sl.get("quality"),
                sl.get("enchant") or "",
                sl.get("enchant_tier") or "none",
                ench_missing,
                sl.get("ref_status") or "",
                is_weak,
                weak_by_slot.get(sname, ""),
                up_by_slot.get(sname, ""),
            ))
        for w in p.get("weak_items") or []:
            sname = w.get("slot") or ""
            if sname and sname not in seen_slots:
                seen_slots.add(sname)
                rows.append((
                    report_code,
                    raid_date,
                    encounter_id,
                    encounter_name,
                    pname,
                    spec,
                    sname,
                    0,
                    w.get("name") or "(EMPTY)",
                    w.get("ilvl") or 0,
                    0,
                    "",
                    "none",
                    0,
                    "",
                    1,
                    w.get("reason") or "empty slot",
                    up_by_slot.get(sname, ""),
                ))
    cur.executemany(
        """INSERT OR REPLACE INTO player_gear (
            report_code, raid_date, encounter_id, encounter_name, player_name, spec,
            slot, item_id, item_name, ilvl, quality, enchant_name, enchant_tier,
            enchant_missing, match_status, is_weak, weak_reason, upgrade_target
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        rows,
    )


def _ingest_report_conn(
    conn: sqlite3.Connection,
    code: str,
    data_dir: str,
    ref_dir: str,
) -> None:
    cur = conn.cursor()
    root_out, enc_outs = analyze.run_multi(code, data_dir=data_dir, ref_dir=ref_dir)
    root_bundle = root_out["bundle"]
    manifest = root_bundle["manifest"]
    rdate = _raid_date(manifest)

    # Delete existing rows for this report (idempotent upsert)
    cur.execute("DELETE FROM reports WHERE code = ?", (code,))
    for tbl in TABLES:
        if tbl != "reports":
            cur.execute(f"DELETE FROM {tbl} WHERE report_code = ?", (code,))

    cur.execute(
        """INSERT INTO reports (
            code, label, zone, zone_id, raid_date, start_iso, owner, guild,
            source_url, pulls, kills, wipes, schema_version, fetched_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            code,
            manifest.get("label") or code,
            manifest.get("zone") or "",
            manifest.get("zone_id"),
            rdate,
            manifest.get("start") or "",
            manifest.get("owner") or "",
            manifest.get("guild") or "",
            manifest.get("source_url") or "",
            int(manifest.get("boss_pulls") or 0),
            int(manifest.get("kills") or 0),
            int(manifest.get("wipes") or 0),
            int(manifest.get("schema_version") or 3),
            manifest.get("fetched_at") or "",
        ),
    )

    # Player readiness (raid-wide merge of gear + consumes)
    gear_by_player = {p["name"]: p for p in (root_out["gear"].get("players") or [])}
    cons_by_player = {p["name"]: p for p in (root_out["consumes"].get("players") or [])}
    readiness_rows = []
    for p in root_bundle["players"]:
        pname = p["name"]
        gp = gear_by_player.get(pname) or {}
        cp = cons_by_player.get(pname) or {}
        weak_str = ", ".join(
            f"{w.get('slot')}: {w.get('name')} ({w.get('reason')})"
            for w in (gp.get("weak_items") or [])
        )
        cc_dict = cp.get("combat_consumables") or {}
        cc_str = ", ".join(f"{k} x{v}" for k, v in sorted(cc_dict.items()))
        readiness_rows.append((
            code,
            rdate,
            pname,
            p.get("class") or "",
            gp.get("spec") or p.get("spec") or "",
            p.get("role") or "",
            p.get("subrole") or "",
            gp.get("ilvl") or p.get("item_level") or 0,
            len(gp.get("missing_standard") or []),
            ", ".join(gp.get("missing_standard") or []),
            ", ".join(gp.get("missing_rep") or []),
            len(gp.get("weak_items") or []),
            weak_str,
            gp.get("prebis_matches") or 0,
            gp.get("prebis_checked") or 0,
            gp.get("prebis_pct"),
            cp.get("score"),
            ", ".join(cp.get("flasks") or []),
            ", ".join(cp.get("elixirs") or []),
            cp.get("elixir_uptime_pct"),
            cp.get("food_uptime_pct"),
            ", ".join(cp.get("weapon_enchants") or []),
            cp.get("weapon_enchant_pct"),
            int(cp.get("total_combat_uses") or 0),
            cc_str,
            "; ".join(cp.get("missing") or []),
        ))
    cur.executemany(
        """INSERT INTO player_readiness (
            report_code, raid_date, player_name, class, spec, role, subrole, ilvl,
            missing_std_enchants_count, missing_std_enchants, missing_rep_enchants,
            weak_items_count, weak_items, prebis_matches, prebis_checked, prebis_pct,
            consume_score, flasks, elixirs, elixir_uptime_pct, food_uptime_pct,
            weapon_enchants, weapon_enchant_pct, combat_consumes_total,
            combat_consumes, missing_consumes
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        readiness_rows,
    )

    # Raid-wide gear snapshot (encounter_id = 0)
    _insert_gear_rows(cur, code, rdate, 0, "__RAID__", root_out["gear"])

    # Raid-wide ability casts (encounter_id = 0)
    root_boss_min = max(1e-6, float(root_bundle.get("total_boss_ms") or 0) / 60_000.0)
    pcasts_raw = (root_bundle["tables"].get("player_casts") or {})
    raid_cast_rows = []
    for pid_s, ab_list in pcasts_raw.items():
        try:
            pid = int(pid_s)
        except ValueError:
            continue
        p = root_bundle["players_by_id"].get(pid)
        if not p:
            continue
        merged: dict[str, int] = collections.defaultdict(int)
        for ab in ab_list or []:
            nm = ab.get("name") or ""
            cnt = int(ab.get("total") or 0)
            if nm and cnt > 0:
                merged[nm] += cnt
        for nm, cnt in merged.items():
            raid_cast_rows.append((
                code, rdate, 0, "__RAID__", p["name"], p["role"], p["spec"],
                nm, cnt, round(cnt / root_boss_min, 2),
            ))
    cur.executemany(
        """INSERT OR REPLACE INTO ability_casts (
            report_code, raid_date, encounter_id, encounter_name, player_name,
            role, spec, ability_name, casts, cpm
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        raid_cast_rows,
    )

    # Per-encounter tables
    enc_meta_map = {
        int(e.get("id") or 0): e for e in (manifest.get("encounters") or [])
    }
    for enc_out in enc_outs:
        eb = enc_out["bundle"]
        eid = int(eb.get("encounter_id") or ((eb["manifest"].get("best_pull") or {}).get("encounter_id")) or 0)
        ename = eb.get("encounter_name") or ((eb["manifest"].get("best_pull") or {}).get("encounter_name")) or f"Encounter {eid}"
        em = enc_meta_map.get(eid) or eb.get("encounter_meta") or {}
        best_meta = eb["manifest"].get("best_pull") or {}
        pos_res = enc_out["positioning"]
        wipes_res = enc_out["wipes"]
        perf_res = enc_out["performance"]
        mech_res = enc_out["mechanics"]
        death_res = enc_out["deaths"]
        heal_res = enc_out["healing"]

        kg = wipes_res.get("kill_gap") or {}
        kills = int(em.get("kills") if em.get("kills") is not None else eb["manifest"].get("kills") or 0)
        wipes_cnt = int(em.get("wipes") if em.get("wipes") is not None else eb["manifest"].get("wipes") or 0)
        pulls_cnt = int(em.get("pulls") if em.get("pulls") is not None else len(eb.get("boss_fights") or []))
        total_deaths = int(death_res.get("total_deaths") or 0)

        cur.execute(
            """INSERT OR REPLACE INTO encounters (
                report_code, raid_date, encounter_id, encounter_name, pulls, kills, wipes,
                deaths, is_progression, best_fight_id, best_kill, best_hp_left_pct,
                best_duration_s, median_kill_duration_s, boss_max_hp, kill_gap_hp,
                kill_gap_s, has_positioning, has_rankings
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                code,
                rdate,
                eid,
                ename,
                pulls_cnt,
                kills,
                wipes_cnt,
                total_deaths,
                1 if wipes_cnt > 0 else 0,
                best_meta.get("fight"),
                1 if best_meta.get("kill") else 0,
                best_meta.get("boss_hp_left_pct"),
                best_meta.get("duration_s"),
                perf_res.get("median_kill_duration_s"),
                pos_res.get("boss_max_hp") or kg.get("est_boss_max_hp"),
                kg.get("est_remaining_hp"),
                kg.get("seconds_short"),
                1 if pos_res.get("available") else 0,
                1 if perf_res.get("has_rankings") else 0,
            ),
        )

        # Fights
        fight_rows = []
        for idx, fl in enumerate(wipes_res.get("pulls") or [], start=1):
            early = fl.get("early_deaths") or []
            d0 = early[0] if early else None
            fight_rows.append((
                code,
                rdate,
                eid,
                ename,
                fl.get("fight"),
                idx,
                1 if fl.get("kill") else 0,
                fl.get("duration_s"),
                fl.get("hp_left_pct"),
                int(fl.get("total_deaths") or 0),
                d0.get("offset_s") if d0 else None,
                d0.get("player") if d0 else "",
                d0.get("role") if d0 else "",
            ))
        cur.executemany(
            """INSERT OR REPLACE INTO fights (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                pull_num, kill, duration_s, hp_left_pct, total_deaths,
                first_death_s, first_death_player, first_death_role
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            fight_rows,
        )

        # Deaths (use all_records exposed by deaths.py)
        all_death_recs = death_res.get("all_records") or []
        deaths_by_player: collections.Counter = collections.Counter()
        early_by_player: collections.Counter = collections.Counter()
        death_rows = []
        for d in all_death_recs:
            pname = d.get("player") or ""
            deaths_by_player[pname] += 1
            if d.get("is_early"):
                early_by_player[pname] += 1
            kb = d.get("killing_blow")
            if isinstance(kb, dict):
                kb_str = kb.get("name") or ""
            else:
                kb_str = str(kb or "")
            surv = ", ".join(d.get("used_survival_consume") or [])
            death_rows.append((
                code,
                rdate,
                eid,
                ename,
                d.get("fight"),
                int(d.get("death_order") or 0),
                1 if d.get("is_early") else 0,
                d.get("offset_s"),
                d.get("danger_s"),
                pname,
                d.get("role") or "",
                d.get("spec") or "",
                kb_str,
                _fmt_fatal_chain(d.get("damage_abilities") or []),
                int(d.get("damage_total") or 0),
                int(d.get("healing_total") or 0),
                d.get("heal_ratio_pct"),
                d.get("max_hp"),
                int(d.get("overkill") or 0),
                1 if d.get("is_close_call") else 0,
                1 if d.get("armor_shred_hit") else 0,
                _fmt_healer_mana(d.get("healer_mana") or []),
                surv,
                int(d.get("avoidable_dmg") or 0),
                d.get("category") or "",
                ", ".join(d.get("tags") or []),
            ))
        cur.executemany(
            """INSERT INTO deaths (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                death_order, is_early, offset_s, danger_s, player_name, role, spec,
                killing_blow, fatal_chain, damage_total, healing_total, heal_ratio_pct,
                max_hp, overkill, is_close_call, armor_shred_hit, healer_mana_summary,
                survival_consume, avoidable_dmg, category, tags
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            death_rows,
        )

        # Mechanics + mechanic offenders + avoidable_dmg accumulation per player
        full_clumps_count: collections.Counter = collections.Counter()
        for ab_nm, cl_list in (pos_res.get("clumps_by_ability") or {}).items():
            full_clumps_count[ab_nm] = len(cl_list or [])
        avoidable_by_player: collections.Counter = collections.Counter()
        mech_rows = []
        off_rows = []
        for u in mech_res.get("unified") or []:
            aname = u.get("ability") or ""
            cls = u.get("classification") or ""
            flagged = 1 if u.get("flagged") else 0
            clumps = u.get("clumps") or []
            closest_yd = min((c.get("min_dist_yd") for c in clumps if c.get("min_dist_yd") is not None), default=None)
            clumps_cnt = max(len(clumps), full_clumps_count.get(aname, 0))
            ratio = u.get("ratio")
            mech_rows.append((
                code,
                rdate,
                eid,
                ename,
                aname,
                cls,
                u.get("label") or "",
                u.get("applies_to") or "",
                flagged,
                int(u.get("our_nt_dpm") or 0),
                int(u.get("base_nt_dpm") or 0),
                float(ratio) if ratio is not None else None,
                int(u.get("total_raid_dmg") or 0),
                int(u.get("nt_dmg") or 0),
                int(u.get("tank_dmg") or 0),
                clumps_cnt,
                closest_yd,
                u.get("pos_note") or "",
                u.get("how_to_fix") or "",
            ))
            for off in u.get("offenders") or []:
                oname = off.get("name") or ""
                orole = off.get("role") or ""
                otot = int(off.get("total") or 0)
                if flagged and cls in ("strictly_avoidable", "spread_positioning", "tank_only"):
                    if not (cls == "tank_only" and orole == "tank"):
                        avoidable_by_player[oname] += otot
                off_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    aname,
                    cls,
                    flagged,
                    oname,
                    orole,
                    off.get("spec") or "",
                    otot,
                    int(off.get("per_pull") or 0),
                    int(off.get("best_pull") or 0),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO mechanics (
                report_code, raid_date, encounter_id, encounter_name, ability_name,
                classification, label, applies_to, flagged, our_nt_dpm, base_nt_dpm,
                baseline_ratio, total_raid_dmg, nt_dmg, tank_dmg, clumps_count,
                closest_yd, pos_note, how_to_fix
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            mech_rows,
        )
        cur.executemany(
            """INSERT OR REPLACE INTO mechanic_offenders (
                report_code, raid_date, encounter_id, encounter_name, ability_name,
                classification, flagged, player_name, role, spec, total_dmg,
                per_pull_dmg, best_pull_dmg
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            off_rows,
        )

        # Clump events (deduplicated from clump_violations + clumps_by_ability)
        seen_clumps: set[tuple[Any, Any, Any]] = set()
        clump_rows = []
        raw_clumps = list(pos_res.get("clump_violations") or [])
        for cl_list in (pos_res.get("clumps_by_ability") or {}).values():
            raw_clumps.extend(cl_list or [])
        for cl in raw_clumps:
            key = (cl.get("fight"), cl.get("offset_s"), cl.get("ability"))
            if key in seen_clumps:
                continue
            seen_clumps.add(key)
            pairs_str = ", ".join(
                f"{a}-{b} ({d}yd)" for a, b, d in (cl.get("close_pairs") or [])
            )
            clump_rows.append((
                code,
                rdate,
                eid,
                ename,
                cl.get("fight"),
                cl.get("offset_s"),
                cl.get("ability") or "",
                cl.get("target_spread_yd"),
                int(cl.get("player_count") or 0),
                cl.get("min_dist_yd"),
                cl.get("avg_dist_yd"),
                int(cl.get("total_dmg") or 0),
                ", ".join(cl.get("players_hit") or []),
                pairs_str,
            ))
        cur.executemany(
            """INSERT INTO clump_events (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                offset_s, ability_name, target_spread_yd, player_count,
                min_dist_yd, avg_dist_yd, total_dmg, players_hit, close_pairs
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            clump_rows,
        )

        # Tank armor shred (per fight)
        shred_rows = []
        for t in pos_res.get("tank_armor_shred") or []:
            by_fight = t.get("by_fight") or {}
            if by_fight:
                for fid_k, fd in by_fight.items():
                    shred_rows.append((
                        code,
                        rdate,
                        eid,
                        ename,
                        int(fid_k),
                        t.get("name") or "",
                        int(t.get("baseline_armor") or 0),
                        int(t.get("threshold_armor") or 0),
                        int(fd.get("hits") or 0),
                        int(fd.get("dmg") or 0),
                        int(fd.get("min_armor") or 0),
                        int(t.get("total_melee_hits") or 0),
                    ))
            elif int(t.get("total_melee_hits") or 0) > 0:
                shred_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    0,
                    t.get("name") or "",
                    int(t.get("baseline_armor") or 0),
                    int(t.get("threshold_armor") or 0),
                    0,
                    0,
                    t.get("worst_armor"),
                    int(t.get("total_melee_hits") or 0),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO tank_armor_shred (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                tank_name, baseline_armor, threshold_armor, shredded_hits,
                shredded_dmg, min_armor, total_melee_hits
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            shred_rows,
        )

        # Add switches
        add_rows = []
        for add in mech_res.get("priority_adds") or []:
            aname = add.get("add_name") or ""
            share = add.get("share_pct")
            fid = add.get("fight") or best_meta.get("fight") or 0
            for pl in add.get("players") or []:
                add_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    int(fid),
                    aname,
                    share,
                    pl.get("name") or "",
                    pl.get("role") or "",
                    pl.get("spec") or "",
                    pl.get("delay_s"),
                    int(pl.get("total_dmg") or 0),
                    int(pl.get("hits") or 0),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO add_switches (
                report_code, raid_date, encounter_id, encounter_name, fight_id,
                add_name, add_share_pct, player_name, role, spec, delay_s,
                total_dmg, hits
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            add_rows,
        )

        # Raid debuffs
        debuff_rows = [
            (
                code,
                rdate,
                eid,
                ename,
                rd.get("name") or "",
                rd.get("uptime_pct"),
                rd.get("target_pct"),
                int(rd.get("uses") or 0),
                1 if rd.get("low") else 0,
                rd.get("impact") or "",
            )
            for rd in (perf_res.get("raid_debuffs") or [])
        ]
        cur.executemany(
            """INSERT OR REPLACE INTO raid_debuffs (
                report_code, raid_date, encounter_id, encounter_name, debuff_name,
                uptime_pct, target_pct, uses, is_low, impact
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            debuff_rows,
        )

        # Interrupts by player (encounter-scoped)
        int_by_pid: collections.Counter = collections.Counter()
        for entry in eb["tables"].get("interrupts") or []:
            pid = entry.get("id")
            if isinstance(pid, int):
                int_by_pid[pid] += int(entry.get("total") or 0)

        # Player performance (exact role deduplication across dps/tanks/healers)
        healer_detail_map = {h["name"]: h for h in (heal_res.get("healers") or [])}
        p_by_name = eb["players_by_name"]
        perf_rows = []
        for group_role, rows_list in (
            ("dps", perf_res.get("dps") or []),
            ("tank", perf_res.get("tanks") or []),
            ("healer", perf_res.get("healers") or []),
        ):
            for r in rows_list:
                pname = r.get("name") or ""
                pmeta = p_by_name.get(pname) or {}
                pid = r.get("id") or pmeta.get("id")
                hdet = healer_detail_map.get(pname) or {}
                cpm_val = r.get("cpm") if r.get("cpm") is not None else hdet.get("cpm")
                perf_rows.append((
                    code,
                    rdate,
                    eid,
                    ename,
                    pname,
                    pmeta.get("class") or "",
                    r.get("spec") or pmeta.get("spec") or "",
                    group_role,
                    r.get("ilvl"),
                    r.get("overall_dps"),
                    r.get("best_dps"),
                    r.get("boss_dps"),
                    r.get("add_dps"),
                    r.get("overall_hps"),
                    r.get("best_hps"),
                    r.get("overheal_pct"),
                    r.get("active_pct"),
                    r.get("alive_pct"),
                    r.get("active_while_alive_pct"),
                    cpm_val,
                    int(r.get("dispels") or 0),
                    int(int_by_pid.get(pid, 0)) if pid is not None else 0,
                    r.get("rank_pct"),
                    r.get("bracket_pct"),
                    r.get("bench_pct"),
                    int(deaths_by_player.get(pname, 0)),
                    int(early_by_player.get(pname, 0)),
                    int(avoidable_by_player.get(pname, 0)),
                    "; ".join(r.get("flags") or []),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO player_performance (
                report_code, raid_date, encounter_id, encounter_name, player_name,
                class, spec, role, ilvl, overall_dps, best_dps, boss_dps, add_dps,
                overall_hps, best_hps, overheal_pct, active_pct, alive_pct,
                active_while_alive_pct, cpm, dispels, interrupts, rank_pct,
                bracket_pct, bench_pct, deaths, early_deaths, avoidable_dmg, flags
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            perf_rows,
        )

        # Healer details
        hd_rows = []
        for h in heal_res.get("healers") or []:
            top_sp = ", ".join(
                f"{sp.get('name', '?')} {sp.get('share_pct', 0):.0f}%"
                for sp in (h.get("top_spells") or [])[:4]
            )
            hd_rows.append((
                code,
                rdate,
                eid,
                ename,
                h.get("name") or "",
                h.get("spec") or "",
                h.get("overall_hps"),
                h.get("raw_hps"),
                h.get("best_hps"),
                h.get("overheal_pct"),
                h.get("active_pct"),
                h.get("cpm"),
                int(h.get("dispels") or 0),
                h.get("mana_min_pct"),
                h.get("mana_med_pct"),
                h.get("tank_share_pct"),
                int(h.get("triage_attempts") or 0),
                int(h.get("triage_healing") or 0),
                ", ".join(h.get("mana_recovery") or []),
                top_sp,
            ))
        cur.executemany(
            """INSERT OR REPLACE INTO healer_details (
                report_code, raid_date, encounter_id, encounter_name, player_name,
                spec, overall_hps, raw_hps, best_hps, overheal_pct, active_pct, cpm,
                dispels, mana_min_pct, mana_med_pct, tank_share_pct, triage_attempts,
                triage_healing, mana_recovery, top_spells
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            hd_rows,
        )

        # Encounter-scoped exact best-pull gear
        if eid > 0:
            _insert_gear_rows(cur, code, rdate, eid, ename, enc_out["gear"])

        # Encounter-scoped ability casts
        enc_boss_min = max(1e-6, float(eb.get("total_boss_ms") or 0) / 60_000.0)
        enc_cast_rows = []
        for entry in eb["tables"].get("casts") or []:
            pid = entry.get("id")
            p = eb["players_by_id"].get(pid)
            if not p:
                continue
            merged_c: dict[str, int] = collections.defaultdict(int)
            for ab in entry.get("abilities") or []:
                nm = ab.get("name") or ""
                cnt = int(ab.get("total") or 0)
                if nm and cnt > 0:
                    merged_c[nm] += cnt
            for nm, cnt in merged_c.items():
                enc_cast_rows.append((
                    code, rdate, eid, ename, p["name"], p["role"], p["spec"],
                    nm, cnt, round(cnt / enc_boss_min, 2),
                ))
        cur.executemany(
            """INSERT OR REPLACE INTO ability_casts (
                report_code, raid_date, encounter_id, encounter_name, player_name,
                role, spec, ability_name, casts, cpm
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            enc_cast_rows,
        )


def _update_meta(conn: sqlite3.Connection) -> None:
    cnt = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    conn.executemany(
        "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
        [
            ("schema_version", SCHEMA_VERSION),
            ("built_at", now),
            ("report_count", str(cnt)),
        ],
    )


def build_db(
    data_dir: str = common.DATA_DIR,
    ref_dir: str = common.REF_DIR,
    db_path: str | None = None,
    report_code: str | None = None,
) -> dict[str, Any]:
    """Build or incrementally update data/raids.sqlite from archived reports."""
    target = db_path or os.path.join(data_dir, "raids.sqlite")
    os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
    t0 = time.monotonic()

    # Incremental upsert only if DB exists with matching schema version
    if report_code and os.path.isfile(target):
        try:
            conn = sqlite3.connect(target, timeout=5.0)
            row = conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
            if row and row[0] == SCHEMA_VERSION:
                conn.execute("PRAGMA journal_mode = DELETE")
                with conn:
                    _ingest_report_conn(conn, report_code, data_dir, ref_dir)
                    _update_meta(conn)
                cnt = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
                conn.close()
                return {
                    "db_path": target,
                    "mode": "upsert",
                    "reports_indexed": cnt,
                    "upserted": report_code,
                    "size_bytes": os.path.getsize(target),
                    "elapsed_s": round(time.monotonic() - t0, 2),
                }
            conn.close()
        except sqlite3.Error:
            pass  # Fall through to clean atomic rebuild

    # Full atomic rebuild (write temp file, swap into place)
    codes = _list_report_codes(data_dir)
    if not codes:
        raise SystemExit(f"No archived reports found in {data_dir}")
    tmp_path = f"{target}.tmp.{os.getpid()}"
    if os.path.exists(tmp_path):
        os.unlink(tmp_path)
    conn = sqlite3.connect(tmp_path, timeout=5.0)
    try:
        conn.execute("PRAGMA journal_mode = DELETE")
        conn.executescript(SCHEMA_SQL)
        with conn:
            for c in codes:
                _ingest_report_conn(conn, c, data_dir, ref_dir)
            _update_meta(conn)
        conn.close()
        os.replace(tmp_path, target)
    except Exception:
        conn.close()
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise

    return {
        "db_path": target,
        "mode": "rebuild",
        "reports_indexed": len(codes),
        "codes": codes,
        "size_bytes": os.path.getsize(target),
        "elapsed_s": round(time.monotonic() - t0, 2),
    }


# --- Read-only query layer -------------------------------------------------------------------

_ALLOWED_AUTHORIZER_ACTIONS = {
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_RECURSIVE,
}


def _ro_authorizer(action: int, arg1: Any, arg2: Any, db_name: Any, source: Any) -> int:
    if action in _ALLOWED_AUTHORIZER_ACTIONS:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION:
        if isinstance(arg2, str) and arg2.lower() == "load_extension":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _strip_sql_literals_and_comments(sql: str) -> str:
    # Remove -- line comments, /* */ block comments, single-quoted and double-quoted strings
    pattern = re.compile(r"--[^\n]*|/\*[\s\S]*?\*/|'(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"")
    return pattern.sub(" ", sql)


def _validate_select_sql(sql: str) -> str:
    q = (sql or "").strip()
    if not q:
        raise ValueError("SQL query is empty")
    # Allow a single trailing semicolon only
    if q.endswith(";"):
        q = q[:-1].strip()
    cleaned = _strip_sql_literals_and_comments(q)
    if ";" in cleaned:
        raise ValueError("Only a single SELECT statement is allowed (no semicolons).")
    first = cleaned.lstrip().split(None, 1)[0].upper() if cleaned.strip() else ""
    if first not in ("SELECT", "WITH"):
        raise ValueError(f"Only SELECT / WITH read-only queries are allowed (got {first or 'empty'}).")
    return q


def _open_ro(db_path: str) -> sqlite3.Connection:
    if not os.path.isfile(db_path):
        raise FileNotFoundError(
            f"SQLite index not found at {db_path}. "
            "Run: python3 scripts/raid_db.py build"
        )
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=3.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    deadline = time.monotonic() + QUERY_TIMEOUT_S

    def _progress() -> int:
        return 1 if time.monotonic() > deadline else 0

    conn.set_progress_handler(_progress, 10_000)
    conn.set_authorizer(_ro_authorizer)
    return conn


def _cell(val: Any) -> str:
    if val is None or val == "":
        return "-"
    if isinstance(val, float):
        if val == int(val):
            return str(int(val))
        return f"{val:.1f}"
    s = str(val).replace("|", "\\|").replace("\n", " ").strip()
    return s if len(s) <= 80 else s[:77] + "..."


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    if not rows:
        return "_No matching rows._"
    out = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" for _ in headers) + "|",
    ]
    for r in rows:
        out.append("| " + " | ".join(_cell(x) for x in r) + " |")
    return "\n".join(out)


def _fmt_parse(rank_pct: Any, bracket_pct: Any) -> str:
    if rank_pct is None:
        return "-"
    if bracket_pct is not None:
        return f"{rank_pct}({bracket_pct})"
    return str(rank_pct)


def _clamp(text: str, max_chars: int = MAX_RESULT_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    suffix = "\n\n... _(truncated at 8,000 chars — narrow your filter/limit)_"
    return text[: max(0, max_chars - len(suffix))].rstrip() + suffix


def _resolve_report(conn: sqlite3.Connection, report: str | None) -> str | None:
    if not report:
        return None
    r = str(report).strip()
    row = conn.execute("SELECT code FROM reports WHERE code = ?", (r,)).fetchone()
    if row:
        return row["code"]
    row = conn.execute(
        "SELECT code FROM reports WHERE label LIKE ? OR raid_date = ? ORDER BY raid_date DESC LIMIT 1",
        (f"%{r}%", r),
    ).fetchone()
    return row["code"] if row else r


def _enc_clause(enc: str | int | None, prefix: str = "") -> tuple[str, list[Any]]:
    if enc is None or str(enc).strip() == "":
        return "", []
    s = str(enc).strip()
    if s.isdigit():
        return f" AND {prefix}encounter_id = ?", [int(s)]
    return f" AND LOWER({prefix}encounter_name) LIKE LOWER(?)", [f"%{s}%"]


def query_raids(conn: sqlite3.Connection) -> str:
    rows = conn.execute(
        """SELECT code, raid_date, zone, label, pulls, kills, wipes, fetched_at
           FROM reports ORDER BY raid_date DESC, fetched_at DESC"""
    ).fetchall()
    enc_counts = {
        r["report_code"]: r["n"]
        for r in conn.execute("SELECT report_code, COUNT(*) AS n FROM encounters GROUP BY report_code").fetchall()
    }
    tbl = [
        [r["code"], r["raid_date"], r["zone"], r["pulls"], r["kills"], r["wipes"], enc_counts.get(r["code"], 0), r["label"]]
        for r in rows
    ]
    return _clamp("### Archived Raids\n\n" + _md_table(
        ["Code", "Date", "Zone", "Pulls", "Kills", "Wipes", "Bosses", "Label"], tbl
    ))


def query_boss(conn: sqlite3.Connection, encounter: str, report: str | None = None) -> str:
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM encounters WHERE 1=1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec + " ORDER BY raid_date DESC, is_progression DESC LIMIT 1"
    params.extend(ep)
    enc = conn.execute(sql, params).fetchone()
    if not enc:
        return f"No encounter matching `{encounter}`" + (f" in report `{report}`." if report else ".")

    rc, eid = enc["report_code"], enc["encounter_id"]
    lines = [f"### {enc['encounter_name']} — {enc['raid_date']} (`{rc}`, eid `{eid}`)"]
    res_s = f"{enc['kills']}K / {enc['wipes']}W ({enc['pulls']} pulls)"
    best_outcome = "KILL" if enc["best_kill"] else f"{enc['best_hp_left_pct']}% left"
    best_s = f"#{enc['best_fight_id']} {best_outcome} ({enc['best_duration_s']}s)"
    gap_s = f" | Kill-Gap: **{enc['kill_gap_hp']:,} HP (~{enc['kill_gap_s']}s)**" if enc["kill_gap_hp"] else ""
    hp_s = f" | Boss HP: {enc['boss_max_hp']:,}" if enc["boss_max_hp"] else ""
    lines.append(f"\n{res_s} · Best: {best_s} · Deaths: {enc['deaths']}{hp_s}{gap_s} · Pos: {'yes' if enc['has_positioning'] else 'no'}\n")

    # Top flagged mechanics
    mechs = conn.execute(
        """SELECT ability_name, label, our_nt_dpm, base_nt_dpm, baseline_ratio, clumps_count, closest_yd, pos_note
           FROM mechanics WHERE report_code = ? AND encounter_id = ? AND flagged = 1
           ORDER BY COALESCE(baseline_ratio, 0) DESC, nt_dmg DESC LIMIT 8""",
        (rc, eid),
    ).fetchall()
    if mechs:
        lines.append("#### Flagged Mechanics")
        lines.append(_md_table(
            ["Ability", "Label", "Ours/m", "Clean/m", "Ratio", "Clumps", "Positioning"],
            [[m["ability_name"], m["label"], m["our_nt_dpm"], m["base_nt_dpm"],
              f"{m['baseline_ratio']:.1f}x" if m["baseline_ratio"] is not None else "-",
              m["clumps_count"], m["pos_note"]] for m in mechs],
        ))
        lines.append("")

    # Armor shred summary
    shreds = conn.execute(
        """SELECT tank_name, SUM(shredded_hits) AS hits, SUM(shredded_dmg) AS dmg, MIN(min_armor) AS min_ar, MAX(baseline_armor) AS base_ar
           FROM tank_armor_shred WHERE report_code = ? AND encounter_id = ? AND shredded_hits > 0
           GROUP BY tank_name ORDER BY hits DESC""",
        (rc, eid),
    ).fetchall()
    if shreds:
        lines.append("#### Tank Armor-Shred Hits")
        lines.append(_md_table(
            ["Tank", "Shred Hits", "Dmg", "Min Armor", "Baseline"],
            [[s["tank_name"], s["hits"], f"{s['dmg']:,}", s["min_ar"], s["base_ar"]] for s in shreds],
        ))
        lines.append("")

    # Performance top / bottom summary
    perfs = conn.execute(
        """SELECT player_name, role, spec, rank_pct, bracket_pct, boss_dps, add_dps, best_hps, active_pct, cpm, early_deaths, flags
           FROM player_performance WHERE report_code = ? AND encounter_id = ?
           ORDER BY CASE role WHEN 'tank' THEN 0 WHEN 'dps' THEN 1 ELSE 2 END, COALESCE(best_dps, 0) DESC, COALESCE(best_hps, 0) DESC""",
        (rc, eid),
    ).fetchall()
    if perfs:
        lines.append("#### Roster Performance")
        lines.append(_md_table(
            ["Player", "Role", "Spec", "Parse", "BossDPS", "AddDPS", "HPS", "Act%", "CPM", "ED", "Flags"],
            [[p["player_name"], p["role"], p["spec"],
              _fmt_parse(p["rank_pct"], p["bracket_pct"]),
              p["boss_dps"], p["add_dps"], p["best_hps"], p["active_pct"], p["cpm"], p["early_deaths"], p["flags"]]
             for p in perfs],
        ))
    return _clamp("\n".join(lines))


def query_player(conn: sqlite3.Connection, name: str, report: str | None = None, encounter: str | None = None) -> str:
    ecode = _resolve_report(conn, report)
    params: list[Any] = [f"%{name.strip()}%"]
    sql = "SELECT * FROM player_performance WHERE LOWER(player_name) LIKE LOWER(?)"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec + " ORDER BY raid_date DESC, encounter_name LIMIT 25"
    params.extend(ep)
    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return f"No player records matching `{name}`."

    exact_name = rows[0]["player_name"]
    lines = [f"### Player Profile: {exact_name}\n"]
    # Readiness across raids
    r_params: list[Any] = [exact_name]
    r_sql = "SELECT raid_date, report_code, spec, ilvl, missing_std_enchants_count, weak_items_count, prebis_pct, consume_score, elixir_uptime_pct, food_uptime_pct, missing_consumes FROM player_readiness WHERE player_name = ?"
    if ecode:
        r_sql += " AND report_code = ?"
        r_params.append(ecode)
    r_sql += " ORDER BY raid_date DESC LIMIT 10"
    rrows = conn.execute(r_sql, r_params).fetchall()
    if rrows:
        lines.append("#### Raid Readiness")
        lines.append(_md_table(
            ["Date", "Code", "Spec", "iLvl", "MissEnch", "Weak", "PreBiS%", "Cons", "Elix%", "Food%", "Missing"],
            [[r["raid_date"], r["report_code"], r["spec"], r["ilvl"], r["missing_std_enchants_count"],
              r["weak_items_count"], r["prebis_pct"], r["consume_score"], r["elixir_uptime_pct"],
              r["food_uptime_pct"], r["missing_consumes"]] for r in rrows],
        ))
        lines.append("")

    lines.append("#### Encounter Performance")
    lines.append(_md_table(
        ["Date", "Boss", "Role", "Parse", "BossDPS", "AddDPS", "HPS", "Act%", "CPM", "D/ED", "AvoidDmg", "Flags"],
        [[r["raid_date"], r["encounter_name"], r["role"],
          _fmt_parse(r["rank_pct"], r["bracket_pct"]),
          r["boss_dps"], r["add_dps"], r["best_hps"], r["active_pct"], r["cpm"],
          f"{r['deaths']}/{r['early_deaths']}", f"{r['avoidable_dmg']:,}", r["flags"]] for r in rows],
    ))
    return _clamp("\n".join(lines))


def query_deaths(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    fight_id: int | None = None,
    early_only: bool = True,
    category: str | None = None,
    limit: int = 20,
) -> str:
    lim = max(1, min(int(limit or 20), MAX_SQL_LIMIT))
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM deaths WHERE 1=1"
    if early_only:
        sql += " AND is_early = 1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec
    params.extend(ep)
    if player:
        sql += " AND LOWER(player_name) LIKE LOWER(?)"
        params.append(f"%{player.strip()}%")
    if fight_id is not None:
        sql += " AND fight_id = ?"
        params.append(int(fight_id))
    if category:
        sql += " AND LOWER(category) = LOWER(?)"
        params.append(category.strip())
    sql += " ORDER BY raid_date DESC, fight_id ASC, death_order ASC LIMIT ?"
    params.append(lim)
    rows = conn.execute(sql, params).fetchall()
    hdr = "### Early Wipe-Trigger Deaths" if early_only else "### Deaths"
    return _clamp(f"{hdr} ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Boss", "Pull", "Time", "Player", "Danger", "Fatal Chain", "Heal", "Cat", "Tags"],
        [[r["raid_date"], r["encounter_name"], f"#{r['fight_id']}.{r['death_order']}",
          f"@{r['offset_s']}s", r["player_name"], f"{r['danger_s']}s",
          r["fatal_chain"], f"{r['healing_total']:,}", r["category"], r["tags"]] for r in rows],
    ))


def query_mechanics(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    classification: str | None = None,
    flagged_only: bool = True,
    limit: int = 25,
) -> str:
    lim = max(1, min(int(limit or 25), MAX_SQL_LIMIT))
    ecode = _resolve_report(conn, report)
    if player:
        params: list[Any] = [f"%{player.strip()}%"]
        sql = "SELECT * FROM mechanic_offenders WHERE LOWER(player_name) LIKE LOWER(?)"
        if flagged_only:
            sql += " AND flagged = 1"
        if ecode:
            sql += " AND report_code = ?"
            params.append(ecode)
        ec, ep = _enc_clause(encounter)
        sql += ec
        params.extend(ep)
        if classification:
            sql += " AND LOWER(classification) = LOWER(?)"
            params.append(classification.strip())
        sql += " ORDER BY total_dmg DESC LIMIT ?"
        params.append(lim)
        rows = conn.execute(sql, params).fetchall()
        return _clamp(f"### Mechanic Hits — Player `{player}` ({len(rows)} row(s))\n\n" + _md_table(
            ["Date", "Boss", "Ability", "Class", "Flag", "Player", "Total", "PerPull", "BestPull"],
            [[r["raid_date"], r["encounter_name"], r["ability_name"], r["classification"],
              "YES" if r["flagged"] else "no", r["player_name"], f"{r['total_dmg']:,}",
              f"{r['per_pull_dmg']:,}", f"{r['best_pull_dmg']:,}"] for r in rows],
        ))

    params = []
    sql = "SELECT * FROM mechanics WHERE 1=1"
    if flagged_only:
        sql += " AND flagged = 1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    ec, ep = _enc_clause(encounter)
    sql += ec
    params.extend(ep)
    if classification:
        sql += " AND LOWER(classification) = LOWER(?)"
        params.append(classification.strip())
    sql += " ORDER BY raid_date DESC, flagged DESC, COALESCE(baseline_ratio, 0) DESC, nt_dmg DESC LIMIT ?"
    params.append(lim)
    rows = conn.execute(sql, params).fetchall()
    return _clamp(f"### Boss Mechanics ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Boss", "Ability", "Label", "Ours/m", "Clean/m", "Ratio", "Clumps", "Positioning"],
        [[r["raid_date"], r["encounter_name"], r["ability_name"], r["label"],
          r["our_nt_dpm"], r["base_nt_dpm"],
          f"{r['baseline_ratio']:.1f}x" if r["baseline_ratio"] is not None else "-",
          r["clumps_count"], r["pos_note"]] for r in rows],
    ))


def query_gear(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    exceptions_only: bool = False,
) -> str:
    ecode = _resolve_report(conn, report)
    if not player:
        # Readiness exceptions summary across roster
        params: list[Any] = []
        sql = "SELECT * FROM player_readiness WHERE 1=1"
        if ecode:
            sql += " AND report_code = ?"
            params.append(ecode)
        else:
            sql += " AND report_code = (SELECT code FROM reports ORDER BY raid_date DESC, fetched_at DESC LIMIT 1)"
        if exceptions_only:
            sql += " AND (missing_std_enchants_count > 0 OR weak_items_count > 0)"
        sql += " ORDER BY (missing_std_enchants_count + weak_items_count) DESC, ilvl ASC LIMIT 40"
        rows = conn.execute(sql, params).fetchall()
        return _clamp(f"### Roster Gear & Enchant Exceptions ({len(rows)} player(s))\n\n" + _md_table(
            ["Player", "Spec", "iLvl", "MissStd", "Weak", "PreBiS%", "Cons"],
            [[r["player_name"], r["spec"], r["ilvl"],
              r["missing_std_enchants"] or "0", r["weak_items"] or "0",
              r["prebis_pct"], r["consume_score"]] for r in rows],
        ))

    params = [f"%{player.strip()}%"]
    sql = "SELECT * FROM player_gear WHERE LOWER(player_name) LIKE LOWER(?)"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    else:
        sql += " AND report_code = (SELECT code FROM reports ORDER BY raid_date DESC, fetched_at DESC LIMIT 1)"
    if encounter:
        ec, ep = _enc_clause(encounter)
        sql += ec
        params.extend(ep)
    else:
        sql += " AND encounter_id = 0"
    if exceptions_only:
        sql += " AND (enchant_missing = 1 OR is_weak = 1)"
    sql += " ORDER BY encounter_id DESC, slot ASC LIMIT 40"
    rows = conn.execute(sql, params).fetchall()
    if not rows:
        return f"No gear snapshot matching player `{player}`" + (f" on `{encounter}`." if encounter else ".")
    hdr = f"### Gear: {rows[0]['player_name']} ({rows[0]['spec']}) — {rows[0]['raid_date']} / {rows[0]['encounter_name']}\n\n"
    return _clamp(hdr + _md_table(
        ["Slot", "Item", "iLvl", "Enchant", "Status", "Flag", "Upgrade"],
        [[r["slot"], r["item_name"], r["ilvl"],
          r["enchant_name"] or ("MISSING" if r["enchant_missing"] else "-"),
          r["match_status"], r["weak_reason"] if r["is_weak"] else "-", r["upgrade_target"]]
         for r in rows],
    ))


def query_casts(
    conn: sqlite3.Connection,
    report: str | None = None,
    encounter: str | None = None,
    player: str | None = None,
    ability: str | None = None,
    limit: int = 25,
) -> str:
    lim = max(1, min(int(limit or 25), MAX_SQL_LIMIT))
    ecode = _resolve_report(conn, report)
    params: list[Any] = []
    sql = "SELECT * FROM ability_casts WHERE 1=1"
    if ecode:
        sql += " AND report_code = ?"
        params.append(ecode)
    if encounter:
        ec, ep = _enc_clause(encounter)
        sql += ec
        params.extend(ep)
    else:
        sql += " AND encounter_id = 0"
    if player:
        sql += " AND LOWER(player_name) LIKE LOWER(?)"
        params.append(f"%{player.strip()}%")
    if ability:
        sql += " AND LOWER(ability_name) LIKE LOWER(?)"
        params.append(f"%{ability.strip()}%")
    sql += " ORDER BY raid_date DESC, casts DESC LIMIT ?"
    params.append(lim)
    rows = conn.execute(sql, params).fetchall()
    return _clamp(f"### Ability Casts ({len(rows)} row(s))\n\n" + _md_table(
        ["Date", "Scope", "Player", "Spec", "Ability", "Casts", "CPM"],
        [[r["raid_date"], r["encounter_name"], r["player_name"], r["spec"],
          r["ability_name"], r["casts"], r["cpm"]] for r in rows],
    ))


def query_compare(
    conn: sqlite3.Connection,
    encounter: str | None = None,
    player: str | None = None,
) -> str:
    if player:
        params: list[Any] = [f"%{player.strip()}%"]
        sql = """SELECT raid_date, encounter_name, role, rank_pct, boss_dps, best_hps, active_pct, deaths, early_deaths, avoidable_dmg
                 FROM player_performance WHERE LOWER(player_name) LIKE LOWER(?)"""
        ec, ep = _enc_clause(encounter)
        sql += ec + " ORDER BY raid_date DESC, encounter_name LIMIT 30"
        params.extend(ep)
        rows = conn.execute(sql, params).fetchall()
        return _clamp(f"### Multi-Raid Comparison — Player `{player}`\n\n" + _md_table(
            ["Date", "Boss", "Role", "Parse", "BossDPS", "HPS", "Act%", "D/ED", "AvoidDmg"],
            [[r["raid_date"], r["encounter_name"], r["role"], r["rank_pct"], r["boss_dps"],
              r["best_hps"], r["active_pct"], f"{r['deaths']}/{r['early_deaths']}", f"{r['avoidable_dmg']:,}"]
             for r in rows],
        ))

    if encounter:
        ec, ep = _enc_clause(encounter)
        rows = conn.execute(
            f"""SELECT raid_date, report_code, encounter_name, pulls, kills, wipes, deaths, best_kill, best_hp_left_pct, best_duration_s, kill_gap_hp
                FROM encounters WHERE 1=1{ec} ORDER BY raid_date DESC LIMIT 20""",
            ep,
        ).fetchall()
        return _clamp(f"### Multi-Raid Progression — `{encounter}`\n\n" + _md_table(
            ["Date", "Code", "Boss", "Pulls", "K/W", "Deaths", "Best", "Dur", "KillGap"],
            [[r["raid_date"], r["report_code"], r["encounter_name"], r["pulls"],
              f"{r['kills']}/{r['wipes']}", r["deaths"],
              "KILL" if r["best_kill"] else f"{r['best_hp_left_pct']}%",
              f"{r['best_duration_s']}s", f"{r['kill_gap_hp']:,}" if r["kill_gap_hp"] else "-"]
             for r in rows],
        ))

    rows = conn.execute(
        """SELECT r.raid_date, r.code, r.zone, r.pulls, r.kills, r.wipes,
                  (SELECT COUNT(*) FROM deaths d WHERE d.report_code = r.code AND d.is_early = 1) AS early_deaths,
                  (SELECT ROUND(AVG(pr.consume_score), 0) FROM player_readiness pr WHERE pr.report_code = r.code) AS avg_cons
           FROM reports r ORDER BY r.raid_date DESC LIMIT 20"""
    ).fetchall()
    return _clamp("### Multi-Raid Overview\n\n" + _md_table(
        ["Date", "Code", "Zone", "Pulls", "Kills", "Wipes", "EarlyDeaths", "AvgCons"],
        [[r["raid_date"], r["code"], r["zone"], r["pulls"], r["kills"], r["wipes"],
          r["early_deaths"], r["avg_cons"]] for r in rows],
    ))


def query_schema(conn: sqlite3.Connection) -> str:
    tables = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    lines = ["### SQLite Schema (`data/raids.sqlite`)\n"]
    for t in tables:
        name = t["name"]
        cnt = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        raw_sql = t["sql"] or ""
        inner = raw_sql[raw_sql.find("(") + 1 : raw_sql.rfind(")")] if "(" in raw_sql and ")" in raw_sql else ""
        inner = re.split(r",\s*(?:PRIMARY|UNIQUE|FOREIGN|CHECK|CONSTRAINT)\b", inner, maxsplit=1, flags=re.I)[0]
        cols = []
        for part in inner.split(","):
            toks = part.strip().split()
            if not toks:
                continue
            cname = toks[0].strip('"`[]')
            ctype = toks[1].upper() if len(toks) > 1 else ""
            cols.append(f"{cname}:{ctype}" if ctype else cname)
        lines.append(f"- **{name}** ({cnt} rows): {', '.join(cols)}")
    return _clamp("\n".join(lines))


def query_sql(conn: sqlite3.Connection, sql: str, limit: int = DEFAULT_SQL_LIMIT) -> str:
    q = _validate_select_sql(sql)
    lim = max(1, min(int(limit or DEFAULT_SQL_LIMIT), MAX_SQL_LIMIT))
    cur = conn.execute(q)
    headers = [d[0] for d in (cur.description or [])]
    fetched = cur.fetchmany(lim + 1)
    truncated = len(fetched) > lim
    rows = [list(r) for r in fetched[:lim]]
    note = f"\n\n_(showing first {lim} rows — add LIMIT or filter)_" if truncated else ""
    return _clamp(_md_table(headers, rows) + note)


def run_query(args: dict[str, Any], db_path: str = DEFAULT_DB_PATH) -> str:
    action = str(args.get("action") or "").strip().lower()
    if not action:
        return "ERROR: missing required parameter 'action'."
    try:
        conn = _open_ro(db_path)
    except Exception as e:
        return f"ERROR: {e}"
    try:
        if action == "raids":
            return query_raids(conn)
        if action == "boss":
            if not args.get("encounter"):
                return "ERROR: action='boss' requires 'encounter'."
            return query_boss(conn, str(args["encounter"]), args.get("report"))
        if action == "player":
            pname = args.get("player") or args.get("name")
            if not pname:
                return "ERROR: action='player' requires 'player'."
            return query_player(conn, str(pname), args.get("report"), args.get("encounter"))
        if action == "deaths":
            early_only = bool(args.get("early_only", True))
            return query_deaths(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                fight_id=args.get("fight_id"),
                early_only=early_only,
                category=args.get("category"),
                limit=int(args.get("limit") or 20),
            )
        if action == "mechanics":
            flagged_only = bool(args.get("flagged_only", True))
            return query_mechanics(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                classification=args.get("classification"),
                flagged_only=flagged_only,
                limit=int(args.get("limit") or 25),
            )
        if action == "gear":
            return query_gear(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                exceptions_only=bool(args.get("exceptions_only", False)),
            )
        if action == "casts":
            return query_casts(
                conn,
                report=args.get("report"),
                encounter=args.get("encounter"),
                player=args.get("player"),
                ability=args.get("ability"),
                limit=int(args.get("limit") or 25),
            )
        if action == "compare":
            return query_compare(conn, args.get("encounter"), args.get("player"))
        if action == "schema":
            return query_schema(conn)
        if action == "sql":
            return query_sql(conn, str(args.get("query") or ""), int(args.get("limit") or DEFAULT_SQL_LIMIT))
        return f"ERROR: unknown action {action!r}."
    except Exception as e:
        return f"ERROR: query failed: {e}"
    finally:
        conn.close()


# --- CLI -------------------------------------------------------------------------------------

def main() -> None:
    p = argparse.ArgumentParser(description="Build & query the Rank One raid SQLite index.")
    p.add_argument("--db", default=DEFAULT_DB_PATH, help="Path to raids.sqlite")
    sub = p.add_subparsers(dest="cmd", required=True)

    pb = sub.add_parser("build", help="Rebuild or upsert archived reports into SQLite")
    pb.add_argument("--report", help="Single report code to upsert")

    sub.add_parser("raids", help="List archived raids")

    pbo = sub.add_parser("boss", help="Single-boss scorecard")
    pbo.add_argument("--encounter", required=True)
    pbo.add_argument("--report")

    ppl = sub.add_parser("player", help="Player profile across encounters/raids")
    ppl.add_argument("--name", required=True)
    ppl.add_argument("--report")
    ppl.add_argument("--encounter")

    pd = sub.add_parser("deaths", help="Query death autopsies")
    pd.add_argument("--report")
    pd.add_argument("--encounter")
    pd.add_argument("--player")
    pd.add_argument("--fight", type=int)
    pd.add_argument("--all", action="store_true", help="Include non-early deaths")
    pd.add_argument("--category")
    pd.add_argument("--limit", type=int, default=20)

    pm = sub.add_parser("mechanics", help="Query mechanics or player hits")
    pm.add_argument("--report")
    pm.add_argument("--encounter")
    pm.add_argument("--player")
    pm.add_argument("--classification")
    pm.add_argument("--all", action="store_true", help="Include unflagged abilities")
    pm.add_argument("--limit", type=int, default=25)

    pg = sub.add_parser("gear", help="Query roster exceptions or player gear snapshot")
    pg.add_argument("--report")
    pg.add_argument("--encounter")
    pg.add_argument("--player")
    pg.add_argument("--exceptions-only", action="store_true")

    pc = sub.add_parser("casts", help="Query ability cast counts and CPM")
    pc.add_argument("--report")
    pc.add_argument("--encounter")
    pc.add_argument("--player")
    pc.add_argument("--ability")
    pc.add_argument("--limit", type=int, default=25)

    pco = sub.add_parser("compare", help="Multi-raid comparison")
    pco.add_argument("--encounter")
    pco.add_argument("--player")

    sub.add_parser("schema", help="Show SQLite schema and row counts")

    psq = sub.add_parser("sql", help="Run a read-only SELECT query")
    psq.add_argument("query")
    psq.add_argument("--limit", type=int, default=DEFAULT_SQL_LIMIT)

    ns = p.parse_args()
    if ns.cmd == "build":
        info = build_db(db_path=ns.db, report_code=ns.report)
        print(json.dumps(info, indent=2))
        return

    req: dict[str, Any] = {"action": ns.cmd}
    if ns.cmd == "boss":
        req.update({"encounter": ns.encounter, "report": ns.report})
    elif ns.cmd == "player":
        req.update({"player": ns.name, "report": ns.report, "encounter": ns.encounter})
    elif ns.cmd == "deaths":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "fight_id": ns.fight, "early_only": not ns.all, "category": ns.category, "limit": ns.limit,
        })
    elif ns.cmd == "mechanics":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "classification": ns.classification, "flagged_only": not ns.all, "limit": ns.limit,
        })
    elif ns.cmd == "gear":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "exceptions_only": ns.exceptions_only,
        })
    elif ns.cmd == "casts":
        req.update({
            "report": ns.report, "encounter": ns.encounter, "player": ns.player,
            "ability": ns.ability, "limit": ns.limit,
        })
    elif ns.cmd == "compare":
        req.update({"encounter": ns.encounter, "player": ns.player})
    elif ns.cmd == "sql":
        req.update({"query": ns.query, "limit": ns.limit})

    print(run_query(req, db_path=ns.db))


if __name__ == "__main__":
    main()
