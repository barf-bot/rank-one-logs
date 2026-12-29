#!/usr/bin/env python3
"""Per-player WoWSims-Forever DPS gear upgrade simulator with content-addressed caching.

Pure Python 3.10+ stdlib. For each DPS player in `player_gear_diff`, hydrates
their actual equipped items (and real enchants from archived `player_details.json`)
over their spec's WoWSims default setup, runs a baseline sim, then sims each
actionable Pre-BiS / BiS upgrade target one slot at a time via `wowsimcli`.

Results are cached by `(wowsims_version, iterations, spec, gear_hash, slot,
equipped_item_id, target_item_id, target_enchant_id)` in
`reference/wowsims/player_gear_sims.json` so subsequent raids only re-sim
players whose gear actually changed.

Usage:
  python3 scripts/sim_gear_upgrades.py \
      [--db data/raids.sqlite] \
      [--out reference/wowsims/player_gear_sims.json] \
      [--wowsims-dir /path/to/wowsims-forever] \
      [--cli-bin /path/to/wowsimcli] \
      [--iterations 1500] \
      [--player "Barf Yznarf"] \
      [--skip-if-missing] \
      [--force]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import calibrate_stat_weights as csw  # noqa: E402

DEFAULT_DB_PATH = REPO_ROOT / "data" / "raids.sqlite"
DEFAULT_OUT_PATH = REPO_ROOT / "reference" / "wowsims" / "player_gear_sims.json"
DEFAULT_ITERATIONS = 1500
ENCOUNTER_PROFILE = "neutral"  # no zone/terrain (Forest, etc.) or mob-type (Beasts, etc.) bonuses


def neutralize_encounter(enc: dict[str, Any] | None) -> dict[str, Any]:
    """Strip zone/area/mob-type/creature-family fields so conditional bonuses do not fire."""
    out = dict(enc) if isinstance(enc, dict) and enc else dict(csw._default_encounter_obj())
    out["zoneId"] = 0
    out["areaTypes"] = []
    raw_targets = out.get("targets")
    if isinstance(raw_targets, list):
        clean_targets = []
        for t in raw_targets:
            if isinstance(t, dict):
                tc = dict(t)
                tc["mobType"] = "MobTypeUnknown"
                tc["creatureFamily"] = "CreatureFamilyUnknown"
                clean_targets.append(tc)
            else:
                clean_targets.append(t)
        out["targets"] = clean_targets
    return out

# WCL slot name -> WoWSims proto equipment.items 17-slot array index
WCL_SLOT_TO_WOWSIMS_IDX: dict[str, int] = {
    "Head": 0,
    "Neck": 1,
    "Shoulder": 2,
    "Back": 3,
    "Chest": 4,
    "Wrist": 5,
    "Hands": 6,
    "Waist": 7,
    "Legs": 8,
    "Feet": 9,
    "Finger 1": 10,
    "Finger 2": 11,
    "Trinket 1": 12,
    "Trinket 2": 13,
    "Main Hand": 14,
    "Off Hand": 15,
    "Ranged": 16,
}

_PAIRED_SLOTS: dict[str, str] = {
    "Finger 1": "Finger 2",
    "Finger 2": "Finger 1",
    "Trinket 1": "Trinket 2",
    "Trinket 2": "Trinket 1",
}

_HAND_TYPE_TWO_HAND = 4


def discover_wowsims_paths(
    wowsims_dir: str | None = None,
    cli_bin: str | None = None,
) -> tuple[str | None, str | None]:
    """Auto-discover wowsims-forever checkout and wowsimcli binary."""
    repo_candidates: list[Path] = []
    if wowsims_dir:
        repo_candidates.append(Path(wowsims_dir))
    env_repo = os.environ.get("WOWSIMS_REPO_DIR", "").strip()
    if env_repo:
        repo_candidates.append(Path(env_repo))
    repo_candidates.extend([
        Path("/opt/data/repos/wowsims-forever"),
        REPO_ROOT.parent / "wowsims-forever",
        Path.home() / ".local" / "share" / "hermes-friends" / "repos" / "wowsims-forever",
    ])

    resolved_repo: str | None = None
    for cand in repo_candidates:
        if cand.is_dir() and (cand / "ui" / "specs").is_dir():
            resolved_repo = str(cand.resolve())
            break

    cli_candidates: list[Path] = []
    if cli_bin:
        cli_candidates.append(Path(cli_bin))
    env_cli = os.environ.get("WOWSIMCLI_BIN", "").strip()
    if env_cli:
        cli_candidates.append(Path(env_cli))
    if resolved_repo:
        cli_candidates.append(Path(resolved_repo) / "bin" / "wowsimcli")
    which_cli = shutil.which("wowsimcli")
    if which_cli:
        cli_candidates.append(Path(which_cli))

    resolved_cli: str | None = None
    for cand in cli_candidates:
        if cand.is_file() and os.access(cand, os.X_OK):
            resolved_cli = str(cand.resolve())
            break

    return resolved_repo, resolved_cli


def detect_wowsims_version(cli_bin: str, wowsims_repo: str) -> str:
    """Return `wowsimcli version` string (or fallback 'unknown')."""
    try:
        proc = subprocess.run(
            [cli_bin, "version"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=10.0,
            cwd=wowsims_repo,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip().splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return "unknown"


def load_wowsims_db_items(wowsims_repo: str) -> tuple[set[int], dict[int, int]]:
    """Return (known_item_ids, hand_type_by_item_id) from assets/database/db.json."""
    db_path = Path(wowsims_repo) / "assets" / "database" / "db.json"
    if not db_path.is_file():
        return set(), {}
    try:
        data = json.loads(db_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return set(), {}
    known: set[int] = set()
    hand_types: dict[int, int] = {}
    for it in data.get("items") or []:
        if not isinstance(it, dict) or "id" not in it:
            continue
        iid = int(it["id"])
        known.add(iid)
        if it.get("handType") is not None:
            hand_types[iid] = int(it["handType"])
    return known, hand_types


def load_report_player_enchants(data_dir: Path, report_code: str) -> dict[str, dict[int, int]]:
    """Extract {player_name: {wcl_slot: permanentEnchant_effect_id}} from player_details.json."""
    pd_path = data_dir / report_code / "player_details.json"
    if not pd_path.is_file():
        return {}
    try:
        raw = json.loads(pd_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}

    out: dict[str, dict[int, int]] = {}

    def _walk(obj: Any) -> None:
        if isinstance(obj, dict):
            name = obj.get("name")
            ci = obj.get("combatantInfo")
            if isinstance(name, str) and name and isinstance(ci, dict) and isinstance(ci.get("gear"), list):
                slot_ench = out.setdefault(name, {})
                for g in ci["gear"]:
                    if not isinstance(g, dict):
                        continue
                    sl = g.get("slot")
                    pe = g.get("permanentEnchant")
                    if isinstance(sl, int) and isinstance(pe, int) and pe > 0:
                        slot_ench[sl] = pe
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for v in obj:
                _walk(v)

    _walk(raw)
    return out


def compute_gear_hash(
    wowsims_version: str,
    iterations: int,
    spec: str,
    items: list[dict[str, Any]],
) -> str:
    """Deterministic 16-char hash covering sim version, iterations, spec, and 17 equipped slots."""
    canonical = [
        (i, int(it.get("id") or 0), int(it.get("enchant") or 0))
        for i, it in enumerate(items[:17])
    ]
    payload = json.dumps(
        {
            "v": wowsims_version,
            "it": int(iterations),
            "enc": ENCOUNTER_PROFILE,
            "spec": spec,
            "eq": canonical,
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def build_candidate_equipment(
    base_items: list[dict[str, Any]],
    slot: str,
    target_item_id: int,
    hand_types: dict[int, int],
    preset_enchant_by_item: dict[tuple[str, int], int],
    valid_enchants: set[int],
    spec: str,
) -> tuple[list[dict[str, Any]], int, bool] | None:
    """Return (candidate_items, target_enchant_id, clears_offhand) or None if invalid."""
    idx = WCL_SLOT_TO_WOWSIMS_IDX.get(slot)
    if idx is None or target_item_id <= 0:
        return None

    # Guard against equipping duplicate unique rings/trinkets
    paired_slot = _PAIRED_SLOTS.get(slot)
    if paired_slot is not None:
        paired_idx = WCL_SLOT_TO_WOWSIMS_IDX[paired_slot]
        if int(base_items[paired_idx].get("id") or 0) == target_item_id:
            return None

    cand_items = [dict(x) for x in base_items]
    eq_id = int(cand_items[idx].get("id") or 0)
    eq_ench = int(cand_items[idx].get("enchant") or 0)
    clears_offhand = False
    target_ench = eq_ench

    if slot == "Main Hand":
        eq_ht = hand_types.get(eq_id, 0)
        tgt_ht = hand_types.get(target_item_id, 0)
        if tgt_ht == _HAND_TYPE_TWO_HAND and cand_items[15].get("id"):
            cand_items[15] = {}
            clears_offhand = True
        if (eq_ht == _HAND_TYPE_TWO_HAND) != (tgt_ht == _HAND_TYPE_TWO_HAND):
            # Hand-type switched between 1H and 2H: if player enchanted their MH,
            # use the target's preset enchant so 2H/1H-only enchants stay valid.
            if eq_ench > 0:
                pe = preset_enchant_by_item.get((spec, target_item_id), 0)
                target_ench = pe if (pe > 0 and (not valid_enchants or pe in valid_enchants)) else 0
            else:
                target_ench = 0

    cand_items[idx] = {"id": int(target_item_id), "enchant": target_ench} if target_ench > 0 else {"id": int(target_item_id)}
    return cand_items, target_ench, clears_offhand


def _load_existing_cache(out_path: Path) -> dict[str, Any]:
    if not out_path.is_file():
        return {}
    try:
        data = json.loads(out_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp_path.replace(path)


def run_roster_sims(
    db_path: Path,
    out_path: Path,
    wowsims_repo: str,
    cli_bin: str,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    player_filter: set[str] | None = None,
    force: bool = False,
    data_dir: Path | None = None,
) -> dict[str, Any]:
    """Run incremental WoWSims DPS upgrade sims for all DPS players in `raids.sqlite`."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        # Identify latest role per player (DPS only)
        dps_players: dict[str, str] = {}
        for r in conn.execute(
            """SELECT player_name, role
               FROM player_readiness
               GROUP BY player_name
               HAVING raid_date = MAX(raid_date)"""
        ).fetchall():
            if str(r["role"] or "").lower() == "dps":
                dps_players[str(r["player_name"])] = "dps"

        valid_enchants: set[int] = {
            int(r[0]) for r in conn.execute("SELECT effect_id FROM sim_enchants WHERE effect_id IS NOT NULL").fetchall()
        }
        preset_enchant_by_item: dict[tuple[str, int], int] = {}
        for r in conn.execute(
            "SELECT wcl_spec, item_id, enchant_id FROM sim_presets WHERE item_id IS NOT NULL AND enchant_id IS NOT NULL"
        ).fetchall():
            key = (str(r["wcl_spec"]), int(r["item_id"]))
            preset_enchant_by_item.setdefault(key, int(r["enchant_id"]))

        rows_by_player: dict[str, list[dict[str, Any]]] = {}
        for r in conn.execute("SELECT * FROM player_gear_diff ORDER BY player_name, wcl_slot").fetchall():
            pname = str(r["player_name"] or "")
            if pname not in dps_players:
                continue
            rows_by_player.setdefault(pname, []).append(dict(r))
    finally:
        conn.close()

    wowsims_version = detect_wowsims_version(cli_bin, wowsims_repo)
    known_items, hand_types = load_wowsims_db_items(wowsims_repo)
    existing = {} if force else _load_existing_cache(out_path)
    cache_compatible = (
        existing.get("wowsims_version") == wowsims_version
        and int(existing.get("iterations") or 0) == int(iterations)
    )
    existing_players: dict[str, Any] = existing.get("players") if (cache_compatible and isinstance(existing.get("players"), dict)) else {}

    resolved_data_dir = data_dir or db_path.parent
    report_ench_cache: dict[str, dict[str, dict[int, int]]] = {}
    spec_iss_cache: dict[str, dict[str, Any]] = {}

    out_players: dict[str, Any] = {}
    # When filtering to a subset of players, preserve other cached players untouched
    if player_filter and cache_compatible:
        for pname, pdata in existing_players.items():
            if pname in rows_by_player and pname not in player_filter:
                out_players[pname] = pdata

    stats_summary = {
        "players_total": 0,
        "players_simmed": 0,
        "players_cached": 0,
        "slots_simmed": 0,
        "slots_cached": 0,
        "slots_skipped": 0,
        "errors": 0,
    }

    t0 = time.monotonic()
    for pname in sorted(rows_by_player.keys()):
        if player_filter and pname not in player_filter:
            continue
        p_rows = rows_by_player[pname]
        spec = str(p_rows[0].get("spec") or "")
        if spec not in csw.DPS_SPEC_DEFAULTS:
            continue
        report_code = str(p_rows[0].get("report_code") or "")
        raid_date = str(p_rows[0].get("raid_date") or "")

        if report_code and report_code not in report_ench_cache:
            report_ench_cache[report_code] = load_report_player_enchants(resolved_data_dir, report_code)
        p_ench_by_wcl_slot = report_ench_cache.get(report_code, {}).get(pname, {})

        # Build player's 17-slot equipped gear array (strict integer IDs)
        base_items: list[dict[str, Any]] = [{} for _ in range(17)]
        for r in p_rows:
            slot = str(r.get("slot") or "")
            idx = WCL_SLOT_TO_WOWSIMS_IDX.get(slot)
            eq_id = int(r.get("equipped_item_id") or 0)
            if idx is None or eq_id <= 0:
                continue
            if known_items and eq_id not in known_items:
                continue
            wcl_sl = r.get("wcl_slot")
            ench_id = p_ench_by_wcl_slot.get(int(wcl_sl), 0) if wcl_sl is not None else 0
            if ench_id > 0 and valid_enchants and ench_id not in valid_enchants:
                ench_id = 0
            base_items[idx] = {"id": eq_id, "enchant": ench_id} if ench_id > 0 else {"id": eq_id}

        # Collect actionable upgrade candidates
        candidates: list[dict[str, Any]] = []
        for r in p_rows:
            tgt_id = int(r.get("target_item_id") or 0)
            st = str(r.get("status") or "")
            if tgt_id <= 0 or st not in ("Upgrade Available", "Pre-BiS"):
                continue
            if known_items and tgt_id not in known_items:
                stats_summary["slots_skipped"] += 1
                continue
            candidates.append(r)

        if not candidates:
            continue

        stats_summary["players_total"] += 1
        gear_hash = compute_gear_hash(wowsims_version, iterations, spec, base_items)

        prev_entry = existing_players.get(pname) if isinstance(existing_players.get(pname), dict) else None
        prev_valid = (
            prev_entry is not None
            and prev_entry.get("spec") == spec
            and prev_entry.get("gear_hash") == gear_hash
            and isinstance(prev_entry.get("base_dps"), (int, float))
            and float(prev_entry["base_dps"]) > 0
        )
        prev_slots: dict[str, Any] = prev_entry.get("slots", {}) if (prev_valid and isinstance(prev_entry.get("slots"), dict)) else {}

        # Plan each slot candidate and check cache hits
        slot_plans: list[tuple[str, int, int, list[dict[str, Any]], int, bool]] = []
        cached_slots_out: dict[str, dict[str, Any]] = {}
        for r in candidates:
            slot = str(r.get("slot") or "")
            eq_id = int(r.get("equipped_item_id") or 0)
            tgt_id = int(r.get("target_item_id") or 0)
            built = build_candidate_equipment(
                base_items, slot, tgt_id, hand_types, preset_enchant_by_item, valid_enchants, spec
            )
            if built is None:
                stats_summary["slots_skipped"] += 1
                continue
            cand_items, target_ench, clears_oh = built
            prev_s = prev_slots.get(slot)
            if (
                prev_valid
                and isinstance(prev_s, dict)
                and int(prev_s.get("equipped_item_id") or 0) == eq_id
                and int(prev_s.get("target_item_id") or 0) == tgt_id
                and int(prev_s.get("target_enchant_id") or 0) == target_ench
                and bool(prev_s.get("clears_offhand", False)) == clears_oh
                and isinstance(prev_s.get("cand_dps"), (int, float))
            ):
                cached_slots_out[slot] = dict(prev_s)
                stats_summary["slots_cached"] += 1
            else:
                slot_plans.append((slot, eq_id, tgt_id, cand_items, target_ench, clears_oh))

        if not slot_plans and prev_valid:
            out_players[pname] = {
                "spec": spec,
                "report_code": report_code,
                "raid_date": raid_date,
                "gear_hash": gear_hash,
                "base_dps": round(float(prev_entry["base_dps"]), 2),
                "slots": dict(sorted(cached_slots_out.items())),
            }
            stats_summary["players_cached"] += 1
            continue

        # Need to run wowsimcli for this player
        tp = time.monotonic()
        try:
            if spec not in spec_iss_cache:
                loaded_iss = dict(csw._load_spec_sim_settings(cli_bin, wowsims_repo, spec))
                loaded_iss["encounter"] = neutralize_encounter(loaded_iss.get("encounter"))
                spec_iss_cache[spec] = loaded_iss
            spec_iss = spec_iss_cache[spec]
            with tempfile.TemporaryDirectory(prefix="gear_sim_") as tmp_dir:
                iss_base = dict(spec_iss)
                player_base = dict(spec_iss.get("player") or {})
                player_base["equipment"] = {"items": base_items}
                iss_base["player"] = player_base

                if prev_valid:
                    base_dps = float(prev_entry["base_dps"])
                else:
                    base_dps = csw._run_sim(cli_bin, wowsims_repo, iss_base, None, iterations, tmp_dir, "base")

                slots_out = dict(cached_slots_out)
                for idx_i, (slot, eq_id, tgt_id, cand_items, target_ench, clears_oh) in enumerate(slot_plans):
                    iss_cand = dict(spec_iss)
                    player_cand = dict(spec_iss.get("player") or {})
                    player_cand["equipment"] = {"items": cand_items}
                    iss_cand["player"] = player_cand
                    try:
                        cand_dps = csw._run_sim(
                            cli_bin, wowsims_repo, iss_cand, None, iterations, tmp_dir, f"s{idx_i}"
                        )
                        delta_dps = cand_dps - base_dps
                        delta_pct = (delta_dps / base_dps) * 100.0 if base_dps > 0 else 0.0
                        slots_out[slot] = {
                            "equipped_item_id": eq_id,
                            "target_item_id": tgt_id,
                            "target_enchant_id": target_ench,
                            "cand_dps": round(cand_dps, 2),
                            "delta_dps": round(delta_dps, 2),
                            "delta_pct": round(delta_pct, 3),
                            "clears_offhand": clears_oh,
                        }
                        stats_summary["slots_simmed"] += 1
                    except Exception as exc:
                        stats_summary["errors"] += 1
                        print(f"  WARN: {pname} ({spec}) {slot} -> {tgt_id}: {exc}", file=sys.stderr, flush=True)

                out_players[pname] = {
                    "spec": spec,
                    "report_code": report_code,
                    "raid_date": raid_date,
                    "gear_hash": gear_hash,
                    "base_dps": round(base_dps, 2),
                    "slots": dict(sorted(slots_out.items())),
                }
                stats_summary["players_simmed"] += 1
                print(
                    f"  {pname:22s} ({spec:20s}) base={base_dps:6.1f} DPS  "
                    f"simmed={len(slot_plans):2d} cached={len(cached_slots_out):2d}  ({time.monotonic() - tp:.1f}s)",
                    file=sys.stderr,
                    flush=True,
                )
        except Exception as exc:
            stats_summary["errors"] += 1
            print(f"  ERROR: {pname} ({spec}): {exc}", file=sys.stderr, flush=True)

    payload = {
        "source": "wowsimcli",
        "wowsims_version": wowsims_version,
        "encounter_profile": ENCOUNTER_PROFILE,
        "iterations": int(iterations),
        "players": dict(sorted(out_players.items())),
    }
    _atomic_write_json(out_path, payload)
    print(
        f"Done in {time.monotonic() - t0:.1f}s: {stats_summary['players_simmed']} simmed, "
        f"{stats_summary['players_cached']} cached "
        f"({stats_summary['slots_simmed']} slots simmed, {stats_summary['slots_cached']} cached, "
        f"{stats_summary['errors']} errors) -> {out_path}",
        file=sys.stderr,
    )
    return stats_summary


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Simulate per-player WoWSims-Forever DPS gear upgrades.")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="Path to data/raids.sqlite")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_PATH, help="Output JSON cache path")
    ap.add_argument("--wowsims-dir", help="Path to wowsims-forever checkout (auto-discovered if omitted)")
    ap.add_argument("--cli-bin", help="Path to wowsimcli binary (auto-discovered if omitted)")
    ap.add_argument("--iterations", type=int, default=DEFAULT_ITERATIONS, help="Iterations per sim (default 1500)")
    ap.add_argument("--player", action="append", help="Optional player name filter (repeatable)")
    ap.add_argument("--force", action="store_true", help="Ignore existing cache and re-sim everything")
    ap.add_argument(
        "--skip-if-missing",
        action="store_true",
        help="Exit 0 silently if wowsimcli or wowsims-forever checkout is unavailable",
    )
    ns = ap.parse_args(argv)

    if not ns.db.is_file():
        print(f"ERROR: database not found: {ns.db}", file=sys.stderr)
        return 2

    wowsims_repo, cli_bin = discover_wowsims_paths(ns.wowsims_dir, ns.cli_bin)
    if not wowsims_repo or not cli_bin:
        msg = f"sim_gear_upgrades: skipped (wowsims_dir={wowsims_repo!r}, cli_bin={cli_bin!r})"
        if ns.skip_if_missing:
            print(msg, file=sys.stderr)
            return 0
        print(f"ERROR: {msg}", file=sys.stderr)
        return 2

    p_filter = set(ns.player) if ns.player else None
    summary = run_roster_sims(
        ns.db,
        ns.out,
        wowsims_repo,
        cli_bin,
        iterations=ns.iterations,
        player_filter=p_filter,
        force=ns.force,
    )
    return 0 if summary["errors"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
