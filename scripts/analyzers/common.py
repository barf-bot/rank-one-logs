"""Shared data loading, role classification, and formatting helpers."""
from __future__ import annotations

import glob
import json
import os
import re
from typing import Any

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA_DIR = os.path.join(ROOT, "data")
REF_DIR = os.path.join(ROOT, "reference")

HEALER_SPECS = {
    "Priest-Holy",
    "Priest-Discipline",
    "Druid-Restoration",
    "Paladin-Holy",
    "Shaman-Restoration",
}
TANK_SPECS = {
    "Warrior-Protection",
    "Paladin-Protection",
    "Druid-Guardian",
    "Warlock-Tank",
    "Rogue-Tank",
    "Shaman-Tank",
}
MELEE_SPECS = {
    "Warrior-Fury",
    "Warrior-Arms",
    "Warrior-Gladiator",
    "Rogue-Subtlety",
    "Rogue-Combat",
    "Rogue-Assassination",
    "Paladin-Retribution",
    "Shaman-Enhancement",
    "Druid-Feral",
}
RANGED_PHYS_SPECS = {
    "Hunter-Marksmanship",
    "Hunter-BeastMastery",
    "Hunter-Survival",
}
CASTER_SPECS = {
    "Mage-Frost",
    "Mage-Fire",
    "Mage-Arcane",
    "Warlock-Affliction",
    "Warlock-Destruction",
    "Warlock-Demonology",
    "Priest-Shadow",
    "Shaman-Elemental",
    "Druid-Balance",
}

CASTER_CLASSES = {"Mage", "Warlock"}
MELEE_CLASSES = {"Warrior", "Rogue"}


def load_json(path: str, default: Any = None) -> Any:
    if not os.path.isfile(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def pick_report_code(code: str | None = None, data_dir: str = DATA_DIR) -> str:
    if code:
        m = re.search(r"(?:/reports/)?([A-Za-z0-9]{16})\b", code)
        if m:
            return m.group(1)
        return code
    if not os.path.isdir(data_dir):
        raise SystemExit(f"No data directory found at {data_dir}")
    dirs = [
        d
        for d in os.listdir(data_dir)
        if os.path.isdir(os.path.join(data_dir, d))
        and os.path.isfile(os.path.join(data_dir, d, "manifest.json"))
    ]
    if not dirs:
        raise SystemExit(f"No archived reports found in {data_dir}")
    return max(dirs, key=lambda d: os.path.getmtime(os.path.join(data_dir, d, "manifest.json")))


def load_encounter_config(encounter_id: int | None, ref_dir: str = REF_DIR) -> dict[str, Any] | None:
    if not encounter_id:
        return None
    enc_dir = os.path.join(ref_dir, "encounters")
    matches = glob.glob(os.path.join(enc_dir, f"{encounter_id}-*.json")) + glob.glob(
        os.path.join(enc_dir, f"{encounter_id}.json")
    )
    if not matches:
        return None
    return load_json(matches[0])


def load_benchmark(encounter_id: int | None, ref_dir: str = REF_DIR) -> dict[str, Any] | None:
    if not encounter_id:
        return None
    return load_json(os.path.join(ref_dir, "benchmarks", f"{encounter_id}.json"))


def load_prebis(spec_key: str, ref_dir: str = REF_DIR) -> tuple[dict[str, Any] | None, str]:
    """Return (prebis_data, source_kind) preferring curated over observed WCL top gear."""
    if not spec_key:
        return None, "none"
    curated = load_json(os.path.join(ref_dir, "prebis", f"{spec_key}.json"))
    if curated:
        return curated, "curated"
    observed = load_json(os.path.join(ref_dir, "prebis", "_observed_cache", f"{spec_key}.json"))
    if observed:
        return observed, "observed"
    return None, "none"


def classify_subrole(role: str, spec: str, cls: str) -> str:
    """Return one of: tank, healer, melee_dps, ranged_physical, caster_dps."""
    if role == "tank" or spec in TANK_SPECS:
        return "tank"
    if role == "healer" or spec in HEALER_SPECS:
        return "healer"
    if spec in MELEE_SPECS:
        return "melee_dps"
    if spec in RANGED_PHYS_SPECS or cls == "Hunter":
        return "ranged_physical"
    if spec in CASTER_SPECS or cls in CASTER_CLASSES:
        return "caster_dps"
    if cls in MELEE_CLASSES:
        return "melee_dps"
    if cls in ("Paladin", "Shaman", "Druid"):
        return "melee_dps"
    return "caster_dps"


def load_report_bundle(code: str, data_dir: str = DATA_DIR, ref_dir: str = REF_DIR) -> dict[str, Any]:
    """Load all JSON files for an archived report and resolve canonical player roles."""
    base = os.path.join(data_dir, code)
    if not os.path.isdir(base):
        raise SystemExit(f"Report {code!r} not found at {base}. Run scripts/fetch_report.py first.")

    manifest = load_json(os.path.join(base, "manifest.json"), {})
    report = load_json(os.path.join(base, "report.json"), {})
    players_raw = load_json(os.path.join(base, "players.json"), [])
    abilities_raw = load_json(os.path.join(base, "abilities.json"), [])
    player_details = load_json(os.path.join(base, "player_details.json"), {})

    tables_dir = os.path.join(base, "tables")
    best_dir = os.path.join(tables_dir, "best_pull")
    events_dir = os.path.join(base, "events")

    tables = {
        "damagedone": (load_json(os.path.join(tables_dir, "damagedone.json"), {}).get("data") or {}).get("entries", []),
        "healing": (load_json(os.path.join(tables_dir, "healing.json"), {}).get("data") or {}).get("entries", []),
        "damagetaken": (load_json(os.path.join(tables_dir, "damagetaken.json"), {}).get("data") or {}).get("entries", []),
        "deaths": (load_json(os.path.join(tables_dir, "deaths.json"), {}).get("data") or {}).get("entries", []),
        "casts": (load_json(os.path.join(tables_dir, "casts.json"), {}).get("data") or {}).get("entries", []),
        "buffs": (load_json(os.path.join(tables_dir, "buffs.json"), {}).get("data") or {}).get("auras", []),
        "debuffs": (load_json(os.path.join(tables_dir, "debuffs.json"), {}).get("data") or {}).get("auras", []),
        "enemy_debuffs": (load_json(os.path.join(tables_dir, "enemy_debuffs.json"), {}).get("data") or {}).get("auras", []),
        "interrupts": (load_json(os.path.join(tables_dir, "interrupts.json"), {}).get("data") or {}).get("entries", []),
        "dispels": (load_json(os.path.join(tables_dir, "dispels.json"), {}).get("data") or {}).get("entries", []),
        "healing_received": (load_json(os.path.join(tables_dir, "healing_received.json"), {}).get("data") or {}).get("entries", []),
        "player_buffs": load_json(os.path.join(tables_dir, "player_buffs.json"), {}),
        "player_casts": load_json(os.path.join(tables_dir, "player_casts.json"), {}),
        "player_healing": load_json(os.path.join(tables_dir, "player_healing.json"), {}),
    }

    best_pull = {
        "damagedone": (load_json(os.path.join(best_dir, "damagedone.json"), {}).get("data") or {}).get("entries", []),
        "healing": (load_json(os.path.join(best_dir, "healing.json"), {}).get("data") or {}).get("entries", []),
        "healing_received": (load_json(os.path.join(best_dir, "healing_received.json"), {}).get("data") or {}).get("entries", []),
        "damagetaken": (load_json(os.path.join(best_dir, "damagetaken.json"), {}).get("data") or {}).get("entries", []),
        "deaths": (load_json(os.path.join(best_dir, "deaths.json"), {}).get("data") or {}).get("entries", []),
        "player_buffs": load_json(os.path.join(best_dir, "player_buffs.json"), {}),
        "player_details": load_json(os.path.join(best_dir, "player_details.json"), {}),
    }

    events = {
        "combatant_info": load_json(os.path.join(events_dir, "combatant_info.json"), []),
        "deaths": load_json(os.path.join(events_dir, "deaths.json"), []),
        "dispels": load_json(os.path.join(events_dir, "dispels.json"), []),
        "debuffs": load_json(os.path.join(events_dir, "debuffs.json"), []),
        "consumable_casts": load_json(os.path.join(events_dir, "consumable_casts.json"), []),
    }

    boss_fights = [f for f in report.get("fights", []) if (f.get("encounterID") or 0) > 0]
    total_boss_ms = sum(max(0, (f.get("endTime") or 0) - (f.get("startTime") or 0)) for f in boss_fights)

    # Resolve canonical role/spec per player using best_pull player_details first,
    # then overall healing vs damage vs damage-taken heuristics so hybrid players
    # (e.g. a Druid who healed 18 pulls and tanked 2 pulls) get their true main role.
    best_roles: dict[int, tuple[str, str, list[dict[str, Any]]]] = {}
    bpd = ((best_pull["player_details"].get("data") or {}).get("playerDetails")) or {}
    for rkey, rname in (("tanks", "tank"), ("healers", "healer"), ("dps", "dps")):
        for p in bpd.get(rkey) or []:
            ci = p.get("combatantInfo")
            gear = ci.get("gear", []) if isinstance(ci, dict) else []
            best_roles[p["id"]] = (rname, p.get("icon") or "", gear)

    dd_by_id = {e["id"]: e for e in tables["damagedone"] if "id" in e}
    hd_by_id = {e["id"]: e for e in tables["healing"] if "id" in e}
    dt_by_id = {e["id"]: e for e in tables["damagetaken"] if "id" in e}

    players_by_id: dict[int, dict[str, Any]] = {}
    for p in players_raw:
        pid = p["id"]
        cls = p.get("class") or ""
        role = p.get("primary_role") or "dps"
        spec = p.get("primary_spec") or cls
        gear = p.get("gear") or []

        if pid in best_roles:
            b_role, b_spec, b_gear = best_roles[pid]
            role = b_role
            if b_spec:
                spec = b_spec
            if b_gear:
                gear = b_gear

        # Cross-check multi-role hybrids against overall contribution
        if len(p.get("roles") or []) > 1:
            dmg_tot = (dd_by_id.get(pid) or {}).get("total", 0)
            heal_tot = (hd_by_id.get(pid) or {}).get("total", 0)
            dt_tot = (dt_by_id.get(pid) or {}).get("total", 0)
            if heal_tot > dmg_tot * 1.5 and heal_tot > 200_000 and "healer" in p["roles"]:
                role = "healer"
                spec = next((s for s in p.get("specs", []) if s in HEALER_SPECS), spec)
            elif dt_tot > 450_000 and "tank" in p["roles"]:
                role = "tank"
                spec = next((s for s in p.get("specs", []) if s in TANK_SPECS), spec)
            elif dmg_tot > heal_tot and "dps" in p["roles"] and dt_tot <= 450_000:
                role = "dps"
                spec = next((s for s in p.get("specs", []) if s not in TANK_SPECS and s not in HEALER_SPECS), spec)

        subrole = classify_subrole(role, spec, cls)
        players_by_id[pid] = {
            **p,
            "role": role,
            "spec": spec,
            "subrole": subrole,
            "gear": gear,
            "is_tank": role == "tank",
            "is_healer": role == "healer",
        }

    # Primary encounter config & benchmark
    encs = manifest.get("encounters") or []
    primary_eid = encs[0]["id"] if encs else (boss_fights[0].get("encounterID") if boss_fights else None)
    encounter_cfg = load_encounter_config(primary_eid, ref_dir=ref_dir)
    benchmark = load_benchmark(primary_eid, ref_dir=ref_dir)

    return {
        "code": code,
        "base": base,
        "ref_dir": ref_dir,
        "manifest": manifest,
        "report": report,
        "boss_fights": boss_fights,
        "boss_fights_by_id": {f["id"]: f for f in boss_fights},
        "total_boss_ms": total_boss_ms,
        "players": sorted(players_by_id.values(), key=lambda x: x["name"].lower()),
        "players_by_id": players_by_id,
        "players_by_name": {p["name"]: p for p in players_by_id.values()},
        "abilities_by_id": {a["gameID"]: a["name"] for a in abilities_raw if "gameID" in a},
        "tables": tables,
        "best_pull": best_pull,
        "events": events,
        "encounter_id": primary_eid,
        "encounter_cfg": encounter_cfg,
        "benchmark": benchmark,
        "ref_consumes": load_json(os.path.join(ref_dir, "consumes.json"), {}),
        "ref_enchants": load_json(os.path.join(ref_dir, "enchants.json"), {}),
        "ref_raid_debuffs": load_json(os.path.join(ref_dir, "raid_debuffs.json"), {}),
        "ref_cooldowns": load_json(os.path.join(ref_dir, "cooldowns.json"), {}),
    }


def fmt_num(n: float | int) -> str:
    return f"{int(round(n)):,}"


def fmt_dur(seconds: float | int | None) -> str:
    if seconds is None:
        return "-"
    s = int(round(seconds))
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"
