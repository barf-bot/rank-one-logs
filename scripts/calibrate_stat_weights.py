#!/usr/bin/env python3
"""Calibrate WoWSims-Forever DPS stat weights via wowsimcli.

Pure Python 3.10+ stdlib. Perturbs `player.bonusStats.stats` (40-float proto
array matching `import_wowsims.STAT_NAMES`) over each spec's default gear/APL
setup using fixed seed and iterations to produce deterministic `dps_per_pt` and
`pct_dps_per_pt` weights.

Usage:
  python3 scripts/calibrate_stat_weights.py \
      --wowsims-dir /home/franzi/.local/share/hermes-friends/repos/wowsims-forever \
      --cli-bin /home/franzi/.local/share/hermes-friends/repos/wowsims-forever/bin/wowsimcli \
      --out reference/wowsims/stat_weights.json \
      [--iterations 1500] [--spec Druid-Balance]
"""
from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from typing import Any

# Exact proto/common.proto enum Stat indices (0..39), matching import_wowsims.STAT_NAMES
STAT_INDEX: dict[str, int] = {
    "str": 0,
    "agi": 1,
    "sta": 2,
    "int": 3,
    "heal": 4,
    "sp": 5,
    "arc_sp": 6,
    "fire_sp": 7,
    "frost_sp": 8,
    "holy_sp": 9,
    "nat_sp": 10,
    "shad_sp": 11,
    "spell_pen": 12,
    "spi": 13,
    "ap": 14,
    "rap": 15,
    "fap": 16,
    "hit": 17,
    "crit": 18,
    "haste": 19,
    "arp": 20,
    "exp": 21,
    "def": 22,
    "block": 23,
    "bv": 24,
    "dodge": 25,
    "parry": 26,
    "armor": 27,
    "bonus_armor": 28,
    "health": 29,
    "mana": 30,
    "mp5": 31,
    "arc_res": 32,
    "fire_res": 33,
    "frost_res": 34,
    "nat_res": 35,
    "shad_res": 36,
    "phys_dmg": 37,
    "armor_no_mods": 38,
    "hp5": 39,
}

# Mirrored 20 DPS specs from frzi-strix/hermes/plugins/wowsims/sim_tool.py
DPS_SPEC_DEFAULTS: dict[str, tuple[str, str | None] | dict[str, Any]] = {
    # Native .siml defaults
    "Druid-Balance": ("ui/specs/druid/balance/defaults.siml", None),
    "Hunter-BeastMastery": ("ui/specs/hunter/dps/defaults.siml", "ui/specs/hunter/dps/builds/bm.siml"),
    "Hunter-Marksmanship": ("ui/specs/hunter/dps/defaults.siml", "ui/specs/hunter/dps/builds/mm.siml"),
    "Hunter-Survival": ("ui/specs/hunter/dps/defaults.siml", "ui/specs/hunter/dps/builds/sv.siml"),
    "Paladin-Retribution": ("ui/specs/paladin/retribution/defaults.siml", "ui/specs/paladin/retribution/apls/default.apl.siml"),
    "Priest-Shadow": ("ui/specs/priest/dps/defaults.siml", None),
    "Shaman-Elemental": ("ui/specs/shaman/elemental/defaults.siml", None),
    "Shaman-Enhancement": ("ui/specs/shaman/enhancement/defaults.siml", None),
    # Native .build.json specs (Warlock)
    "Warlock-Affliction": {"kind": "build_json", "path": "ui/specs/warlock/dps/builds/aff_wrack.build.json"},
    "Warlock-Demonology": {"kind": "build_json", "path": "ui/specs/warlock/dps/builds/demo_shadow_brand.build.json"},
    "Warlock-Destruction": {"kind": "build_json", "path": "ui/specs/warlock/dps/builds/destro.build.json"},
    # Assembled JSON/SIML specs (Mage, Warrior, Rogue, Druid Feral)
    "Mage-Arcane": {
        "kind": "assembled",
        "class": "ClassMage",
        "race": "RaceGnome",
        "spec_key": "mage",
        "spec_options": {"options": {"classOptions": {"defaultMageArmor": "MageArmorMageArmor"}}},
        "talents": "050205223101311531-5500003-003",
        "gear_rel": "ui/specs/mage/dps/gear_sets/raidArcane.gear.json",
        "apl_rel": "ui/specs/mage/dps/apls/arcane.apl.json",
        "distance": 20,
    },
    "Mage-Fire": {
        "kind": "assembled",
        "class": "ClassMage",
        "race": "RaceGnome",
        "spec_key": "mage",
        "spec_options": {"options": {"classOptions": {"defaultMageArmor": "MageArmorMageArmor"}}},
        "talents": "0502052001001-55500001230133031-003",
        "gear_rel": "ui/specs/mage/dps/gear_sets/raidFire.gear.json",
        "apl_rel": "ui/specs/mage/dps/apls/deepFire.apl.json",
        "distance": 20,
    },
    "Mage-Frost": {
        "kind": "assembled",
        "class": "ClassMage",
        "race": "RaceGnome",
        "spec_key": "mage",
        "spec_options": {"options": {"classOptions": {"defaultMageArmor": "MageArmorMageArmor"}}},
        "talents": "2032250100003--053500001121331251",
        "gear_rel": "ui/specs/mage/dps/gear_sets/raidFrost.gear.json",
        "apl_rel": "ui/specs/mage/dps/apls/frost.apl.json",
        "distance": 20,
    },
    "Warrior-Fury": {
        "kind": "assembled",
        "class": "ClassWarrior",
        "race": "RaceHuman",
        "spec_key": "dpsWarrior",
        "spec_options": {
            "options": {
                "classOptions": {
                    "queueDelay": 250,
                    "startingRage": 50,
                    "useBattleShout": True,
                    "defaultStance": "WarriorStanceBerserker",
                    "stanceSnapshot": True,
                },
            },
        },
        "talents": "30303213102-050530035122100231",
        "gear_rel": "ui/specs/warrior/dps/gear_sets/bis_fury.gear.json",
        "apl_rel": "ui/specs/warrior/dps/apls/fury.apl.json",
        "distance": 5,
    },
    "Warrior-Arms": {
        "kind": "assembled",
        "class": "ClassWarrior",
        "race": "RaceHuman",
        "spec_key": "dpsWarrior",
        "spec_options": {
            "options": {
                "classOptions": {
                    "queueDelay": 250,
                    "startingRage": 50,
                    "useBattleShout": True,
                    "defaultStance": "WarriorStanceBerserker",
                    "stanceSnapshot": True,
                },
            },
        },
        "talents": "30303213132215201-05050005012-1",
        "gear_rel": "ui/specs/warrior/dps/gear_sets/bis_arms.gear.json",
        "apl_rel": "ui/specs/warrior/dps/apls/arms.apl.json",
        "distance": 5,
    },
    "Rogue-Combat": {
        "kind": "assembled",
        "class": "ClassRogue",
        "race": "RaceHuman",
        "spec_key": "rogue",
        "spec_options": {"options": {"classOptions": {}}},
        "talents": "00530320201-3200132202012321551",
        "gear_rel": "ui/specs/rogue/dps/gear_sets/sinister/sinister_ar.gear.json",
        "apl_rel": "ui/specs/rogue/dps/apls/default.apl.json",
        "distance": 5,
    },
    "Rogue-Subtlety": {
        "kind": "assembled",
        "class": "ClassRogue",
        "race": "RaceHuman",
        "spec_key": "rogue",
        "spec_options": {"options": {"classOptions": {}}},
        "talents": "0053031121135102-02-0052030313210001",
        "gear_rel": "ui/specs/rogue/dps/gear_sets/hemo/hemo.gear.json",
        "apl_rel": "ui/specs/rogue/dps/apls/default.apl.json",
        "distance": 5,
    },
    "Rogue-Assassination": {
        "kind": "assembled",
        "class": "ClassRogue",
        "race": "RaceHuman",
        "spec_key": "rogue",
        "spec_options": {"options": {"classOptions": {}}},
        "talents": "00530311231251031-32030302020103-001",
        "gear_rel": "ui/specs/rogue/dps/gear_sets/muti/muti.gear.json",
        "apl_rel": "ui/specs/rogue/dps/apls/default.apl.json",
        "distance": 5,
    },
    "Druid-Feral": {
        "kind": "assembled",
        "class": "ClassDruid",
        "race": "RaceNightElf",
        "spec_key": "feralCatDruid",
        "spec_options": {"options": {"assumeBleedActive": True}},
        "talents": "050021-53200032123012125001-055",
        "gear_rel": "ui/specs/druid/feralcat/gear_sets/cat.gear.siml",
        "apl_rel": "ui/specs/druid/feralcat/apls/adaptive.apl.siml",
        "distance": 5,
    },
}

CASTER_STATS: list[tuple[str, float]] = [
    ("sp", 50.0),
    ("crit", 28.0),
    ("hit", 20.0),
    ("haste", 20.0),
    ("int", 50.0),
    ("spi", 50.0),
    ("mp5", 20.0),
]

MELEE_STATS: list[tuple[str, float]] = [
    ("str", 50.0),
    ("agi", 50.0),
    ("ap", 50.0),
    ("crit", 28.0),
    ("hit", 20.0),
    ("haste", 20.0),
    ("exp", 20.0),
    ("arp", 100.0),
    ("phys_dmg", 10.0),
]

RANGED_STATS: list[tuple[str, float]] = [
    ("agi", 50.0),
    ("rap", 50.0),
    ("ap", 50.0),
    ("crit", 28.0),
    ("hit", 20.0),
    ("haste", 20.0),
    ("arp", 100.0),
    ("int", 50.0),
    ("str", 50.0),
]

SPEC_EXTRA_STATS: dict[str, list[tuple[str, float]]] = {
    "Druid-Balance": [("nat_sp", 50.0), ("arc_sp", 50.0)],
    "Mage-Arcane": [("arc_sp", 50.0)],
    "Mage-Fire": [("fire_sp", 50.0)],
    "Mage-Frost": [("frost_sp", 50.0)],
    "Priest-Shadow": [("shad_sp", 50.0)],
    "Shaman-Elemental": [("nat_sp", 50.0)],
    "Warlock-Affliction": [("shad_sp", 50.0)],
    "Warlock-Demonology": [("shad_sp", 50.0)],
    "Warlock-Destruction": [("fire_sp", 50.0), ("shad_sp", 50.0)],
    "Druid-Feral": [("fap", 50.0)],
    "Paladin-Retribution": [("sp", 50.0), ("holy_sp", 50.0), ("int", 50.0)],
    "Shaman-Enhancement": [("sp", 50.0), ("int", 50.0)],
}

CASTER_SPECS = {
    "Druid-Balance",
    "Mage-Arcane",
    "Mage-Fire",
    "Mage-Frost",
    "Priest-Shadow",
    "Shaman-Elemental",
    "Warlock-Affliction",
    "Warlock-Demonology",
    "Warlock-Destruction",
}

RANGED_SPECS = {
    "Hunter-BeastMastery",
    "Hunter-Marksmanship",
    "Hunter-Survival",
}

CAP_FALLBACK_STATS = {"hit", "exp"}


def _default_encounter_obj() -> dict[str, Any]:
    stats = [0.0] * 36
    stats[27] = 3731.0  # armor
    return {
        "duration": 180,
        "durationVariation": 5,
        "executeProportion20": 0.2,
        "executeProportion35": 0.35,
        "zoneId": 16597,
        "areaTypes": ["AreaTypeForestGrassland", "AreaTypeMountainous"],
        "targets": [{
            "id": 31146,
            "name": "Raid Target",
            "level": 63,
            "stats": stats,
            "minBaseDamage": 2601,
            "damageSpread": 0.5,
            "swingSpeed": 2.0,
            "parryHaste": True,
            "canCrush": True,
        }],
    }


def _parse_json_or_siml(cli_bin: str, wowsims_repo: str, rel_path: str) -> dict[str, Any]:
    full = os.path.join(wowsims_repo, rel_path)
    if not os.path.isfile(full):
        raise FileNotFoundError(f"Spec file not found: {full}")
    if rel_path.endswith(".siml"):
        proc = subprocess.run(
            [cli_bin, "siml", "parse", "-json", full],
            shell=False,
            capture_output=True,
            text=True,
            timeout=15.0,
            cwd=wowsims_repo,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"siml parse failed for {rel_path}: {proc.stderr.strip()}")
        return json.loads(proc.stdout)
    with open(full, encoding="utf-8") as fh:
        return json.load(fh)


def _load_spec_sim_settings(cli_bin: str, wowsims_repo: str, spec: str) -> dict[str, Any]:
    spec_def = DPS_SPEC_DEFAULTS[spec]
    if isinstance(spec_def, tuple):
        defaults_rel, build_rel = spec_def
        iss = _parse_json_or_siml(cli_bin, wowsims_repo, defaults_rel)
        player_obj = dict(iss.get("player") or {})
        if build_rel:
            bld = _parse_json_or_siml(cli_bin, wowsims_repo, build_rel)
            if bld.get("type") == "TypeAPL":
                player_obj["rotation"] = bld
            else:
                for k, v in (bld.get("player") or {}).items():
                    if v:
                        player_obj[k] = v
        iss = dict(iss)
        iss["player"] = player_obj
        if not iss.get("encounter"):
            iss["encounter"] = _default_encounter_obj()
        return iss

    kind = spec_def.get("kind")
    if kind == "build_json":
        iss = _parse_json_or_siml(cli_bin, wowsims_repo, str(spec_def["path"]))
        iss = dict(iss)
        if not iss.get("encounter"):
            iss["encounter"] = _default_encounter_obj()
        return iss

    if kind == "assembled":
        gear = _parse_json_or_siml(cli_bin, wowsims_repo, str(spec_def["gear_rel"]))
        apl = _parse_json_or_siml(cli_bin, wowsims_repo, str(spec_def["apl_rel"]))
        is_caster = spec in CASTER_SPECS
        if is_caster:
            p_buffs = {"greaterBlessingOfKings": True, "greaterBlessingOfWisdom": 1}
            raid_buffs = {
                "arcaneIntellect": True,
                "prayerOfSpirit": True,
                "markOfTheWild": True,
                "powerWordFortitude": True,
            }
            party_buffs = {"manaSpringTotem": "TristateEffectRegular"}
            debuffs = {"judgementOfWisdom": True, "curseOfElements": True}
        else:
            p_buffs = {"greaterBlessingOfKings": True, "greaterBlessingOfMight": 1}
            raid_buffs = {
                "markOfTheWild": True,
                "powerWordFortitude": True,
                "strengthOfEarthTotem": 1,
                "graceOfAirTotem": 1,
                "windfuryTotem": True,
                "battleShout": 1,
                "leaderOfThePack": True,
            }
            party_buffs = {}
            debuffs = {
                # Faerie Fire shares MinorArmorReduction with Curse of Recklessness (EV-0256)
                "faerieFire": True,
                "sunderArmor": True,
            }
        player_obj = {
            "class": spec_def["class"],
            "race": spec_def["race"],
            "equipment": gear,
            "talentsString": spec_def.get("talents", ""),
            "rotation": apl,
            "distanceFromTarget": spec_def.get("distance", 5),
            "reactionTimeMs": 150,
            "reactionTimeMaxMs": 350,
            "buffs": p_buffs,
            spec_def["spec_key"]: dict(spec_def.get("spec_options") or {}),
        }
        return {
            "player": player_obj,
            "raidBuffs": raid_buffs,
            "partyBuffs": party_buffs,
            "debuffs": debuffs,
            "encounter": _default_encounter_obj(),
            "targetDummies": 0,
        }

    raise ValueError(f"Unsupported spec descriptor kind {kind!r} for {spec}")


def _spec_stats(spec: str) -> list[tuple[str, float]]:
    if spec in CASTER_SPECS:
        base = list(CASTER_STATS)
    elif spec in RANGED_SPECS:
        base = list(RANGED_STATS)
    else:
        base = list(MELEE_STATS)
    seen = {k for k, _ in base}
    for k, d in SPEC_EXTRA_STATS.get(spec, []):
        if k not in seen:
            base.append((k, d))
            seen.add(k)
    return base


def _run_sim(
    cli_bin: str,
    wowsims_repo: str,
    iss: dict[str, Any],
    bonus_vec: list[float] | None,
    iterations: int,
    tmp_dir: str,
    tag: str,
) -> float:
    player_obj = dict(iss.get("player") or {})
    if bonus_vec is not None:
        player_obj["bonusStats"] = {"stats": bonus_vec}
    else:
        player_obj.pop("bonusStats", None)

    req = {
        "raid": {
            "parties": [{"players": [player_obj], "buffs": iss.get("partyBuffs") or {}}],
            "buffs": iss.get("raidBuffs") or {},
            "debuffs": iss.get("debuffs") or {},
            "targetDummies": iss.get("targetDummies") or 0,
        },
        "encounter": iss.get("encounter") or _default_encounter_obj(),
        "simOptions": {"iterations": iterations, "randomSeed": 1337},
    }
    inp = os.path.join(tmp_dir, f"in_{tag}.json")
    out = os.path.join(tmp_dir, f"out_{tag}.json")
    with open(inp, "w", encoding="utf-8") as fh:
        json.dump(req, fh)
    proc = subprocess.run(
        [cli_bin, "sim", "--infile", inp, "--outfile", out],
        shell=False,
        capture_output=True,
        text=True,
        timeout=60.0,
        cwd=wowsims_repo,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"wowsimcli sim failed ({tag}, rc={proc.returncode}): {proc.stderr.strip()[:400]}")
    with open(out, encoding="utf-8") as fh:
        res = json.load(fh)
    val = ((res.get("raidMetrics") or {}).get("dps") or {}).get("avg")
    if not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) <= 0:
        raise RuntimeError(f"Invalid DPS value for {tag}: {val!r}")
    return float(val)


def calibrate_spec(
    cli_bin: str,
    wowsims_repo: str,
    spec: str,
    iterations: int,
) -> dict[str, Any]:
    iss = _load_spec_sim_settings(cli_bin, wowsims_repo, spec)
    stats_to_test = _spec_stats(spec)
    with tempfile.TemporaryDirectory(prefix=f"calib_{spec}_") as tmp_dir:
        base_dps = _run_sim(cli_bin, wowsims_repo, iss, None, iterations, tmp_dir, "base")
        weights: dict[str, dict[str, float]] = {}
        for stat_key, delta in stats_to_test:
            idx = STAT_INDEX[stat_key]
            vec = [0.0] * 40
            vec[idx] = float(delta)
            pert_dps = _run_sim(cli_bin, wowsims_repo, iss, vec, iterations, tmp_dir, f"{stat_key}_pos")
            dps_per_pt = (pert_dps - base_dps) / float(delta)
            # If hit/exp is capped on the preset, test -delta to capture the uncapped marginal slope
            if stat_key in CAP_FALLBACK_STATS and dps_per_pt < 0.05:
                vec_neg = [0.0] * 40
                vec_neg[idx] = -float(delta)
                neg_dps = _run_sim(cli_bin, wowsims_repo, iss, vec_neg, iterations, tmp_dir, f"{stat_key}_neg")
                neg_slope = (base_dps - neg_dps) / float(delta)
                if neg_slope > dps_per_pt:
                    dps_per_pt = neg_slope
            dps_clamped = max(0.0, round(dps_per_pt, 4))
            pct_clamped = max(0.0, round((dps_clamped / base_dps) * 100.0, 5))
            weights[stat_key] = {"dps": dps_clamped, "pct": pct_clamped}
        return {
            "base_dps": round(base_dps, 2),
            "weights": dict(sorted(weights.items())),
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Calibrate WoWSims-Forever DPS stat weights.")
    parser.add_argument("--wowsims-dir", required=True, help="Path to wowsims-forever checkout")
    parser.add_argument("--cli-bin", required=True, help="Path to wowsimcli binary")
    parser.add_argument("--out", required=True, help="Output JSON path")
    parser.add_argument("--iterations", type=int, default=1500, help="Sim iterations per run")
    parser.add_argument("--spec", action="append", help="Optional spec filter (repeatable)")
    args = parser.parse_args(argv)

    specs = args.spec if args.spec else sorted(DPS_SPEC_DEFAULTS.keys())
    unknown = [s for s in specs if s not in DPS_SPEC_DEFAULTS]
    if unknown:
        print(f"ERROR: unknown spec(s): {', '.join(unknown)}", file=sys.stderr)
        return 2

    out_specs: dict[str, Any] = {}
    t0 = time.monotonic()
    for i, spec in enumerate(specs, start=1):
        ts = time.monotonic()
        try:
            res = calibrate_spec(args.cli_bin, args.wowsims_dir, spec, args.iterations)
            out_specs[spec] = res
            top = sorted(res["weights"].items(), key=lambda kv: -kv[1]["dps"])[:4]
            top_s = ", ".join(f"{k}={v['dps']:.2f}" for k, v in top)
            print(
                f"[{i:2d}/{len(specs)}] {spec:22s} base={res['base_dps']:7.1f} DPS  top: {top_s}  ({time.monotonic() - ts:.1f}s)",
                file=sys.stderr,
                flush=True,
            )
        except Exception as exc:
            print(f"[{i:2d}/{len(specs)}] {spec:22s} FAILED: {exc}", file=sys.stderr, flush=True)

    payload = {
        "source": "wowsimcli",
        "iterations": int(args.iterations),
        "specs": dict(sorted(out_specs.items())),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, sort_keys=True)
        fh.write("\n")
    print(
        f"Done: calibrated {len(out_specs)}/{len(specs)} specs in {time.monotonic() - t0:.1f}s -> {args.out}",
        file=sys.stderr,
    )
    return 0 if len(out_specs) == len(specs) else 1


if __name__ == "__main__":
    raise SystemExit(main())
