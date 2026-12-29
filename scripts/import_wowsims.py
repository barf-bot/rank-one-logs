#!/usr/bin/env python3
"""Extract static WoW: Forever reference data from a local wowsims/forever checkout.

Pure Python 3.10+ stdlib (zero third-party deps, zero Go/Node required).
Writes deterministic, diff-friendly JSON files under:
  - reference/wowsims/{items,enchants,consumables,presets,zones,encounters,buffs,debuffs,meta}.json
  - reference/prebis/<Class>-<Spec>.json  (respects hand-curated overrides)

Usage:
  python3 scripts/import_wowsims.py \
      --wowsims-dir /opt/data/repos/wowsims-forever \
      --ref-dir reference \
      [--rebuild-db] [--git-push] [--dry-run]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import statistics
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

# Exact proto/common.proto enum Stat (0..39)
STAT_NAMES: dict[int, str] = {
    0: "str",
    1: "agi",
    2: "sta",
    3: "int",
    4: "heal",
    5: "sp",
    6: "arc_sp",
    7: "fire_sp",
    8: "frost_sp",
    9: "holy_sp",
    10: "nat_sp",
    11: "shad_sp",
    12: "spell_pen",
    13: "spi",
    14: "ap",
    15: "rap",
    16: "fap",
    17: "hit",
    18: "crit",
    19: "haste",
    20: "arp",
    21: "exp",
    22: "def",
    23: "block",
    24: "bv",
    25: "dodge",
    26: "parry",
    27: "armor",
    28: "bonus_armor",
    29: "health",
    30: "mana",
    31: "mp5",
    32: "arc_res",
    33: "fire_res",
    34: "frost_res",
    35: "nat_res",
    36: "shad_res",
    37: "phys_dmg",
    38: "armor_no_mods",
    39: "hp5",
}

# Exact proto/common.proto enum PseudoStat indices for passive item stats
PSEUDO_STAT_NAMES: dict[int, str] = {
    4: "dodge_pct",
    5: "parry_pct",
    12: "melee_hit_pct",
    13: "spell_hit_pct",
    14: "melee_crit_pct",
    15: "spell_crit_pct",
    16: "block_pct",
    20: "melee_haste_pct",
    21: "ranged_haste_pct",
    22: "spell_haste_pct",
    24: "ranged_hit_pct",
    25: "ranged_crit_pct",
    27: "exp_pct",
    37: "feral_skill",
}

# proto/common.proto ItemType -> WCL CombatantInfo slot integer
ITEM_TYPE_TO_WCL_SLOT: dict[int, int] = {
    1: 0,    # Head
    2: 1,    # Neck
    3: 2,    # Shoulder
    4: 14,   # Back
    5: 4,    # Chest
    6: 8,    # Wrist
    7: 9,    # Hands
    8: 5,    # Waist
    9: 6,    # Legs
    10: 7,   # Feet
    11: 10,  # Finger
    12: 12,  # Trinket
    13: 15,  # Weapon (Main Hand)
    14: 17,  # Ranged
}

# proto/common.proto ItemSlot (gear.json array index) -> WCL CombatantInfo slot
WOWSIMS_SLOT_TO_WCL_SLOT: dict[int, int] = {
    0: 0,    # Head
    1: 1,    # Neck
    2: 2,    # Shoulder
    3: 14,   # Back
    4: 4,    # Chest
    5: 8,    # Wrist
    6: 9,    # Hands
    7: 5,    # Waist
    8: 6,    # Legs
    9: 7,    # Feet
    10: 10,  # Finger 1
    11: 11,  # Finger 2
    12: 12,  # Trinket 1
    13: 13,  # Trinket 2
    14: 15,  # Main Hand
    15: 16,  # Off Hand
    16: 17,  # Ranged
}

SIML_SLOT_TO_WCL_SLOT: dict[str, int] = {
    "head": 0,
    "neck": 1,
    "shoulder": 2,
    "back": 14,
    "chest": 4,
    "wrist": 8,
    "hands": 9,
    "waist": 5,
    "legs": 6,
    "feet": 7,
    "finger1": 10,
    "finger2": 11,
    "trinket1": 12,
    "trinket2": 13,
    "main_hand": 15,
    "off_hand": 16,
    "ranged": 17,
}

WCL_SLOT_NAMES: dict[int, str] = {
    0: "Head",
    1: "Neck",
    2: "Shoulder",
    4: "Chest",
    5: "Waist",
    6: "Legs",
    7: "Feet",
    8: "Wrist",
    9: "Hands",
    10: "Finger 1",
    11: "Finger 2",
    12: "Trinket 1",
    13: "Trinket 2",
    14: "Back",
    15: "Main Hand",
    16: "Off Hand",
    17: "Ranged",
}

CONSUMABLE_TYPES: dict[int, str] = {
    1: "potion",
    2: "flask",
    3: "food",
    4: "scroll",
    5: "explosive",
    6: "imbue",
    7: "other",
    8: "herb",
    9: "bandage",
    10: "device",
    11: "elixir",
    12: "conjured",
    13: "weapon_imbue",
}

# proto/common.proto enum Stat -> normalized stat key for buffmanifest/buffs.go & buffs_debuffs_auto_gen.ts
PROTO_STAT_TO_KEY: dict[str, str] = {
    "StatStrength": "str",
    "StatAgility": "agi",
    "StatStamina": "sta",
    "StatIntellect": "int",
    "StatHealingPower": "heal",
    "StatSpellDamage": "sp",
    "StatArcaneDamage": "arc_sp",
    "StatFireDamage": "fire_sp",
    "StatFrostDamage": "frost_sp",
    "StatHolyDamage": "holy_sp",
    "StatNatureDamage": "nat_sp",
    "StatShadowDamage": "shad_sp",
    "StatSpellPenetration": "spell_pen",
    "StatSpirit": "spi",
    "StatAttackPower": "ap",
    "StatRangedAttackPower": "rap",
    "StatFeralAttackPower": "fap",
    "StatHitRating": "hit",
    "StatCritRating": "crit",
    "StatHasteRating": "haste",
    "StatArmorPenetration": "arp",
    "StatExpertiseRating": "exp",
    "StatDefenseRating": "def",
    "StatBlockRating": "block",
    "StatBlockValue": "bv",
    "StatDodgeRating": "dodge",
    "StatParryRating": "parry",
    "StatArmor": "armor",
    "StatBonusArmor": "bonus_armor",
    "StatHealth": "health",
    "StatMana": "mana",
    "StatMP5": "mp5",
    "StatArcaneResistance": "arc_res",
    "StatFireResistance": "fire_res",
    "StatFrostResistance": "frost_res",
    "StatNatureResistance": "nat_res",
    "StatShadowResistance": "shad_res",
    "StatPhysicalDamage": "phys_dmg",
    "StatArmorNoMods": "armor_no_mods",
    "StatHP5": "hp5",
}

RES_STAT_TO_SCHOOL: dict[str, str] = {
    "arc_res": "arcane",
    "fire_res": "fire",
    "frost_res": "frost",
    "nat_res": "nature",
    "shad_res": "shadow",
}

BUFF_KIND_MAP: dict[str, str] = {
    "KindPlain": "plain",
    "KindDamageShield": "damage_shield",
    "KindExternalCD": "external_cd",
    "KindProc": "proc",
    "KindItemCount": "item_count",
    "KindManual": "manual",
    "KindFlag": "flag",
}


def _snake_to_camel(snake: str) -> str:
    parts = [p for p in (snake or "").split("_") if p]
    if not parts:
        return ""
    return parts[0] + "".join(p[:1].upper() + p[1:] for p in parts[1:])


def _snake_to_pascal(snake: str) -> str:
    return "".join(p[:1].upper() + p[1:] for p in (snake or "").split("_") if p)


def _snake_to_title(snake: str) -> str:
    return " ".join(p.capitalize() for p in (snake or "").split("_") if p)


def _strip_go_comments(text: str) -> str:
    """Strip // line comments outside string literals."""
    out_lines: list[str] = []
    for line in text.splitlines():
        in_str = False
        esc = False
        cut = len(line)
        for i, ch in enumerate(line):
            if esc:
                esc = False
                continue
            if ch == "\\" and in_str:
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if not in_str and ch == "/" and i + 1 < len(line) and line[i + 1] == "/":
                cut = i
                break
        out_lines.append(line[:cut])
    return "\n".join(out_lines)


def _extract_brace_block(text: str, start_brace: int) -> tuple[str, int]:
    """Return (contents inside { ... }, index after matching '}') handling strings."""
    depth = 0
    in_str = False
    esc = False
    for i in range(start_brace, len(text)):
        ch = text[i]
        if esc:
            esc = False
            continue
        if ch == "\\" and in_str:
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start_brace + 1 : i], i + 1
    raise ValueError(f"Unmatched brace starting at offset {start_brace}")


def _split_top_level_structs(body: str) -> list[str]:
    """Split a Go slice literal body into top-level { ... } struct literals."""
    structs: list[str] = []
    i = 0
    in_str = False
    esc = False
    while i < len(body):
        ch = body[i]
        if esc:
            esc = False
            i += 1
            continue
        if ch == "\\" and in_str:
            esc = True
            i += 1
            continue
        if ch == '"':
            in_str = not in_str
            i += 1
            continue
        if not in_str and ch == "{":
            inner, end_idx = _extract_brace_block(body, i)
            structs.append(inner)
            i = end_idx
            continue
        i += 1
    return structs


def _parse_go_str_field(block: str, name: str) -> str:
    m = re.search(rf'\b{re.escape(name)}\s*:\s*"((?:\\.|[^"\\])*)"', block)
    if not m:
        return ""
    return m.group(1).replace('\\"', '"').replace("\\\\", "\\")


def _parse_go_int_field(block: str, name: str) -> int | None:
    m = re.search(rf"\b{re.escape(name)}\s*:\s*(\d+)\b", block)
    return int(m.group(1)) if m else None


def _parse_go_bool_field(block: str, name: str) -> bool:
    m = re.search(rf"\b{re.escape(name)}\s*:\s*(true|false)\b", block)
    return m.group(1) == "true" if m else False


def _parse_auto_gen_labels(go_text: str) -> dict[str, str]:
    """Map camelCase field prefix or spell_id string -> resolved UI label from *_auto_gen.go."""
    by_key: dict[str, str] = {}
    # Match optional // <Comment>\n...var <name>Meta = &Meta{ ... Label: "<label>" ... }
    for m in re.finditer(
        r"var\s+(\w+)Meta\s*=\s*&Meta\s*\{",
        go_text,
    ):
        var_prefix = m.group(1)
        brace_idx = go_text.find("{", m.start())
        if brace_idx < 0:
            continue
        inner, _ = _extract_brace_block(go_text, brace_idx)
        lbl = _parse_go_str_field(inner, "Label")
        if lbl:
            by_key[var_prefix] = lbl
    # Also capture standalone comment + spell var for rows without Meta (e.g. Judgement of the Crusader)
    for m in re.finditer(r"^//\s+([^\n]+)\n//\s+func NewSpellData(\w+)Aura", go_text, re.M):
        comment_lbl = m.group(1).strip()
        pascal = m.group(2)
        if comment_lbl and not comment_lbl.startswith("Left out:"):
            camel = pascal[:1].lower() + pascal[1:]
            by_key.setdefault(camel, comment_lbl)
    return by_key


def _parse_ts_buff_metadata(ts_text: str) -> tuple[dict[str, str], dict[str, str], dict[str, dict[str, int]]]:
    """Parse buffs_debuffs_auto_gen.ts for:
      - field_labels: camelCase fieldName -> label
      - field_owners: PascalCase config var -> owner class (e.g. 'Priest')
      - overwrites:   PascalCase config var -> {stat_key: value}
    """
    field_labels: dict[str, str] = {}
    for m in re.finditer(r"make\w+Input\s*\(\s*\{", ts_text):
        brace_idx = ts_text.find("{", m.start())
        if brace_idx < 0:
            continue
        inner, _ = _extract_brace_block(ts_text, brace_idx)
        fn_m = re.search(r"fieldName\s*:\s*'([^']+)'", inner)
        lb_m = re.search(r"label\s*:\s*'((?:\\.|[^'\\])*)'", inner)
        if fn_m and lb_m:
            field_labels[fn_m.group(1)] = lb_m.group(1).replace("\\'", "'")

    field_owners: dict[str, str] = {}
    for m in re.finditer(
        r"config\s*:\s*(\w+)\s*,[^}]*?ownerClass\s*:\s*Class\.Class(\w+)",
        ts_text,
        re.S,
    ):
        field_owners[m.group(1)] = m.group(2)

    overwrites: dict[str, dict[str, int]] = {}
    ow_m = re.search(r"export const GENERATED_OVERWRITING_BUFFS[^=]*=\s*\[(.*?)\];", ts_text, re.S)
    if ow_m:
        arr_body = ow_m.group(1)
        for obj_inner in _split_top_level_structs(arr_body):
            cfg_m = re.search(r"config\s*:\s*(\w+)", obj_inner)
            stats_m = re.search(r"stats\s*:\s*\{([^}]*)\}", obj_inner)
            if not cfg_m or not stats_m:
                continue
            cfg_var = cfg_m.group(1)
            s_map: dict[str, int] = {}
            for sm in re.finditer(r"\[Stat\.(Stat\w+)\]\s*:\s*(\d+)", stats_m.group(1)):
                sk = PROTO_STAT_TO_KEY.get(sm.group(1))
                if sk:
                    s_map[sk] = int(sm.group(2))
            if s_map:
                overwrites[cfg_var] = dict(sorted(s_map.items()))
    return field_labels, field_owners, overwrites


def _parse_extra_alt_spells(wowsims_dir: Path) -> dict[str, list[int]]:
    """Parse hand-written rank/group spell IDs from sim/core/buffs/{priest,battle_shout}.go."""
    extras: dict[str, set[int]] = {}
    priest_path = wowsims_dir / "sim" / "core" / "buffs" / "priest.go"
    if priest_path.is_file():
        pt = priest_path.read_text(encoding="utf-8")
        m_fort = re.search(r"prayerOfFortitudeRow\s*=\s*spelldata\.MustFind\((\d+)\)", pt)
        if m_fort:
            extras.setdefault("power_word_fortitude", set()).add(int(m_fort.group(1)))
        m_sp = re.search(r"prayerOfShadowProtectionRow\s*=\s*spelldata\.MustFind\((\d+)\)", pt)
        if m_sp:
            extras.setdefault("shadow_protection", set()).add(int(m_sp.group(1)))
    bs_path = wowsims_dir / "sim" / "core" / "buffs" / "battle_shout.go"
    if bs_path.is_file():
        bt = bs_path.read_text(encoding="utf-8")
        m_bs = re.search(r"battleShoutBookRank\s*=\s*spelldata\.MustFind\((\d+)\)", bt)
        if m_bs:
            extras.setdefault("battle_shout", set()).add(int(m_bs.group(1)))
    return {k: sorted(v) for k, v in extras.items()}


def _extract_buffs_and_debuffs(wowsims_dir: Path) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    """Extract structured buff and debuff exclusivity rules from wowsims/forever Go/TS sources."""
    manifest_path = wowsims_dir / "tools" / "database" / "buffmanifest" / "buffs.go"
    if not manifest_path.is_file():
        return None, None

    raw_manifest = _strip_go_comments(manifest_path.read_text(encoding="utf-8"))

    go_labels: dict[str, str] = {}
    for rel in ("sim/core/buffs/buffs_auto_gen.go", "sim/core/buffs/debuffs_auto_gen.go"):
        p = wowsims_dir / rel
        if p.is_file():
            go_labels.update(_parse_auto_gen_labels(p.read_text(encoding="utf-8")))

    ts_labels: dict[str, str] = {}
    ts_owners: dict[str, str] = {}
    ts_overwrites: dict[str, dict[str, int]] = {}
    ts_path = wowsims_dir / "ui" / "features" / "settings" / "model" / "buffs_debuffs_auto_gen.ts"
    if ts_path.is_file():
        ts_labels, ts_owners, ts_overwrites = _parse_ts_buff_metadata(ts_path.read_text(encoding="utf-8"))

    extra_alt_spells = _parse_extra_alt_spells(wowsims_dir)

    scope_map = (
        ("Raid", "raid"),
        ("Party", "party"),
        ("Individual", "individual"),
        ("Debuffs", "debuff"),
    )

    buff_entries: list[dict[str, Any]] = []
    debuff_entries: list[dict[str, Any]] = []

    for var_name, scope in scope_map:
        sm = re.search(rf"var\s+{var_name}\s*=\s*\[\]BuffSpec\s*\{{", raw_manifest)
        if not sm:
            continue
        brace_idx = raw_manifest.find("{", sm.start())
        slice_body, _ = _extract_brace_block(raw_manifest, brace_idx)
        for struct_body in _split_top_level_structs(slice_body):
            field = _parse_go_str_field(struct_body, "Field")
            if not field:
                continue
            spell_id = _parse_go_int_field(struct_body, "SpellID")
            cast_id = _parse_go_int_field(struct_body, "CastID")
            tooltip_id = _parse_go_int_field(struct_body, "TooltipID")
            label_override = _parse_go_str_field(struct_body, "Label")
            category = _parse_go_str_field(struct_body, "Category")
            shared_cat = _parse_go_str_field(struct_body, "SharedCategory")
            elixir_cat = _parse_go_str_field(struct_body, "ElixirCategory")
            single_aura = _parse_go_bool_field(struct_body, "SingleAura")
            reason = _parse_go_str_field(struct_body, "Reason")

            owner_m = re.search(r"Owner\s*:\s*proto\.Class_Class(\w+)", struct_body)
            camel = _snake_to_camel(field)
            pascal = _snake_to_pascal(field)
            owner_cls = owner_m.group(1) if owner_m else ts_owners.get(pascal, "")

            kind_m = re.search(r"Kind\s*:\s*(Kind\w+)", struct_body)
            kind = BUFF_KIND_MAP.get(kind_m.group(1), "plain") if kind_m else "plain"
            deprecated = kind == "flag"

            # Ranks slice
            rank_spell_ids: list[int] = []
            ranks_m = re.search(r"Ranks\s*:\s*\[\]BuffRank\s*\{", struct_body)
            if ranks_m:
                rb_idx = struct_body.find("{", ranks_m.start())
                rb_body, _ = _extract_brace_block(struct_body, rb_idx)
                for r_struct in _split_top_level_structs(rb_body):
                    r_sid = _parse_go_int_field(r_struct, "SpellID")
                    r_cid = _parse_go_int_field(r_struct, "CastID")
                    if r_sid and r_sid not in rank_spell_ids:
                        rank_spell_ids.append(r_sid)
                    if r_cid and r_cid not in rank_spell_ids:
                        rank_spell_ids.append(r_cid)
            for aid in extra_alt_spells.get(field, []):
                if aid != spell_id and aid not in rank_spell_ids:
                    rank_spell_ids.append(aid)

            # Stats slice
            stats_list: list[str] = []
            stats_m = re.search(r"Stats\s*:\s*\[\]proto\.Stat\s*\{([^}]*)\}", struct_body)
            if stats_m:
                for st_tok in re.findall(r"proto\.Stat_(Stat\w+)", stats_m.group(1)):
                    sk = PROTO_STAT_TO_KEY.get(st_tok)
                    if sk and sk not in stats_list:
                        stats_list.append(sk)

            label = (
                label_override
                or go_labels.get(camel)
                or ts_labels.get(camel)
                or _snake_to_title(field)
            )
            # Mark of the Wild carries all school resistances in wowsims/forever at runtime
            res_schools = sorted({RES_STAT_TO_SCHOOL[s] for s in stats_list if s in RES_STAT_TO_SCHOOL})
            if field == "mark_of_the_wild":
                res_schools = ["arcane", "fire", "frost", "nature", "shadow"]

            if scope == "debuff":
                debuff_entries.append({
                    "field": field,
                    "label": label,
                    "spell_id": spell_id,
                    "cast_id": cast_id,
                    "tooltip_id": tooltip_id,
                    "rank_spell_ids": sorted(rank_spell_ids),
                    "owner_class": owner_cls,
                    "kind": kind,
                    "deprecated": deprecated,
                    "category": category,
                    "single_aura": single_aura,
                    "stats": sorted(stats_list),
                })
            else:
                ow_stats = ts_overwrites.get(pascal, {})
                rec: dict[str, Any] = {
                    "field": field,
                    "scope": scope,
                    "label": label,
                    "spell_id": spell_id,
                    "cast_id": cast_id,
                    "tooltip_id": tooltip_id,
                    "rank_spell_ids": sorted(rank_spell_ids),
                    "owner_class": owner_cls,
                    "kind": kind,
                    "deprecated": deprecated,
                    "category": category,
                    "shared_category": shared_cat,
                    "elixir_category": elixir_cat,
                    "single_aura": single_aura,
                    "stats": sorted(stats_list),
                    "resistance_schools": res_schools,
                    "overwrites_stats": ow_stats,
                }
                if reason:
                    rec["reason"] = reason
                buff_entries.append(rec)

    buff_entries.sort(key=lambda x: (x["scope"], x["field"]))
    debuff_entries.sort(key=lambda x: x["field"])

    # Build exclusivity_groups for buffs
    buff_excl: dict[str, dict[str, Any]] = {}
    for e in buff_entries:
        if e["deprecated"]:
            continue
        cat = e["category"]
        if cat:
            g = buff_excl.setdefault(cat, {
                "single_aura": False,
                "shared_player_only": False,
                "per_stat": False,
                "fields": [],
                "labels": [],
                "spell_ids": [],
            })
            if e["single_aura"]:
                g["single_aura"] = True
            if e["field"] not in g["fields"]:
                g["fields"].append(e["field"])
            if e["label"] and e["label"] not in g["labels"]:
                g["labels"].append(e["label"])
            for sid in ([e["spell_id"]] if e["spell_id"] else []) + e["rank_spell_ids"]:
                if sid not in g["spell_ids"]:
                    g["spell_ids"].append(sid)
        scat = e["shared_category"]
        if scat:
            sg = buff_excl.setdefault(scat, {
                "single_aura": False,
                "shared_player_only": True,
                "per_stat": False,
                "fields": [],
                "labels": [],
                "spell_ids": [],
            })
            if e["field"] not in sg["fields"]:
                sg["fields"].append(e["field"])
            if e["label"] and e["label"] not in sg["labels"]:
                sg["labels"].append(e["label"])
            for sid in ([e["spell_id"]] if e["spell_id"] else []) + e["rank_spell_ids"]:
                if sid not in sg["spell_ids"]:
                    sg["spell_ids"].append(sid)
    for cat, g in buff_excl.items():
        g["fields"].sort()
        g["labels"].sort()
        g["spell_ids"].sort()
        if cat == "StatBuff":
            g["per_stat"] = True
    buff_excl = dict(sorted(buff_excl.items()))

    # Build resistance_groups for buffs
    res_groups: dict[str, dict[str, list[str]]] = {}
    for school in ("arcane", "fire", "frost", "nature", "shadow"):
        all_fields: list[str] = []
        dedicated_fields: list[str] = []
        dedicated_labels: list[str] = []
        for e in buff_entries:
            if e["deprecated"] or school not in e["resistance_schools"]:
                continue
            all_fields.append(e["field"])
            if e["field"] != "mark_of_the_wild":
                dedicated_fields.append(e["field"])
                if e["label"] and e["label"] not in dedicated_labels:
                    dedicated_labels.append(e["label"])
        if all_fields:
            res_groups[school] = {
                "all_fields": sorted(set(all_fields)),
                "dedicated_fields": sorted(set(dedicated_fields)),
                "dedicated_labels": sorted(set(dedicated_labels)),
            }

    # Build elixir_overwrites map
    elixir_overwrites: dict[str, dict[str, Any]] = {}
    for e in buff_entries:
        if e["deprecated"] or not e["overwrites_stats"]:
            continue
        for sk, sv in e["overwrites_stats"].items():
            prev = elixir_overwrites.get(sk)
            if prev is None or sv > prev["value"]:
                elixir_overwrites[sk] = {
                    "field": e["field"],
                    "label": e["label"],
                    "value": int(sv),
                    "spell_ids": sorted(
                        ([e["spell_id"]] if e["spell_id"] else []) + e["rank_spell_ids"]
                    ),
                }
    elixir_overwrites = dict(sorted(elixir_overwrites.items()))

    # Build exclusivity_groups for debuffs
    debuff_excl: dict[str, dict[str, Any]] = {}
    for e in debuff_entries:
        if e["deprecated"]:
            continue
        cat = e["category"]
        if not cat:
            continue
        g = debuff_excl.setdefault(cat, {
            "single_aura": False,
            "fields": [],
            "labels": [],
            "spell_ids": [],
        })
        if e["single_aura"]:
            g["single_aura"] = True
        if e["field"] not in g["fields"]:
            g["fields"].append(e["field"])
        if e["label"] and e["label"] not in g["labels"]:
            g["labels"].append(e["label"])
        for sid in ([e["spell_id"]] if e["spell_id"] else []) + e["rank_spell_ids"]:
            if sid not in g["spell_ids"]:
                g["spell_ids"].append(sid)
    for g in debuff_excl.values():
        g["fields"].sort()
        g["labels"].sort()
        g["spell_ids"].sort()
    debuff_excl = dict(sorted(debuff_excl.items()))

    buffs_payload = {
        "entries": buff_entries,
        "exclusivity_groups": buff_excl,
        "resistance_groups": res_groups,
        "elixir_overwrites": elixir_overwrites,
    }
    debuffs_payload = {
        "entries": debuff_entries,
        "exclusivity_groups": debuff_excl,
    }
    return buffs_payload, debuffs_payload


# Exact proto/common.proto enum AreaType (1..17)
AREA_TYPE_NAMES: dict[int, str] = {
    1: "Forest / Grassland",
    2: "Mountainous",
    3: "Snowy",
    4: "Desert",
    5: "Swamp",
    6: "Wasteland",
    7: "Haunted",
    8: "Cavernous",
    9: "Volcanic",
    10: "Strongholds / Cities",
    11: "Day",
    12: "Night",
    13: "Water",
    14: "Spring",
    15: "Summer",
    16: "Autumn",
    17: "Winter",
}

# Exact proto/common.proto enum MobType (1..8)
MOB_TYPE_NAMES: dict[int, str] = {
    1: "Beast",
    2: "Demon",
    3: "Dragonkin",
    4: "Elemental",
    5: "Giant",
    6: "Humanoid",
    7: "Mechanical",
    8: "Undead",
}

# Exact proto/common.proto enum CreatureFamily (1..20)
CREATURE_FAMILY_NAMES: dict[int, str] = {
    1: "Naga",
    2: "Satyr",
    3: "Aquatic",
    4: "Earth Elemental",
    5: "Fire Elemental",
    6: "Mountain Giant",
    7: "Swine",
    8: "Plant",
    9: "Troll",
    10: "Orc",
    11: "Ogre",
    12: "Wolf",
    13: "Worgen",
    14: "Murloc",
    15: "Furbolg",
    16: "Dwarf",
    17: "Dinosaur",
    18: "Serpentine",
    19: "Elf",
    20: "Winged",
}

ILVL_SUFFIX_RE = re.compile(r"_ilvl(\d+)$")
PREBIS_MARKERS = ("pre_raid", "preraid", "prebis", "pre_bis")


def _normalize_zone_key(name: str) -> str:
    """Normalize zone name so 'Barrow Deeps' matches 'The Barrow Deeps'."""
    s = (name or "").strip().lower()
    if s.startswith("the "):
        s = s[4:]
    return s


def _extract_item_area_stats(item: dict[str, Any]) -> list[dict[str, Any]]:
    raw_entries: list[Any] = []
    sc = item.get("scalingOptions")
    if isinstance(sc, dict):
        opt0 = sc.get("0")
        if isinstance(opt0, dict) and isinstance(opt0.get("areaStats"), list):
            raw_entries = opt0["areaStats"]
    if not raw_entries and isinstance(item.get("areaStats"), list):
        raw_entries = item["areaStats"]
    merged: dict[int, dict[str, int | float]] = {}
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        at = entry.get("areaType")
        if not at:
            continue
        stats = _extract_stats_from_unit_stats(entry.get("unitStats"))
        if not stats:
            continue
        at_i = int(at)
        bucket = merged.setdefault(at_i, {})
        for k, v in stats.items():
            total = bucket.get(k, 0) + v
            bucket[k] = int(total) if isinstance(total, (int, float)) and float(total).is_integer() else round(float(total), 2)
    out: list[dict[str, Any]] = []
    for at_i in sorted(merged):
        out.append({
            "area_type": at_i,
            "area_name": AREA_TYPE_NAMES.get(at_i, f"Area {at_i}"),
            "stats": dict(sorted(merged[at_i].items())),
        })
    return out


def _extract_zone_stats(raw_entries: Any) -> list[dict[str, Any]]:
    if not isinstance(raw_entries, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        zids = sorted({int(z) for z in (entry.get("zoneIds") or []) if z})
        stats = _extract_stats_from_unit_stats(entry.get("unitStats"))
        if not zids or not stats:
            continue
        out.append({
            "zone_ids": zids,
            "stats": stats,
        })
    return out


def _extract_mob_type_stats(raw_entries: Any) -> list[dict[str, Any]]:
    """Merge mobTypeStats entries sharing the same mobTypes tuple (e.g. ap + rap)."""
    if not isinstance(raw_entries, list):
        return []
    merged: dict[tuple[int, ...], dict[str, int | float]] = {}
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        mtypes = tuple(sorted({int(m) for m in (entry.get("mobTypes") or []) if m}))
        stats = _extract_stats_from_unit_stats(entry.get("unitStats"))
        if not mtypes or not stats:
            continue
        bucket = merged.setdefault(mtypes, {})
        for k, v in stats.items():
            total = bucket.get(k, 0) + v
            bucket[k] = int(total) if isinstance(total, (int, float)) and float(total).is_integer() else round(float(total), 2)
    out: list[dict[str, Any]] = []
    for mtypes in sorted(merged):
        out.append({
            "mob_types": list(mtypes),
            "mob_type_names": [MOB_TYPE_NAMES.get(m, f"Mob {m}") for m in mtypes],
            "stats": dict(sorted(merged[mtypes].items())),
        })
    return out


def _extract_zones(db: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for z in db.get("zones") or []:
        if not isinstance(z, dict) or not z.get("id"):
            continue
        area_types = sorted({int(a) for a in (z.get("areaTypes") or []) if a})
        out.append({
            "id": int(z["id"]),
            "name": str(z.get("name") or ""),
            "instance_type": int(z["instanceType"]) if z.get("instanceType") is not None else 0,
            "parent_zone_id": int(z["parentZoneId"]) if z.get("parentZoneId") else 0,
            "area_types": area_types,
            "area_type_names": [AREA_TYPE_NAMES.get(a, f"Area {a}") for a in area_types],
        })
    out.sort(key=lambda x: x["id"])
    return out


def _extract_encounters(
    db: dict[str, Any],
    zones_out: list[dict[str, Any]],
    npcs: dict[int, tuple[str, int | None]],
) -> list[dict[str, Any]]:
    zone_by_id = {int(z["id"]): z["name"] for z in zones_out}
    zone_by_norm = {_normalize_zone_key(z["name"]): (int(z["id"]), z["name"]) for z in zones_out if z.get("name")}
    out: list[dict[str, Any]] = []
    for enc in db.get("encounters") or []:
        if not isinstance(enc, dict) or not enc.get("path"):
            continue
        path = str(enc["path"])
        if "/" in path:
            category, name = path.split("/", 1)
        else:
            category, name = "", path
        is_template = category.strip().lower() == "default"
        targets = [t for t in (enc.get("targets") or []) if isinstance(t, dict) and isinstance(t.get("target"), dict)]
        if not targets:
            continue
        t0 = targets[0]["target"]
        stats0 = t0.get("stats") if isinstance(t0.get("stats"), list) else []
        npc_id = int(t0["id"]) if t0.get("id") else 0
        mob_type = int(t0["mobType"]) if t0.get("mobType") else 0
        creature_family = int(t0["creatureFamily"]) if t0.get("creatureFamily") else 0

        zone_id = 0
        zone_name = ""
        if npc_id and npc_id in npcs and npcs[npc_id][1]:
            zone_id = int(npcs[npc_id][1] or 0)
            zone_name = zone_by_id.get(zone_id, "")
        if not zone_id and category and not is_template:
            hit = zone_by_norm.get(_normalize_zone_key(category))
            if hit:
                zone_id, zone_name = hit

        def _stat_at(idx: int) -> float:
            if idx < len(stats0) and isinstance(stats0[idx], (int, float)):
                return float(stats0[idx])
            return 0.0

        hm_raw = enc.get("healingModel")
        healing_model = None
        if isinstance(hm_raw, dict) and hm_raw:
            healing_model = {
                "hps": float(hm_raw.get("hps") or 0.0),
                "cadence_seconds": float(hm_raw.get("cadenceSeconds") or 0.0),
                "cadence_variation": float(hm_raw.get("cadenceVariation") or 0.0),
                "absorb_frac": float(hm_raw.get("absorbFrac") or 0.0),
                "burst_window": int(hm_raw.get("burstWindow") or 0),
                "inspiration_uptime": float(hm_raw.get("inspirationUptime") or 0.0),
            }

        adds_acc: dict[tuple[int, str], dict[str, Any]] = {}
        for t in targets[1:]:
            td = t["target"]
            aid = int(td["id"]) if td.get("id") else 0
            anm = str(td.get("name") or "")
            astats = td.get("stats") if isinstance(td.get("stats"), list) else []
            amt = int(td["mobType"]) if td.get("mobType") else 0
            key = (aid, anm)
            if key not in adds_acc:
                adds_acc[key] = {
                    "npc_id": aid,
                    "name": anm,
                    "count": 0,
                    "level": int(td.get("level") or 0),
                    "mob_type": amt,
                    "mob_type_name": MOB_TYPE_NAMES.get(amt, "") if amt else "",
                    "armor": int(astats[27]) if len(astats) > 27 and isinstance(astats[27], (int, float)) else 0,
                    "min_base_damage": float(td.get("minBaseDamage") or 0.0),
                    "swing_speed": float(td.get("swingSpeed") or 0.0),
                }
            adds_acc[key]["count"] += 1
        adds = sorted(adds_acc.values(), key=lambda x: (x["npc_id"], x["name"]))

        target_inputs = [
            str(inp.get("label"))
            for inp in (t0.get("targetInputs") or [])
            if isinstance(inp, dict) and inp.get("label")
        ]

        out.append({
            "path": path,
            "category": category,
            "name": name,
            "is_template": is_template,
            "zone_id": zone_id,
            "zone_name": zone_name,
            "npc_id": npc_id,
            "level": int(t0.get("level") or 0),
            "mob_type": mob_type,
            "mob_type_name": MOB_TYPE_NAMES.get(mob_type, "") if mob_type else "",
            "creature_family": creature_family,
            "creature_family_name": CREATURE_FAMILY_NAMES.get(creature_family, "") if creature_family else "",
            "health": int(round(_stat_at(29))),
            "armor": int(round(_stat_at(27))),
            "attack_power": round(_stat_at(14), 2),
            "min_base_damage": round(float(t0.get("minBaseDamage") or 0.0), 2),
            "damage_spread": round(float(t0.get("damageSpread") or 0.0), 4),
            "swing_speed": float(t0.get("swingSpeed") or 0.0),
            "creature_melee_damage_mod": float(t0.get("creatureMeleeDamageMod") or 0.0),
            "parry_haste": bool(t0.get("parryHaste")),
            "can_crush": bool(t0.get("canCrush")),
            "dual_wield": bool(t0.get("dualWield")),
            "bleed_immune": bool(t0.get("bleedImmune")),
            "mounted": bool(t0.get("mounted")),
            "suppress_dodge": bool(t0.get("suppressDodge")),
            "healing_model": healing_model,
            "adds": adds,
            "target_inputs": target_inputs,
            "raw_targets": [t["target"] for t in targets],
        })
    out.sort(key=lambda x: (x["is_template"], x["path"]))
    return out


def siml_slug(text: str) -> str:
    """Normalize an item or enchant name to wowsims SIML identifier form."""
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    s = norm.lower().replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", "_", s)
    return s.strip("_")


def _extract_ilvl(item: dict[str, Any]) -> int:
    sc = item.get("scalingOptions")
    if isinstance(sc, dict):
        opt0 = sc.get("0")
        if isinstance(opt0, dict) and opt0.get("ilvl"):
            return int(opt0["ilvl"])
        for v in sc.values():
            if isinstance(v, dict) and v.get("ilvl"):
                return int(v["ilvl"])
    if item.get("ilvl"):
        return int(item["ilvl"])
    return 0


def _extract_stats_from_map(raw_map: Any) -> dict[str, int | float]:
    out: dict[str, int | float] = {}
    if not isinstance(raw_map, dict):
        return out
    for k, v in raw_map.items():
        if not v:
            continue
        try:
            idx = int(k)
        except (TypeError, ValueError):
            continue
        nm = STAT_NAMES.get(idx, f"stat_{idx}")
        val = int(v) if isinstance(v, (int, float)) and float(v).is_integer() else round(float(v), 2)
        out[nm] = val
    return dict(sorted(out.items()))


def _extract_stats_from_unit_stats(unit_stats: Any) -> dict[str, int | float]:
    if not isinstance(unit_stats, dict):
        return {}
    arr = unit_stats.get("stats")
    if not isinstance(arr, list):
        return {}
    out: dict[str, int | float] = {}
    for idx, v in enumerate(arr):
        if not v:
            continue
        nm = STAT_NAMES.get(idx, f"stat_{idx}")
        val = int(v) if isinstance(v, (int, float)) and float(v).is_integer() else round(float(v), 2)
        out[nm] = val
    return dict(sorted(out.items()))


def _extract_pseudo_stats_from_list(raw_list: Any) -> dict[str, int | float]:
    out: dict[str, int | float] = {}
    if not isinstance(raw_list, list):
        return out
    for idx, v in enumerate(raw_list):
        if not v:
            continue
        nm = PSEUDO_STAT_NAMES.get(idx)
        if not nm:
            continue
        val = int(v) if isinstance(v, (int, float)) and float(v).is_integer() else round(float(v), 2)
        out[nm] = val
    return dict(sorted(out.items()))


def _extract_item_stats(item: dict[str, Any]) -> dict[str, int | float]:
    out: dict[str, int | float] = {}
    sc = item.get("scalingOptions")
    opt0 = sc.get("0") if isinstance(sc, dict) else None
    if isinstance(opt0, dict) and isinstance(opt0.get("stats"), dict):
        out.update(_extract_stats_from_map(opt0["stats"]))
    else:
        out.update(_extract_stats_from_map(item.get("stats")))
    ps_raw = (opt0.get("pseudoStats") if isinstance(opt0, dict) else None) or item.get("pseudoStats")
    if ps_raw:
        out.update(_extract_pseudo_stats_from_list(ps_raw))
    return dict(sorted(out.items()))


def _format_source(
    sources: Any,
    zones: dict[int, str],
    npcs: dict[int, tuple[str, int | None]],
) -> str:
    if not isinstance(sources, list) or not sources:
        return ""
    for src in sources:
        if not isinstance(src, dict):
            continue
        if isinstance(src.get("drop"), dict):
            d = src["drop"]
            if d.get("otherName"):
                return str(d["otherName"])
            npc_id = d.get("npcId")
            zone_id = d.get("zoneId")
            npc_nm = ""
            if npc_id and int(npc_id) in npcs:
                npc_nm, nz = npcs[int(npc_id)]
                zone_id = zone_id or nz
            zone_nm = zones.get(int(zone_id), "") if zone_id else ""
            if npc_nm and zone_nm:
                return f"Drop: {npc_nm} ({zone_nm})"
            if npc_nm:
                return f"Drop: {npc_nm}"
            if zone_nm:
                return f"Drop: {zone_nm}"
        if isinstance(src.get("crafted"), dict):
            return "Crafted"
        if isinstance(src.get("quest"), dict):
            q = src["quest"]
            return f"Quest: {q.get('name')}" if q.get("name") else "Quest"
        if isinstance(src.get("soldBy"), dict):
            s = src["soldBy"]
            nm = s.get("npcName") or (npcs.get(int(s["npcId"]), ("", None))[0] if s.get("npcId") else "")
            return f"Vendor: {nm}" if nm else "Vendor"
        if isinstance(src.get("trainer"), dict):
            return "Trainer"
        if isinstance(src.get("rep"), dict):
            return "Reputation"
    return ""


def map_preset_to_wcl_specs(rel_path: str) -> tuple[list[str], str]:
    """Map ui/specs/<class>/<spec>/gear_sets/... path to (wcl_specs, tier)."""
    norm = rel_path.replace("\\", "/").lower()
    parts = norm.split("/")
    try:
        idx = parts.index("specs")
        cls_dir = parts[idx + 1]
        spec_dir = parts[idx + 2]
    except (ValueError, IndexError):
        return [], "bis"
    fname = Path(norm).name
    stem = re.sub(r"\.gear\.(json|siml)$", "", fname)
    subpath = "/".join(parts[idx + 3 :])
    tier = "prebis" if any(m in stem or m in subpath for m in PREBIS_MARKERS) else "bis"

    if cls_dir == "druid":
        if spec_dir == "balance":
            return ["Druid-Balance"], tier
        if spec_dir == "feralbear":
            return ["Druid-Guardian"], tier
        if spec_dir == "feralcat":
            return ["Druid-Feral"], tier
    elif cls_dir == "hunter" and spec_dir == "dps":
        return ["Hunter-BeastMastery", "Hunter-Marksmanship", "Hunter-Survival"], tier
    elif cls_dir == "mage" and spec_dir == "dps":
        if "fire" in stem:
            return ["Mage-Fire"], tier
        if "frost" in stem:
            return ["Mage-Frost"], tier
        if "arcane" in stem:
            return ["Mage-Arcane"], tier
        return ["Mage-Arcane", "Mage-Fire", "Mage-Frost"], tier
    elif cls_dir == "paladin":
        if spec_dir == "holy":
            return ["Paladin-Holy"], tier
        if spec_dir == "protection":
            return ["Paladin-Protection"], tier
        if spec_dir == "retribution":
            return ["Paladin-Retribution"], tier
    elif cls_dir == "priest":
        if spec_dir == "dps":
            return ["Priest-Shadow"], tier
        if spec_dir == "healer":
            return ["Priest-Holy", "Priest-Discipline"], tier
    elif cls_dir == "rogue" and spec_dir == "dps":
        if "hemo" in subpath or "backstab" in subpath:
            return ["Rogue-Subtlety"], tier
        if "muti" in subpath:
            return ["Rogue-Assassination"], tier
        if "sinister" in subpath:
            return ["Rogue-Combat"], tier
        return ["Rogue-Subtlety"], tier
    elif cls_dir == "shaman":
        if spec_dir == "elemental":
            return ["Shaman-Elemental"], tier
        if spec_dir == "enhancement":
            return ["Shaman-Enhancement"], tier
        if spec_dir in ("restoration", "healer"):
            return ["Shaman-Restoration"], tier
    elif cls_dir == "warlock" and spec_dir == "dps":
        if "aff" in stem:
            return ["Warlock-Affliction"], tier
        if "demo" in stem:
            return ["Warlock-Demonology"], tier
        if "destro" in stem:
            return ["Warlock-Destruction"], tier
        return ["Warlock-Affliction", "Warlock-Demonology", "Warlock-Destruction"], tier
    elif cls_dir == "warrior":
        if spec_dir == "protection":
            return ["Warrior-Protection"], tier
        if spec_dir == "dps":
            if "arms" in stem:
                return ["Warrior-Arms"], tier
            if "fury" in stem:
                return ["Warrior-Fury"], tier
            return ["Warrior-Fury"], tier
    return [], tier


def _build_lookups(
    db: dict[str, Any],
    leftover_db: dict[str, Any] | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[str, list[dict[str, Any]]], dict[int, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
    items_by_id: dict[int, dict[str, Any]] = {}
    items_by_slug: dict[str, list[dict[str, Any]]] = {}

    def _index_item(it: dict[str, Any]) -> None:
        iid = it.get("id")
        nm = it.get("name") or ""
        if not iid or not nm:
            return
        iid_int = int(iid)
        if iid_int not in items_by_id:
            items_by_id[iid_int] = it
        sl = siml_slug(nm)
        ilvl = _extract_ilvl(it)
        items_by_slug.setdefault(sl, []).append(it)
        if ilvl:
            items_by_slug.setdefault(f"{sl}_ilvl{ilvl}", []).append(it)
        items_by_slug.setdefault(f"{sl}_{iid_int}", []).append(it)

    for it in db.get("items") or []:
        _index_item(it)
    if leftover_db:
        for it in leftover_db.get("items") or []:
            _index_item(it)

    ench_by_id: dict[int, list[dict[str, Any]]] = {}
    ench_by_slug: dict[str, list[dict[str, Any]]] = {}
    for e in db.get("enchants") or []:
        eid = e.get("effectId")
        nm = e.get("name") or ""
        if not eid or not nm:
            continue
        eid_int = int(eid)
        ench_by_id.setdefault(eid_int, []).append(e)
        for variant in (nm, re.sub(r"^Enchant\s+", "", nm, flags=re.I)):
            sl = siml_slug(variant)
            ench_by_slug.setdefault(sl, []).append(e)
            ench_by_slug.setdefault(f"{sl}_{eid_int}", []).append(e)
    return items_by_id, items_by_slug, ench_by_id, ench_by_slug


def _pick_best_item(cands: list[dict[str, Any]]) -> dict[str, Any]:
    return sorted(cands, key=lambda x: (-_extract_ilvl(x), -int(x.get("phase") or 0), int(x.get("id") or 0)))[0]


def _resolve_siml_item(
    tok: str,
    items_by_slug: dict[str, list[dict[str, Any]]],
    items_by_id: dict[int, dict[str, Any]] | None = None,
    siml_item_names: dict[str, int] | None = None,
) -> dict[str, Any] | None:
    if siml_item_names and items_by_id and tok in siml_item_names:
        it = items_by_id.get(int(siml_item_names[tok]))
        if it is not None:
            return it
    if tok in items_by_slug:
        return _pick_best_item(items_by_slug[tok])
    # Try stripping trailing _ilvlNN and picking closest/highest ilvl match
    m = ILVL_SUFFIX_RE.search(tok)
    if m:
        base = tok[: m.start()]
        target_ilvl = int(m.group(1))
        if base in items_by_slug:
            cands = items_by_slug[base]
            return sorted(cands, key=lambda x: (abs(_extract_ilvl(x) - target_ilvl), -_extract_ilvl(x), int(x.get("id") or 0)))[0]
    return None


def _resolve_siml_enchant(
    tok: str,
    ench_by_slug: dict[str, list[dict[str, Any]]],
    ench_by_id: dict[int, list[dict[str, Any]]] | None = None,
    siml_ench_names: dict[str, int] | None = None,
    wcl_slot: int | None = None,
) -> dict[str, Any] | None:
    if siml_ench_names and ench_by_id and tok in siml_ench_names:
        cands = ench_by_id.get(int(siml_ench_names[tok]))
        if cands:
            return _pick_enchant_for_slot(cands, wcl_slot) if wcl_slot is not None else cands[0]
    if tok in ench_by_slug:
        return ench_by_slug[tok][0]
    return None


def _pick_enchant_for_slot(cands: list[dict[str, Any]], wcl_slot: int) -> dict[str, Any]:
    """Prefer the enchant whose slot/extraTypes matches wcl_slot (handles shared effectIds)."""
    for e in cands:
        eslot = ITEM_TYPE_TO_WCL_SLOT.get(int(e.get("type") or 0))
        extra = {ITEM_TYPE_TO_WCL_SLOT[int(t)] for t in (e.get("extraTypes") or []) if int(t) in ITEM_TYPE_TO_WCL_SLOT}
        if eslot == wcl_slot or wcl_slot in extra:
            return e
    # Off-hand shields use type=13 (Weapon/Shield) in wowsims
    if wcl_slot == 16:
        for e in cands:
            if "shield" in (e.get("name") or "").lower():
                return e
    return cands[0]


def _parse_gear_json(
    path: Path,
    items_by_id: dict[int, dict[str, Any]],
    ench_by_id: dict[int, list[dict[str, Any]]],
) -> tuple[list[dict[str, Any]], list[str]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    out: list[dict[str, Any]] = []
    unresolved: list[str] = []
    arr = raw.get("items") or []
    for idx, entry in enumerate(arr):
        if not isinstance(entry, dict) or not entry.get("id"):
            continue
        wcl_slot = WOWSIMS_SLOT_TO_WCL_SLOT.get(idx)
        if wcl_slot is None:
            continue
        iid = int(entry["id"])
        it = items_by_id.get(iid)
        if not it:
            unresolved.append(f"id:{iid}")
            iname = f"Item #{iid}"
            ilvl = 0
        else:
            iname = str(it.get("name") or f"Item #{iid}")
            ilvl = _extract_ilvl(it)
        eid = int(entry["enchant"]) if entry.get("enchant") else None
        ename = ""
        if eid and eid in ench_by_id:
            en = _pick_enchant_for_slot(ench_by_id[eid], wcl_slot)
            ename = str(en.get("name") or "")
        out.append({
            "wcl_slot": wcl_slot,
            "slot_name": WCL_SLOT_NAMES.get(wcl_slot, f"Slot {wcl_slot}"),
            "item_id": iid,
            "item_name": iname,
            "ilvl": ilvl,
            "enchant_id": eid,
            "enchant_name": ename,
        })
    return out, unresolved


def _parse_gear_siml_lines(
    lines: list[str],
    items_by_slug: dict[str, list[dict[str, Any]]],
    ench_by_slug: dict[str, list[dict[str, Any]]],
    items_by_id: dict[int, dict[str, Any]] | None = None,
    ench_by_id: dict[int, list[dict[str, Any]]] | None = None,
    siml_item_names: dict[str, int] | None = None,
    siml_ench_names: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    out: list[dict[str, Any]] = []
    unresolved: list[str] = []
    seen_slots: set[int] = set()
    for raw_line in lines:
        line = raw_line.split("//", 1)[0].split("#", 1)[0].strip()
        if not line or line.startswith("siml "):
            continue
        parts = line.split(None, 1)
        if len(parts) < 2:
            continue
        slot_key, rest = parts[0].strip().lower(), parts[1].strip()
        wcl_slot = SIML_SLOT_TO_WCL_SLOT.get(slot_key)
        if wcl_slot is None or wcl_slot in seen_slots:
            continue
        item_part, ench_part = (rest.split("+", 1) + [None])[:2]
        item_tok = item_part.strip().split()[0]
        if item_tok in ("empty", "none", "-"):
            continue
        it = _resolve_siml_item(item_tok, items_by_slug, items_by_id, siml_item_names)
        if not it:
            unresolved.append(f"siml:{item_tok}")
            continue
        seen_slots.add(wcl_slot)
        eid = None
        ename = ""
        if ench_part and ench_part.strip():
            etok = ench_part.strip().split()[0]
            en = _resolve_siml_enchant(etok, ench_by_slug, ench_by_id, siml_ench_names, wcl_slot)
            if en:
                eid = int(en["effectId"])
                ename = str(en.get("name") or "")
        out.append({
            "wcl_slot": wcl_slot,
            "slot_name": WCL_SLOT_NAMES.get(wcl_slot, f"Slot {wcl_slot}"),
            "item_id": int(it["id"]),
            "item_name": str(it.get("name") or ""),
            "ilvl": _extract_ilvl(it),
            "enchant_id": eid,
            "enchant_name": ename,
        })
    return out, unresolved


def _parse_gear_siml(
    path: Path,
    items_by_slug: dict[str, list[dict[str, Any]]],
    ench_by_slug: dict[str, list[dict[str, Any]]],
    items_by_id: dict[int, dict[str, Any]] | None = None,
    ench_by_id: dict[int, list[dict[str, Any]]] | None = None,
    siml_item_names: dict[str, int] | None = None,
    siml_ench_names: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    return _parse_gear_siml_lines(
        path.read_text(encoding="utf-8").splitlines(),
        items_by_slug,
        ench_by_slug,
        items_by_id,
        ench_by_id,
        siml_item_names,
        siml_ench_names,
    )


def _parse_defaults_siml_gear(
    path: Path,
    items_by_slug: dict[str, list[dict[str, Any]]],
    ench_by_slug: dict[str, list[dict[str, Any]]],
    items_by_id: dict[int, dict[str, Any]] | None = None,
    ench_by_id: dict[int, list[dict[str, Any]]] | None = None,
    siml_item_names: dict[str, int] | None = None,
    siml_ench_names: dict[str, int] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract the top-level `gear:` block from a spec `defaults.siml` file."""
    gear_lines: list[str] = []
    in_gear = False
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.split("//", 1)[0].split("#", 1)[0].strip()
        if not in_gear:
            if stripped == "gear:":
                in_gear = True
            continue
        if not stripped:
            continue
        if not raw_line[:1].isspace():
            break
        gear_lines.append(raw_line)
    if not gear_lines:
        return [], []
    return _parse_gear_siml_lines(
        gear_lines,
        items_by_slug,
        ench_by_slug,
        items_by_id,
        ench_by_id,
        siml_item_names,
        siml_ench_names,
    )


def _git_info(wowsims_dir: Path) -> tuple[str, str]:
    commit = ""
    tag = ""
    if not (wowsims_dir / ".git").exists():
        return commit, tag
    try:
        commit = subprocess.check_output(
            ["git", "-c", f"safe.directory={wowsims_dir}", "-C", str(wowsims_dir), "rev-parse", "--short", "HEAD"],
            text=True, stderr=subprocess.DEVNULL, timeout=10,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        tag = subprocess.check_output(
            ["git", "-c", f"safe.directory={wowsims_dir}", "-C", str(wowsims_dir), "describe", "--tags", "--always"],
            text=True, stderr=subprocess.DEVNULL, timeout=10,
        ).strip()
    except (OSError, subprocess.SubprocessError):
        tag = commit
    return commit, tag or commit


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _write_if_changed(path: Path, content: str, dry_run: bool = False) -> bool:
    if path.is_file() and path.read_text(encoding="utf-8") == content:
        return False
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".part")
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(path)
    return True


def extract_wowsims(
    wowsims_dir: Path,
    ref_dir: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    db_path = wowsims_dir / "assets" / "database" / "db.json"
    if not db_path.is_file():
        raise FileNotFoundError(f"wowsims db.json not found at {db_path}")
    db = json.loads(db_path.read_text(encoding="utf-8"))
    leftover_path = wowsims_dir / "assets" / "database" / "leftover_db.json"
    leftover_db = json.loads(leftover_path.read_text(encoding="utf-8")) if leftover_path.is_file() else None

    zones = {int(z["id"]): str(z.get("name") or "") for z in (db.get("zones") or []) if z.get("id")}
    npcs = {
        int(n["id"]): (str(n.get("name") or ""), int(n["zoneId"]) if n.get("zoneId") else None)
        for n in (db.get("npcs") or [])
        if n.get("id")
    }
    items_by_id, items_by_slug, ench_by_id, ench_by_slug = _build_lookups(db, leftover_db)
    siml_names_path = wowsims_dir / "sim" / "siml" / "names.json"
    siml_names = json.loads(siml_names_path.read_text(encoding="utf-8")) if siml_names_path.is_file() else {}
    siml_item_names = {
        str(k): int(v) for k, v in (siml_names.get("items") or {}).items() if isinstance(v, int)
    }
    siml_ench_names = {
        str(k): int(v) for k, v in (siml_names.get("enchants") or {}).items() if isinstance(v, int)
    }

    # 1. Parse all ui/specs/**/*.gear.{json,siml} presets
    preset_paths = sorted(
        glob.glob(str(wowsims_dir / "ui" / "specs" / "**" / "*.gear.json"), recursive=True)
        + glob.glob(str(wowsims_dir / "ui" / "specs" / "**" / "*.gear.siml"), recursive=True)
    )
    presets_out: list[dict[str, Any]] = []
    preset_item_ids: set[int] = set()
    unresolved_all: list[str] = []

    for p_str in preset_paths:
        p = Path(p_str)
        rel = os.path.relpath(p, wowsims_dir).replace("\\", "/")
        wcl_specs, tier = map_preset_to_wcl_specs(rel)
        if not wcl_specs:
            continue
        if p.name.endswith(".gear.json"):
            slots, unres = _parse_gear_json(p, items_by_id, ench_by_id)
            preset_name = p.name[:-len(".gear.json")]
        else:
            slots, unres = _parse_gear_siml(
                p, items_by_slug, ench_by_slug, items_by_id, ench_by_id, siml_item_names, siml_ench_names
            )
            preset_name = p.name[:-len(".gear.siml")]
        for u in unres:
            unresolved_all.append(f"{rel}: {u}")
        for s in slots:
            preset_item_ids.add(int(s["item_id"]))
        for wspec in wcl_specs:
            presets_out.append({
                "wcl_spec": wspec,
                "preset_name": preset_name,
                "tier": tier,
                "source_file": rel,
                "slots": sorted(slots, key=lambda x: x["wcl_slot"]),
            })

    # 1b. Parse inline `gear:` Phase 1 BiS blocks from ui/specs/**/defaults.siml
    defaults_siml_paths = sorted(
        glob.glob(str(wowsims_dir / "ui" / "specs" / "**" / "defaults.siml"), recursive=True)
    )
    for p_str in defaults_siml_paths:
        p = Path(p_str)
        rel = os.path.relpath(p, wowsims_dir).replace("\\", "/")
        wcl_specs, _tier = map_preset_to_wcl_specs(rel)
        if not wcl_specs:
            continue
        slots, unres = _parse_defaults_siml_gear(
            p, items_by_slug, ench_by_slug, items_by_id, ench_by_id, siml_item_names, siml_ench_names
        )
        if not slots:
            continue
        for u in unres:
            unresolved_all.append(f"{rel}: {u}")
        for s in slots:
            preset_item_ids.add(int(s["item_id"]))
        for wspec in wcl_specs:
            presets_out.append({
                "wcl_spec": wspec,
                "preset_name": "p1_bis",
                "tier": "bis",
                "source_file": rel,
                "slots": sorted(slots, key=lambda x: x["wcl_slot"]),
            })
    presets_out.sort(key=lambda x: (x["wcl_spec"], x["tier"], x["preset_name"], x["source_file"]))

    # 2. Extract items (ilvl >= 45 OR quality >= 3 OR referenced in any preset)
    items_out: list[dict[str, Any]] = []
    seen_item_ids: set[int] = set()
    for it in (db.get("items") or []) + ((leftover_db.get("items") or []) if leftover_db else []):
        if not it.get("id") or not it.get("name"):
            continue
        iid = int(it["id"])
        if iid in seen_item_ids:
            continue
        ilvl = _extract_ilvl(it)
        qual = int(it.get("quality") or 0)
        if ilvl < 45 and qual < 3 and iid not in preset_item_ids:
            continue
        seen_item_ids.add(iid)
        wcl_slot = ITEM_TYPE_TO_WCL_SLOT.get(int(it.get("type") or 0))
        rec: dict[str, Any] = {
            "id": iid,
            "name": str(it["name"]),
            "slot": wcl_slot,
            "slot_name": WCL_SLOT_NAMES.get(wcl_slot, "") if wcl_slot is not None else "",
            "quality": qual,
            "ilvl": ilvl,
            "phase": int(it.get("phase") or 0),
            "source": _format_source(it.get("sources"), zones, npcs),
            "stats": _extract_item_stats(it),
        }
        if it.get("setName"):
            rec["set_name"] = str(it["setName"])
        raw_icon = str(it.get("icon") or "").strip().lower()
        if raw_icon and raw_icon != "temp.jpg":
            rec["icon"] = raw_icon if raw_icon.endswith(".jpg") else f"{raw_icon}.jpg"
        area_stats = _extract_item_area_stats(it)
        if area_stats:
            rec["area_stats"] = area_stats
        items_out.append(rec)
    items_out.sort(key=lambda x: x["id"])

    # 3. Extract enchants
    enchants_out: list[dict[str, Any]] = []
    for e in db.get("enchants") or []:
        if not e.get("effectId") or not e.get("name"):
            continue
        wcl_slot = ITEM_TYPE_TO_WCL_SLOT.get(int(e.get("type") or 0))
        extra_slots = sorted({
            ITEM_TYPE_TO_WCL_SLOT[int(t)]
            for t in (e.get("extraTypes") or [])
            if int(t) in ITEM_TYPE_TO_WCL_SLOT
        })
        enchants_out.append({
            "effect_id": int(e["effectId"]),
            "item_id": int(e["itemId"]) if e.get("itemId") else None,
            "spell_id": int(e["spellId"]) if e.get("spellId") else None,
            "name": str(e["name"]),
            "slot": wcl_slot,
            "slot_name": WCL_SLOT_NAMES.get(wcl_slot, "") if wcl_slot is not None else "",
            "extra_slots": extra_slots,
            "quality": int(e.get("quality") or 0),
            "phase": int(e.get("phase") or 0),
            "stats": _extract_stats_from_unit_stats(e.get("unitStats")) or _extract_stats_from_map(e.get("stats")),
            "source": _format_source(e.get("sources"), zones, npcs),
        })
    enchants_out.sort(key=lambda x: (x["effect_id"], x["name"]))

    # 4. Extract consumables
    consumables_out: list[dict[str, Any]] = []
    for c in db.get("consumables") or []:
        if not c.get("id") or not c.get("name"):
            continue
        ctype = c.get("type")
        cat = CONSUMABLE_TYPES.get(int(ctype), "other") if ctype is not None else "other"
        buff_id = None
        for eff in c.get("itemEffects") or []:
            if isinstance(eff, dict) and eff.get("buffId"):
                buff_id = int(eff["buffId"])
                break
        temp_ench_id = None
        te = c.get("temporaryEnchant")
        if isinstance(te, dict) and te.get("effectId"):
            temp_ench_id = int(te["effectId"])
        stats = _extract_stats_from_unit_stats(c.get("unitStats"))
        if not stats and isinstance(te, dict):
            stats = _extract_stats_from_unit_stats(te.get("unitStats"))
        c_rec: dict[str, Any] = {
            "item_id": int(c["id"]),
            "name": str(c["name"]),
            "category": cat,
            "lvl": int(c.get("lvl") or 0),
            "buff_id": buff_id,
            "temp_enchant_id": temp_ench_id,
            "potion_classes": sorted(int(x) for x in (c.get("potionClasses") or [])),
            "stats": stats,
            "group_key": str(c.get("groupKey") or ""),
            "group_name": str(c.get("groupName") or ""),
            "counts_with_elixirs": bool(c.get("countsWithElixirs")),
            "stacks_with_elixirs": bool(c.get("stacksWithElixirs")),
        }
        zone_stats = _extract_zone_stats(c.get("zoneStats"))
        if zone_stats:
            c_rec["zone_stats"] = zone_stats
        mob_type_stats = _extract_mob_type_stats(c.get("mobTypeStats"))
        if mob_type_stats:
            c_rec["mob_type_stats"] = mob_type_stats
        consumables_out.append(c_rec)
    consumables_out.sort(key=lambda x: x["item_id"])

    # 4b. Extract zones (with areaTypes) and encounters (boss stats, flags, healing models, adds)
    zones_out = _extract_zones(db)
    encounters_out = _extract_encounters(db, zones_out, npcs)

    # 4c. Extract buff and debuff stacking/exclusivity rules from Go/TS manifests (when present)
    buffs_out, debuffs_out = _extract_buffs_and_debuffs(wowsims_dir)

    # 5. Write deterministic JSON files under reference/wowsims/
    ws_dir = ref_dir / "wowsims"
    changed_files: list[str] = []
    data_changed = False
    outputs_to_write: list[tuple[str, Any]] = [
        ("items.json", items_out),
        ("enchants.json", enchants_out),
        ("consumables.json", consumables_out),
        ("presets.json", presets_out),
        ("zones.json", zones_out),
        ("encounters.json", encounters_out),
    ]
    if buffs_out is not None:
        outputs_to_write.append(("buffs.json", buffs_out))
    if debuffs_out is not None:
        outputs_to_write.append(("debuffs.json", debuffs_out))
    for fname, payload in outputs_to_write:
        fpath = ws_dir / fname
        if _write_if_changed(fpath, _canonical_json(payload), dry_run=dry_run):
            changed_files.append(str(fpath))
            data_changed = True

    # 6. Build reference/prebis/<Class>-<Spec>.json (respect hand-curated overrides)
    commit, tag = _git_info(wowsims_dir)
    by_spec: dict[str, list[dict[str, Any]]] = {}
    for pr in presets_out:
        by_spec.setdefault(pr["wcl_spec"], []).append(pr)

    prebis_dir = ref_dir / "prebis"
    prebis_written: list[str] = []
    skipped_curated: list[str] = []
    for wspec, plist in sorted(by_spec.items()):
        out_path = prebis_dir / f"{wspec}.json"
        if out_path.is_file():
            try:
                existing = json.loads(out_path.read_text(encoding="utf-8"))
                src = str(existing.get("source") or "")
                if not src.startswith("wowsims-forever"):
                    skipped_curated.append(wspec)
                    continue
            except (OSError, json.JSONDecodeError):
                pass
        slots_acc: dict[str, dict[str, Any]] = {}
        ilvl_samples_bis: list[int] = []
        ilvl_samples_pre: list[int] = []
        for pr in plist:
            tier = pr["tier"]
            for s in pr["slots"]:
                sk = str(s["wcl_slot"])
                bucket = slots_acc.setdefault(sk, {"bis": {}, "prebis": {}, "enchants": {}})
                iid = int(s["item_id"])
                ilvl = int(s["ilvl"] or 0)
                bucket[tier].setdefault(iid, {"id": iid, "name": s["item_name"], "ilvl": ilvl})
                if ilvl > 0:
                    (ilvl_samples_bis if tier == "bis" else ilvl_samples_pre).append(ilvl)
                if s.get("enchant_id"):
                    eid = int(s["enchant_id"])
                    bucket["enchants"].setdefault(eid, {"effect_id": eid, "name": s["enchant_name"]})
        slots_clean: dict[str, Any] = {}
        for sk in sorted(slots_acc, key=lambda x: int(x)):
            b = slots_acc[sk]
            entry: dict[str, Any] = {
                "bis": sorted(b["bis"].values(), key=lambda x: (-x["ilvl"], x["id"])),
                "prebis": sorted(b["prebis"].values(), key=lambda x: (-x["ilvl"], x["id"])),
            }
            if b["enchants"]:
                entry["enchants"] = sorted(b["enchants"].values(), key=lambda x: x["effect_id"])
            slots_clean[sk] = entry
        ilvls = ilvl_samples_bis or ilvl_samples_pre
        med_ilvl = round(statistics.median(ilvls)) if ilvls else None
        spec_payload = {
            "spec": wspec,
            "source": f"wowsims-forever ({tag})" if tag else "wowsims-forever",
            "median_ilvl": med_ilvl,
            "slots": slots_clean,
        }
        if _write_if_changed(out_path, _canonical_json(spec_payload), dry_run=dry_run):
            changed_files.append(str(out_path))
            data_changed = True
        prebis_written.append(wspec)

    # Write meta.json ONLY when data changed or meta.json doesn't exist yet (no noisy commit ticks)
    meta_path = ws_dir / "meta.json"
    counts_dict: dict[str, int] = {
        "items": len(items_out),
        "enchants": len(enchants_out),
        "consumables": len(consumables_out),
        "presets": len(presets_out),
        "wcl_specs": len(by_spec),
        "zones": len(zones_out),
        "encounters": len(encounters_out),
    }
    if buffs_out is not None:
        counts_dict["buffs"] = len(buffs_out["entries"])
    if debuffs_out is not None:
        counts_dict["debuffs"] = len(debuffs_out["entries"])
    meta_payload = {
        "schema_version": 1,
        "wowsims_commit": commit,
        "wowsims_tag": tag,
        "counts": counts_dict,
        "unresolved_count": len(unresolved_all),
        "unresolved_sample": unresolved_all[:10],
    }
    if data_changed or not meta_path.is_file():
        if _write_if_changed(meta_path, _canonical_json(meta_payload), dry_run=dry_run):
            changed_files.append(str(meta_path))

    return {
        "changed": data_changed or bool(changed_files),
        "changed_files": changed_files,
        "meta": meta_payload,
        "prebis_specs": prebis_written,
        "skipped_curated": skipped_curated,
        "unresolved": unresolved_all,
    }


def _git_commit_and_push(repo_root: Path, tag_label: str) -> None:
    def _git(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-c", f"safe.directory={repo_root}", "-C", str(repo_root), *args],
            capture_output=True, text=True, timeout=60,
        )

    _git("add", "reference/wowsims", "reference/prebis")
    diff = _git("diff", "--cached", "--quiet")
    if diff.returncode == 0:
        return  # nothing staged
    msg = f"Update WoW: Forever reference data from wowsims ({tag_label or 'sync'})"
    c = _git("commit", "-m", msg)
    if c.returncode != 0:
        raise RuntimeError(f"git commit failed: {c.stderr.strip()}")
    p = _git("push", "origin", "main")
    if p.returncode != 0:
        raise RuntimeError(f"git push failed: {p.stderr.strip()}")


def main(argv: list[str] | None = None) -> int:
    default_ws = os.environ.get("WOWSIMS_REPO_DIR", "/opt/data/repos/wowsims-forever")
    ap = argparse.ArgumentParser(description="Import static WoW: Forever reference data from wowsims/forever")
    ap.add_argument("--wowsims-dir", type=Path, default=Path(default_ws), help="Path to wowsims-forever checkout")
    ap.add_argument("--ref-dir", type=Path, default=REPO_ROOT / "reference", help="Target reference/ directory")
    ap.add_argument("--rebuild-db", action="store_true", help="Rebuild data/raids.sqlite if reference data changed or DB missing")
    ap.add_argument("--git-push", action="store_true", help="Commit & push reference/wowsims and reference/prebis when changed")
    ap.add_argument("--dry-run", action="store_true", help="Compute stats without writing files")
    args = ap.parse_args(argv)

    res = extract_wowsims(args.wowsims_dir, args.ref_dir, dry_run=args.dry_run)
    meta = res["meta"]
    if args.rebuild_db and not args.dry_run:
        db_file = REPO_ROOT / "data" / "raids.sqlite"
        if res["changed"] or not db_file.is_file():
            import raid_db  # noqa: E402
            raid_db.build_db(ref_dir=str(args.ref_dir), db_path=str(db_file))
    if args.git_push and res["changed"] and not args.dry_run:
        _git_commit_and_push(REPO_ROOT, meta.get("wowsims_tag") or meta.get("wowsims_commit") or "sync")

    print(json.dumps({
        "changed": res["changed"],
        "changed_files_count": len(res["changed_files"]),
        "wowsims_tag": meta["wowsims_tag"],
        "wowsims_commit": meta["wowsims_commit"],
        "counts": meta["counts"],
        "unresolved_count": meta["unresolved_count"],
        "unresolved_sample": meta["unresolved_sample"],
        "skipped_curated": res["skipped_curated"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
