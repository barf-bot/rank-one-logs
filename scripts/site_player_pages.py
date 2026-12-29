"""Phase 2: Clickable Guild Roster & Player Career Pages (pure stdlib).

Renders:
  - players/index.html (filterable, sortable Guild Roster directory)
  - players/<slug>.html (per-player career page: KPIs, boss progression,
    readiness/enchants/consumes history, deaths & avoidable damage, linked audits)
"""
from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

import build_site as bs


def _loads(raw: str | None, default: Any) -> Any:
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def _player_parse_badge(
    rank_pct: int | None,
    bracket_pct: int | None,
    bench_pct: float | None,
) -> tuple[str, float]:
    if rank_pct is not None:
        rp = int(rank_pct)
        txt = f"{rp} ({bracket_pct})" if bracket_pct is not None else str(rp)
        return f'<span class="parse-val {bs.wcl_parse_class(rp)}">{bs.esc(txt)}</span>', float(rp)
    if bench_pct is not None:
        bp = round(float(bench_pct))
        return f'<span class="parse-val {bs.wcl_parse_class(bp)}">{bp}% T50</span>', float(bp)
    return '<span class="muted">-</span>', -1.0


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return bool(
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
        ).fetchone()
    )


def _load_roster_links(
    conn: sqlite3.Connection,
) -> tuple[dict[str, str], dict[str, list[str]], dict[str, sqlite3.Row]]:
    """Return (char->main, main->[alts], main->member_row) if roster tables exist."""
    char_to_main: dict[str, str] = {}
    main_to_alts: dict[str, list[str]] = {}
    members: dict[str, sqlite3.Row] = {}
    if _has_table(conn, "roster_aliases"):
        for r in conn.execute(
            "SELECT character_name, main_name, is_main FROM roster_aliases ORDER BY is_main DESC, character_name ASC"
        ).fetchall():
            cn, mn = str(r["character_name"]), str(r["main_name"])
            char_to_main[cn] = mn
            if not r["is_main"] and cn.lower() != mn.lower():
                main_to_alts.setdefault(mn, []).append(cn)
    if _has_table(conn, "roster_members"):
        for r in conn.execute("SELECT * FROM roster_members").fetchall():
            members[str(r["main_name"])] = r
    return char_to_main, main_to_alts, members


def _avg(vals: list[float]) -> float | None:
    return (sum(vals) / len(vals)) if vals else None


ELIX_TARGET_PCT = 80.0
ELIX_BAD_PCT = 50.0
FOOD_TARGET_PCT = 75.0
FOOD_BAD_PCT = 50.0
OIL_TARGET_PCT = 70.0
OIL_BAD_PCT = 30.0
COMBAT_RATE_TARGET_PCT = 70.0
COMBAT_RATE_BAD_PCT = 40.0

_COMBAT_POT_KEYS = frozenset({"dps_potion", "mana_potion", "rune", "explosive", "slaying_potion"})
_SURVIVAL_CONSUME_KEYS = frozenset({"healthstone", "healing_potion", "protection_potion"})


def _parse_combat_consume_cats(raw: str | None) -> tuple[bool, bool]:
    """Return (has_combat_pot, has_survival) from player_readiness.combat_consumes."""
    has_pot = False
    has_surv = False
    for part in str(raw or "").split(","):
        p = part.strip()
        if not p:
            continue
        key = p.split(" x", 1)[0].strip().lower()
        if key in _COMBAT_POT_KEYS:
            has_pot = True
        elif key in _SURVIVAL_CONSUME_KEYS:
            has_surv = True
    return has_pot, has_surv


def _slot_thresholds(slot_key: str) -> tuple[float, float]:
    if slot_key in ("flask", "elixir_primary", "elixir_secondary", "elixir_crit"):
        return (ELIX_TARGET_PCT, ELIX_BAD_PCT)
    if slot_key == "food":
        return (FOOD_TARGET_PCT, FOOD_BAD_PCT)
    if slot_key == "weapon_imbue":
        return (OIL_TARGET_PCT, OIL_BAD_PCT)
    if slot_key in ("combat_potion", "survival"):
        return (COMBAT_RATE_TARGET_PCT, COMBAT_RATE_BAD_PCT)
    return (70.0, 50.0)


_RATING_DIVISORS: dict[str, tuple[float, str]] = {
    "crit": (14.0, "% Crit"),
    "hit": (10.0, "% Hit"),
    "haste": (10.0, "% Haste"),
    "exp": (10.0, "% Exp"),
    "dodge": (12.0, "% Dodge"),
    "parry": (15.0, "% Parry"),
    "block": (5.0, "% Block"),
}

_FLAT_STAT_LABELS: dict[str, str] = {
    "sp": "SP",
    "heal": "Heal",
    "int": "Int",
    "spi": "Spi",
    "sta": "Sta",
    "str": "Str",
    "agi": "Agi",
    "ap": "AP",
    "rap": "RAP",
    "fap": "FAP",
    "mp5": "MP5",
    "def": "Def",
    "bv": "Block Val",
    "armor": "Armor",
    "arp": "ArP",
    "spell_pen": "Spell Pen",
    "phys_dmg": "Wep Dmg",
    "fire_sp": "Fire SP",
    "frost_sp": "Frost SP",
    "arc_sp": "Arc SP",
    "shad_sp": "Shadow SP",
    "nat_sp": "Nature SP",
    "holy_sp": "Holy SP",
}

_NON_REAL_STAT_KEYS = {"armor", "arc_res", "fire_res", "frost_res", "nat_res", "shad_res"}

_PSEUDO_STAT_KEYS = frozenset({
    "dodge_pct", "parry_pct", "block_pct",
    "melee_hit_pct", "spell_hit_pct", "ranged_hit_pct",
    "melee_crit_pct", "spell_crit_pct", "ranged_crit_pct",
    "melee_haste_pct", "ranged_haste_pct", "spell_haste_pct",
    "exp_pct", "feral_skill",
})


def _normalize_pseudo_stats(
    raw: dict[str, float],
    subrole: str,
) -> dict[str, float]:
    """Fold role-applicable WoWSims pseudoStats into standard rating equivalents."""
    if not raw or not any(k in _PSEUDO_STAT_KEYS for k in raw):
        return raw
    out = {k: v for k, v in raw.items() if k not in _PSEUDO_STAT_KEYS}

    def _add(key: str, pts: float) -> None:
        if abs(pts) > 1e-6:
            out[key] = out.get(key, 0.0) + pts

    if subrole in ("caster_dps", "healer"):
        _add("crit", float(raw.get("spell_crit_pct") or 0.0) * 14.0)
        _add("hit", float(raw.get("spell_hit_pct") or 0.0) * 10.0)
        _add("haste", float(raw.get("spell_haste_pct") or 0.0) * 10.0)
    elif subrole == "ranged_physical":
        _add("crit", float(raw.get("ranged_crit_pct") or 0.0) * 14.0)
        _add("hit", float(raw.get("ranged_hit_pct") or 0.0) * 10.0)
        _add("haste", float(raw.get("ranged_haste_pct") or 0.0) * 10.0)
    else:  # melee_dps / tank
        _add("crit", float(raw.get("melee_crit_pct") or 0.0) * 14.0)
        _add("hit", float(raw.get("melee_hit_pct") or 0.0) * 10.0)
        _add("haste", float(raw.get("melee_haste_pct") or 0.0) * 10.0)
        _add("exp", float(raw.get("exp_pct") or 0.0) * 10.0)
        _add("dodge", float(raw.get("dodge_pct") or 0.0) * 12.0)
        _add("parry", float(raw.get("parry_pct") or 0.0) * 15.0)
        _add("block", float(raw.get("block_pct") or 0.0) * 5.0)
    return out

_FALLBACK_ROLE_WEIGHTS: dict[str, dict[str, float]] = {
    "caster_dps": {
        "sp": 1.0, "fire_sp": 0.9, "frost_sp": 0.9, "arc_sp": 0.9, "shad_sp": 0.9, "nat_sp": 0.9,
        "haste": 1.0, "hit": 0.9, "crit": 0.75, "int": 0.3, "mp5": 0.25, "spi": 0.1, "spell_pen": 0.2,
    },
    "melee_dps": {
        "phys_dmg": 2.0, "hit": 1.1, "exp": 1.0, "crit": 0.9, "haste": 0.85,
        "str": 0.9, "agi": 0.85, "ap": 0.45, "fap": 0.45, "arp": 0.35, "sp": 0.25, "holy_sp": 0.2, "int": 0.15,
    },
    "ranged_physical": {
        "hit": 1.1, "agi": 1.0, "crit": 0.85, "haste": 0.8, "rap": 0.45, "ap": 0.45,
        "arp": 0.35, "int": 0.3, "mp5": 0.2, "str": 0.05,
    },
    "tank": {
        "sta": 1.2, "def": 1.1, "dodge": 0.9, "parry": 0.85, "block": 0.6, "bv": 0.5,
        "armor": 0.08, "str": 0.5, "agi": 0.6, "hit": 0.7, "exp": 0.75, "sp": 0.35,
    },
    "healer": {
        "heal": 1.0, "mp5": 1.8, "int": 0.65, "spi": 0.5, "crit": 0.55, "haste": 0.7,
    },
}


def _has_real_stats(stats: dict[str, float]) -> bool:
    return any(k not in _NON_REAL_STAT_KEYS and abs(float(v)) > 1e-6 for k, v in stats.items())


def _filter_role_stats(
    stats: dict[str, float],
    subrole: str,
    spec: str,
) -> dict[str, float]:
    out: dict[str, float] = {}
    if subrole == "tank":
        arm = float(stats.get("armor") or 0.0) + float(stats.get("bonus_armor") or 0.0)
        if abs(arm) > 1e-6:
            out["armor"] = arm
        allowed = {"sta", "def", "dodge", "parry", "block", "bv", "str", "agi", "hit", "exp"}
        if spec == "Paladin-Protection":
            allowed.add("sp")
    elif subrole == "caster_dps":
        allowed = {"sp", "fire_sp", "frost_sp", "arc_sp", "shad_sp", "nat_sp", "crit", "hit", "haste", "int", "mp5", "spi", "spell_pen"}
    elif subrole == "ranged_physical":
        allowed = {"agi", "rap", "ap", "crit", "hit", "haste", "int", "mp5", "arp"}
        if abs(float(stats.get("rap") or 0.0)) > 1e-6:
            allowed.discard("ap")
    elif subrole == "healer":
        allowed = {"heal", "mp5", "int", "spi", "crit", "haste", "sp"}
        if abs(float(stats.get("heal") or 0.0)) > 1e-6:
            allowed.discard("sp")
    else:  # melee_dps
        allowed = {"str", "agi", "ap", "fap", "crit", "hit", "haste", "exp", "arp", "phys_dmg"}
        if spec in ("Paladin-Retribution", "Shaman-Enhancement"):
            allowed.update({"sp", "int"})
            if spec == "Paladin-Retribution":
                allowed.add("holy_sp")
    for k in allowed:
        val = float(stats.get(k) or 0.0)
        if abs(val) > 1e-6:
            out[k] = val
    return out


def _fmt_stat_val(stat_key: str, val: float) -> str:
    sign = "+" if val > 0 else "-"
    av = abs(val)
    if stat_key in _RATING_DIVISORS:
        div, suffix = _RATING_DIVISORS[stat_key]
        pct = av / div
        num_s = f"{pct:.0f}" if abs(pct - round(pct)) < 0.05 else f"{pct:.1f}"
        return f"{sign}{num_s}{suffix}"
    lbl = _FLAT_STAT_LABELS.get(stat_key, stat_key.upper())
    num_s = f"{av:.0f}" if abs(av - round(av)) < 0.05 else f"{av:.1f}"
    return f"{sign}{num_s} {lbl}"


_ZONE_SHORT_MAP: tuple[tuple[str, str], ...] = (
    ("(Hyjal Summit)", "(Hyjal)"),
    ("(The Barrow Deeps)", "(Barrow Deeps)"),
    ("(Onyxia's Lair)", "(Onyxia)"),
    ("(Molten Core)", "(MC)"),
    ("(Blackwing Lair)", "(BWL)"),
    ("(Temple of Ahn'Qiraj)", "(AQ40)"),
    ("(Ruins of Ahn'Qiraj)", "(AQ20)"),
    ("(Zul'Gurub)", "(ZG)"),
)

_STD_ENCHANT_SLOTS = {"Back", "Chest", "Wrist", "Hands", "Feet", "Main Hand"}
_ARMORY_LEFT_SLOTS: tuple[str, ...] = ("Head", "Neck", "Shoulder", "Back", "Chest", "Wrist")
_ARMORY_RIGHT_ARMOR_SLOTS: tuple[str, ...] = ("Hands", "Waist", "Legs", "Feet")
_ARMORY_RIGHT_JEWELRY_SLOTS: tuple[str, ...] = ("Finger 1", "Finger 2", "Trinket 1", "Trinket 2")
_ARMORY_WEAPON_SLOTS: tuple[str, ...] = ("Main Hand", "Off Hand", "Ranged")
_ELIX_SLOTS: tuple[str, ...] = ("flask", "elixir_primary", "elixir_secondary", "elixir_crit")


def _parse_slot_uptimes(row: sqlite3.Row | None) -> dict[str, float]:
    """Parse per-slot consumable uptime JSON from a player_readiness row."""
    if row is None or "slot_uptimes_json" not in row.keys():
        return {}
    raw = row["slot_uptimes_json"]
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return {str(k): float(v) for k, v in data.items() if v is not None}
    except (ValueError, TypeError):
        pass
    return {}


def _short_enchant_name(name: str) -> str:
    s = (name or "").strip()
    if not s:
        return ""
    s = re.sub(r"^Enchant\s+(?:2H\s+)?[A-Za-z]+\s*-\s*", "", s)
    return s.strip() or (name or "").strip()


def _short_drop_source(src: str) -> str:
    s = (src or "").strip()
    while s.startswith("Drop: Drop: "):
        s = s[6:].strip()
    for long_z, short_z in _ZONE_SHORT_MAP:
        if long_z in s:
            s = s.replace(long_z, short_z)
    return s


def _dedupe_role_gain_chips(
    role_gain_lbl: str,
    chips: list[tuple[str, str, float]],
) -> list[tuple[str, str, float]]:
    """Drop stat chips redundant with the promoted role-gain pill."""
    if not role_gain_lbl:
        return list(chips)
    norm_lbl = re.sub(r"\s+", " ", role_gain_lbl.strip()).lower()
    ilvl_m = re.match(r"^\+(\d+)\s+ilvl$", norm_lbl)
    alt_ilvl = f"ilvl +{ilvl_m.group(1)}" if ilvl_m else ""
    out: list[tuple[str, str, float]] = []
    for clbl, ccls, cimp in chips:
        nc = re.sub(r"\s+", " ", clbl.strip()).lower()
        if nc == norm_lbl or (alt_ilvl and nc == alt_ilvl):
            continue
        out.append((clbl, ccls, cimp))
    return out


def _analyze_gear_upgrades_detailed(
    conn: sqlite3.Connection,
    diff_rows: list[sqlite3.Row],
    primary_role: str,
    p_sub: str,
    p_spec: str,
) -> tuple[list[dict[str, Any]], set[str], dict[str, dict[str, Any]]]:
    """Return (ranked actionable upgrades, Pre-BiS sidegrade slot names, sidegrade stat-delta map)."""
    if not diff_rows:
        return [], set(), {}
    candidates = [
        d for d in diff_rows
        if d["target_item_id"] is not None and d["status"] in ("Upgrade Available", "Pre-BiS")
    ]
    if not candidates:
        return [], set(), {}

    item_ids: set[int] = set()
    for d in candidates:
        if d["equipped_item_id"]:
            item_ids.add(int(d["equipped_item_id"]))
        if d["target_item_id"]:
            item_ids.add(int(d["target_item_id"]))

    stats_by_id: dict[int, dict[str, float]] = {}
    quality_by_id: dict[int, int] = {}
    if item_ids and _has_table(conn, "sim_items"):
        ph = ",".join("?" for _ in item_ids)
        for r in conn.execute(
            f"SELECT item_id, stats_json, quality FROM sim_items WHERE item_id IN ({ph})",
            list(item_ids),
        ).fetchall():
            iid_int = int(r["item_id"])
            if r["quality"] is not None:
                quality_by_id[iid_int] = int(r["quality"])
            raw = _loads(r["stats_json"], {})
            if isinstance(raw, dict):
                stats_by_id[iid_int] = {
                    str(k): float(v) for k, v in raw.items() if isinstance(v, (int, float))
                }

    sw_dps: dict[str, float] = {}
    sw_pct: dict[str, float] = {}
    if primary_role == "dps" and p_spec and _has_table(conn, "sim_stat_weights"):
        for r in conn.execute(
            "SELECT stat_key, dps_per_pt, pct_dps_per_pt FROM sim_stat_weights WHERE wcl_spec = ?",
            (p_spec,),
        ).fetchall():
            sw_dps[str(r["stat_key"])] = float(r["dps_per_pt"] or 0.0)
            sw_pct[str(r["stat_key"])] = float(r["pct_dps_per_pt"] or 0.0)

    player_name_row = str(diff_rows[0]["player_name"] or "") if diff_rows else ""
    sim_by_slot: dict[tuple[str, int], dict[str, Any]] = {}
    if primary_role == "dps" and p_spec and player_name_row and _has_table(conn, "player_gear_sim"):
        for r in conn.execute(
            """SELECT slot, equipped_item_id, target_item_id, base_dps, cand_dps,
                      delta_dps, delta_pct, iterations, wowsims_version, clears_offhand
               FROM player_gear_sim
               WHERE player_name = ? AND spec = ?""",
            (player_name_row, p_spec),
        ).fetchall():
            sim_by_slot[(str(r["slot"] or ""), int(r["target_item_id"] or 0))] = dict(r)

    has_cal_weights = bool(sw_dps)
    role_key = p_sub if p_sub in _FALLBACK_ROLE_WEIGHTS else (
        "tank" if primary_role == "tank" else ("healer" if primary_role == "healer" else "melee_dps")
    )
    ep_weights = sw_dps if has_cal_weights else _FALLBACK_ROLE_WEIGHTS[role_key]

    results: list[dict[str, Any]] = []
    sidegrade_slots: set[str] = set()
    sidegrade_info: dict[str, dict[str, Any]] = {}
    for d in candidates:
        slot = str(d["slot"] or "")
        eq_id = int(d["equipped_item_id"] or 0)
        tgt_id = int(d["target_item_id"] or 0)
        eq_ilvl = int(d["equipped_ilvl"] or 0)
        tgt_ilvl = int(d["target_ilvl"] or 0)
        ilvl_delta = tgt_ilvl - eq_ilvl
        tgt_name = str(d["target_item_name"] or "")
        tgt_source = str(d["target_source"] or "")
        tier = "BiS" if (d["bis_item_id"] and tgt_id == int(d["bis_item_id"])) else "Pre-BiS"

        eq_raw = _normalize_pseudo_stats(stats_by_id.get(eq_id, {}), role_key)
        tgt_raw = _normalize_pseudo_stats(stats_by_id.get(tgt_id, {}), role_key)
        eq_real = _has_real_stats(eq_raw)
        tgt_real = _has_real_stats(tgt_raw)

        is_phys_weapon = (
            (p_sub in ("melee_dps", "ranged_physical") and slot in ("Main Hand", "Off Hand"))
            or (p_sub == "ranged_physical" and slot == "Ranged")
        )

        # Avoid double-counting ap+rap when scoring ranged physical
        def _score_vec(vec: dict[str, float], weights: dict[str, float]) -> float:
            total = 0.0
            for k, v in vec.items():
                if k == "ap" and p_sub == "ranged_physical" and abs(vec.get("rap", 0.0)) > 1e-6:
                    continue
                total += float(v) * float(weights.get(k, 0.0))
            return total

        chips: list[tuple[str, str, float]] = []  # (label, cls, impact)
        all_delta_title: list[str] = []
        dps_pct: float | None = None
        dps_source = ""
        sim_note = ""
        ep_delta = 0.0
        sort_tier = 0
        sort_score = 0.0

        sim_row = sim_by_slot.get((slot, tgt_id)) if primary_role == "dps" else None
        if (
            sim_row is not None
            and sim_row.get("equipped_item_id") is not None
            and int(sim_row["equipped_item_id"]) != eq_id
        ):
            sim_row = None

        if sim_row is not None:
            sim_base = float(sim_row.get("base_dps") or 0.0)
            sim_cand = float(sim_row.get("cand_dps") or 0.0)
            sim_ddps = float(sim_row.get("delta_dps") or 0.0)
            sim_dpct = float(sim_row.get("delta_pct") or 0.0)
            sim_iters = int(sim_row.get("iterations") or 0)
            sim_ver = str(sim_row.get("wowsims_version") or "")
            sim_clears_oh = bool(sim_row.get("clears_offhand"))
            ver_s = f" {sim_ver}" if sim_ver else ""
            iter_s = f", {sim_iters} iters" if sim_iters else ""
            sim_note = (
                f"WoWSims Forever{ver_s} ({p_spec}{iter_s}): "
                f"{sim_base:.1f} → {sim_cand:.1f} DPS ({sim_ddps:+.1f} DPS, {sim_dpct:+.1f}%)"
            )
            if sim_clears_oh:
                sim_note += " · replaces 1H + Off Hand"

            # Gather stat-delta chips for display alongside the real simmed DPS gain
            stat_chips_sim: list[tuple[str, str, float]] = []
            stat_titles_sim: list[str] = []
            prefix_lbl_sim = ""
            if eq_real and tgt_real:
                eq_filt = _filter_role_stats(eq_raw, role_key, p_spec)
                tgt_filt = _filter_role_stats(tgt_raw, role_key, p_spec)
                keys = sorted(set(eq_filt.keys()) | set(tgt_filt.keys()))
                deltas = {k: tgt_filt.get(k, 0.0) - eq_filt.get(k, 0.0) for k in keys}
                deltas = {k: v for k, v in deltas.items() if abs(v) >= 0.5}
                ranked_d = sorted(
                    deltas.items(),
                    key=lambda kv: (-abs(kv[1]) * max(ep_weights.get(kv[0], 0.05), 0.05), -abs(kv[1])),
                )
                for k, dv in ranked_d:
                    txt = _fmt_stat_val(k, dv)
                    stat_titles_sim.append(txt)
                    stat_chips_sim.append(
                        (txt, "stat-pos" if dv > 0 else "stat-neg", abs(dv) * max(ep_weights.get(k, 0.05), 0.05))
                    )
            elif not eq_real and tgt_real:
                tgt_filt = _filter_role_stats(tgt_raw, role_key, p_spec)
                ranked_t = sorted(
                    tgt_filt.items(),
                    key=lambda kv: (-abs(kv[1]) * max(ep_weights.get(kv[0], 0.05), 0.05), -abs(kv[1])),
                )
                for k, tv in ranked_t:
                    txt = _fmt_stat_val(k, tv)
                    stat_titles_sim.append(f"Target {txt}")
                    stat_chips_sim.append((txt, "stat-meta", abs(tv)))
                if stat_chips_sim:
                    prefix_lbl_sim = "Target:"
            elif ilvl_delta > 0:
                stat_chips_sim.append((f"iLvl +{ilvl_delta}", "stat-meta", float(ilvl_delta)))
                stat_titles_sim.append(f"iLvl {eq_ilvl} → {tgt_ilvl} (+{ilvl_delta})")

            is_upg_avail = d["status"] == "Upgrade Available"
            if tier != "BiS" and sim_dpct < 0.05:
                if is_upg_avail:
                    sidegrade_slots.add(slot)
                    sg_chips: list[tuple[str, str, float]] = []
                    sim_chip_lbl = "~0% DPS" if abs(sim_dpct) < 0.05 else f"{sim_dpct:+.1f}% DPS"
                    sim_chip_cls = "stat-neg" if sim_dpct <= -0.1 else "stat-meta"
                    sg_chips.append((sim_chip_lbl, sim_chip_cls, 100.0))
                    if ilvl_delta != 0:
                        sg_sign = "+" if ilvl_delta > 0 else ""
                        sg_chips.append((f"{sg_sign}{ilvl_delta} iLvl", "stat-meta", 99.0))
                    sg_chips.extend(stat_chips_sim)
                    sg_title_parts = [sim_note] + stat_titles_sim
                    sidegrade_info[slot] = {
                        "chips": sg_chips[:5],
                        "ilvl_delta": ilvl_delta,
                        "title": " · ".join(sg_title_parts),
                    }
                continue

            dps_source = "wowsims"
            if sim_dpct >= 0.05:
                dps_pct = sim_dpct
                sort_tier = 3
                sort_score = sim_dpct
                chips = stat_chips_sim
            else:
                # BiS target whose solo 1-slot swap sims <= 0% (e.g., 2H->1H without OH or hit-cap shift)
                sort_tier = 1
                sort_score = float(ilvl_delta)
                solo_lbl = "~0% solo" if abs(sim_dpct) < 0.05 else f"{sim_dpct:+.1f}% solo"
                chips = [(solo_lbl, "stat-meta", 100.0)] + stat_chips_sim
            all_delta_title = [sim_note] + stat_titles_sim
            results.append({
                "slot": slot,
                "target_item_id": tgt_id,
                "target_quality": quality_by_id.get(tgt_id),
                "target_name": tgt_name,
                "target_ilvl": tgt_ilvl,
                "equipped_name": str(d["equipped_item_name"] or ""),
                "equipped_ilvl": eq_ilvl,
                "ilvl_delta": ilvl_delta,
                "tier": tier,
                "dps_pct": dps_pct,
                "dps_source": dps_source,
                "sim_note": sim_note,
                "role_gain_lbl": "",
                "chips": chips[:5],
                "prefix_lbl": prefix_lbl_sim,
                "title": " · ".join(all_delta_title),
                "source": tgt_source,
                "short_source": _short_drop_source(tgt_source),
                "sort_key": (sort_tier, sort_score, ilvl_delta, -int(d["wcl_slot"] or 99)),
            })
            continue

        if eq_real and tgt_real:
            eq_filt = _filter_role_stats(eq_raw, role_key, p_spec)
            tgt_filt = _filter_role_stats(tgt_raw, role_key, p_spec)
            keys = sorted(set(eq_filt.keys()) | set(tgt_filt.keys()))
            deltas = {k: tgt_filt.get(k, 0.0) - eq_filt.get(k, 0.0) for k in keys}
            # Remove near-zero noise
            deltas = {k: v for k, v in deltas.items() if abs(v) >= 0.5}
            ep_delta = _score_vec(tgt_raw, ep_weights) - _score_vec(eq_raw, ep_weights)
            is_upg_avail = d["status"] == "Upgrade Available"
            is_trinket = slot in ("Trinket 1", "Trinket 2")
            # Treat Pre-BiS-only comparisons with non-positive stat weight delta as sidegrades
            # (except higher-iLvl trinkets, whose main value often lives in an on-use/proc effect)
            if tier != "BiS" and ep_delta <= 0 and not (is_trinket and is_upg_avail and ilvl_delta > 0):
                if is_upg_avail:
                    sidegrade_slots.add(slot)
                    sg_chips: list[tuple[str, str, float]] = []
                    sg_title: list[str] = []
                    if ilvl_delta != 0:
                        sg_sign = "+" if ilvl_delta > 0 else ""
                        sg_chips.append((f"{sg_sign}{ilvl_delta} iLvl", "stat-meta", 100.0))
                        sg_title.append(f"iLvl {eq_ilvl} → {tgt_ilvl} ({sg_sign}{ilvl_delta})")
                    ranked_sg = sorted(
                        deltas.items(),
                        key=lambda kv: (-abs(kv[1]) * max(ep_weights.get(kv[0], 0.05), 0.05), -abs(kv[1])),
                    )
                    for k, dv in ranked_sg:
                        txt = _fmt_stat_val(k, dv)
                        sg_title.append(txt)
                        sg_chips.append((txt, "stat-pos" if dv > 0 else "stat-neg", abs(dv) * max(ep_weights.get(k, 0.05), 0.05)))
                    sidegrade_info[slot] = {
                        "chips": sg_chips[:5],
                        "ilvl_delta": ilvl_delta,
                        "title": " · ".join(sg_title),
                    }
                continue
            if primary_role == "dps" and has_cal_weights and not is_phys_weapon:
                est_pct = _score_vec(tgt_raw, sw_pct) - _score_vec(eq_raw, sw_pct)
                if est_pct >= 0.05:
                    dps_pct = est_pct
                    sort_tier = 3
                    sort_score = est_pct
                elif is_upg_avail and ilvl_delta > 0:
                    sort_tier = 1
                    sort_score = float(ilvl_delta)
                    chips.append((f"iLvl +{ilvl_delta}", "stat-meta", 100.0))
                    if is_trinket:
                        chips.append(("Proc / Use", "stat-meta", 99.0))
                else:
                    continue
            elif is_phys_weapon:
                if tier == "BiS" and (ilvl_delta >= 0 or ep_delta >= 0):
                    sort_tier = 3
                    sort_score = max(
                        2.5 if slot == "Main Hand" else 1.8,
                        max(ilvl_delta, 0) * 0.45 + max(ep_delta, 0.0) * 0.03,
                    )
                elif ep_delta <= 0 and ilvl_delta <= 0 and not is_upg_avail:
                    continue
                else:
                    sort_tier = 2 if ilvl_delta >= 10 else 1
                    sort_score = max(ep_delta, 0.0) + max(ilvl_delta, 0) * 1.5
                if ilvl_delta > 0:
                    chips.append((f"iLvl +{ilvl_delta}", "stat-meta", 100.0))
                chips.append(("Weapon / Proc", "stat-meta", 99.0))
            else:
                if ep_delta <= 0 and not is_upg_avail:
                    continue
                sort_tier = 2 if ep_delta > 0 else 1
                sort_score = ep_delta if ep_delta > 0 else float(ilvl_delta)

            role_gain_lbl = ""
            if primary_role == "healer":
                if deltas.get("heal", 0.0) >= 5.0:
                    role_gain_lbl = f"+{int(round(deltas['heal']))} Heal"
                elif deltas.get("mp5", 0.0) >= 2.0:
                    role_gain_lbl = f"+{int(round(deltas['mp5']))} MP5"
                elif deltas.get("int", 0.0) >= 3.0:
                    role_gain_lbl = f"+{int(round(deltas['int']))} Int"
                elif deltas.get("sp", 0.0) >= 5.0:
                    role_gain_lbl = f"+{int(round(deltas['sp']))} SP"
                elif ilvl_delta > 0:
                    role_gain_lbl = f"+{ilvl_delta} iLvl"
            elif primary_role == "tank":
                if deltas.get("sta", 0.0) >= 3.0:
                    role_gain_lbl = f"+{int(round(deltas['sta']))} Sta"
                elif deltas.get("def", 0.0) >= 2.0:
                    role_gain_lbl = f"+{int(round(deltas['def']))} Def"
                elif deltas.get("armor", 0.0) >= 50.0:
                    role_gain_lbl = f"+{int(round(deltas['armor']))} Armor"
                elif ilvl_delta > 0:
                    role_gain_lbl = f"+{ilvl_delta} iLvl"

            ranked_d = sorted(
                deltas.items(),
                key=lambda kv: (-abs(kv[1]) * max(ep_weights.get(kv[0], 0.05), 0.05), -abs(kv[1])),
            )
            for k, dv in ranked_d:
                txt = _fmt_stat_val(k, dv)
                all_delta_title.append(txt)
                chips.append((txt, "stat-pos" if dv > 0 else "stat-neg", abs(dv) * max(ep_weights.get(k, 0.05), 0.05)))
        elif not eq_real and tgt_real:
            tgt_filt = _filter_role_stats(tgt_raw, role_key, p_spec)
            tgt_ep = _score_vec(tgt_raw, ep_weights)
            if tgt_ep <= 0 or (tier != "BiS" and ilvl_delta < -4):
                continue
            sort_tier = 2 if ilvl_delta >= 10 else 1
            sort_score = tgt_ep + max(ilvl_delta, 0) * 1.2
            ranked_t = sorted(
                tgt_filt.items(),
                key=lambda kv: (-abs(kv[1]) * max(ep_weights.get(kv[0], 0.05), 0.05), -abs(kv[1])),
            )
            if ilvl_delta > 0:
                chips.append((f"iLvl +{ilvl_delta}", "stat-meta", 100.0))
            for k, tv in ranked_t:
                txt = _fmt_stat_val(k, tv)
                all_delta_title.append(f"Target {txt}")
                chips.append((txt, "stat-meta", abs(tv)))
            if chips:
                # Mark as target stats rather than exact diff
                prefix_lbl = "Target:"
                all_delta_title.insert(0, f"Current item ({d['equipped_item_name'] or 'empty'}) has no flat stats")
                results.append({
                    "slot": slot,
                    "target_item_id": tgt_id,
                    "target_quality": quality_by_id.get(tgt_id),
                    "target_name": tgt_name,
                    "target_ilvl": tgt_ilvl,
                    "equipped_name": str(d["equipped_item_name"] or ""),
                    "equipped_ilvl": eq_ilvl,
                    "ilvl_delta": ilvl_delta,
                    "tier": tier,
                    "dps_pct": None,
                    "role_gain_lbl": f"+{ilvl_delta} iLvl" if (primary_role != "dps" and ilvl_delta > 0) else "",
                    "chips": chips[:5],
                    "prefix_lbl": prefix_lbl,
                    "title": " · ".join(all_delta_title),
                    "source": tgt_source,
                    "short_source": _short_drop_source(tgt_source),
                    "sort_key": (sort_tier, sort_score, ilvl_delta, -int(d["wcl_slot"] or 99)),
                })
                continue
        else:
            # Target lacks flat stats (proc trinket, relic, weapon) — include if higher iLvl or BiS physical weapon
            is_upg_avail = d["status"] == "Upgrade Available"
            if is_phys_weapon and tier == "BiS" and (ilvl_delta > 0 or is_upg_avail):
                sort_tier = 3
                sort_score = max(3.0 if slot == "Main Hand" else 2.0, max(ilvl_delta, 0) * 0.6)
                chips = []
                if ilvl_delta > 0:
                    chips.append((f"iLvl +{ilvl_delta}", "stat-meta", float(ilvl_delta)))
                chips.append(("Weapon / Proc", "stat-meta", 0.0))
                all_delta_title = [f"iLvl {eq_ilvl} → {tgt_ilvl} (+{ilvl_delta})", "Weapon / Proc"]
                role_gain_lbl = ""
            elif tgt_ilvl <= eq_ilvl:
                continue
            else:
                tag = "Relic / Proc" if slot == "Ranged" else ("Weapon / Proc" if slot in ("Main Hand", "Off Hand") else "Proc / Use")
                chips = [(f"iLvl +{ilvl_delta}", "stat-meta", float(ilvl_delta)), (tag, "stat-meta", 0.0)]
                sort_tier = 2 if ilvl_delta >= 10 else 0
                sort_score = float(ilvl_delta) * 2.0
                all_delta_title = [f"iLvl {eq_ilvl} → {tgt_ilvl} (+{ilvl_delta})", tag]
                role_gain_lbl = f"+{ilvl_delta} iLvl" if (primary_role != "dps" and ilvl_delta > 0) else ""

        results.append({
            "slot": slot,
            "target_item_id": tgt_id,
            "target_quality": quality_by_id.get(tgt_id),
            "target_name": tgt_name,
            "target_ilvl": tgt_ilvl,
            "equipped_name": str(d["equipped_item_name"] or ""),
            "equipped_ilvl": eq_ilvl,
            "ilvl_delta": ilvl_delta,
            "tier": tier,
            "dps_pct": dps_pct,
            "role_gain_lbl": role_gain_lbl,
            "chips": chips[:5],
            "prefix_lbl": "",
            "title": " · ".join(all_delta_title),
            "source": tgt_source,
            "short_source": _short_drop_source(tgt_source),
            "sort_key": (sort_tier, sort_score, ilvl_delta, -int(d["wcl_slot"] or 99)),
        })

    # Blend huge iLvl jumps (tier 2) cleanly alongside quantified DPS gains (tier 3)
    results.sort(key=lambda x: (-(x["sort_key"][0] >= 2), -x["sort_key"][0], -x["sort_key"][1], -x["sort_key"][2], x["sort_key"][3]))
    return results, sidegrade_slots, sidegrade_info


def _analyze_gear_upgrades(
    conn: sqlite3.Connection,
    diff_rows: list[sqlite3.Row],
    primary_role: str,
    p_sub: str,
    p_spec: str,
) -> tuple[list[dict[str, Any]], set[str]]:
    """Return (ranked actionable upgrades, Pre-BiS sidegrade slot names)."""
    results, sidegrade_slots, _sidegrade_info = _analyze_gear_upgrades_detailed(
        conn, diff_rows, primary_role, p_sub, p_spec
    )
    return results, sidegrade_slots


def _compute_top_upgrades(
    conn: sqlite3.Connection,
    diff_rows: list[sqlite3.Row],
    primary_role: str,
    p_sub: str,
    p_spec: str,
    limit: int = 5,
) -> list[dict[str, Any]]:
    results, _sidegrades = _analyze_gear_upgrades(conn, diff_rows, primary_role, p_sub, p_spec)
    return results[:limit]


def render_players_index_page(
    conn: sqlite3.Connection,
    player_slugs: dict[str, str],
    css_ver: str,
    js_ver: str,
    icons: bs.IconCatalog,
) -> str:
    """Render players/index.html — sortable, filterable guild roster directory."""
    # Gather per-player latest identity from report_players joined with reports
    rp_rows = conn.execute(
        """SELECT rp.player_name, rp.class, rp.spec, rp.role, rp.item_level,
                  r.raid_date, r.start_ms, r.code
           FROM report_players rp
           JOIN reports r ON r.code = rp.report_code
           ORDER BY r.raid_date DESC, COALESCE(r.start_ms, 0) DESC"""
    ).fetchall()

    by_player: dict[str, dict[str, Any]] = {}
    for row in rp_rows:
        pname = row["player_name"]
        entry = by_player.setdefault(
            pname,
            {
                "name": pname,
                "class": (row["class"] or "").lower(),
                "role": (row["role"] or "").lower(),
                "latest_spec": row["spec"] or "",
                "specs": [],
                "roles": [],
                "raids": set(),
                "latest_date": row["raid_date"] or "",
                "latest_ilvl": row["item_level"],
            },
        )
        entry["raids"].add(row["code"])
        sp = row["spec"] or ""
        if sp and sp not in entry["specs"]:
            entry["specs"].append(sp)
        rl = (row["role"] or "").lower()
        if rl and rl not in entry["roles"]:
            entry["roles"].append(rl)
        if not entry["latest_ilvl"] and row["item_level"]:
            entry["latest_ilvl"] = row["item_level"]

    # Ensure audit-only players (if any) are represented
    for arow in conn.execute(
        "SELECT player_name, player_class, player_role, audit_date FROM audits WHERE player_name IS NOT NULL AND player_name != ''"
    ).fetchall():
        pname = arow["player_name"]
        if pname not in by_player:
            by_player[pname] = {
                "name": pname,
                "class": (arow["player_class"] or "").lower(),
                "role": (arow["player_role"] or "").lower(),
                "latest_spec": "",
                "specs": [],
                "roles": [(arow["player_role"] or "").lower()] if arow["player_role"] else [],
                "raids": set(),
                "latest_date": arow["audit_date"] or "",
                "latest_ilvl": None,
            }

    # Aggregate readiness metrics across raids
    readiness_by_player: dict[str, list[sqlite3.Row]] = {}
    for r in conn.execute(
        """SELECT pr.*, r.start_ms
           FROM player_readiness pr
           JOIN reports r ON r.code = pr.report_code
           ORDER BY pr.raid_date DESC, COALESCE(r.start_ms, 0) DESC"""
    ).fetchall():
        readiness_by_player.setdefault(r["player_name"], []).append(r)

    # Aggregate parses from player_performance
    perf_by_player: dict[str, list[sqlite3.Row]] = {}
    for p in conn.execute(
        "SELECT player_name, rank_pct, bench_pct, active_pct, early_deaths FROM player_performance"
    ).fetchall():
        perf_by_player.setdefault(p["player_name"], []).append(p)

    # Audit counts per player
    audit_counts: dict[str, int] = {}
    for ar in conn.execute(
        "SELECT player_name, COUNT(*) AS cnt FROM audits WHERE player_name IS NOT NULL GROUP BY player_name"
    ).fetchall():
        audit_counts[ar["player_name"]] = int(ar["cnt"])

    # Missing enchant slots from player_gear_diff (catches non-standard Forever slots like Neck)
    diff_miss_ench: dict[str, list[str]] = {}
    if _has_table(conn, "player_gear_diff"):
        for dr in conn.execute(
            "SELECT player_name, slot FROM player_gear_diff WHERE enchant_ok = 0 ORDER BY slot"
        ).fetchall():
            diff_miss_ench.setdefault(str(dr["player_name"]), []).append(str(dr["slot"]))

    char_to_main, main_to_alts, _roster_members = _load_roster_links(conn)

    roster = bs.RosterLookup(
        by_name={
            k: {"class": v["class"], "role": v["role"], "spec": v["latest_spec"]}
            for k, v in by_player.items()
        },
        player_slugs=player_slugs,
        player_href_prefix=".",
    )

    role_counts = {"tank": 0, "healer": 0, "dps": 0}
    tr_list: list[str] = []

    sorted_players = sorted(
        by_player.values(),
        key=lambda x: (-len(x["raids"]), x["name"].lower()),
    )

    for idx, info in enumerate(sorted_players):
        eager = idx < 15
        pname = info["name"]
        role = info["role"] or "dps"
        if role in role_counts:
            role_counts[role] += 1

        raids_cnt = len(info["raids"])
        r_rows = readiness_by_player.get(pname, [])
        p_rows = perf_by_player.get(pname, [])

        latest_ilvl = info["latest_ilvl"]
        if r_rows and r_rows[0]["ilvl"]:
            latest_ilvl = r_rows[0]["ilvl"]

        # Spec display (primary + alt specs)
        spec_lines: list[tuple[str, str]] = []
        if info["specs"]:
            spec_lines.append((bs.render_spec_cell(info["specs"][0], info["class"], icons, eager=eager, show_icon=False), ""))
            if len(info["specs"]) > 1:
                alt_names = ", ".join(bs.format_spec_name(sp) for sp in info["specs"][1:])
                spec_lines.append((bs.esc("Alt: " + alt_names), "cell-sub"))
        spec_html = bs.stack_html(spec_lines) if spec_lines else '<span class="muted">-</span>'

        # Parse average (prefer ranked parses; fallback to avg Top-50%)
        ranks = [float(p["rank_pct"]) for p in p_rows if p["rank_pct"] is not None]
        benches = [float(p["bench_pct"]) for p in p_rows if p["bench_pct"] is not None]
        if ranks:
            avg_r = round(sum(ranks) / len(ranks))
            parse_html = f'<span class="parse-val {bs.wcl_parse_class(avg_r)}">{avg_r}%</span> <span class="cell-sub">({len(ranks)})</span>'
            parse_sort = float(avg_r)
        elif benches:
            avg_b = round(sum(benches) / len(benches))
            parse_html = f'<span class="parse-val {bs.wcl_parse_class(avg_b)}">{avg_b}% T50</span>'
            parse_sort = float(avg_b)
        else:
            parse_html = '<span class="muted">-</span>'
            parse_sort = -1.0

        # Active%
        acts = [float(r["active_pct"]) for r in r_rows if r["active_pct"] is not None]
        if not acts:
            acts = [float(p["active_pct"]) for p in p_rows if p["active_pct"] is not None]
        avg_act = _avg(acts)
        act_html = f"{avg_act:.0f}%" if avg_act is not None else '<span class="muted">-</span>'

        # Latest enchants & avg consumes
        if r_rows:
            latest_ench = max(0, 6 - int(r_rows[0]["missing_std_enchants_count"] or 0))
            miss_slots = diff_miss_ench.get(pname, [])
            if latest_ench == 6 and miss_slots:
                ench_cls = ""
                miss_txt = ", ".join(miss_slots)
                ench_html = bs.stack_html([
                    ('<span class="text-kill">6/6 std</span>', ""),
                    (f'<span class="cell-warn" title="Missing optional/non-std enchant: {bs.esc(miss_txt)}">miss {bs.esc(miss_txt)}</span>', "cell-sub"),
                ])
            elif latest_ench == 6:
                ench_cls = "text-kill"
                ench_html = "6/6"
            elif latest_ench == 5:
                ench_cls = "cell-warn"
                ench_html = f"{latest_ench}/6"
            else:
                ench_cls = "cell-bad"
                ench_html = f"{latest_ench}/6"
            ench_sort = latest_ench - (0.5 if (latest_ench == 6 and miss_slots) else 0.0)

            elix_avg = _avg([float(r["elixir_uptime_pct"] or 0) for r in r_rows]) or 0.0
            food_avg = _avg([float(r["food_uptime_pct"] or 0) for r in r_rows]) or 0.0
            oil_avg = _avg([float(r["weapon_enchant_pct"] or 0) for r in r_rows]) or 0.0
            pots_sum = sum(int(r["combat_consumes_total"] or 0) for r in r_rows)
            pots_per_raid = pots_sum / max(1, len(r_rows))
            elix_tone = "is-good" if elix_avg >= ELIX_TARGET_PCT else ("is-bad" if elix_avg < ELIX_BAD_PCT else "is-warn")
            food_tone = "is-good" if food_avg >= FOOD_TARGET_PCT else ("is-bad" if food_avg < FOOD_BAD_PCT else "is-warn")
            oil_tone = "is-good" if oil_avg >= OIL_TARGET_PCT else ("is-bad" if oil_avg < OIL_BAD_PCT else "is-warn")
            cons_html = bs.stack_html([
                (
                    f'<span class="consume-row">'
                    f'<span class="consume-pill {elix_tone}">Elix {elix_avg:.0f}%</span>'
                    f'<span class="consume-pill {food_tone}">Food {food_avg:.0f}%</span>'
                    f'<span class="consume-pill {oil_tone}">Oil {oil_avg:.0f}%</span>'
                    f"</span>",
                    "",
                ),
                (f"{pots_per_raid:.1f}/raid ({pots_sum} total pots/HS)", "cell-sub"),
            ])
            cons_sort = elix_avg + food_avg + oil_avg
            early_d = sum(int(r["early_deaths"] or 0) for r in r_rows)
        else:
            ench_html, ench_cls, ench_sort = '<span class="muted">-</span>', "", -1
            cons_html, cons_sort = '<span class="muted">-</span>', -1.0
            early_d = sum(int(p["early_deaths"] or 0) for p in p_rows)
        early_d_per_raid = early_d / max(1, raids_cnt)
        ed_cls = "cell-bad" if early_d_per_raid >= 3.0 else ("cell-warn" if early_d_per_raid >= 1.5 else "")
        early_d_html = bs.stack_html([
            (f'<strong class="{ed_cls}">{early_d_per_raid:.1f}/raid</strong>' if ed_cls else f"<strong>{early_d_per_raid:.1f}/raid</strong>", ""),
            (f"{early_d} total", "cell-sub"),
        ])

        acnt = audit_counts.get(pname, 0)
        audit_html = bs.render_badge(f"{acnt} audit" if acnt == 1 else f"{acnt} audits", "pill-gold") if acnt else '<span class="muted">-</span>'

        raids_cell = bs.stack_html([
            (f"<strong>{raids_cnt}</strong>", ""),
            (bs.esc(info["latest_date"]), "cell-sub"),
        ])

        p_chip = bs.render_player_chip(
            pname, roster, icons, size=15,
            role_override=role, cls_override=info["class"],
            spec_override=info["latest_spec"],
            asset_prefix="../assets",
            eager=eager,
        )
        linked_main = char_to_main.get(pname)
        linked_alts = main_to_alts.get(pname, [])
        link_bits: list[str] = []
        if linked_main and linked_main.lower() != pname.lower():
            m_slug = player_slugs.get(linked_main)
            m_lbl = f'<a href="./{bs.esc(m_slug)}.html">{bs.esc(linked_main)}</a>' if m_slug else bs.esc(linked_main)
            link_bits.append(f'<span class="pill pill-neutral">Alt of {m_lbl}</span>')
        elif linked_alts:
            link_bits.append(bs.render_badge(f"+{len(linked_alts)} alt" if len(linked_alts) == 1 else f"+{len(linked_alts)} alts", "pill-blue"))
        player_cell = (
            bs.stack_html([(p_chip, ""), (" ".join(link_bits), "cell-sub")])
            if link_bits
            else p_chip
        )

        roles_attr = "|".join(sorted(set(info["roles"] or [role])))
        fmt_specs = " ".join(bs.format_spec_name(sp) for sp in info["specs"])
        linked_search = " ".join([linked_main or ""] + linked_alts)
        search_txt = f"{pname} {linked_search} {info['class']} {' '.join(info['specs'])} {fmt_specs} {roles_attr}".lower()
        row_cells = [
            bs.td(player_cell, "left", "cell-player", sort_val=pname.lower()),
            bs.td(spec_html, "left", sort_val=(info["specs"][0] if info["specs"] else "").lower()),
            bs.td(raids_cell, "right", sort_val=raids_cnt),
            bs.td(str(latest_ilvl or "-"), "right", sort_val=latest_ilvl or 0),
            bs.td(parse_html, "right", sort_val=parse_sort),
            bs.td(act_html, "right", sort_val=avg_act or 0),
            bs.td(ench_html, "right", ench_cls, sort_val=ench_sort),
            bs.td(cons_html, "left", sort_val=cons_sort),
            bs.td(early_d_html, "right", sort_val=round(early_d_per_raid, 3)),
            bs.td(audit_html, "left", sort_val=acnt),
        ]
        tr_list.append(
            f'<tr data-roles="|{bs.esc(roles_attr)}|" data-search="{bs.esc(search_txt)}">{"".join(row_cells)}</tr>'
        )

    tbl = bs.render_data_table(
        [
            ("Player", "left"), ("Spec(s)", "left"), ("Raids", "right"), ("iLvl", "right"),
            ("Avg Parse", "right"), ("Active%", "right"), ("Ench", "right"),
            ("Consumes Avg", "left"), ("Early D / Raid", "right"), ("Audits", "left"),
        ],
        tr_list,
    )

    total_raids = conn.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
    nav_html = bs.render_site_nav("players", "..", title="Guild Roster")

    # Attendance & Role Coverage Matrix
    all_reports = conn.execute(
        "SELECT code, slug, raid_date, zone, zone_id, COALESCE(start_ms, 0) AS start_ms FROM reports ORDER BY raid_date DESC, start_ms DESC, code DESC"
    ).fetchall()
    attendance_html = ""
    if all_reports:
        cov_trs: list[str] = []
        zone_by_code = {r["code"]: (r["zone"] or "Raid") for r in all_reports}
        date_by_code = {r["code"]: (r["raid_date"] or "") for r in all_reports}
        codes_chrono = [r["code"] for r in all_reports]
        for rep in all_reports:
            rc = rep["code"]
            r_roles = conn.execute(
                "SELECT role, COUNT(*) AS cnt FROM report_players WHERE report_code = ? GROUP BY role",
                (rc,),
            ).fetchall()
            rm = {(x["role"] or "").lower(): int(x["cnt"]) for x in r_roles}
            tk, hl, dp = rm.get("tank", 0), rm.get("healer", 0), rm.get("dps", 0)
            tot = tk + hl + dp
            z_ic = icons.zone_icon_html(rep["zone"] or "", 15, zone_id=rep["zone_id"])
            cov_trs.append(bs.tr_row([
                bs.td(f'<a href="../reports/{bs.esc(rep["slug"])}.html">{bs.esc(rep["raid_date"])}</a>', "left", sort_val=rep["raid_date"] or ""),
                bs.td(f'<span class="icon-inline">{z_ic}<span>{bs.esc(rep["zone"] or "")}</span></span>', "left"),
                bs.td(str(tk), "right", sort_val=tk),
                bs.td(str(hl), "right", sort_val=hl),
                bs.td(str(dp), "right", sort_val=dp),
                bs.td(f"<strong>{tot}</strong>", "right", sort_val=tot),
            ]))
        cov_tbl = bs.render_data_table(
            [("Raid Date", "left"), ("Zone", "left"), ("Tanks", "right"), ("Healers", "right"), ("DPS", "right"), ("Total", "right")],
            cov_trs,
        )

        # Consolidated member attendance (grouped by main via roster_aliases)
        mem_att: dict[str, dict[str, Any]] = {}
        for row in rp_rows:
            rc = row["code"]
            pname = str(row["player_name"])
            main = char_to_main.get(pname, pname)
            ent = mem_att.setdefault(main, {
                "main": main,
                "class": (row["class"] or "").lower(),
                "role": (row["role"] or "").lower(),
                "spec": row["spec"] or "",
                "codes": set(),
                "zones": {},
                "chars": set(),
                "last_date": "",
            })
            if rc not in ent["codes"]:
                ent["codes"].add(rc)
                zn = zone_by_code.get(rc, "Raid")
                ent["zones"][zn] = ent["zones"].get(zn, 0) + 1
            ent["chars"].add(pname)
            d = date_by_code.get(rc, "")
            if d > ent["last_date"]:
                ent["last_date"] = d
                ent["role"] = (row["role"] or ent["role"]).lower()
                if pname == main and row["class"]:
                    ent["class"] = (row["class"] or "").lower()
                if pname == main and row["spec"]:
                    ent["spec"] = row["spec"]
                elif not ent["spec"] and row["spec"]:
                    ent["spec"] = row["spec"]
            elif d == ent["last_date"] and pname == main and row["spec"]:
                ent["spec"] = row["spec"]

        att_trs: list[str] = []
        for main, ent in sorted(mem_att.items(), key=lambda kv: (-len(kv[1]["codes"]), kv[0].lower())):
            att_n = len(ent["codes"])
            att_pct = (att_n / len(codes_chrono) * 100.0) if codes_chrono else 0.0
            streak = 0
            for rc in codes_chrono:
                if rc in ent["codes"]:
                    streak += 1
                else:
                    break
            m_chip = bs.render_player_chip(
                main, roster, icons, size=15,
                role_override=ent["role"], cls_override=ent["class"],
                spec_override=ent["spec"],
                asset_prefix="../assets",
            )
            alts_played = sorted(c for c in ent["chars"] if c.lower() != main.lower())
            if alts_played:
                alt_links = []
                for an in alts_played:
                    asl = player_slugs.get(an)
                    alt_links.append(f'<a href="./{bs.esc(asl)}.html">{bs.esc(an)}</a>' if asl else bs.esc(an))
                m_cell = bs.stack_html([(m_chip, ""), ("Alts: " + ", ".join(alt_links), "cell-sub")])
            else:
                m_cell = m_chip
            zone_s = " · ".join(f"{z}: {cnt}" for z, cnt in sorted(ent["zones"].items()))
            att_trs.append(bs.tr_row([
                bs.td(m_cell, "left", "cell-player", sort_val=main.lower()),
                bs.td(bs.esc(bs.ROLE_TITLES.get(ent["role"], ent["role"].capitalize() or "-")), "left"),
                bs.td(f"{att_n}/{len(codes_chrono)}", "right", sort_val=att_n),
                bs.td(bs.render_pct_bar(att_pct, warn_below=75.0, bad_below=40.0), "right", sort_val=att_pct),
                bs.td(bs.esc(zone_s), "left"),
                bs.td(f"{streak}" if streak else '<span class="muted">0</span>', "right", sort_val=streak),
                bs.td(bs.esc(ent["last_date"]), "left", sort_val=ent["last_date"]),
            ]))
        att_tbl = bs.render_data_table(
            [
                ("Member", "left"), ("Role", "left"), ("Raids", "right"), ("Attendance", "right"),
                ("By Zone", "left"), ("Streak", "right"), ("Last Seen", "left"),
            ],
            att_trs,
        )
        attendance_html = (
            f'<details class="report-section kind-readiness" id="attendance-matrix" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Attendance &amp; Role Coverage Matrix</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(mem_att)} members · {len(codes_chrono)} raids", "pill-neutral")}</span></summary>'
            f'<div class="section-body">'
            f'<h4 class="sub-banner">Role Coverage by Raid</h4>{cov_tbl}'
            f'<h4 class="sub-banner">Member Attendance &amp; Streak</h4>{att_tbl}'
            f'</div></details>'
        )

    body_html = f"""
<header class="index-hero">
  <div class="container">
    {nav_html}
    <div class="index-metrics">
      <span class="meta-chip"><strong>{len(sorted_players)}</strong> raiders</span>
      <span class="meta-chip">{bs.role_icon_html("tank", 14, asset_prefix="../assets", eager=True)} <strong>{role_counts["tank"]}</strong> tanks</span>
      <span class="meta-chip">{bs.role_icon_html("healer", 14, asset_prefix="../assets", eager=True)} <strong>{role_counts["healer"]}</strong> healers</span>
      <span class="meta-chip">{bs.role_icon_html("dps", 14, asset_prefix="../assets", eager=True)} <strong>{role_counts["dps"]}</strong> DPS</span>
      <span class="meta-chip"><strong>{total_raids}</strong> archived raids</span>
    </div>
  </div>
</header>

<main class="container index-main">
  <div class="roster-controls">
    <div class="filter-bar" role="group" aria-label="Filter players by role">
      <button type="button" class="filter-pill is-active" data-role-filter="all">All</button>
      <button type="button" class="filter-pill" data-role-filter="tank">{bs.role_icon_html("tank", 14, asset_prefix="../assets", eager=True)}<span>Tanks</span></button>
      <button type="button" class="filter-pill" data-role-filter="healer">{bs.role_icon_html("healer", 14, asset_prefix="../assets", eager=True)}<span>Healers</span></button>
      <button type="button" class="filter-pill" data-role-filter="dps">{bs.role_icon_html("dps", 14, asset_prefix="../assets", eager=True)}<span>DPS</span></button>
    </div>
    <label class="roster-search">
      <input type="search" id="roster-search-input" placeholder="Search player, class, or spec…" aria-label="Search roster">
    </label>
  </div>

  <section class="index-section">
    {tbl}
  </section>

  {attendance_html}
</main>
"""
    return bs.render_page_shell(
        page_title="Guild Roster — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class="page-players",
    )


def render_player_career_page(
    conn: sqlite3.Connection,
    player_name: str,
    player_slugs: dict[str, str],
    boss_slugs: dict[int, str],
    report_slug_map: dict[str, str],
    css_ver: str,
    js_ver: str,
    icons: bs.IconCatalog,
) -> str:
    """Render players/<slug>.html — full cross-raid career profile for one player."""
    # Identity across raids (newest first)
    rp_rows = conn.execute(
        """SELECT rp.*, r.raid_date, r.zone, r.zone_id, r.slug AS report_slug, r.start_ms
           FROM report_players rp
           JOIN reports r ON r.code = rp.report_code
           WHERE rp.player_name = ?
           ORDER BY r.raid_date DESC, COALESCE(r.start_ms, 0) DESC""",
        (player_name,),
    ).fetchall()

    audits = conn.execute(
        "SELECT * FROM audits WHERE player_name = ? ORDER BY audit_date DESC, slug DESC",
        (player_name,),
    ).fetchall()
    annotations = conn.execute(
        """SELECT a.*, r.raid_date, r.zone, r.slug AS report_slug
           FROM report_annotations a
           JOIN reports r ON r.code = a.report_code
           WHERE a.player_name = ?
           ORDER BY r.raid_date DESC, a.created_at DESC""",
        (player_name,),
    ).fetchall()

    readiness_rows = conn.execute(
        """SELECT pr.*, r.zone, r.zone_id, r.slug AS report_slug, r.start_ms
           FROM player_readiness pr
           JOIN reports r ON r.code = pr.report_code
           WHERE pr.player_name = ?
           ORDER BY pr.raid_date DESC, COALESCE(r.start_ms, 0) DESC""",
        (player_name,),
    ).fetchall()

    perf_rows = conn.execute(
        """SELECT pp.*, r.zone, r.slug AS report_slug, r.start_ms,
                  e.best_kill, e.best_hp_left_pct, e.is_deep_dive, e.pulls
           FROM player_performance pp
           JOIN reports r ON r.code = pp.report_code
           LEFT JOIN encounters e ON e.report_code = pp.report_code AND e.encounter_id = pp.encounter_id
           WHERE pp.player_name = ?
           ORDER BY pp.raid_date DESC, COALESCE(r.start_ms, 0) DESC, pp.encounter_id ASC""",
        (player_name,),
    ).fetchall()

    death_rows = conn.execute(
        """SELECT d.*, r.slug AS report_slug
           FROM deaths d
           JOIN reports r ON r.code = d.report_code
           WHERE d.player_name = ?
           ORDER BY d.raid_date DESC, d.fight_id DESC, d.death_order ASC
           LIMIT 50""",
        (player_name,),
    ).fetchall()

    offender_rows = conn.execute(
        """SELECT mo.encounter_id, mo.encounter_name, mo.ability_name, mo.classification,
                  mo.attribution_mode,
                  COUNT(DISTINCT mo.report_code) AS raids,
                  SUM(mo.total_dmg) AS total_dmg,
                  ROUND(AVG(mo.per_pull_dmg)) AS avg_per_pull,
                  MAX(mo.best_pull_dmg) AS worst_pull,
                  SUM(COALESCE(mo.fault_count, 0)) AS total_faults,
                  ROUND(AVG(COALESCE(mo.per_pull_faults, 0.0)), 1) AS avg_faults_per_pull,
                  MAX(COALESCE(mo.best_pull_faults, 0)) AS worst_pull_faults,
                  SUM(COALESCE(mo.raid_dmg_caused, 0)) AS total_raid_dmg_caused,
                  MAX(COALESCE(mo.metric_label, '')) AS metric_label,
                  MAX(COALESCE(mr.fault_label_singular, '')) AS fault_label_singular,
                  MAX(COALESCE(mr.fault_label_plural, '')) AS fault_label_plural
           FROM mechanic_offenders mo
           LEFT JOIN mechanic_rules mr
             ON mr.encounter_id = mo.encounter_id AND mr.ability_name = mo.ability_name
           WHERE mo.player_name = ? AND (COALESCE(mo.fault_count, 0) > 0 OR mo.total_dmg > 0)
           GROUP BY mo.encounter_id, mo.ability_name, mo.attribution_mode
           ORDER BY (CASE WHEN mo.attribution_mode = 'fault' THEN 0 ELSE 1 END) ASC,
                    total_faults DESC, total_dmg DESC
           LIMIT 25""",
        (player_name,),
    ).fetchall()

    action_rows = conn.execute(
        """SELECT pa.*, r.zone, r.slug AS report_slug, r.start_ms
           FROM player_actions pa
           JOIN reports r ON r.code = pa.report_code
           WHERE pa.player_name = ?
           ORDER BY pa.raid_date DESC, COALESCE(r.start_ms, 0) DESC""",
        (player_name,),
    ).fetchall()

    mvp_rows = conn.execute(
        """SELECT m.*, r.zone, r.slug AS report_slug, r.start_ms
           FROM mvp_awards m
           JOIN reports r ON r.code = m.report_code
           WHERE m.player_name = ?
           ORDER BY m.raid_date DESC, COALESCE(r.start_ms, 0) DESC, m.sort_order ASC""",
        (player_name,),
    ).fetchall()

    tank_rows = conn.execute(
        """SELECT ts.*, r.zone, r.slug AS report_slug
           FROM tank_survivability ts
           JOIN reports r ON r.code = ts.report_code
           WHERE ts.tank_name = ?
           ORDER BY ts.raid_date DESC, ts.dmg_taken DESC""",
        (player_name,),
    ).fetchall()

    # Determine primary identity
    primary_cls = ""
    primary_role = ""
    specs_seen: list[str] = []
    roles_seen: list[str] = []
    for r in rp_rows:
        if not primary_cls and r["class"]:
            primary_cls = r["class"].lower()
        if not primary_role and r["role"]:
            primary_role = r["role"].lower()
        if r["spec"] and r["spec"] not in specs_seen:
            specs_seen.append(r["spec"])
        rl = (r["role"] or "").lower()
        if rl and rl not in roles_seen:
            roles_seen.append(rl)
    if not primary_cls and audits:
        primary_cls = (audits[0]["player_class"] or "").lower()
    if not primary_role and audits:
        primary_role = (audits[0]["player_role"] or "").lower()

    # Global roster lookup for healer/source chips inside forensic deaths
    global_roster = bs.build_global_roster(conn, player_slugs, player_href_prefix=".")

    raids_attended = len(rp_rows)
    dates = sorted({r["raid_date"] for r in rp_rows if r["raid_date"]})
    date_span = f"{dates[0]} – {dates[-1]}" if len(dates) >= 2 else (dates[0] if dates else "No raids")
    latest_report_slug = rp_rows[0]["report_slug"] if rp_rows else None

    # iLvl & progression delta
    ilvls_chrono = [
        int(r["ilvl"]) for r in reversed(readiness_rows) if r["ilvl"]
    ] or [
        int(r["item_level"]) for r in reversed(rp_rows) if r["item_level"]
    ]
    latest_ilvl = ilvls_chrono[-1] if ilvls_chrono else None
    ilvl_trend = ""
    if len(ilvls_chrono) >= 2 and ilvls_chrono[-1] != ilvls_chrono[0]:
        diff = ilvls_chrono[-1] - ilvls_chrono[0]
        ilvl_trend = f" ({ilvls_chrono[0]} → {ilvls_chrono[-1]}, {'+' if diff > 0 else ''}{diff})"

    # Parse & Activity stats
    rank_vals = [int(p["rank_pct"]) for p in perf_rows if p["rank_pct"] is not None]
    bench_vals = [float(p["bench_pct"]) for p in perf_rows if p["bench_pct"] is not None]
    act_vals = [float(r["active_pct"]) for r in readiness_rows if r["active_pct"] is not None] or [
        float(p["active_pct"]) for p in perf_rows if p["active_pct"] is not None
    ]
    alive_vals = [float(r["alive_pct"]) for r in readiness_rows if r["alive_pct"] is not None] or [
        float(p["alive_pct"]) for p in perf_rows if p["alive_pct"] is not None
    ]
    total_early_deaths = sum(int(r["early_deaths"] or 0) for r in readiness_rows) if readiness_rows else sum(
        int(p["early_deaths"] or 0) for p in perf_rows
    )
    total_avoidable = sum(int(p["avoidable_dmg"] or 0) for p in perf_rows)
    total_boss_kills = sum(1 for p in perf_rows if p["best_kill"])

    # Resolve player subrole / spec & consume recommendations upfront for the top cards
    p_sub = str(readiness_rows[0]["subrole"] or "") if readiness_rows else ""
    p_spec = str((readiness_rows[0]["spec"] if readiness_rows else None) or (specs_seen[0] if specs_seen else "") or "")
    if not p_sub and primary_role:
        if primary_role == "tank":
            p_sub = "tank"
        elif primary_role == "healer":
            p_sub = "healer"
        elif "Hunter" in p_spec:
            p_sub = "ranged_physical"
        elif any(x in p_spec for x in ("Mage-", "Warlock-", "Priest-Shadow", "Druid-Balance", "Shaman-Elemental")):
            p_sub = "caster_dps"
        else:
            p_sub = "melee_dps"

    consume_recs: list[dict[str, Any]] = []
    if _has_table(conn, "consume_recommendations"):
        merged_recs: dict[str, dict[str, Any]] = {}
        if p_sub:
            for cr in conn.execute(
                "SELECT * FROM consume_recommendations WHERE subrole = ? AND spec = '' ORDER BY sort_order, slot_key",
                (p_sub,),
            ).fetchall():
                merged_recs[cr["slot_key"]] = dict(cr)
        if p_spec:
            for cr in conn.execute(
                "SELECT * FROM consume_recommendations WHERE spec = ? ORDER BY sort_order, slot_key",
                (p_spec,),
            ).fetchall():
                merged_recs[cr["slot_key"]] = dict(cr)
        consume_recs = sorted(merged_recs.values(), key=lambda x: (int(x.get("sort_order") or 0), str(x.get("slot_key") or "")))

    row_slot_uptimes = [_parse_slot_uptimes(r) for r in readiness_rows]
    latest_slot_ups = row_slot_uptimes[0] if row_slot_uptimes else {}

    def _slot_missing_last_raid(slot_key: str, miss_text: str, latest_r: sqlite3.Row | None) -> bool:
        ml = (miss_text or "").lower()
        if slot_key in _ELIX_SLOTS:
            if slot_key in latest_slot_ups:
                return latest_slot_ups[slot_key] < ELIX_TARGET_PCT
            if "flask" in ml or "elixir" in ml:
                return True
            if latest_r is not None and float(latest_r["elixir_uptime_pct"] or 0.0) < ELIX_TARGET_PCT:
                return True
        if slot_key == "food":
            if "food" in ml:
                return True
            if latest_r is not None and float(latest_r["food_uptime_pct"] or 0.0) < FOOD_TARGET_PCT:
                return True
        if slot_key == "weapon_imbue":
            if "weapon" in ml or "oil" in ml or "stone" in ml:
                return True
            if latest_r is not None and float(latest_r["weapon_enchant_pct"] or 0.0) < OIL_TARGET_PCT:
                return True
        if slot_key == "combat_potion":
            if latest_r is not None:
                has_pot, _has_surv = _parse_combat_consume_cats(latest_r["combat_consumes"])
                return not has_pot
            return "combat" in ml or "pot" in ml or "rune" in ml
        if slot_key == "survival":
            if latest_r is not None:
                _has_pot, has_surv = _parse_combat_consume_cats(latest_r["combat_consumes"])
                return not has_surv
            return "healthstone" in ml or "healing" in ml or "hs" in ml
        return False

    def _fmt_secondary_consume(detail: str) -> str:
        raw = (detail or "").strip()
        if not raw:
            return ""
        # Secondary item pattern e.g. "+ Dark/Demonic Rune", "+ Dark/Demonic Rune / Major Spellblasting Potion +47 SP", "/ Superior Spellblasting Potion +33 SP"
        if (raw.startswith("+ ") or raw.startswith("/ ")) and not raw[2:3].isdigit():
            first_sep = raw[0]
            rest = raw[2:].strip()
            parts = [p.strip() for p in rest.split(" / ") if p.strip()]
            out_bits: list[str] = []
            for idx_p, part in enumerate(parts):
                sep = first_sep if idx_p == 0 else "/"
                stat_txt = ""
                m_stat = re.match(r"^(.*?)(\s+[+-]\d[\w\s%]*)$", part)
                if m_stat:
                    item_txt = m_stat.group(1).strip()
                    stat_txt = m_stat.group(2).strip()
                else:
                    item_txt = part
                lookup_nm = "Demonic Rune" if "rune" in item_txt.lower() else item_txt.split(",")[0].strip()
                if item_txt.lower() == "major healthstone":
                    lookup_nm = "Major Healthstone"
                elif item_txt.lower() == "healthstone":
                    lookup_nm = "Healthstone"
                sid = icons.lookup_item_id(None, lookup_nm)
                s_ic = icons.ability_icon_html(lookup_nm, 13, title=None if sid else lookup_nm, eager=True)
                s_lbl = bs.render_wowhead_item_link(
                    f"{s_ic}<span>{bs.esc(item_txt)}</span>" if s_ic else bs.esc(item_txt),
                    sid,
                    cls="item-link icon-inline" if s_ic else "item-link",
                    aria_label=lookup_nm,
                    fallback_tag="span",
                )
                st_html = f'<span class="consume-rec-detail nowrap">{bs.esc(stat_txt)}</span>' if stat_txt else ""
                out_bits.append(
                    f'<span class="consume-rec-secondary">'
                    f'<span class="consume-rec-sep">{bs.esc(sep)}</span>{s_lbl}{st_html}</span>'
                )
            return "".join(out_bits)
        return f' <span class="consume-rec-detail nowrap">{bs.esc(raw)}</span>'

    def _fmt_rec_item_mini(name: str, detail: str) -> str:
        nm = (name or "").strip()
        if not nm:
            return ""
        cid = icons.lookup_item_id(None, nm)
        ic = icons.ability_icon_html(nm, 14, title=None if cid else nm, eager=True)
        dt = _fmt_secondary_consume(detail)
        nm_html = bs.render_wowhead_item_link(
            f"<strong>{bs.esc(nm)}</strong>",
            cid,
            cls="item-link",
            aria_label=nm,
            fallback_tag="",
        )
        if ic:
            ic_html = bs.render_wowhead_item_link(
                ic,
                cid,
                cls="item-link-icon",
                aria_label=nm,
                fallback_tag="",
            )
            return f'<span class="consume-rec-inline">{ic_html}{nm_html}{dt}</span>'
        return f'<span class="consume-rec-inline">{nm_html}{dt}</span>'

    # Load gear diff upfront so Gear card, Top Upgrades card, and #gear-bis-diff share the query
    diff_rows: list[sqlite3.Row] = []
    if _has_table(conn, "player_gear_diff"):
        diff_rows = conn.execute(
            "SELECT * FROM player_gear_diff WHERE player_name = ? ORDER BY COALESCE(wcl_slot, 99), slot",
            (player_name,),
        ).fetchall()

    # Preload item qualities from sim_items + latest player_gear for accurate WoW quality borders
    item_quality: dict[int, int] = {}
    q_ids: set[int] = set()
    for d in diff_rows:
        if d["equipped_item_id"]:
            q_ids.add(int(d["equipped_item_id"]))
        if d["target_item_id"]:
            q_ids.add(int(d["target_item_id"]))
    if q_ids and _has_table(conn, "sim_items"):
        ph = ",".join("?" for _ in q_ids)
        for qr in conn.execute(
            f"SELECT item_id, quality FROM sim_items WHERE item_id IN ({ph})",
            list(q_ids),
        ).fetchall():
            if qr["quality"] is not None:
                item_quality[int(qr["item_id"])] = int(qr["quality"])
    latest_gear_rows: list[sqlite3.Row] = []
    if _has_table(conn, "player_gear"):
        latest_gear_rows = conn.execute(
            """SELECT slot, item_id, item_name, ilvl, quality, enchant_name, enchant_missing
               FROM player_gear
               WHERE player_name = ? AND encounter_id = 0
                 AND report_code = (
                   SELECT report_code FROM player_gear
                   WHERE player_name = ? AND encounter_id = 0
                   ORDER BY raid_date DESC LIMIT 1
                 )
               ORDER BY slot""",
            (player_name, player_name),
        ).fetchall()
        for gr in latest_gear_rows:
            if gr["item_id"] and gr["quality"] is not None:
                item_quality.setdefault(int(gr["item_id"]), int(gr["quality"]))

    # Card 1: Consolidated Career Summary (all 6 metrics in 1 compact card)
    kv_items: list[str] = []
    kv_items.append(
        '<div class="summary-kv-item tone-neutral">'
        '<span class="summary-label">Raids Logged</span>'
        f'<span class="summary-kv-val">{raids_attended}</span>'
        "</div>"
    )

    ilvl_tone = "good" if (readiness_rows and (readiness_rows[0]["missing_std_enchants_count"] or 0) == 0) else "neutral"
    ilvl_title = f' title="{bs.esc(ilvl_trend.strip(" ()"))}"' if ilvl_trend else ""
    kv_items.append(
        f'<div class="summary-kv-item tone-{ilvl_tone}"{ilvl_title}>'
        '<span class="summary-label">Latest Item Level</span>'
        f'<span class="summary-kv-val">{latest_ilvl or "-"}</span>'
        "</div>"
    )

    # Per-spec average parse with spec icons (avoid lumping multiple specs into one number)
    rank_by_spec: dict[str, list[int]] = {}
    bench_by_spec: dict[str, list[float]] = {}
    for p in perf_rows:
        sp = p["spec"] or ""
        if not sp:
            continue
        if p["rank_pct"] is not None:
            rank_by_spec.setdefault(sp, []).append(int(p["rank_pct"]))
        if p["bench_pct"] is not None:
            bench_by_spec.setdefault(sp, []).append(float(p["bench_pct"]))

    if rank_by_spec:
        spec_items = sorted(rank_by_spec.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        chips = []
        overall_avg_rank = round(sum(rank_vals) / len(rank_vals)) if rank_vals else 50
        for sp, vals in spec_items:
            sp_avg = round(sum(vals) / len(vals))
            sp_ic = icons.spec_icon_html(sp, 15, eager=True)
            sp_title = bs.esc(f"{bs.format_spec_name(sp)} ({len(vals)} ranked)")
            chips.append(
                f'<span class="summary-chip" title="{sp_title}">'
                f'{sp_ic}<span class="{bs.wcl_parse_class(sp_avg)}">{sp_avg}%</span></span>'
            )
        p_tone = "good" if overall_avg_rank >= 75 else ("warn" if overall_avg_rank < 40 else "neutral")
        kv_items.append(
            f'<div class="summary-kv-item tone-{p_tone}">'
            '<span class="summary-label">Avg WCL Parse</span>'
            f'<span class="summary-kv-val summary-inline-list">{"".join(chips)}</span>'
            "</div>"
        )
    elif bench_by_spec:
        spec_items = sorted(bench_by_spec.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        chips = []
        overall_avg_b = round(sum(bench_vals) / len(bench_vals)) if bench_vals else 50
        for sp, vals in spec_items:
            sp_avg = round(sum(vals) / len(vals))
            sp_ic = icons.spec_icon_html(sp, 15, eager=True)
            sp_title = bs.esc(f"{bs.format_spec_name(sp)} ({len(vals)} encounters vs T50)")
            chips.append(
                f'<span class="summary-chip" title="{sp_title}">'
                f'{sp_ic}<span class="{bs.wcl_parse_class(sp_avg)}">{sp_avg}%</span></span>'
            )
        p_tone = "good" if overall_avg_b >= 80 else ("warn" if overall_avg_b < 55 else "neutral")
        kv_items.append(
            f'<div class="summary-kv-item tone-{p_tone}">'
            '<span class="summary-label">Avg vs Top-50</span>'
            f'<span class="summary-kv-val summary-inline-list">{"".join(chips)}</span>'
            "</div>"
        )
    else:
        kv_items.append(
            '<div class="summary-kv-item tone-neutral">'
            '<span class="summary-label">Avg WCL Parse</span>'
            '<span class="summary-kv-val">-</span>'
            "</div>"
        )

    avg_act = _avg(act_vals)
    act_tone = "good" if (avg_act or 0) >= 92 else ("warn" if (avg_act or 0) < 80 else "neutral")
    kv_items.append(
        f'<div class="summary-kv-item tone-{act_tone}">'
        '<span class="summary-label">Avg Active</span>'
        f'<span class="summary-kv-val">{f"{avg_act:.1f}%" if avg_act is not None else "-"}</span>'
        "</div>"
    )

    # Guild per-zone median avoidable dmg/raid for contextual coloring
    zone_avoid_medians: dict[str, float] = {}
    z_totals: dict[str, dict[tuple[str, str], int]] = {}
    for zr in conn.execute(
        """SELECT r.zone, pp.report_code, pp.player_name, SUM(COALESCE(pp.avoidable_dmg, 0)) AS tot
           FROM player_performance pp
           JOIN reports r ON r.code = pp.report_code
           GROUP BY r.zone, pp.report_code, pp.player_name"""
    ).fetchall():
        zn = str(zr["zone"] or "Raid")
        z_totals.setdefault(zn, {})[(str(zr["report_code"]), str(zr["player_name"]))] = int(zr["tot"] or 0)
    for zn, m in z_totals.items():
        svals = sorted(m.values())
        if svals:
            mid = len(svals) // 2
            zone_avoid_medians[zn] = (
                float(svals[mid]) if len(svals) % 2 == 1 else (svals[mid - 1] + svals[mid]) / 2.0
            )

    # Average avoidable damage per raid, broken down by raid zone/type
    avoid_by_zone_raid: dict[str, dict[str, int]] = {}
    for p in perf_rows:
        zname = p["zone"] or "Raid"
        rc = p["report_code"] or ""
        avoid_by_zone_raid.setdefault(zname, {})
        avoid_by_zone_raid[zname][rc] = avoid_by_zone_raid[zname].get(rc, 0) + int(p["avoidable_dmg"] or 0)
    av_lbl_html = (
        '<a class="summary-label summary-jump boss-jump" href="#deaths-avoidable" data-jump-target="deaths-avoidable">Avg Avoidable / Raid →</a>'
        if (offender_rows or death_rows)
        else '<span class="summary-label">Avg Avoidable / Raid</span>'
    )
    if avoid_by_zone_raid:
        zone_entries = sorted(
            avoid_by_zone_raid.items(),
            key=lambda kv: (-len(kv[1]), kv[0]),
        )
        z_chips = []
        avg_all_raid = (sum(sum(rm.values()) for rm in avoid_by_zone_raid.values()) / max(1, sum(len(rm) for rm in avoid_by_zone_raid.values())))
        any_bad = False
        for zname, rmap in zone_entries:
            z_avg = sum(rmap.values()) / max(1, len(rmap))
            z_med = zone_avoid_medians.get(zname, 0.0)
            z_cls = ""
            if z_med > 0:
                if z_avg >= z_med * 2.5:
                    z_cls = "cell-bad"
                    any_bad = True
                elif z_avg >= z_med * 1.5:
                    z_cls = "cell-warn"
                elif z_avg <= z_med * 0.75:
                    z_cls = "text-kill"
            z_ic = icons.zone_icon_html(zname, 14, eager=True)
            z_short = zname.replace(" Summit", "").replace("The ", "")
            med_tip = f" · guild med {bs.fmt_num(z_med)}" if z_med > 0 else ""
            z_chips.append(
                f'<span class="summary-chip" title="{bs.esc(zname)} ({len(rmap)} raid(s)){bs.esc(med_tip)}">'
                f'{z_ic}<span class="summary-chip-tag">{bs.esc(z_short)}</span><span class="{z_cls}">{bs.fmt_num(z_avg)}</span></span>'
            )
        av_tone = "good" if avg_all_raid == 0 else ("bad" if any_bad else "neutral")
        kv_items.append(
            f'<div class="summary-kv-item summary-kv-wide tone-{av_tone}">'
            f'{av_lbl_html}'
            f'<span class="summary-kv-val summary-inline-list">{"".join(z_chips)}</span>'
            "</div>"
        )
    else:
        kv_items.append(
            f'<div class="summary-kv-item summary-kv-wide tone-neutral">'
            f'{av_lbl_html}'
            '<span class="summary-kv-val">-</span>'
            "</div>"
        )

    if readiness_rows:
        elix_avg = _avg([float(r["elixir_uptime_pct"] or 0) for r in readiness_rows]) or 0.0
        food_avg = _avg([float(r["food_uptime_pct"] or 0) for r in readiness_rows]) or 0.0
        oil_avg = _avg([float(r["weapon_enchant_pct"] or 0) for r in readiness_rows]) or 0.0
        consume_cats = [_parse_combat_consume_cats(r["combat_consumes"]) for r in readiness_rows]
        combat_pot_rate_pct = 100.0 * sum(1 for has_pot, _ in consume_cats if has_pot) / len(readiness_rows)
        survival_rate_pct = 100.0 * sum(1 for _, has_surv in consume_cats if has_surv) / len(readiness_rows)
        elix_cls = "text-kill" if elix_avg >= ELIX_TARGET_PCT else ("cell-bad" if elix_avg < ELIX_BAD_PCT else "cell-warn")
        food_cls = "text-kill" if food_avg >= FOOD_TARGET_PCT else ("cell-bad" if food_avg < FOOD_BAD_PCT else "cell-warn")
        oil_cls = "text-kill" if oil_avg >= OIL_TARGET_PCT else ("cell-bad" if oil_avg < OIL_BAD_PCT else "cell-warn")
        fl_ic = icons.consumable_icon_html("flask", 14, eager=True)
        fd_ic = icons.consumable_icon_html("food", 14, eager=True)
        ol_ic = icons.consumable_icon_html("oil", 14, eager=True)
        kv_items.append(
            '<div class="summary-kv-item summary-kv-wide tone-neutral">'
            '<a class="summary-label summary-jump boss-jump" href="#readiness-history" data-jump-target="readiness-history">Consumables →</a>'
            '<span class="summary-kv-val summary-inline-list">'
            f'<span class="summary-chip" title="Flask / Elixir uptime"><span class="icon-inline">{fl_ic}<span class="{elix_cls}">{elix_avg:.0f}%</span></span></span>'
            f'<span class="summary-chip" title="Food uptime"><span class="icon-inline">{fd_ic}<span class="{food_cls}">{food_avg:.0f}%</span></span></span>'
            f'<span class="summary-chip" title="Weapon Oil / Stone uptime"><span class="icon-inline">{ol_ic}<span class="{oil_cls}">{oil_avg:.0f}%</span></span></span>'
            "</span>"
            "</div>"
        )
    else:
        kv_items.append(
            '<div class="summary-kv-item summary-kv-wide tone-neutral">'
            '<span class="summary-label">Consumables</span>'
            '<span class="summary-kv-val">-</span>'
            "</div>"
        )

    card_summary = (
        '<div class="player-overview-card card-summary">'
        '<div class="overview-card-head">'
        '<span class="overview-card-title">Career Summary</span>'
        f'<span class="overview-card-meta muted">{bs.esc(date_span)}</span>'
        "</div>"
        f'<div class="summary-kv-grid">{"".join(kv_items)}</div>'
        "</div>"
    )

    # Card 2: Recommended Consumables (BiS & Budget) — full-width Row 2
    def _slot_career_metric(slot_key: str) -> tuple[float | None, str, int]:
        if not readiness_rows:
            return (None, "", 0)
        if slot_key in _ELIX_SLOTS:
            vals = [su[slot_key] for su in row_slot_uptimes if slot_key in su]
            if vals:
                return (_avg(vals), "avg", len(vals))
            return (elix_avg, "avg", len(readiness_rows))
        if slot_key == "food":
            return (food_avg, "avg", len(readiness_rows))
        if slot_key == "weapon_imbue":
            return (oil_avg, "avg", len(readiness_rows))
        if slot_key == "combat_potion":
            return (combat_pot_rate_pct, "raids", len(readiness_rows))
        if slot_key == "survival":
            return (survival_rate_pct, "raids", len(readiness_rows))
        return (None, "", 0)

    latest_r_row = readiness_rows[0] if readiness_rows else None
    latest_miss = str(latest_r_row["missing_consumes"] or "") if latest_r_row else ""
    base_cons_meta = bs.format_spec_name(p_spec) or p_sub.replace("_", " ").title()
    all_recs: list[tuple[dict[str, Any], float | None, str, int, bool]] = []
    latest_gap_cnt = 0
    avg_only_gap_cnt = 0
    for cr in consume_recs:
        skey = cr["slot_key"]
        pct, unit, n_raids = _slot_career_metric(skey)
        target_pct, _bad_pct = _slot_thresholds(skey)
        is_miss = _slot_missing_last_raid(skey, latest_miss, latest_r_row)
        is_avg_gap = pct is not None and pct < target_pct
        if is_miss:
            latest_gap_cnt += 1
        elif is_avg_gap:
            avg_only_gap_cnt += 1
        all_recs.append((cr, pct, unit, n_raids, is_miss))

    if readiness_rows and consume_recs:
        if latest_gap_cnt > 0 and avg_only_gap_cnt > 0:
            prefix = f"{latest_gap_cnt} latest · {avg_only_gap_cnt} avg gap{'s' if avg_only_gap_cnt != 1 else ''}"
        elif latest_gap_cnt > 0:
            prefix = f"{latest_gap_cnt} gap{'s' if latest_gap_cnt != 1 else ''}"
        elif avg_only_gap_cnt > 0:
            prefix = f"{avg_only_gap_cnt} avg gap{'s' if avg_only_gap_cnt != 1 else ''}"
        else:
            prefix = "All on target"
        cons_meta = f"{prefix} · {base_cons_meta}" if base_cons_meta else prefix
    else:
        cons_meta = base_cons_meta

    if not consume_recs:
        cons_body = '<p class="overview-empty muted">No consumable recommendations configured for this spec yet.</p>'
    else:
        c_rows_html = []
        any_miss_dot = False
        for cr, pct, unit, n_raids, is_miss in all_recs:
            skey = cr["slot_key"]
            target_pct, bad_pct = _slot_thresholds(skey)
            if is_miss:
                any_miss_dot = True
            miss_dot = (
                '<span class="consume-miss-dot" title="Missing or low uptime in latest raid" aria-label="Missing or low uptime in latest raid"></span>'
                if is_miss
                else ""
            )
            is_met = (pct is not None and pct > 80.0) and not is_miss
            avg_html = ""
            if pct is not None:
                if pct < bad_pct:
                    avg_cls = "cell-bad"
                elif pct < target_pct:
                    avg_cls = "cell-warn"
                else:
                    avg_cls = "text-kill"
                if unit == "raids":
                    avg_tip = f' title="Used in {pct:.0f}% of raids"'
                elif n_raids > 0 and n_raids != len(readiness_rows):
                    avg_tip = f' title="{pct:.0f}% avg uptime ({n_raids} raid{"s" if n_raids != 1 else ""})"'
                else:
                    avg_tip = f' title="{pct:.0f}% avg uptime"'
                avg_html = f'<span class="consume-slot-sep" aria-hidden="true">·</span><span class="consume-slot-avg {avg_cls}"{avg_tip}>{pct:.0f}%</span>'
            bis_cell = _fmt_rec_item_mini(cr["bis_name"], cr.get("bis_detail") or "")
            chp_cell = _fmt_rec_item_mini(cr["cheap_name"], cr.get("cheap_detail") or "")
            row_cls = ' class="consume-row-met"' if is_met else ""
            c_rows_html.append(
                f"<tr{row_cls}>"
                f'<td class="consume-mini-slot">{bs.esc(cr["slot_label"])}{avg_html}{miss_dot}</td>'
                f"<td>{bis_cell}</td>"
                f"<td>{chp_cell}</td>"
                "</tr>"
            )
        legend_html = (
            '<div class="consume-mini-legend muted"><span class="consume-miss-dot"></span> Missing or low uptime in latest raid</div>'
            if any_miss_dot
            else ""
        )
        cons_body = (
            '<div class="consume-mini-wrap">'
            '<table class="consume-mini-table">'
            '<thead><tr><th>Slot</th><th>BiS / Progression</th><th>Cheap / Budget</th></tr></thead>'
            f'<tbody>{"".join(c_rows_html)}</tbody>'
            f"</table></div>{legend_html}"
        )

    card_consumes = (
        '<div class="player-overview-card card-consumes">'
        '<div class="overview-card-head">'
        '<span class="overview-card-title">Recommended Consumables (BiS &amp; Budget)</span>'
        f'<span class="overview-card-meta muted">{bs.esc(cons_meta)}</span>'
        "</div>"
        f"{cons_body}"
        "</div>"
    )

    # Armory Gear & Upgrades analysis (always open below Row 2; replaces Gear & Enchants + Top Upgrades + collapsed Gear Diff)
    std_ench_done = max(0, 6 - int(readiness_rows[0]["missing_std_enchants_count"] or 0)) if readiness_rows else None
    no_preset_all = bool(diff_rows) and all(d["status"] == "No Preset" for d in diff_rows)
    if no_preset_all:
        all_ranked_upgrades: list[dict[str, Any]] = []
        sidegrade_slots: set[str] = set()
        sidegrade_info: dict[str, dict[str, Any]] = {}
    else:
        all_ranked_upgrades, sidegrade_slots, sidegrade_info = _analyze_gear_upgrades_detailed(conn, diff_rows, primary_role, p_sub, p_spec)
    all_upg_by_slot = {u["slot"]: u for u in all_ranked_upgrades}
    actionable_upg_cnt = len(all_ranked_upgrades)

    missing_ench_lines: list[str] = []

    def _render_armory_slot_from_diff(d: sqlite3.Row) -> str:
        slot_s = str(d["slot"] or "")
        st = str(d["status"] or "-")
        is_sidegrade = slot_s in sidegrade_slots and st == "Upgrade Available"
        if is_sidegrade:
            st = "Sidegrade"

        u_info = all_upg_by_slot.get(slot_s)
        sg_info = sidegrade_info.get(slot_s) if (not u_info and is_sidegrade) else None
        has_target_fallback = (
            not u_info
            and not is_sidegrade
            and bool(d["target_item_name"])
            and d["status"] in ("Upgrade Available", "Pre-BiS")
        )
        show_upgrade = bool(u_info or is_sidegrade or has_target_fallback)

        eq_id_d = int(d["equipped_item_id"] or 0)
        eq_nm_d = str(d["equipped_item_name"] or "")
        eq_ilvl_d = d["equipped_ilvl"]
        eq_e = str(d["equipped_enchant"] or "")
        rec_e = str(d["recommended_enchant"] or "")
        ench_ok = bool(d["enchant_ok"])

        if not ench_ok:
            if rec_e:
                missing_ench_lines.append(f"- [ ] {slot_s}: {rec_e}")
            else:
                missing_ench_lines.append(f"- [ ] {slot_s}: Enchant missing")

        # Equipped item icon + name + enchant sub-line
        if eq_nm_d or eq_id_d:
            eq_iid = icons.lookup_item_id(eq_id_d, eq_nm_d)
            eq_ic = icons.item_icon_html(
                item_id=eq_iid,
                name=eq_nm_d,
                slot=slot_s,
                size=32,
                quality=item_quality.get(eq_id_d),
                eager=True,
                title=None if eq_iid else f"{slot_s}: {eq_nm_d}",
            )
            miss_dot = '<span class="gear-miss-ench-dot" aria-label="Missing enchant"></span>' if not ench_ok else ""
            eq_icon_wrap = bs.render_wowhead_item_link(
                f"{eq_ic}{miss_dot}",
                eq_iid,
                cls="armory-icon-wrap item-link-icon",
                aria_label=eq_nm_d or slot_s,
                fallback_tag="span",
            )
            eq_name_link = bs.render_wowhead_item_link(
                f'<span class="armory-item-name">{bs.esc(eq_nm_d or "Empty")}</span>',
                eq_iid,
                cls="item-link",
                aria_label=eq_nm_d or slot_s,
                fallback_tag="span",
            )
            eq_ilvl_html = f'<span class="armory-ilvl muted">{eq_ilvl_d}</span>' if eq_ilvl_d else ""
        else:
            eq_icon_wrap = '<span class="armory-icon-wrap armory-icon-empty" aria-hidden="true"></span>'
            eq_name_link = '<span class="armory-item-name muted">Empty</span>'
            eq_ilvl_html = ""

        if not ench_ok:
            miss_lbl = "MISSING" if slot_s in _STD_ENCHANT_SLOTS else "MISSING (opt)"
            short_rec = _short_enchant_name(rec_e) if rec_e else ""
            ench_tip = f' title="Recommended: {bs.esc(rec_e)}"' if rec_e else ""
            rec_part = f": {bs.esc(short_rec)}" if short_rec else ""
            ench_sub = f'<span class="armory-ench armory-ench-miss"{ench_tip}>{bs.esc(miss_lbl)}{rec_part}</span>'
        elif eq_e:
            ench_sub = f'<span class="armory-ench armory-ench-ok" title="{bs.esc(eq_e)}">{bs.esc(eq_e)}</span>'
        elif st in ("2H Equipped", "2H / Optional"):
            ench_sub = '<span class="armory-ench muted">Optional (2H)</span>'
        else:
            ench_sub = ""

        eq_meta_sep = '<span class="armory-sub-sep" aria-hidden="true">·</span>' if ench_sub else ""
        equipped_html = (
            '<div class="armory-equipped">'
            f"{eq_icon_wrap}"
            '<div class="armory-item-text">'
            f'<div class="armory-item-line">{eq_name_link}{eq_ilvl_html}</div>'
            f'<div class="armory-sub-line"><span class="armory-slot-tag">{bs.esc(slot_s)}</span>{eq_meta_sep}{ench_sub}</div>'
            "</div>"
            "</div>"
        )

        # Tone class for left accent bar
        if u_info or (has_target_fallback and d["status"] == "Upgrade Available"):
            tone_cls = "is-upgrade"
        elif is_sidegrade:
            tone_cls = "is-sidegrade"
        elif st in ("BiS", "Above Pre-BiS"):
            tone_cls = "is-bis"
        elif st == "Pre-BiS":
            tone_cls = "is-prebis"
        else:
            tone_cls = "is-neutral"
        if not ench_ok:
            tone_cls = f"{tone_cls} is-miss-ench"

        if show_upgrade:
            tgt_id_d = int((u_info.get("target_item_id") if u_info else d["target_item_id"]) or 0)
            tgt_nm_d = str((u_info.get("target_name") if u_info else d["target_item_name"]) or "")
            tgt_ilvl_d = (u_info.get("target_ilvl") if u_info else d["target_ilvl"])
            if is_sidegrade:
                tier_lbl, tier_cls = "Sidegrade", "pill-neutral"
            elif u_info:
                tier_lbl = str(u_info["tier"])
                tier_cls = "pill-kill" if tier_lbl == "BiS" else "pill-ok"
            else:
                tier_lbl = "BiS" if (d["bis_item_id"] and tgt_id_d == int(d["bis_item_id"])) else "Pre-BiS"
                tier_cls = "pill-kill" if tier_lbl == "BiS" else "pill-ok"

            tgt_iid = icons.lookup_item_id(tgt_id_d, tgt_nm_d)
            tgt_ic = icons.item_icon_html(
                item_id=tgt_iid,
                name=tgt_nm_d,
                slot=slot_s,
                size=22,
                quality=item_quality.get(tgt_id_d),
                eager=True,
                title=None if tgt_iid else tgt_nm_d,
            )
            tgt_link = bs.render_wowhead_item_link(
                f'{tgt_ic}<strong class="armory-target-name">{bs.esc(tgt_nm_d)}</strong>',
                tgt_iid,
                cls="item-link icon-inline armory-target-link",
                aria_label=tgt_nm_d,
                fallback_tag="span",
            )
            tgt_ilvl_html = f'<span class="armory-ilvl muted">{tgt_ilvl_d}</span>' if tgt_ilvl_d else ""
            upg_block = (
                '<div class="armory-upgrade">'
                f'<div class="armory-item-line">{tgt_link}{tgt_ilvl_html}</div>'
                f'<div class="armory-sub-line"><span class="pill pill-mini {tier_cls}">{bs.esc(tier_lbl)}</span></div>'
                "</div>"
            )

            # Gain block (DPS % / role gain pill + short stat chips)
            gain_bits: list[str] = []
            gain_title = ""
            if u_info:
                shown_chips = list(u_info.get("chips") or [])
                if primary_role == "dps" and u_info.get("dps_pct") is not None:
                    if u_info.get("dps_source") == "wowsims":
                        sim_tip = str(u_info.get("sim_note") or f"Simulated via WoWSims Forever ({p_spec})")
                        gain_bits.append(
                            f'<span class="dps-gain-pill dps-gain-sim" title="{bs.esc(sim_tip)}">'
                            f'+{u_info["dps_pct"]:.1f}% DPS</span>'
                        )
                    else:
                        gain_bits.append(
                            f'<span class="dps-gain-pill" title="Estimated via WoWSims Forever {bs.esc(p_spec)} stat weights">'
                            f'~+{u_info["dps_pct"]:.1f}% DPS</span>'
                        )
                elif u_info.get("role_gain_lbl"):
                    gain_bits.append(f'<span class="role-gain-pill">{bs.esc(u_info["role_gain_lbl"])}</span>')
                    shown_chips = _dedupe_role_gain_chips(u_info["role_gain_lbl"], shown_chips)
                if u_info.get("prefix_lbl"):
                    gain_bits.append(f'<span class="muted upgrade-prefix">{bs.esc(u_info["prefix_lbl"])}</span>')
                for clbl, ccls, _imp in shown_chips[:4]:
                    gain_bits.append(f'<span class="stat-chip {ccls}">{bs.esc(clbl)}</span>')
                gain_title = str(u_info.get("title") or "")
                if primary_role == "dps" and u_info.get("dps_pct") is None and u_info.get("dps_source") != "wowsims" and ("Trinket" in slot_s or slot_s == "Ranged"):
                    note = "On-use/proc effect — DPS % requires full WoWSims sim"
                    gain_title = f"{gain_title} · {note}" if gain_title else note
            elif sg_info and sg_info.get("chips"):
                for clbl, ccls, _imp in sg_info["chips"][:4]:
                    gain_bits.append(f'<span class="stat-chip {ccls}">{bs.esc(clbl)}</span>')
                gain_title = str(sg_info.get("title") or "")
            else:
                ilvl_diff = int(tgt_ilvl_d or 0) - int(eq_ilvl_d or 0)
                if ilvl_diff > 0:
                    gain_bits.append(f'<span class="stat-chip stat-meta">+{ilvl_diff} iLvl</span>')
                if slot_s == "Ranged":
                    gain_bits.append('<span class="stat-chip stat-meta">Relic / Proc</span>')
                elif "Trinket" in slot_s:
                    gain_bits.append('<span class="stat-chip stat-meta">Proc / Use</span>')
                    gain_title = "On-use/proc effect — DPS % requires full WoWSims sim"

            gain_tip_attr = f' title="{bs.esc(gain_title)}"' if gain_title else ""
            gain_block = f'<div class="armory-gain"{gain_tip_attr}>{"".join(gain_bits)}</div>'
            arrow_cls = "armory-arrow is-muted" if is_sidegrade else "armory-arrow"
            return (
                f'<div class="armory-slot-row has-upgrade {tone_cls}">'
                f"{equipped_html}"
                f'<span class="{arrow_cls}" aria-hidden="true">→</span>'
                f"{upg_block}"
                f"{gain_block}"
                "</div>"
            )

        st_cls_map = {
            "BiS": "pill-kill",
            "Pre-BiS": "pill-ok",
            "Above Pre-BiS": "pill-ok",
            "2H Equipped": "pill-neutral",
            "2H / Optional": "pill-neutral",
        }
        status_end = (
            f'<div class="armory-status-end">{bs.render_badge(st, st_cls_map.get(st, "pill-neutral"))}</div>'
            if (st and st not in ("-", "No Preset"))
            else ""
        )
        return (
            f'<div class="armory-slot-row {tone_cls}">'
            f"{equipped_html}"
            f"{status_end}"
            "</div>"
        )

    def _render_armory_slot_from_gear(gr: sqlite3.Row) -> str:
        slot_s = str(gr["slot"] or "")
        eq_id = int(gr["item_id"] or 0)
        eq_nm = str(gr["item_name"] or "")
        eq_e = str(gr["enchant_name"] or "")
        miss = bool(gr["enchant_missing"])
        iid = icons.lookup_item_id(eq_id, eq_nm)
        ic = icons.item_icon_html(
            item_id=iid,
            name=eq_nm,
            slot=slot_s,
            size=32,
            quality=gr["quality"],
            eager=True,
            title=None if iid else f"{slot_s}: {eq_nm}",
        )
        miss_dot = '<span class="gear-miss-ench-dot" aria-label="Missing enchant"></span>' if miss else ""
        icon_wrap = bs.render_wowhead_item_link(
            f"{ic}{miss_dot}",
            iid,
            cls="armory-icon-wrap item-link-icon",
            aria_label=eq_nm or slot_s,
            fallback_tag="span",
        )
        name_link = bs.render_wowhead_item_link(
            f'<span class="armory-item-name">{bs.esc(eq_nm or "Empty")}</span>',
            iid,
            cls="item-link",
            aria_label=eq_nm or slot_s,
            fallback_tag="span",
        )
        ilvl_html = f'<span class="armory-ilvl muted">{gr["ilvl"]}</span>' if gr["ilvl"] else ""
        if miss:
            ench_sub = '<span class="armory-ench armory-ench-miss">MISSING</span>'
        elif eq_e:
            ench_sub = f'<span class="armory-ench armory-ench-ok" title="{bs.esc(eq_e)}">{bs.esc(eq_e)}</span>'
        else:
            ench_sub = ""
        sep = '<span class="armory-sub-sep" aria-hidden="true">·</span>' if ench_sub else ""
        tone_cls = "is-neutral is-miss-ench" if miss else "is-neutral"
        return (
            f'<div class="armory-slot-row {tone_cls}">'
            '<div class="armory-equipped">'
            f"{icon_wrap}"
            '<div class="armory-item-text">'
            f'<div class="armory-item-line">{name_link}{ilvl_html}</div>'
            f'<div class="armory-sub-line"><span class="armory-slot-tag">{bs.esc(slot_s)}</span>{sep}{ench_sub}</div>'
            "</div>"
            "</div>"
            "</div>"
        )

    armory_section_html = ""
    if diff_rows:
        diff_by_slot = {str(d["slot"] or ""): d for d in diff_rows}
        bis_cnt = sum(1 for d in diff_rows if d["status"] == "BiS")
        pre_cnt = sum(1 for d in diff_rows if d["status"] == "Pre-BiS")
        above_pre_cnt = sum(1 for d in diff_rows if d["status"] == "Above Pre-BiS")
        miss_ench_slots_diff = [str(d["slot"]) for d in diff_rows if not d["enchant_ok"]]

        left_rows_html = [_render_armory_slot_from_diff(diff_by_slot[s]) for s in _ARMORY_LEFT_SLOTS if s in diff_by_slot]
        right_armor_html = [_render_armory_slot_from_diff(diff_by_slot[s]) for s in _ARMORY_RIGHT_ARMOR_SLOTS if s in diff_by_slot]
        right_jewelry_html = [_render_armory_slot_from_diff(diff_by_slot[s]) for s in _ARMORY_RIGHT_JEWELRY_SLOTS if s in diff_by_slot]
        weapon_rows_html = [_render_armory_slot_from_diff(diff_by_slot[s]) for s in _ARMORY_WEAPON_SLOTS if s in diff_by_slot]

        known_armory_slots = set(_ARMORY_LEFT_SLOTS) | set(_ARMORY_RIGHT_ARMOR_SLOTS) | set(_ARMORY_RIGHT_JEWELRY_SLOTS) | set(_ARMORY_WEAPON_SLOTS)
        for d in diff_rows:
            sl_extra = str(d["slot"] or "")
            if sl_extra and sl_extra not in known_armory_slots:
                weapon_rows_html.append(_render_armory_slot_from_diff(d))

        # Copyable shopping list (enchants + missing or below-target consumes from latest raid)
        shop_lines: list[str] = [f"Shopping List — {player_name} ({diff_rows[0]['spec']})"]
        if missing_ench_lines:
            shop_lines.append("Enchants:")
            shop_lines.extend(missing_ench_lines)
        rec_by_slot = {cr["slot_key"]: cr for cr in consume_recs}
        shop_con_lines: list[str] = []
        seen_slots: set[str] = set()
        if readiness_rows:
            lr = readiness_rows[0]
            has_per_slot_elix = any(sk in latest_slot_ups for sk in _ELIX_SLOTS)
            if lr["missing_consumes"]:
                for mc in str(lr["missing_consumes"]).split("; "):
                    mc_clean = mc.strip()
                    if not mc_clean:
                        continue
                    ml = mc_clean.lower()
                    skey = ""
                    if "flask" in ml or "elixir" in ml:
                        if has_per_slot_elix:
                            continue
                        skey = "elixir_primary"
                    elif "food" in ml:
                        skey = "food"
                    elif "weapon" in ml or "oil" in ml or "stone" in ml:
                        skey = "weapon_imbue"
                    elif "combat" in ml or "pot" in ml or "rune" in ml or "hs" in ml:
                        skey = "combat_potion"
                    slot_match = rec_by_slot.get(skey) if skey else None
                    if slot_match and skey not in seen_slots:
                        seen_slots.add(skey)
                        bis_s = f"{slot_match['bis_name']} ({slot_match['bis_detail']})" if slot_match.get("bis_detail") else slot_match["bis_name"]
                        if slot_match.get("cheap_name"):
                            chp_s = f"{slot_match['cheap_name']} ({slot_match['cheap_detail']})" if slot_match.get("cheap_detail") else slot_match["cheap_name"]
                            shop_con_lines.append(f"- [ ] {slot_match['slot_label']}: {bis_s} [budget: {chp_s}]")
                        else:
                            shop_con_lines.append(f"- [ ] {slot_match['slot_label']}: {bis_s}")
                    elif not skey:
                        shop_con_lines.append(f"- [ ] {mc_clean}")
            if has_per_slot_elix:
                for skey in _ELIX_SLOTS:
                    if skey not in latest_slot_ups or skey in seen_slots:
                        continue
                    pct_v = latest_slot_ups[skey]
                    if pct_v < ELIX_TARGET_PCT:
                        seen_slots.add(skey)
                        slot_match = rec_by_slot.get(skey)
                        if slot_match:
                            bis_s = f"{slot_match['bis_name']} ({slot_match['bis_detail']})" if slot_match.get("bis_detail") else slot_match["bis_name"]
                            if slot_match.get("cheap_name"):
                                chp_s = f"{slot_match['cheap_name']} ({slot_match['cheap_detail']})" if slot_match.get("cheap_detail") else slot_match["cheap_name"]
                                shop_con_lines.append(f"- [ ] {slot_match['slot_label']} ({pct_v:.0f}% last raid): {bis_s} [budget: {chp_s}]")
                            else:
                                shop_con_lines.append(f"- [ ] {slot_match['slot_label']} ({pct_v:.0f}% last raid): {bis_s}")
                        else:
                            shop_con_lines.append(f"- [ ] {skey} ({pct_v:.0f}% last raid)")
            else:
                pct_v = float(lr["elixir_uptime_pct"] or 0.0)
                if pct_v < ELIX_TARGET_PCT and "elixir_primary" not in seen_slots:
                    seen_slots.add("elixir_primary")
                    slot_match = rec_by_slot.get("elixir_primary")
                    if slot_match:
                        bis_s = f"{slot_match['bis_name']} ({slot_match['bis_detail']})" if slot_match.get("bis_detail") else slot_match["bis_name"]
                        shop_con_lines.append(f"- [ ] {slot_match['slot_label']} ({pct_v:.0f}% last raid): {bis_s}")
                    else:
                        shop_con_lines.append(f"- [ ] Flask/Elixir ({pct_v:.0f}% last raid)")
            for skey, col, lbl, target_pct in (
                ("food", "food_uptime_pct", "Food", FOOD_TARGET_PCT),
                ("weapon_imbue", "weapon_enchant_pct", "Weapon Oil/Stone", OIL_TARGET_PCT),
            ):
                pct_v = float(lr[col] or 0.0)
                if pct_v < target_pct and skey not in seen_slots:
                    seen_slots.add(skey)
                    slot_match = rec_by_slot.get(skey)
                    if slot_match:
                        bis_s = f"{slot_match['bis_name']} ({slot_match['bis_detail']})" if slot_match.get("bis_detail") else slot_match["bis_name"]
                        shop_con_lines.append(f"- [ ] {slot_match['slot_label']} ({pct_v:.0f}% last raid): {bis_s}")
                    else:
                        shop_con_lines.append(f"- [ ] {lbl} ({pct_v:.0f}% last raid)")
            lr_has_pot, lr_has_surv = _parse_combat_consume_cats(lr["combat_consumes"])
            for skey, is_ok, lbl in (
                ("combat_potion", lr_has_pot, "Combat Potion"),
                ("survival", lr_has_surv, "Survival (Healthstone / Healing Pot)"),
            ):
                if not is_ok and skey not in seen_slots:
                    seen_slots.add(skey)
                    slot_match = rec_by_slot.get(skey)
                    if slot_match:
                        bis_s = f"{slot_match['bis_name']} ({slot_match['bis_detail']})" if slot_match.get("bis_detail") else slot_match["bis_name"]
                        shop_con_lines.append(f"- [ ] {slot_match['slot_label']} (0 used last raid): {bis_s}")
                    else:
                        shop_con_lines.append(f"- [ ] {lbl} (0 used last raid)")
        if shop_con_lines:
            shop_lines.append("Consumables (missing or below target in latest raid):")
            shop_lines.extend(shop_con_lines)

        checklist_html = ""
        shop_item_cnt = len(missing_ench_lines) + len(shop_con_lines)
        if len(shop_lines) > 1:
            checklist_txt = "\n".join(shop_lines)
            checklist_html = (
                '<div class="checklist-card armory-checklist">'
                '<details class="armory-shop-details">'
                '<summary class="armory-shop-summary">'
                '<span class="chev" aria-hidden="true"></span>'
                '<span class="checklist-title">Enchant &amp; Consumable Shopping List</span>'
                f'{bs.render_badge(f"{shop_item_cnt} item" if shop_item_cnt == 1 else f"{shop_item_cnt} items", "pill-neutral")}'
                "</summary>"
                f'<pre class="checklist-pre">{bs.esc(checklist_txt)}</pre>'
                "</details>"
                '<button type="button" class="btn btn-sm btn-copy-checklist">Copy Checklist</button>'
                "</div>"
            )

        ench_badge = ""
        if std_ench_done is not None:
            if std_ench_done == 6 and not miss_ench_slots_diff:
                ench_badge = bs.render_badge("6/6 Std Ench", "pill-kill")
            elif std_ench_done == 6 and miss_ench_slots_diff:
                short_miss = ", ".join(miss_ench_slots_diff[:2]) + (f" +{len(miss_ench_slots_diff) - 2}" if len(miss_ench_slots_diff) > 2 else "")
                ench_badge = bs.render_badge(f"6/6 Std · miss {short_miss}", "pill-med")
            else:
                ench_badge = bs.render_badge(f"{std_ench_done}/6 Std Ench", "pill-high" if std_ench_done <= 4 else "pill-med")

        if no_preset_all:
            spec_lbl = bs.format_spec_name(p_spec) or p_spec or "this spec"
            armory_badges = bs.render_badge("No WoWSims Preset", "pill-neutral") + ench_badge
            armory_notice = f'<div class="armory-notice muted">No WoWSims preset for {bs.esc(spec_lbl)} yet.</div>'
        else:
            armory_badges = (
                (bs.render_badge(f"{bis_cnt} BiS", "pill-kill") if bis_cnt else "")
                + (bs.render_badge(f"{pre_cnt} Pre-BiS", "pill-ok") if pre_cnt else "")
                + (bs.render_badge(f"{above_pre_cnt} Above Pre-BiS", "pill-ok") if above_pre_cnt else "")
                + bs.render_badge(f"{actionable_upg_cnt} Upgrade{'s' if actionable_upg_cnt != 1 else ''}", "pill-med" if actionable_upg_cnt else "pill-neutral")
                + (bs.render_badge(f"{len(sidegrade_slots)} Sidegrade{'s' if len(sidegrade_slots) != 1 else ''}", "pill-neutral") if sidegrade_slots else "")
                + ench_badge
            )
            armory_notice = ""

        right_sep = '<div class="armory-group-divider" aria-hidden="true"></div>' if (right_armor_html and right_jewelry_html) else ""
        wep_cols_cls = f"cols-{min(3, max(1, len(weapon_rows_html)))}"
        weapons_html = (
            f'<div class="armory-weapons-row {wep_cols_cls}">{"".join(weapon_rows_html)}</div>'
            if weapon_rows_html
            else ""
        )
        armory_section_html = (
            '<section class="player-overview-card player-armory-panel" id="gear-bis-diff" aria-label="Gear and upgrades">'
            '<div class="overview-card-head armory-head">'
            '<span class="overview-card-title">Gear &amp; Upgrades</span>'
            f'<span class="badge-group armory-badges">{armory_badges}</span>'
            "</div>"
            f"{armory_notice}"
            '<div class="armory-grid">'
            f'<div class="armory-col armory-col-left">{"".join(left_rows_html)}</div>'
            f'<div class="armory-col armory-col-right">{"".join(right_armor_html)}{right_sep}{"".join(right_jewelry_html)}</div>'
            "</div>"
            f"{weapons_html}"
            f"{checklist_html}"
            "</section>"
        )
    elif latest_gear_rows:
        gear_by_slot = {str(gr["slot"] or ""): gr for gr in latest_gear_rows}
        left_rows_html = [_render_armory_slot_from_gear(gear_by_slot[s]) for s in _ARMORY_LEFT_SLOTS if s in gear_by_slot]
        right_armor_html = [_render_armory_slot_from_gear(gear_by_slot[s]) for s in _ARMORY_RIGHT_ARMOR_SLOTS if s in gear_by_slot]
        right_jewelry_html = [_render_armory_slot_from_gear(gear_by_slot[s]) for s in _ARMORY_RIGHT_JEWELRY_SLOTS if s in gear_by_slot]
        weapon_rows_html = [_render_armory_slot_from_gear(gear_by_slot[s]) for s in _ARMORY_WEAPON_SLOTS if s in gear_by_slot]
        ench_badge = bs.render_badge(f"{std_ench_done}/6 Std Ench", "pill-kill" if std_ench_done == 6 else "pill-med") if std_ench_done is not None else ""
        right_sep = '<div class="armory-group-divider" aria-hidden="true"></div>' if (right_armor_html and right_jewelry_html) else ""
        wep_cols_cls = f"cols-{min(3, max(1, len(weapon_rows_html)))}"
        weapons_html = (
            f'<div class="armory-weapons-row {wep_cols_cls}">{"".join(weapon_rows_html)}</div>'
            if weapon_rows_html
            else ""
        )
        armory_section_html = (
            '<section class="player-overview-card player-armory-panel" id="gear-bis-diff" aria-label="Equipped gear">'
            '<div class="overview-card-head armory-head">'
            '<span class="overview-card-title">Gear &amp; Upgrades</span>'
            f'<span class="badge-group armory-badges">{ench_badge}</span>'
            "</div>"
            '<div class="armory-grid">'
            f'<div class="armory-col armory-col-left">{"".join(left_rows_html)}</div>'
            f'<div class="armory-col armory-col-right">{"".join(right_armor_html)}{right_sep}{"".join(right_jewelry_html)}</div>'
            "</div>"
            f"{weapons_html}"
            "</section>"
        )
    else:
        armory_section_html = (
            '<section class="player-overview-card player-armory-panel" id="gear-bis-diff" aria-label="Gear and upgrades">'
            '<div class="overview-card-head armory-head">'
            '<span class="overview-card-title">Gear &amp; Upgrades</span>'
            "</div>"
            '<p class="overview-empty muted">No logged gear snapshot yet.</p>'
            "</section>"
        )

    # Intro card section above all cards: Raid Shoutouts + Last Raid Action Items (same height)
    card_shoutouts = ""
    if mvp_rows:
        grouped_mvps: dict[str, list[sqlite3.Row]] = {}
        for m in mvp_rows:
            grouped_mvps.setdefault(str(m["award"] or "MVP"), []).append(m)
        sh_rows: list[str] = []
        for award_lbl, m_list in grouped_mvps.items():
            latest_m = m_list[0]
            cnt = len(m_list)
            cnt_badge = f' {bs.render_badge(f"×{cnt}", "pill-gold")}' if cnt > 1 else ""
            z_short = (latest_m["zone"] or "").replace(" Summit", "").replace("The ", "")
            r_href = f'../reports/{bs.esc(latest_m["report_slug"])}.html'
            r_lbl = f'{latest_m["raid_date"]} · {z_short}' if z_short else str(latest_m["raid_date"] or "")
            detail_s = str(latest_m["detail"] or "").strip()
            detail_html = f'<div class="shoutout-detail muted">{bs.esc(detail_s)}</div>' if detail_s else ""
            sh_rows.append(
                '<div class="shoutout-row">'
                '<div class="shoutout-row-top">'
                f'<span class="shoutout-award"><strong>{bs.esc(award_lbl)}</strong>{cnt_badge}</span>'
                f'<a class="overview-card-link nowrap" href="{r_href}">{bs.esc(r_lbl)}</a>'
                "</div>"
                f"{detail_html}"
                "</div>"
            )
        mvp_cnt_lbl = f'{len(mvp_rows)} MVP{"s" if len(mvp_rows) != 1 else ""}'
        card_shoutouts = (
            '<div class="player-overview-card card-shoutouts">'
            '<div class="overview-card-head">'
            '<span class="overview-card-title">Raid Shoutouts</span>'
            f'<span class="overview-card-meta muted">{bs.esc(mvp_cnt_lbl)}</span>'
            "</div>"
            f'<div class="shoutout-list">{"".join(sh_rows)}</div>'
            "</div>"
        )

    latest_report_code = rp_rows[0]["report_code"] if rp_rows else None
    last_action = None
    if action_rows:
        if latest_report_code:
            for a in action_rows:
                if a["report_code"] == latest_report_code:
                    last_action = a
                    break
        else:
            last_action = action_rows[0]

    card_last_actions = ""
    if last_action is not None:
        la_gaps = _loads(last_action["gaps_json"], [])
        non_clean = [
            g for g in la_gaps
            if (g.get("kind") or "").lower() != "clean" and (g.get("text") or "").strip()
        ]
        is_clean, _la_tone, _la_rank, (la_pill_lbl, la_pill_cls) = bs._classify_player_action(la_gaps)
        z_short = (last_action["zone"] or "").replace(" Summit", "").replace("The ", "")
        la_href = f'../reports/{bs.esc(last_action["report_slug"])}.html'
        la_lbl = f'{last_action["raid_date"]} · {z_short}' if z_short else str(last_action["raid_date"] or "")
        la_head_right = (
            '<span class="intro-card-head-right">'
            f'<a class="overview-card-link nowrap" href="{la_href}">{bs.esc(la_lbl)}</a>'
            f'{bs.render_badge(la_pill_lbl, la_pill_cls)}'
            "</span>"
        )
        if is_clean:
            la_body = (
                '<div class="player-action-clean">'
                '<span class="text-kill">Clean / consistent</span>'
                '<span class="muted"> · Keep current routine</span>'
                "</div>"
            )
        else:
            shown_gaps = non_clean[:4]
            extra_gaps = non_clean[4:]
            gap_rows_html = "".join(
                bs._render_action_gap_row(g, icons, player_role=last_action["role"] or primary_role)
                for g in shown_gaps
            )
            if extra_gaps:
                extra_tip = "; ".join(str(g.get("text") or "").strip() for g in extra_gaps)
                gap_rows_html += (
                    f'<div class="action-gap-more muted" title="{bs.esc(extra_tip)}">'
                    f'+{len(extra_gaps)} more: {bs.esc(str(extra_gaps[0].get("text") or "").strip())}'
                    "</div>"
                )
            fix_raw = str(last_action["fix_text"] or "").strip()
            fix_clean = fix_raw.replace(">=", "≥").replace("<=", "≤").rstrip(".")
            fix_inner = bs.inject_ability_icons_html(fix_clean, icons, size=13) if fix_clean else '<span class="muted">-</span>'
            fix_html = (
                '<div class="action-fix">'
                '<span class="action-fix-arrow" aria-hidden="true">→</span>'
                f"<span>{fix_inner}</span>"
                "</div>"
            )
            la_body = f'<div class="action-gaps">{gap_rows_html}</div>{fix_html}'
        card_last_actions = (
            '<div class="player-overview-card card-last-actions">'
            '<div class="overview-card-head">'
            '<span class="overview-card-title">Last Raid Action Items</span>'
            f"{la_head_right}"
            "</div>"
            f"{la_body}"
            "</div>"
        )

    sections: list[str] = []
    # Row 1: Career Summary (first) + Raid Shoutouts (same width as Summary) + Last Raid Action Items
    if card_shoutouts and card_last_actions:
        intro_cls = "player-intro-grid has-all-3"
    elif card_last_actions:
        intro_cls = "player-intro-grid has-summary-actions"
    elif card_shoutouts:
        intro_cls = "player-intro-grid has-2-eq"
    else:
        intro_cls = "player-intro-grid is-single"
    sections.append(
        f'<section class="{intro_cls}" aria-label="Career summary, raid shoutouts, and last raid action items">'
        f"{card_summary}{card_shoutouts}{card_last_actions}"
        f"</section>"
    )

    # Row 2: Full-width Recommended Consumables card
    sections.append(
        f'<section class="player-consumes-section" aria-label="Recommended consumables">'
        f"{card_consumes}"
        f"</section>"
    )

    # Section 3 (always open): WoW Armory Gear & Upgrades panel
    sections.append(armory_section_html)

    # 1. Linked Audits & Coaching Notes
    if audits or annotations:
        ac_parts: list[str] = []
        if audits:
            a_cards = []
            for a in audits:
                klbl = bs.AUDIT_KIND_LABELS.get(a["kind"], "Audit")
                b_ic = icons.boss_icon_html(a["boss_name"] or "", 18, encounter_id=a["encounter_id"])
                a_cards.append(
                    f'<a class="audit-row zone-audit" href="../reports/{bs.esc(a["slug"])}.html">'
                    f'<span class="pill pill-med">{bs.esc(klbl)}</span>'
                    f"{b_ic}"
                    f'<span class="audit-title">{bs.esc(bs._strip_audit_trailing_date(a["title"] or "", a["audit_date"] or ""))}</span>'
                    f'<span class="audit-date">{bs.esc(a["audit_date"] or "")}</span>'
                    f"</a>"
                )
            ac_parts.append(f'<div class="audit-list">{"".join(a_cards)}</div>')
        if annotations:
            ann_cards = []
            for an in annotations:
                tag = (an["tag"] or "note").lower()
                tlbl = bs.ANNOTATION_TAG_LABELS.get(tag, tag.capitalize())
                rlink = f'<a class="meta-chip" href="../reports/{bs.esc(an["report_slug"])}.html">{bs.esc(an["raid_date"])} {bs.esc(an["zone"])}</a>'
                ann_cards.append(
                    f'<div class="annotation-card tag-{bs.esc(tag)}">'
                    f'<div class="annotation-head">'
                    f'<span class="pill pill-ann-{bs.esc(tag)}">{bs.esc(tlbl)}</span>'
                    f'<strong class="annotation-title">{bs.esc(an["title"])}</strong>'
                    f"{rlink}"
                    f'<span class="annotation-author muted">{bs.esc(an["author"] or "")}</span>'
                    f"</div>"
                    f'<p class="annotation-body">{bs.esc(an["body"])}</p>'
                    f"</div>"
                )
            ac_parts.append(f'<div class="annotation-stack">{"".join(ann_cards)}</div>')
        ac_cnt = len(audits) + len(annotations)
        sections.append(
            f'<details class="report-section kind-priorities" id="player-audits" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Audits &amp; Coaching Notes</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{ac_cnt} " + ("item" if ac_cnt == 1 else "items"), "pill-gold")}</span></summary>'
            f'<div class="section-body">{"".join(ac_parts)}</div>'
            f"</details>"
        )

    # 2. Boss Performance History & Personal Bests
    if perf_rows:
        is_healer_primary = (primary_role == "healer") and all(r["role"] == "healer" for r in perf_rows)
        has_any_heal = any(r["role"] == "healer" for r in perf_rows)

        # Personal Bests per Boss
        pb_map: dict[int, dict[str, Any]] = {}
        for p in perf_rows:
            eid = int(p["encounter_id"])
            pb = pb_map.setdefault(
                eid,
                {
                    "eid": eid,
                    "name": p["encounter_name"] or f"Encounter {eid}",
                    "raids": 0,
                    "kills": 0,
                    "best_dps": 0.0,
                    "best_hps": 0.0,
                    "best_rank": None,
                    "best_bench": None,
                    "acts": [],
                    "early_d": 0,
                    "avoid": 0,
                },
            )
            pb["raids"] += 1
            if p["best_kill"]:
                pb["kills"] += 1
            if (p["best_dps"] or 0) > pb["best_dps"]:
                pb["best_dps"] = float(p["best_dps"] or 0)
            if (p["best_hps"] or 0) > pb["best_hps"]:
                pb["best_hps"] = float(p["best_hps"] or 0)
            if p["rank_pct"] is not None:
                pb["best_rank"] = max(pb["best_rank"], int(p["rank_pct"])) if pb["best_rank"] is not None else int(p["rank_pct"])
            if p["bench_pct"] is not None:
                pb["best_bench"] = max(pb["best_bench"], float(p["bench_pct"])) if pb["best_bench"] is not None else float(p["bench_pct"])
            if p["active_pct"] is not None:
                pb["acts"].append(float(p["active_pct"]))
            pb["early_d"] += int(p["early_deaths"] or 0)
            pb["avoid"] += int(p["avoidable_dmg"] or 0)

        pb_trs: list[str] = []
        for idx, pb in enumerate(sorted(pb_map.values(), key=lambda x: (-x["raids"], x["name"].lower()))):
            eid = pb["eid"]
            bslug = boss_slugs.get(eid)
            b_ic = icons.boss_icon_html(pb["name"], 18, encounter_id=eid, eager=(idx < 15))
            b_cell = (
                f'<span class="icon-inline">{b_ic}<a class="boss-jump" href="../bosses/{bs.esc(bslug)}.html">{bs.esc(pb["name"])}</a></span>'
                if bslug
                else f'<span class="icon-inline">{b_ic}<span>{bs.esc(pb["name"])}</span></span>'
            )
            p_html, p_sort = _player_parse_badge(pb["best_rank"], None, pb["best_bench"])
            a_avg = _avg(pb["acts"])
            metric_val = pb["best_hps"] if is_healer_primary else pb["best_dps"]
            pb_trs.append(bs.tr_row([
                bs.td(b_cell, "left", "cell-boss", sort_val=pb["name"].lower()),
                bs.td(f"{pb['kills']}/{pb['raids']}", "right", sort_val=pb["raids"]),
                bs.td(p_html, "right", sort_val=p_sort),
                bs.td(f"{metric_val:.0f}" if metric_val > 0 else "-", "right", sort_val=metric_val),
                bs.td(f"{a_avg:.0f}%" if a_avg is not None else "-", "right", sort_val=a_avg or 0),
                bs.td(str(pb["early_d"]), "right", "cell-warn" if pb["early_d"] > 0 else "", sort_val=pb["early_d"]),
                bs.td(bs.fmt_num(pb["avoid"]) if pb["avoid"] > 0 else '<span class="muted">0</span>', "right", sort_val=pb["avoid"]),
            ]))

        pb_metric_hdr = "Best HPS" if is_healer_primary else "Best DPS"
        pb_tbl = bs.render_data_table(
            [
                ("Boss", "left"), ("Kills/Raids", "right"), ("Best Parse", "right"),
                (pb_metric_hdr, "right"), ("Avg Active%", "right"), ("Early D", "right"), ("Avoidable Dmg", "right"),
            ],
            pb_trs,
        )

        # Chronological Encounter Log
        eh_trs: list[str] = []
        for p in perf_rows:
            eid = int(p["encounter_id"])
            bname = p["encounter_name"] or f"Encounter {eid}"
            bslug = boss_slugs.get(eid)
            b_ic = icons.boss_icon_html(bname, 16, encounter_id=eid)
            b_cell = (
                f'<span class="icon-inline">{b_ic}<a class="boss-jump" href="../bosses/{bs.esc(bslug)}.html">{bs.esc(bname)}</a></span>'
                if bslug
                else f'<span class="icon-inline">{b_ic}<span>{bs.esc(bname)}</span></span>'
            )

            anchor = bs.slugify(bname) if p["is_deep_dive"] else f"farm-boss-{bs.slugify(bname)}"
            raid_href = f"../reports/{p['report_slug']}.html#{anchor}"
            raid_cell = bs.stack_html([
                (f'<a href="{bs.esc(raid_href)}">{bs.esc(p["raid_date"])}</a>', ""),
                (bs.esc(p["zone"] or ""), "cell-sub"),
            ])

            if p["best_kill"]:
                res_html = bs.render_badge("KILL", "pill-kill")
                res_sort = 0.0
            else:
                pct = p["best_hp_left_pct"]
                res_html = bs.render_badge(f"{pct:.2f}% left" if pct is not None else "wipe", "pill-pct-left")
                res_sort = float(pct) if pct is not None else 100.0

            p_html, p_sort = _player_parse_badge(p["rank_pct"], p["bracket_pct"], p["bench_pct"])
            act_s = f"{p['active_pct']:.0f}%" if p["active_pct"] is not None else "-"
            if p["alive_pct"] is not None:
                act_s += f" ({p['alive_pct']:.0f}%)"

            if p["role"] == "healer":
                out_txt = f"{p['best_hps']:.0f} HPS" if p["best_hps"] is not None else "-"
                out_sub = f"OH {p['overheal_pct']:.0f}% · {p['dispels'] or 0} disp" if p["overheal_pct"] is not None else ""
                out_sort = float(p["best_hps"] or 0)
            else:
                out_txt = f"{p['best_dps']:.0f} DPS" if p["best_dps"] is not None else "-"
                out_sub = f"Boss {p['boss_dps']:.0f} / Add {p['add_dps']:.0f}" if (p["add_dps"] or 0) > 0 else ""
                out_sort = float(p["best_dps"] or 0)
            out_html = bs.stack_html([(f"<strong>{bs.esc(out_txt)}</strong>", "")] + ([(bs.esc(out_sub), "cell-sub")] if out_sub else []))
            flags_html = bs.stack_html([(bs.esc(f), "") for f in (p["flags"] or "").split("; ") if f]) if p["flags"] else '<span class="muted">-</span>'

            eh_trs.append(bs.tr_row([
                bs.td(raid_cell, "left", sort_val=p["raid_date"] or ""),
                bs.td(b_cell, "left", "cell-boss", sort_val=bname.lower()),
                bs.td(bs.render_spec_cell(p["spec"], p["class"], icons), "left"),
                bs.td(res_html, "left", sort_val=res_sort),
                bs.td(p_html, "right", sort_val=p_sort),
                bs.td(out_html, "right", sort_val=out_sort),
                bs.td(act_s, "right", sort_val=p["active_pct"] or 0),
                bs.td(f"{p['cpm']:.1f}" if p["cpm"] is not None else "-", "right", sort_val=p["cpm"] or 0),
                bs.td(f"{p['early_deaths'] or 0}/{p['deaths'] or 0}", "right", "cell-warn" if (p["early_deaths"] or 0) > 0 else "", sort_val=p["early_deaths"] or 0),
                bs.td(bs.fmt_num(p["avoidable_dmg"]) if (p["avoidable_dmg"] or 0) > 0 else '<span class="muted">0</span>', "right", sort_val=p["avoidable_dmg"] or 0),
                bs.td(flags_html, "left"),
            ]))

        out_hdr = "HPS (OH%)" if is_healer_primary else ("DPS / HPS" if has_any_heal else "Best DPS")
        eh_tbl = bs.render_data_table(
            [
                ("Raid", "left"), ("Boss", "left"), ("Spec", "left"), ("Result", "left"),
                ("Parse", "right"), (out_hdr, "right"), ("Active (Alive)", "right"),
                ("CPM", "right"), ("Early/Tot D", "right"), ("Avoid Dmg", "right"), ("Notes", "left"),
            ],
            eh_trs,
        )

        perf_body = (
            '<h4 class="sub-banner">Personal Bests by Boss</h4>'
            + pb_tbl
            + '<h4 class="sub-banner">All Logged Boss Encounters</h4>'
            + eh_tbl
        )
        sections.append(
            f'<details class="report-section kind-scorecard" id="boss-performance" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Boss Performance Progression</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(pb_map)} bosses · {len(perf_rows)} logs", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{perf_body}</div>'
            f"</details>"
        )

    # 3. Readiness, Enchants & Consumables History (appended at bottom of all sections)
    readiness_section_html = ""
    if readiness_rows:
        r_trs: list[str] = []
        has_miss_best = False
        latest_missing_ench_slots = [str(d["slot"]) for d in diff_rows if not d["enchant_ok"]]
        for r_idx, r in enumerate(readiness_rows):
            z_ic = icons.zone_icon_html(r["zone"] or "", 15, zone_id=r["zone_id"])
            raid_cell = bs.stack_html([
                (f'<span class="icon-inline">{z_ic}<a href="../reports/{bs.esc(r["report_slug"])}.html">{bs.esc(r["raid_date"])}</a></span>', ""),
                (bs.esc(r["zone"] or ""), "cell-sub"),
            ])
            miss_n = int(r["missing_std_enchants_count"] or 0)
            done = max(0, 6 - miss_n)
            if miss_n > 0:
                e_cls = "cell-bad" if miss_n >= 2 else "cell-warn"
                ench_html = bs.stack_html([(f'<span class="{e_cls}">{done}/6</span>', ""), (bs.esc(r["missing_std_enchants"] or ""), "cell-sub")])
            elif r_idx == 0 and latest_missing_ench_slots:
                opt_txt = ", ".join(latest_missing_ench_slots)
                short_opt = ", ".join(latest_missing_ench_slots[:2]) + (f" +{len(latest_missing_ench_slots) - 2}" if len(latest_missing_ench_slots) > 2 else "")
                ench_html = bs.stack_html([
                    ('<span class="text-kill">6/6 std</span>', ""),
                    (f'<span class="cell-warn" title="Missing optional/non-std enchant: {bs.esc(opt_txt)}">miss {bs.esc(short_opt)}</span>', "cell-sub"),
                ])
            else:
                ench_html = '<span class="text-kill">6/6</span>'

            elix = r["elixir_uptime_pct"]
            elix_bad = not bool(r["best_has_flask_or_elix"])
            if elix_bad:
                has_miss_best = True
            elix_bar = bs.render_pct_bar(
                elix, warn_below=80.0, bad_below=50.0, miss_best=elix_bad,
                title="Missing flask/elixir on best pull" if elix_bad else "",
            )
            fl_list = [x.strip() for x in (r["flasks"] or "").split(",") if x.strip()]
            ex_list = [x.strip() for x in (r["elixirs"] or "").split(",") if x.strip()]
            elix_strip = bs.render_consume_icon_strip(fl_list + ex_list, icons, flask_items=set(fl_list), size=15)
            elix_html = f'<div class="consume-cell">{elix_bar}{elix_strip}</div>' if elix_strip else elix_bar

            food = r["food_uptime_pct"]
            food_bad = not bool(r["best_has_food"])
            if food_bad:
                has_miss_best = True
            food_bar = bs.render_pct_bar(
                food, warn_below=75.0, bad_below=50.0, miss_best=food_bad,
                title="Missing food buff on best pull" if food_bad else "",
            )
            food_strip = bs.render_consume_icon_strip(["Well Fed"], icons, size=14) if (food or 0) > 0 else ""
            food_html = f'<div class="consume-cell">{food_bar}{food_strip}</div>' if food_strip else food_bar

            oil = r["weapon_enchant_pct"]
            oil_bar = bs.render_pct_bar(oil, warn_below=70.0, bad_below=30.0)
            we_list = [x.strip() for x in (r["weapon_enchants"] or "").split(",") if x.strip()]
            oil_strip = bs.render_consume_icon_strip(we_list, icons, size=15)
            oil_html = f'<div class="consume-cell">{oil_bar}{oil_strip}</div>' if oil_strip else oil_bar

            pots = int(r["combat_consumes_total"] or 0)
            pots_html = bs.render_combat_consumes_cell(pots, r["combat_consumes"] or "", icons)

            weak_list = _loads(r["weak_items_json"], [])
            w_lines: list[tuple[str, str]] = []
            if weak_list:
                for w in weak_list[:2]:
                    w_nm = str(w.get("name") or "")
                    w_iid = icons.lookup_item_id(w.get("id"), w_nm)
                    w_ic = icons.item_icon_html(
                        item_id=w_iid,
                        name=w_nm,
                        slot=str(w.get("slot") or ""),
                        size=15,
                        quality=w.get("quality"),
                    )
                    w_lbl = bs.esc(f"{w.get('slot')}: {w.get('name')}")
                    w_link = bs.render_wowhead_item_link(
                        f"{w_ic}<span>{w_lbl}</span>",
                        w_iid,
                        cls="item-link icon-inline",
                        aria_label=w_nm,
                        fallback_tag="span",
                    )
                    w_lines.append((f'<span class="muted">Low iLvl:</span> {w_link}', ""))
                if len(weak_list) > 2:
                    w_lines.append((f"+{len(weak_list) - 2} more", "cell-sub"))
            if r_idx == 0 and latest_missing_ench_slots:
                w_lines.append(
                    (f'<span class="cell-warn">Missing ench: {bs.esc(", ".join(latest_missing_ench_slots))}</span>', "")
                )
            weak_html = bs.stack_html(w_lines) if w_lines else '<span class="muted">Clean</span>'

            ilvl_s = (
                f'<span title="Equipped iLvl {r["ilvl"]} vs. spec Top-50 median iLvl {r["ref_median_ilvl"]:.0f}">'
                f'{r["ilvl"]}<span class="muted">/{r["ref_median_ilvl"]:.0f}</span></span>'
                if r["ref_median_ilvl"]
                else str(r["ilvl"] or "-")
            )
            r_trs.append(bs.tr_row([
                bs.td(raid_cell, "left", sort_val=r["raid_date"] or ""),
                bs.td(bs.render_spec_cell(r["spec"], r["class"], icons), "left"),
                bs.td(ilvl_s, "right", sort_val=r["ilvl"] or 0),
                bs.td(ench_html, "right", sort_val=done),
                bs.td(elix_html, "right", sort_val=elix or 0),
                bs.td(food_html, "right", sort_val=food or 0),
                bs.td(oil_html, "right", sort_val=oil or 0),
                bs.td(pots_html, "right", sort_val=pots),
                bs.td(f"{r['active_pct']:.0f}%" if r["active_pct"] is not None else "-", "right", sort_val=r["active_pct"] or 0),
                bs.td(str(r["early_deaths"] or 0), "right", "cell-warn" if (r["early_deaths"] or 0) > 0 else "", sort_val=r["early_deaths"] or 0),
                bs.td(weak_html, "left"),
            ]))

        r_tbl = bs.render_data_table(
            [
                ("Raid", "left"), ("Spec", "left"), ("iLvl / Ref", "right"), ("Std Ench", "right"),
                ("Flask/Elix", "right"), ("Food", "right"), ("Oil/Stone", "right"),
                ("Pots/HS", "right"), ("Active%", "right"), ("Early D", "right"), ("Gear Notes", "left"),
            ],
            r_trs,
        )
        footnote = (
            '<p class="table-footnote muted"><span class="miss-flag">!</span> Missing on the best pull.</p>'
            if has_miss_best
            else ""
        )
        readiness_section_html = (
            f'<details class="report-section kind-readiness" id="readiness-history" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Readiness, Enchants &amp; Consumables History</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(readiness_rows)} raids", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{r_tbl}{footnote}</div>'
            f"</details>"
        )

    # 4. Deaths & Avoidable Damage History
    if offender_rows or death_rows:
        da_parts: list[str] = []
        if offender_rows:
            has_fault_rows = any((o["attribution_mode"] or "") == "fault" for o in offender_rows)
            o_trs = []
            for o in offender_rows:
                eid = int(o["encounter_id"])
                bname = o["encounter_name"] or f"Encounter {eid}"
                bslug = boss_slugs.get(eid)
                b_ic = icons.boss_icon_html(bname, 16, encounter_id=eid)
                b_cell = (
                    f'<span class="icon-inline">{b_ic}<a class="boss-jump" href="../bosses/{bs.esc(bslug)}.html">{bs.esc(bname)}</a></span>'
                    if bslug
                    else f'<span class="icon-inline">{b_ic}<span>{bs.esc(bname)}</span></span>'
                )
                ab_cell = bs.render_ability_link(
                    o["ability_name"] or "", icons, encounter_id=eid, icon_size=15, cls="spell-link icon-inline",
                )
                if (o["attribution_mode"] or "") == "fault":
                    ftot = int(o["total_faults"] or 0)
                    flbl = bs._format_fault_count(
                        ftot,
                        o["fault_label_singular"] or "",
                        o["fault_label_plural"] or "",
                    )
                    rc_dmg = int(o["total_raid_dmg_caused"] or 0)
                    ftip = f"{bs.fmt_num(rc_dmg)} raid dmg caused" if rc_dmg > 0 else "0 raid dmg caused"
                    tot_cell = bs.td(f'<span title="{bs.esc(ftip)}">{bs.esc(flbl)}</span>', "right", sort_val=ftot)
                    avg_cell = bs.td(f"{float(o['avg_faults_per_pull'] or 0):.1f}/p", "right", sort_val=float(o["avg_faults_per_pull"] or 0))
                    worst_cell = bs.td(f"{int(o['worst_pull_faults'] or 0)}x", "right", sort_val=int(o["worst_pull_faults"] or 0))
                else:
                    tot_cell = bs.td(bs.fmt_num(o["total_dmg"]), "right", sort_val=o["total_dmg"] or 0)
                    avg_cell = bs.td(bs.fmt_num(o["avg_per_pull"]), "right", sort_val=o["avg_per_pull"] or 0)
                    worst_cell = bs.td(bs.fmt_num(o["worst_pull"]), "right", sort_val=o["worst_pull"] or 0)
                o_trs.append(bs.tr_row([
                    bs.td(b_cell, "left", "cell-boss", sort_val=bname.lower()),
                    bs.td(ab_cell, "left"),
                    bs.td(bs.mechanic_label_pill((o["classification"] or "").replace("_", " ").upper()), "left"),
                    bs.td(str(o["raids"]), "right", sort_val=o["raids"]),
                    tot_cell,
                    avg_cell,
                    worst_cell,
                ]))
            banner_lbl = "Mechanic Faults &amp; Damage Taken" if has_fault_rows else "Top Mechanic Damage Taken"
            tot_hdr = "Total / Faults" if has_fault_rows else "Total Dmg"
            da_parts.append(
                f'<h4 class="sub-banner">{banner_lbl}</h4>'
                + bs.render_data_table(
                    [("Boss", "left"), ("Mechanic", "left"), ("Class", "left"), ("Raids", "right"), (tot_hdr, "right"), ("Avg/Pull", "right"), ("Worst Pull", "right")],
                    o_trs,
                )
            )
        if death_rows:
            d_trs = []
            for d in death_rows:
                eid = int(d["encounter_id"])
                bname = d["encounter_name"] or f"Encounter {eid}"
                bslug = boss_slugs.get(eid)
                b_ic = icons.boss_icon_html(bname, 15, encounter_id=eid)
                b_cell = (
                    f'<span class="icon-inline">{b_ic}<a class="boss-jump" href="../bosses/{bs.esc(bslug)}.html">{bs.esc(bname)}</a></span>'
                    if bslug
                    else bs.esc(bname)
                )
                raid_link = f'<a href="../reports/{bs.esc(d["report_slug"])}.html">{bs.esc(d["raid_date"])}</a>'

                dmg_abs = _loads(d["damage_abilities_json"], [])
                fc_lines = []
                for a in dmg_abs[:3]:
                    anm = a.get("name") or ""
                    ab_link = bs.render_ability_link(
                        anm, icons, encounter_id=eid, icon_size=14,
                        label_html=f"<span>{bs.esc(anm)}</span>",
                        cls="spell-link icon-inline",
                    )
                    fc_lines.append((
                        f'<span class="icon-inline nowrap">{ab_link}<strong>{bs.fmt_num(a.get("total"))}</strong></span>',
                        "",
                    ))
                fc_html = bs.stack_html(fc_lines) if fc_lines else bs.esc(d["fatal_chain"] or "-")

                htot = int(d["healing_total"] or 0)
                if htot <= 0:
                    heal_html = '<span class="flag-bad">0</span>'
                else:
                    h_srcs = _loads(d["heal_sources_json"], [])
                    h_lines = [(f"<strong>{bs.fmt_num(htot)}</strong>", "")]
                    for hs in h_srcs[:2]:
                        hname = hs.get("name") or ""
                        if hname:
                            h_lines.append((
                                bs.render_player_chip(
                                    hname, global_roster, icons, size=13,
                                    role_override=hs.get("role"), cls_override=hs.get("class"),
                                    suffix=f" {bs.fmt_num(hs.get('total'))}",
                                    asset_prefix="../assets",
                                ),
                                "cell-sub",
                            ))
                    heal_html = bs.stack_html(h_lines)

                tags = _loads(d["tags_json"], [])
                tags_html = bs.stack_html([(bs.highlight_tag(t), "") for t in tags]) if tags else bs.esc(d["tags"] or "-")
                pull_lbl = f"#{d['fight_id']} @{bs.fmt_dur_s(d['offset_s'])}" + (" ★" if d["is_early"] else "")
                d_trs.append(bs.tr_row([
                    bs.td(raid_link, "left", sort_val=d["raid_date"] or ""),
                    bs.td(b_cell, "left", "cell-boss"),
                    bs.td(pull_lbl, "right", sort_val=d["offset_s"] or 0),
                    bs.td(f"{d['danger_s']:.1f}s" if d["danger_s"] is not None else "-", "right", sort_val=d["danger_s"] or 0),
                    bs.td(fc_html, "left"),
                    bs.td(heal_html, "left", sort_val=htot),
                    bs.td(tags_html, "left"),
                ]))
            da_parts.append(
                '<h4 class="sub-banner">Forensic Death Log (★ = Early Wipe-Trigger Death)</h4>'
                + bs.render_data_table(
                    [("Raid", "left"), ("Boss", "left"), ("Pull / Time", "right"), ("Danger", "right"), ("Fatal Chain", "left"), ("Healed", "left"), ("Root Cause", "left")],
                    d_trs,
                )
            )
        sections.append(
            f'<details class="report-section kind-boss" id="deaths-avoidable" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Avoidable Damage &amp; Forensic Deaths</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(death_rows)} deaths", "pill-high" if total_early_deaths else "pill-neutral")}</span></summary>'
            f'<div class="section-body">{"".join(da_parts)}</div>'
            f"</details>"
        )

    # 5. Tank Survivability History (tanks only)
    if tank_rows:
        t_trs = []
        for t in tank_rows:
            eid = int(t["encounter_id"])
            bname = t["encounter_name"] or f"Encounter {eid}"
            bslug = boss_slugs.get(eid)
            b_ic = icons.boss_icon_html(bname, 16, encounter_id=eid)
            b_cell = (
                f'<span class="icon-inline">{b_ic}<a class="boss-jump" href="../bosses/{bs.esc(bslug)}.html">{bs.esc(bname)}</a></span>'
                if bslug
                else bs.esc(bname)
            )
            flags = _loads(t["flags_json"], [])
            fl_html = bs.stack_html([(bs.highlight_tag(f), "") for f in flags]) if flags else bs.render_badge("OK", "pill-ok")
            t_trs.append(bs.tr_row([
                bs.td(f'<a href="../reports/{bs.esc(t["report_slug"])}.html">{bs.esc(t["raid_date"])}</a>', "left", sort_val=t["raid_date"] or ""),
                bs.td(b_cell, "left", "cell-boss"),
                bs.td(bs.fmt_num(t["dmg_taken"]), "right", sort_val=t["dmg_taken"] or 0),
                bs.td(f"{t['coverage_pct']:.1f}%" if t["coverage_pct"] is not None else "-", "right", sort_val=t["coverage_pct"] or 0),
                bs.td(f"{t['melee_mit_pct']:.1f}%" if t["melee_mit_pct"] is not None else "-", "right", sort_val=t["melee_mit_pct"] or 0),
                bs.td(f"{t['melee_crits']}/{t['melee_crushes']}", "right", sort_val=t["melee_crits"] or 0),
                bs.td(str(t["shredded_hits"] or 0), "right", "cell-bad" if (t["shredded_hits"] or 0) > 0 else "", sort_val=t["shredded_hits"] or 0),
                bs.td(fl_html, "left"),
            ]))
        tank_tbl = bs.render_data_table(
            [("Raid", "left"), ("Boss", "left"), ("Dmg Taken", "right"), ("Cov%", "right"), ("Mit%", "right"), ("Crits/Crush", "right"), ("Shredded", "right"), ("Flags", "left")],
            t_trs,
        )
        sections.append(
            f'<details class="report-section kind-actions" id="tank-survivability" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Tank Survivability History</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(tank_rows)} logs", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{tank_tbl}</div>'
            f"</details>"
        )

    # 6. Readiness, Enchants & Consumables History at the bottom of all sections
    if readiness_section_html:
        sections.append(readiness_section_html)

    # Hero pills & header
    char_to_main, main_to_alts, _roster_members = _load_roster_links(conn)
    cls_ic = icons.class_icon_html(primary_cls, 28, eager=True)
    cls_attr = f"cls-{primary_cls}" if primary_cls in bs.CLASS_NAMES else ""
    meta_pills = []
    if primary_role:
        meta_pills.append(
            f'<span class="meta-chip">{bs.role_icon_html(primary_role, 15, asset_prefix="../assets", eager=True)}'
            f'{bs.esc(bs.ROLE_TITLES.get(primary_role, primary_role.capitalize()))}</span>'
        )
    for sp in specs_seen[:3]:
        meta_pills.append(f'<span class="meta-chip">{bs.render_spec_cell(sp, primary_cls, icons, eager=True)}</span>')
    if audits:
        meta_pills.append(f'<span class="meta-chip zone-chip zone-audit">{len(audits)} {"audit" if len(audits) == 1 else "audits"}</span>')
    linked_main = char_to_main.get(player_name)
    if linked_main and linked_main.lower() != player_name.lower():
        mslug = player_slugs.get(linked_main)
        if mslug:
            meta_pills.append(f'<a class="meta-chip meta-chip-link" href="./{bs.esc(mslug)}.html">Main: {bs.esc(linked_main)}</a>')
        else:
            meta_pills.append(f'<span class="meta-chip">Main: {bs.esc(linked_main)}</span>')
    else:
        alts_list = main_to_alts.get(player_name, [])
        if alts_list:
            alt_parts = []
            for an in alts_list:
                asl = player_slugs.get(an)
                alt_parts.append(f'<a href="./{bs.esc(asl)}.html">{bs.esc(an)}</a>' if asl else bs.esc(an))
            meta_pills.append(f'<span class="meta-chip">Alts: {", ".join(alt_parts)}</span>')

    hero_btn = (
        f'<a class="btn btn-gold" href="../reports/{bs.esc(latest_report_slug)}.html">Latest Raid Report</a>'
        if latest_report_slug
        else ""
    )

    nav_html = bs.render_site_nav("players", "..", trail=[("Players", "./index.html")])

    body_html = f"""
<header class="report-hero">
  <div class="container">
    {nav_html}
    <div class="hero-row">
      <div>
        <h1 class="hero-title hero-title-flex">{cls_ic}<span class="{cls_attr}">{bs.esc(player_name)}</span></h1>
        <div class="hero-meta">{"".join(meta_pills)}</div>
      </div>
      <div class="hero-actions">{hero_btn}</div>
    </div>
  </div>
</header>

<div class="toolbar-sticky">
  <div class="container toolbar-inner">
    <div class="toolbar-group">
      <button type="button" class="btn btn-sm" id="btn-expand-all">Expand All</button>
      <button type="button" class="btn btn-sm" id="btn-collapse-all">Collapse All</button>
      <button type="button" class="btn btn-sm" id="btn-reset-default">Reset Default</button>
    </div>
  </div>
</div>

<main class="container report-main">
  {"".join(sections)}
</main>
"""
    return bs.render_page_shell(
        page_title=f"{player_name} — Player Career — Rank One",
        body_html=body_html,
        css_href=f"../assets/style.css?v={css_ver}",
        js_href=f"../assets/app.js?v={js_ver}",
        body_class="page-report page-player",
    )
