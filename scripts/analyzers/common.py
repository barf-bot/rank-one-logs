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


def load_encounter_baseline(encounter_id: int | None, ref_dir: str = REF_DIR) -> dict[str, Any] | None:
    if not encounter_id:
        return None
    return load_json(os.path.join(ref_dir, "encounters", "baselines", f"{encounter_id}.json"))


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


def load_wowsims_consumables(ref_dir: str = REF_DIR) -> list[dict[str, Any]]:
    data = load_json(os.path.join(ref_dir, "wowsims", "consumables.json"), [])
    return data if isinstance(data, list) else []


def load_wowsims_buffs(ref_dir: str = REF_DIR) -> dict[str, Any]:
    data = load_json(os.path.join(ref_dir, "wowsims", "buffs.json"), {})
    return data if isinstance(data, dict) else {}


def load_wowsims_debuffs(ref_dir: str = REF_DIR) -> dict[str, Any]:
    data = load_json(os.path.join(ref_dir, "wowsims", "debuffs.json"), {})
    return data if isinstance(data, dict) else {}


def load_wowsims_zones(ref_dir: str = REF_DIR) -> list[dict[str, Any]]:
    data = load_json(os.path.join(ref_dir, "wowsims", "zones.json"), [])
    return data if isinstance(data, list) else []


def load_wowsims_encounters(ref_dir: str = REF_DIR) -> list[dict[str, Any]]:
    data = load_json(os.path.join(ref_dir, "wowsims", "encounters.json"), [])
    return data if isinstance(data, list) else []


def _norm_zone_name(name: str | None) -> str:
    s = (name or "").strip().lower()
    return s[4:] if s.startswith("the ") else s


def resolve_sim_zone(zone_name: str | None, ref_dir: str = REF_DIR) -> dict[str, Any] | None:
    target = _norm_zone_name(zone_name)
    if not target:
        return None
    for z in load_wowsims_zones(ref_dir):
        if isinstance(z, dict) and _norm_zone_name(z.get("name")) == target:
            return z
    return None


def resolve_sim_encounter(encounter_name: str | None, ref_dir: str = REF_DIR) -> dict[str, Any] | None:
    target = (encounter_name or "").strip().lower()
    if not target:
        return None
    for enc in load_wowsims_encounters(ref_dir):
        if isinstance(enc, dict) and not enc.get("is_template"):
            if (enc.get("name") or "").strip().lower() == target:
                return enc
    return None


def load_consumes_reference(ref_dir: str = REF_DIR) -> dict[str, Any]:
    """Load reference/consumes.json enriched with buff IDs from reference/wowsims/consumables.json."""
    base = load_json(os.path.join(ref_dir, "consumes.json"), {}) or {}
    ws_cons = load_json(os.path.join(ref_dir, "wowsims", "consumables.json"))
    if not isinstance(ws_cons, list) or not ws_cons:
        return base
    # Shallow-clone categories so we never mutate cached/shared dicts
    cats = base.get("categories") or {}
    excluded_low = {str(n).strip().lower() for n in (base.get("excluded_buff_names") or [])}
    cloned_cats: dict[str, dict[str, Any]] = {}
    for k, v in cats.items():
        cloned_cats[k] = {
            **v,
            "ids": list(v.get("ids") or []),
            "name_exact": list(v.get("name_exact") or []),
        }
    cat_id_sets = {k: set(v["ids"]) for k, v in cloned_cats.items()}
    caster_keys = {"sp", "heal", "int", "mp5", "arc_sp", "fire_sp", "frost_sp", "shad_sp", "nat_sp", "holy_sp"}
    def_keys = {"armor", "bonus_armor", "armor_no_mods", "sta", "def", "dodge", "parry", "block", "bv", "hp5"}
    for item in ws_cons:
        if not isinstance(item, dict):
            continue
        nm = str(item.get("name") or "").strip()
        if not nm or nm.lower() in excluded_low:
            continue
        bid = item.get("buff_id")
        if not isinstance(bid, int) or bid <= 0:
            continue
        cat = str(item.get("category") or "")
        target_key: str | None = None
        if cat == "flask":
            target_key = "flask"
        elif cat == "food":
            target_key = "food"
        elif cat == "elixir" or bool(item.get("counts_with_elixirs")):
            stats = item.get("stats") or {}
            if any(sk in stats for sk in caster_keys):
                target_key = "elixir_caster"
            elif any(sk in stats for sk in def_keys):
                target_key = "elixir_defensive"
            else:
                target_key = "elixir_physical"
        if target_key and target_key in cloned_cats:
            if bid not in cat_id_sets[target_key]:
                cloned_cats[target_key]["ids"].append(bid)
                cat_id_sets[target_key].add(bid)
    return {**base, "categories": cloned_cats}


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


def _resolve_players(
    players_raw: list[dict[str, Any]],
    best_pd: dict[str, Any],
    dd_entries: list[dict[str, Any]],
    hd_entries: list[dict[str, Any]],
    dt_entries: list[dict[str, Any]],
    restrict_ids: set[int] | None = None,
) -> dict[int, dict[str, Any]]:
    dd_by_id = {e["id"]: e for e in dd_entries if "id" in e}
    hd_by_id = {e["id"]: e for e in hd_entries if "id" in e}
    dt_by_id = {e["id"]: e for e in dt_entries if "id" in e}

    best_roles: dict[int, tuple[str, str, list[dict[str, Any]], int | None]] = {}
    bpd = ((best_pd.get("data") or {}).get("playerDetails")) or {}
    for rkey, rname in (("tanks", "tank"), ("healers", "healer"), ("dps", "dps")):
        for p in bpd.get(rkey) or []:
            ci = p.get("combatantInfo")
            gear = ci.get("gear", []) if isinstance(ci, dict) else []
            ilvl = p.get("maxItemLevel") or p.get("minItemLevel")
            best_roles[p["id"]] = (rname, p.get("icon") or "", gear, ilvl)

    players_by_id: dict[int, dict[str, Any]] = {}
    for p in players_raw:
        pid = p["id"]
        if restrict_ids is not None and pid not in restrict_ids and pid not in best_roles:
            continue
        cls = p.get("class") or ""
        role = p.get("primary_role") or "dps"
        spec = p.get("primary_spec") or cls
        gear = p.get("gear") or []
        ilvl = p.get("item_level")

        if pid in best_roles:
            b_role, b_spec, b_gear, b_ilvl = best_roles[pid]
            role = b_role
            if b_spec:
                spec = b_spec
            if b_gear:
                gear = b_gear
            if b_ilvl:
                ilvl = b_ilvl

        # Cross-check multi-role hybrids against overall contribution (only when NOT pinned by single-fight best_pd)
        if not restrict_ids and len(p.get("roles") or []) > 1:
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
            "item_level": ilvl,
            "gear": gear,
            "is_tank": role == "tank",
            "is_healer": role == "healer",
        }
    return players_by_id


def load_report_bundle(code: str, data_dir: str = DATA_DIR, ref_dir: str = REF_DIR) -> dict[str, Any]:
    """Load all JSON files for an archived report and resolve canonical player roles."""
    base = os.path.join(data_dir, code)
    if not os.path.isdir(base):
        raise SystemExit(f"Report {code!r} not found at {base}. Run scripts/fetch_report.py first.")

    manifest = load_json(os.path.join(base, "manifest.json"), {})
    report = load_json(os.path.join(base, "report.json"), {})
    players_raw = load_json(os.path.join(base, "players.json"), [])
    abilities_raw = load_json(os.path.join(base, "abilities.json"), [])

    tables_dir = os.path.join(base, "tables")
    best_dir = os.path.join(tables_dir, "best_pull")
    events_dir = os.path.join(base, "events")

    tables = {
        "damagedone": (load_json(os.path.join(tables_dir, "damagedone.json"), {}).get("data") or {}).get("entries", []),
        "damagedone_targets": (load_json(os.path.join(tables_dir, "damagedone_targets.json"), {}).get("data") or {}).get("entries", []),
        "healing": (load_json(os.path.join(tables_dir, "healing.json"), {}).get("data") or {}).get("entries", []),
        "damagetaken": (load_json(os.path.join(tables_dir, "damagetaken.json"), {}).get("data") or {}).get("entries", []),
        "damagetaken_abilities": (load_json(os.path.join(tables_dir, "damagetaken_abilities.json"), {}).get("data") or {}).get("entries", []),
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
        "trash_player_casts": load_json(os.path.join(tables_dir, "trash_player_casts.json"), None),
        "trash_enemy_debuffs": ((load_json(os.path.join(tables_dir, "trash_enemy_debuffs.json"), {}) or {}).get("data") or {}).get("auras", []),
    }

    best_pull = {
        "damagedone": (load_json(os.path.join(best_dir, "damagedone.json"), {}).get("data") or {}).get("entries", []),
        "damagedone_targets": (load_json(os.path.join(best_dir, "damagedone_targets.json"), {}).get("data") or {}).get("entries", []),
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
    trash_fights = [f for f in report.get("fights", []) if (f.get("encounterID") or 0) == 0]
    meaningful_trash_fights = [
        f for f in trash_fights
        if max(0, (f.get("endTime") or 0) - (f.get("startTime") or 0)) >= 5000
    ] or trash_fights
    total_trash_ms = sum(max(0, (f.get("endTime") or 0) - (f.get("startTime") or 0)) for f in meaningful_trash_fights)
    has_trash_data = tables["trash_player_casts"] is not None
    players_by_id = _resolve_players(
        players_raw, best_pull["player_details"],
        tables["damagedone"], tables["healing"], tables["damagetaken"],
    )

    encs = manifest.get("encounters") or []
    primary_eid = encs[0]["id"] if encs else (boss_fights[0].get("encounterID") if boss_fights else None)
    encounter_cfg = load_encounter_config(primary_eid, ref_dir=ref_dir)
    encounter_baseline = load_encounter_baseline(primary_eid, ref_dir=ref_dir)
    benchmark = load_benchmark(primary_eid, ref_dir=ref_dir)
    ref_ws_cons = load_wowsims_consumables(ref_dir)
    ref_ws_buffs = load_wowsims_buffs(ref_dir)
    ref_ws_debuffs = load_wowsims_debuffs(ref_dir)
    sim_zone = resolve_sim_zone(manifest.get("zone") or (report.get("zone") or {}).get("name"), ref_dir=ref_dir)
    sim_encounter = resolve_sim_encounter(encs[0].get("name") if len(encs) == 1 else None, ref_dir=ref_dir)

    return {
        "code": code,
        "base": base,
        "ref_dir": ref_dir,
        "manifest": manifest,
        "report": report,
        "boss_fights": boss_fights,
        "boss_fights_by_id": {f["id"]: f for f in boss_fights},
        "total_boss_ms": total_boss_ms,
        "trash_fights": trash_fights,
        "meaningful_trash_fights": meaningful_trash_fights,
        "total_trash_ms": total_trash_ms,
        "has_trash_data": has_trash_data,
        "players": sorted(players_by_id.values(), key=lambda x: x["name"].lower()),
        "players_by_id": players_by_id,
        "players_by_name": {p["name"]: p for p in players_by_id.values()},
        "abilities_by_id": {a["gameID"]: a["name"] for a in abilities_raw if "gameID" in a},
        "tables": tables,
        "best_pull": best_pull,
        "events": events,
        "encounter_id": primary_eid,
        "encounter_name": encs[0].get("name") if encs else None,
        "encounter_meta": None,
        "encounter_cfg": encounter_cfg,
        "encounter_baseline": encounter_baseline,
        "benchmark": benchmark,
        "rankings": {},
        "positioning": {},
        "add_switches": {},
        "ref_consumes": load_consumes_reference(ref_dir),
        "ref_wowsims_consumables": ref_ws_cons,
        "ref_wowsims_buffs": ref_ws_buffs,
        "ref_wowsims_debuffs": ref_ws_debuffs,
        "sim_zone": sim_zone,
        "sim_encounter": sim_encounter,
        "ref_enchants": load_json(os.path.join(ref_dir, "enchants.json"), {}),
        "ref_raid_debuffs": load_json(os.path.join(ref_dir, "raid_debuffs.json"), {}),
        "ref_cooldowns": load_json(os.path.join(ref_dir, "cooldowns.json"), {}),
        "is_encounter_scoped": False,
    }


def resolve_encounter_id(bundle_or_manifest: dict[str, Any], query: str | int) -> int:
    """Resolve an encounter ID or substring name from a report manifest."""
    manifest = bundle_or_manifest.get("manifest", bundle_or_manifest)
    encs = manifest.get("encounters") or []
    q = str(query).strip()
    if q.isdigit():
        qid = int(q)
        for e in encs:
            if int(e.get("id") or 0) == qid:
                return qid
        return qid
    ql = q.lower()
    for e in encs:
        if ql == (e.get("name") or "").lower():
            return int(e["id"])
    for e in encs:
        if ql in (e.get("name") or "").lower():
            return int(e["id"])
    names = ", ".join(f"{e['id']}:{e['name']}" for e in encs)
    raise SystemExit(f"No encounter matching {query!r}. Available: {names}")


def load_encounter_bundle(
    code: str,
    encounter_id: int | str,
    data_dir: str = DATA_DIR,
    ref_dir: str = REF_DIR,
) -> dict[str, Any]:
    """Load an isolated per-encounter bundle from data/<code>/encounters/<eid>/ (with v3 slice fallback)."""
    root_bundle = load_report_bundle(code, data_dir=data_dir, ref_dir=ref_dir)
    eid = resolve_encounter_id(root_bundle, encounter_id)
    enc_dir = os.path.join(data_dir, code, "encounters", str(eid))

    enc_fights = [f for f in root_bundle["boss_fights"] if int(f.get("encounterID") or 0) == eid]
    if not enc_fights:
        raise SystemExit(f"Report {code} has no boss fights for encounter {eid}.")
    fids_set = {f["id"] for f in enc_fights}
    total_ms = sum(max(0, (f.get("endTime") or 0) - (f.get("startTime") or 0)) for f in enc_fights)
    enc_name = enc_fights[0].get("name") or f"Encounter {eid}"

    kills = [f for f in enc_fights if f.get("kill")]
    wipes = [f for f in enc_fights if f.get("kill") is False]
    best = (
        min(kills, key=lambda f: f.get("duration_s") or 10**9)
        if kills
        else min(wipes, key=lambda f: (f.get("fightPercentage") if f.get("fightPercentage") is not None else 100.0))
    )

    meta = load_json(os.path.join(enc_dir, "meta.json")) or {
        "encounter_id": eid,
        "name": enc_name,
        "fight_ids": [f["id"] for f in enc_fights],
        "pulls": len(enc_fights),
        "kills": len(kills),
        "wipes": len(wipes),
        "is_progression": len(wipes) > 0,
        "best_fight_id": best["id"],
        "best_kill": bool(best.get("kill")),
        "best_hp_left_pct": best.get("fightPercentage"),
        "best_duration_s": best.get("duration_s"),
    }

    # Filter raw events to this encounter's fights
    events = {
        k: [e for e in v if e.get("fight") in fids_set]
        for k, v in root_bundle["events"].items()
    }

    if os.path.isdir(enc_dir):
        tdir = os.path.join(enc_dir, "tables")
        bdir = os.path.join(tdir, "best_pull")
        tables = {
            **root_bundle["tables"],
            "damagedone": (load_json(os.path.join(tdir, "damagedone.json"), {}).get("data") or {}).get("entries", []),
            "damagedone_targets": (load_json(os.path.join(tdir, "damagedone_targets.json"), {}).get("data") or {}).get("entries", []),
            "healing": (load_json(os.path.join(tdir, "healing.json"), {}).get("data") or {}).get("entries", []),
            "healing_received": (load_json(os.path.join(tdir, "healing_received.json"), {}).get("data") or {}).get("entries", []),
            "damagetaken": (load_json(os.path.join(tdir, "damagetaken.json"), {}).get("data") or {}).get("entries", []),
            "damagetaken_abilities": (load_json(os.path.join(tdir, "damagetaken_abilities.json"), {}).get("data") or {}).get("entries", []),
            "deaths": (load_json(os.path.join(tdir, "deaths.json"), {}).get("data") or {}).get("entries", []),
            "enemy_debuffs": (load_json(os.path.join(tdir, "enemy_debuffs.json"), {}).get("data") or {}).get("auras", []),
            "dispels": (load_json(os.path.join(tdir, "dispels.json"), {}).get("data") or {}).get("entries", []),
            "interrupts": (load_json(os.path.join(tdir, "interrupts.json"), {}).get("data") or {}).get("entries", []),
            "casts": (load_json(os.path.join(tdir, "casts.json"), {}).get("data") or {}).get("entries", []),
        }
        bp_buffs = load_json(os.path.join(bdir, "player_buffs.json"))
        best_pull = {
            "damagedone": (load_json(os.path.join(bdir, "damagedone.json"), {}).get("data") or {}).get("entries", []),
            "damagedone_targets": (load_json(os.path.join(bdir, "damagedone_targets.json"), {}).get("data") or {}).get("entries", []),
            "healing": (load_json(os.path.join(bdir, "healing.json"), {}).get("data") or {}).get("entries", []),
            "healing_received": (load_json(os.path.join(bdir, "healing_received.json"), {}).get("data") or {}).get("entries", []),
            "damagetaken": (load_json(os.path.join(bdir, "damagetaken.json"), {}).get("data") or {}).get("entries", []),
            "deaths": (load_json(os.path.join(bdir, "deaths.json"), {}).get("data") or {}).get("entries", []),
            "player_buffs": bp_buffs if bp_buffs is not None else root_bundle["best_pull"]["player_buffs"],
            "player_details": load_json(os.path.join(bdir, "player_details.json"), {}) or load_json(os.path.join(enc_dir, "player_details.json"), {}),
        }
        rankings = load_json(os.path.join(enc_dir, "rankings.json"), {})
        positioning = load_json(os.path.join(enc_dir, "events", "positioning.json"), {})
        add_switches = load_json(os.path.join(enc_dir, "events", "add_switches.json"), {})
        # Resolve exact per-encounter roles/specs/gear
        enc_pids = {e["id"] for e in tables["damagedone"] if isinstance(e.get("id"), int)} | {
            e["id"] for e in tables["healing"] if isinstance(e.get("id"), int)
        }
        players_raw = load_json(os.path.join(data_dir, code, "players.json"), [])
        players_by_id = _resolve_players(
            players_raw, best_pull["player_details"],
            tables["damagedone"], tables["healing"], tables["damagetaken"],
            restrict_ids=enc_pids or None,
        )
    else:
        # v3 fallback: filter death entries to this encounter's fights
        tables = {
            **root_bundle["tables"],
            "deaths": [d for d in root_bundle["tables"]["deaths"] if d.get("fight") in fids_set],
        }
        best_pull = root_bundle["best_pull"]
        rankings = {}
        positioning = {}
        add_switches = {}
        players_by_id = root_bundle["players_by_id"]

    # Encounter-scoped manifest view
    enc_manifest = {
        **root_bundle["manifest"],
        "boss_fight_ids": [f["id"] for f in enc_fights],
        "boss_pulls": len(enc_fights),
        "kills": len(kills),
        "wipes": len(wipes),
        "best_pull": {
            "fight": best["id"],
            "encounter_id": eid,
            "encounter_name": enc_name,
            "kill": bool(best.get("kill")),
            "boss_hp_left_pct": best.get("fightPercentage"),
            "duration_s": best.get("duration_s"),
        },
    }

    return {
        **root_bundle,
        "manifest": enc_manifest,
        "boss_fights": enc_fights,
        "boss_fights_by_id": {f["id"]: f for f in enc_fights},
        "total_boss_ms": total_ms,
        "players": sorted(players_by_id.values(), key=lambda x: x["name"].lower()),
        "players_by_id": players_by_id,
        "players_by_name": {p["name"]: p for p in players_by_id.values()},
        "tables": tables,
        "best_pull": best_pull,
        "events": events,
        "encounter_id": eid,
        "encounter_name": enc_name,
        "encounter_meta": meta,
        "encounter_cfg": load_encounter_config(eid, ref_dir=ref_dir),
        "encounter_baseline": load_encounter_baseline(eid, ref_dir=ref_dir),
        "benchmark": load_benchmark(eid, ref_dir=ref_dir),
        "sim_encounter": resolve_sim_encounter(enc_name, ref_dir=ref_dir),
        "rankings": rankings,
        "positioning": positioning,
        "add_switches": add_switches,
        "is_encounter_scoped": True,
    }


def fmt_num(n: float | int) -> str:
    return f"{int(round(n)):,}"


def fmt_dur(seconds: float | int | None) -> str:
    if seconds is None:
        return "-"
    s = int(round(seconds))
    return f"{s // 60}m{s % 60:02d}s" if s >= 60 else f"{s}s"
