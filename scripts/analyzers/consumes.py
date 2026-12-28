"""Consumables audit across all boss pulls, best pull, and in-combat casts.

Combines three WCL data sources so nothing is missed or falsely flagged:
  1. tables/player_buffs.json & best_pull/player_buffs.json (catches ALL Forever
     elixirs, flasks, food, and raid buffs — including ones omitted from CombatantInfo)
  2. events/combatant_info.json (pull-by-pull tracking across all pulls + weapon oils/stones)
  3. events/consumable_casts.json + Healing/DamageTaken tables (in-combat Mana Pots,
     Dark/Demonic Runes, Healing Pots, Healthstones, Frenzy/Mighty Rage Pots, Sappers)
"""
from __future__ import annotations

import collections
import re
from typing import Any

_RANK_SUFFIX_RE = re.compile(r"\s*\(rank\s+\d+\)\s*$", re.IGNORECASE)

_OVERWRITE_BUFF_ALIASES: dict[str, set[str]] = {
    "int": {"arcane intellect", "arcane brilliance"},
    "spi": {"prayer of spirit", "divine spirit"},
    "sta": {"power word: fortitude", "prayer of fortitude"},
}


def _strip_rank(name: str | None) -> str:
    return _RANK_SUFFIX_RE.sub("", (name or "").strip()).strip().lower()


def _index_wowsims_stacking(
    ws_cons: list[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Index all wowsims consumables by buff_id and lowercase name for stacking checks."""
    by_id: dict[int, dict[str, Any]] = {}
    by_name: dict[str, dict[str, Any]] = {}
    for item in ws_cons or []:
        if not isinstance(item, dict):
            continue
        nm = str(item.get("name") or "").strip()
        if not nm:
            continue
        rec = {
            "name": nm,
            "category": str(item.get("category") or ""),
            "stats": item.get("stats") or {},
            "group_key": str(item.get("group_key") or ""),
            "group_name": str(item.get("group_name") or ""),
            "counts_with_elixirs": bool(item.get("counts_with_elixirs")),
            "stacks_with_elixirs": bool(item.get("stacks_with_elixirs")),
        }
        by_name[_strip_rank(nm)] = rec
        bid = item.get("buff_id")
        if isinstance(bid, int) and bid > 0:
            by_id[bid] = rec
    return by_id, by_name


def _match_category(
    guid: int | None,
    name: str,
    cat: dict[str, Any],
    excluded_low: set[str],
) -> bool:
    low = (name or "").strip().lower()
    if not low or low in excluded_low:
        return False
    if guid in set(cat.get("ids", [])):
        return True
    if low in {n.lower() for n in cat.get("name_exact", [])}:
        return True
    return any(pat.lower() in low for pat in cat.get("name_contains", []))


def _index_wowsims_conditional_consumables(
    ws_cons: list[dict[str, Any]],
) -> tuple[dict[int, dict[str, Any]], dict[str, dict[str, Any]], dict[int, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Index zone-scoped flasks and mob-type slaying potions by buff_id and lowercase name."""
    zone_by_id: dict[int, dict[str, Any]] = {}
    zone_by_name: dict[str, dict[str, Any]] = {}
    slay_by_id: dict[int, dict[str, Any]] = {}
    slay_by_name: dict[str, dict[str, Any]] = {}
    for item in ws_cons or []:
        if not isinstance(item, dict):
            continue
        nm = str(item.get("name") or "").strip()
        if not nm:
            continue
        low = nm.lower()
        bid = item.get("buff_id")
        z_entries = item.get("zone_stats") or []
        if z_entries:
            zids: set[int] = set()
            for ze in z_entries:
                if isinstance(ze, dict):
                    zids.update(int(z) for z in (ze.get("zone_ids") or []) if isinstance(z, int))
            rec = {"name": nm, "buff_id": bid, "zone_ids": zids}
            zone_by_name[low] = rec
            if isinstance(bid, int) and bid > 0:
                zone_by_id[bid] = rec
        m_entries = item.get("mob_type_stats") or []
        if m_entries:
            mtypes: set[int] = set()
            mnames: list[str] = []
            for me in m_entries:
                if isinstance(me, dict):
                    mtypes.update(int(m) for m in (me.get("mob_types") or []) if isinstance(m, int))
                    for mn in me.get("mob_type_names") or []:
                        if mn and str(mn) not in mnames:
                            mnames.append(str(mn))
            rec = {"name": nm, "buff_id": bid, "mob_types": mtypes, "mob_type_names": mnames}
            slay_by_name[low] = rec
            if isinstance(bid, int) and bid > 0:
                slay_by_id[bid] = rec
    return zone_by_id, zone_by_name, slay_by_id, slay_by_name


def _lookup_conditional(
    gid: int | None,
    name: str,
    by_id: dict[int, dict[str, Any]],
    by_name: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if isinstance(gid, int) and gid in by_id:
        return by_id[gid]
    low = (name or "").strip().lower()
    if low and low in by_name:
        return by_name[low]
    return None


def resolve_consume_recommendations(
    ref_consumes: dict[str, Any] | None,
    subrole: str,
    spec: str = "",
) -> list[dict[str, Any]]:
    """Merge subrole baseline consumable recommendations with spec overrides."""
    recs = (ref_consumes or {}).get("recommendations") or {}
    subroles = recs.get("subroles") or {}
    overrides = recs.get("spec_overrides") or {}
    merged: dict[str, dict[str, Any]] = {}
    for entry in subroles.get(subrole) or []:
        if isinstance(entry, dict) and entry.get("slot_key"):
            merged[str(entry["slot_key"])] = dict(entry)
    for entry in overrides.get(spec) or []:
        if isinstance(entry, dict) and entry.get("slot_key"):
            merged[str(entry["slot_key"])] = dict(entry)
    return sorted(merged.values(), key=lambda x: (int(x.get("sort_order") or 0), str(x.get("slot_key") or "")))


def _missing_to_slot_key(missing_str: str) -> tuple[str | None, str]:
    low = (missing_str or "").lower()
    if "flask" in low or "elixir" in low:
        return "elixir_primary", "Bring"
    if "food" in low:
        return "food", "Bring"
    if "weapon" in low or "oil" in low or "stone" in low:
        return "weapon_imbue", "Apply"
    if "combat" in low or "pot" in low or "rune" in low or "hs" in low:
        return "combat_potion", "Use"
    return None, "Bring"


def format_consume_recommendation(
    missing_str: str,
    subrole: str,
    spec: str,
    ref_consumes: dict[str, Any] | None,
) -> tuple[str, str]:
    """Return (fix_text, icon_ability_name) naming both BiS and budget versions."""
    slot_key, verb = _missing_to_slot_key(missing_str)
    if slot_key:
        rows = resolve_consume_recommendations(ref_consumes, subrole, spec)
        match = next((r for r in rows if r.get("slot_key") == slot_key), None)
        if match:
            bis_nm = str(match.get("bis_name") or "").strip()
            bis_dt = str(match.get("bis_detail") or "").strip()
            chp_nm = str(match.get("cheap_name") or "").strip()
            chp_dt = str(match.get("cheap_detail") or "").strip()
            bis_s = f"{bis_nm} ({bis_dt})" if bis_dt else bis_nm
            chp_s = f"{chp_nm} ({chp_dt})" if chp_dt else chp_nm
            if chp_s and chp_nm != bis_nm:
                return f"{verb} {bis_s} — budget: {chp_s}", bis_nm
            return f"{verb} {bis_s}", bis_nm
    return f"Fix consumes ({missing_str})", "Flask of Supreme Power"


def analyze(bundle: dict[str, Any]) -> dict[str, Any]:
    ref = bundle.get("ref_consumes") or {}
    cats = ref.get("categories") or {}
    excluded = {n.lower() for n in ref.get("excluded_buff_names", [])}
    role_exp = ref.get("role_expectations") or {}
    combat_defs = ref.get("combat_consumables") or []
    total_boss_ms = max(1, bundle["total_boss_ms"])
    total_pulls = max(1, len(bundle["boss_fights"]))

    pbuffs_all = bundle["tables"]["player_buffs"] or {}
    pbuffs_best = bundle["best_pull"]["player_buffs"] or {}

    zone_by_id, zone_by_name, slay_by_id, slay_by_name = _index_wowsims_conditional_consumables(
        bundle.get("ref_wowsims_consumables") or []
    )
    cons_meta_by_id, cons_meta_by_name = _index_wowsims_stacking(
        bundle.get("ref_wowsims_consumables") or []
    )
    elixir_overwrites: dict[str, dict[str, Any]] = (
        (bundle.get("ref_wowsims_buffs") or {}).get("elixir_overwrites") or {}
    )
    overwrite_names: dict[str, set[str]] = {}
    for sk, ow_info in elixir_overwrites.items():
        nms = set(_OVERWRITE_BUFF_ALIASES.get(sk, set()))
        lbl = _strip_rank(ow_info.get("label"))
        if lbl:
            nms.add(lbl)
        overwrite_names[sk] = nms
    sim_zone = bundle.get("sim_zone") or {}
    sim_enc = bundle.get("sim_encounter") or {}
    active_zone_id = sim_zone.get("id") or sim_enc.get("zone_id") or None
    active_zone_name = (
        sim_zone.get("name")
        or sim_enc.get("zone_name")
        or (bundle.get("manifest") or {}).get("zone")
        or ""
    )
    active_mob_type = sim_enc.get("mob_type") or None
    active_mob_type_name = sim_enc.get("mob_type_name") or ""

    # Build numeric temporaryEnchant ID -> readable name map from reference + players' gear
    temp_id_names: dict[int, str] = {}
    for k, v in (ref.get("temp_enchant_names") or {}).items():
        if str(k).isdigit() and v:
            temp_id_names[int(k)] = str(v)
    for p in bundle["players"]:
        for g in p.get("gear") or []:
            tid = g.get("temporaryEnchant")
            tnm = g.get("temporaryEnchantName")
            if tid and tnm:
                temp_id_names[int(tid)] = str(tnm)

    # 1. Per-pull weapon temp enchants & CombatantInfo pull counts
    ci_pulls_by_player: dict[int, set[int]] = collections.defaultdict(set)
    ci_weap_pulls: dict[int, set[int]] = collections.defaultdict(set)
    ci_weap_names: dict[int, set[str]] = collections.defaultdict(set)
    ci_food_pulls: dict[int, set[int]] = collections.defaultdict(set)
    ci_flask_pulls: dict[int, set[int]] = collections.defaultdict(set)
    ci_aura_names: dict[int, set[str]] = collections.defaultdict(set)
    ci_zone_flask_hits: dict[int, set[str]] = collections.defaultdict(set)
    ci_wrong_zone_flask_hits: dict[int, set[str]] = collections.defaultdict(set)
    ci_slay_hits: dict[int, set[str]] = collections.defaultdict(set)
    ci_wrong_mob_slay_hits: dict[int, set[str]] = collections.defaultdict(set)

    for ev in bundle["events"]["combatant_info"]:
        sid = ev.get("sourceID")
        fid = ev.get("fight")
        if sid is None or fid is None:
            continue
        ci_pulls_by_player[sid].add(fid)
        for g in ev.get("gear") or []:
            tid = g.get("temporaryEnchant")
            te = g.get("temporaryEnchantName") or (
                temp_id_names.get(int(tid)) or f"Temp#{tid}" if tid else None
            )
            if te:
                ci_weap_pulls[sid].add(fid)
                ci_weap_names[sid].add(str(te))
        for a in ev.get("auras") or []:
            aid = a.get("ability")
            aname = a.get("name") or ""
            aname_low = _strip_rank(aname)
            if aname_low:
                ci_aura_names[sid].add(aname_low)
            if _match_category(aid, aname, cats.get("food", {}), excluded):
                ci_food_pulls[sid].add(fid)
            zf = _lookup_conditional(aid, aname, zone_by_id, zone_by_name)
            if zf is not None:
                if active_zone_id and zf["zone_ids"] and int(active_zone_id) not in zf["zone_ids"]:
                    ci_wrong_zone_flask_hits[sid].add(zf["name"])
                    continue
                ci_zone_flask_hits[sid].add(zf["name"])
            if _match_category(aid, aname, cats.get("flask", {}), excluded):
                ci_flask_pulls[sid].add(fid)
            sp = _lookup_conditional(aid, aname, slay_by_id, slay_by_name)
            if sp is not None:
                if active_mob_type and sp["mob_types"] and int(active_mob_type) not in sp["mob_types"]:
                    ci_wrong_mob_slay_hits[sid].add(sp["name"])
                else:
                    ci_slay_hits[sid].add(sp["name"])

    # 2. In-combat consumable casts from events/consumable_casts.json
    combat_by_player: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
    slay_cast_active: dict[int, set[str]] = collections.defaultdict(set)
    slay_cast_wrong: dict[int, set[str]] = collections.defaultdict(set)
    id_to_ckey: dict[int, str] = {}
    pat_to_ckey: list[tuple[str, str]] = []
    for cdef in combat_defs:
        ckey = cdef["key"]
        for sid in cdef.get("ids", []):
            id_to_ckey[int(sid)] = ckey
        for pat in cdef.get("name_contains", []):
            pat_to_ckey.append((pat.lower(), ckey))

    abilities = bundle["abilities_by_id"]
    for ev in bundle["events"]["consumable_casts"]:
        sid = ev.get("sourceID")
        aid = ev.get("abilityGameID")
        if sid is None or aid is None:
            continue
        aname_raw = abilities.get(aid) or ""
        sp = _lookup_conditional(aid, aname_raw, slay_by_id, slay_by_name)
        if sp is not None:
            if active_mob_type and sp["mob_types"] and int(active_mob_type) not in sp["mob_types"]:
                slay_cast_wrong[sid].add(sp["name"])
            else:
                slay_cast_active[sid].add(sp["name"])
                combat_by_player[sid]["slaying_potion"] += 1
            continue
        ckey = id_to_ckey.get(aid)
        if not ckey:
            aname = aname_raw.lower()
            for pat, k in pat_to_ckey:
                if pat in aname:
                    ckey = k
                    break
        if ckey:
            combat_by_player[sid][ckey] += 1

    # Fallback: if consumable_casts.json wasn't fetched, detect Healthstone/Healing Pot from Healing table
    if not bundle["events"]["consumable_casts"]:
        for e in bundle["tables"]["healing"]:
            pid = e.get("id")
            for a in e.get("abilities") or []:
                low = (a.get("name") or "").lower()
                if "healthstone" in low:
                    combat_by_player[pid]["healthstone"] += 1
                elif "healing potion" in low:
                    combat_by_player[pid]["healing_potion"] += 1

    rows = []
    for p in bundle["players"]:
        pid = p["id"]
        subrole = p["subrole"]
        exp = role_exp.get(subrole, {"want_flask_or_elixir": ["flask"], "want_food": True, "want_weapon_enchant": True})
        want_elix_cats = exp.get("want_flask_or_elixir", ["flask"])

        # Scan all-pulls player_buffs table
        all_auras = pbuffs_all.get(str(pid)) or []
        best_auras = pbuffs_best.get(str(pid)) or []

        def _extract(
            aura_list: list[dict[str, Any]],
            denom_ms: float,
        ) -> tuple[dict[str, Any], set[str], set[str], set[str], set[str]]:
            found: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
            z_active: set[str] = set()
            z_wrong: set[str] = set()
            s_active: set[str] = set()
            s_wrong: set[str] = set()
            for a in aura_list:
                gid = a.get("guid")
                nm = a.get("name") or ""
                uptime_pct = round(min(100.0, (a.get("totalUptime") or 0) / max(1, denom_ms) * 100.0), 1)
                entry = {"name": nm, "uptime_pct": uptime_pct, "uses": a.get("totalUses") or 0}
                zf = _lookup_conditional(gid, nm, zone_by_id, zone_by_name)
                if zf is not None:
                    if active_zone_id and zf["zone_ids"] and int(active_zone_id) not in zf["zone_ids"]:
                        z_wrong.add(zf["name"])
                        continue
                    z_active.add(zf["name"])
                    found["flask"].append(entry)
                    continue
                sp = _lookup_conditional(gid, nm, slay_by_id, slay_by_name)
                if sp is not None:
                    if active_mob_type and sp["mob_types"] and int(active_mob_type) not in sp["mob_types"]:
                        s_wrong.add(sp["name"])
                    else:
                        s_active.add(sp["name"])
                        found["slaying_potion"].append(entry)
                    continue
                for cname, cdef in cats.items():
                    if _match_category(gid, nm, cdef, excluded):
                        found[cname].append(entry)
            return found, z_active, z_wrong, s_active, s_wrong

        best_meta = bundle["manifest"].get("best_pull") or {}
        best_fid = best_meta.get("fight")
        best_f = bundle["boss_fights_by_id"].get(best_fid) if best_fid else None
        best_ms = max(1, (best_f["endTime"] - best_f["startTime"]) if best_f else 1)

        found_all, z_act_all, z_wrong_all, s_act_all, s_wrong_all = _extract(all_auras, total_boss_ms)
        found_best, z_act_best, z_wrong_best, s_act_best, s_wrong_best = _extract(best_auras, best_ms)

        zone_flasks_active = sorted(z_act_all | z_act_best | ci_zone_flask_hits.get(pid, set()))
        wrong_zone_flasks = sorted(z_wrong_all | z_wrong_best | ci_wrong_zone_flask_hits.get(pid, set()))
        slaying_active = sorted(s_act_all | s_act_best | ci_slay_hits.get(pid, set()) | slay_cast_active.get(pid, set()))
        wrong_mob_slaying = sorted(s_wrong_all | s_wrong_best | ci_wrong_mob_slay_hits.get(pid, set()) | slay_cast_wrong.get(pid, set()))

        # Combine flasks & role-appropriate elixirs
        flasks_all = found_all.get("flask", [])
        elixirs_all = []
        for ck in ("elixir_physical", "elixir_caster", "elixir_defensive"):
            elixirs_all.extend(found_all.get(ck, []))
        food_all = found_all.get("food", [])
        drink_all = found_all.get("stamina_drink", [])
        slay_all = found_all.get("slaying_potion", [])

        # Best-pull check (crucial: did they have consumes on the 4.87% pull?)
        best_has_slay = bool(found_best.get("slaying_potion"))
        overall_has_slay = bool(slay_all)
        best_has_flask_or_elix = any(found_best.get(ck) for ck in want_elix_cats) or best_has_slay
        best_has_food = bool(found_best.get("food"))
        overall_has_flask_or_elix = any(found_all.get(ck) for ck in want_elix_cats) or overall_has_slay
        overall_food_uptime = max((x["uptime_pct"] for x in food_all), default=0.0)
        elix_uptime_cands = [x["uptime_pct"] for ck in want_elix_cats for x in found_all.get(ck, [])]
        if not elix_uptime_cands and slay_all:
            elix_uptime_cands = [x["uptime_pct"] for x in slay_all]
        overall_elix_uptime = max(elix_uptime_cands, default=0.0)

        pulls_seen = max(1, len(ci_pulls_by_player.get(pid, set())) or total_pulls)
        weap_pct = round(len(ci_weap_pulls.get(pid, set())) / pulls_seen * 100.0)
        cc = collections.Counter(combat_by_player.get(pid, collections.Counter()))
        if slay_all and "slaying_potion" not in cc:
            cc["slaying_potion"] += 1
        total_combat_uses = sum(cc.values())

        missing: list[str] = []
        for wf in wrong_zone_flasks:
            missing.append(f"{wf} inactive in {active_zone_name or 'this zone'}")
        for ws in wrong_mob_slaying:
            missing.append(f"{ws} inactive vs {active_mob_type_name or 'this boss'}")

        if not overall_has_flask_or_elix:
            missing.append("NO flask/elixirs all raid")
        elif not best_has_flask_or_elix:
            missing.append("dropped flask/elixirs on best pull")
        elif overall_elix_uptime < 50.0:
            missing.append(f"low elixir uptime ({overall_elix_uptime:.0f}%)")

        if exp.get("want_food", True):
            if not food_all:
                missing.append("NO food all raid")
            elif not best_has_food:
                missing.append("no food on best pull")
            elif overall_food_uptime < 50.0:
                missing.append(f"low food uptime ({overall_food_uptime:.0f}%)")

        if exp.get("want_weapon_enchant", False) and weap_pct < 50:
            missing.append("no weapon oil/stone")

        if total_combat_uses == 0:
            missing.append("0 combat pots/runes/HS")

        # Unique names seen
        flask_names = sorted({x["name"] for x in flasks_all})
        elixir_names = sorted({x["name"] for x in elixirs_all})
        weap_names = sorted(ci_weap_names.get(pid, set()))

        score = 100
        if not overall_has_flask_or_elix:
            score -= 45
        elif not best_has_flask_or_elix:
            score -= 20
        elif overall_elix_uptime < 50:
            score -= 15
        if exp.get("want_food", True):
            if not food_all:
                score -= 25
            elif not best_has_food:
                score -= 10
        if exp.get("want_weapon_enchant", False) and weap_pct < 50:
            score -= 15
        if total_combat_uses == 0:
            score -= 15

        # Score-neutral non-stacking / overwritten consumable notes (R-0054 / wowsims group_key)
        stacking_notes: list[str] = []
        if elixir_overwrites or cons_meta_by_id or cons_meta_by_name:
            seen_aura_names_low = {
                _strip_rank(a.get("name")) for a in all_auras if a.get("name")
            } | ci_aura_names.get(pid, set())
            active_ow_stats: dict[str, dict[str, Any]] = {}
            for sk, ow_info in elixir_overwrites.items():
                if seen_aura_names_low & overwrite_names.get(sk, set()):
                    active_ow_stats[sk] = ow_info

            def _lookup_cons_meta(aura: dict[str, Any]) -> dict[str, Any] | None:
                gid = aura.get("guid")
                if isinstance(gid, int) and gid in cons_meta_by_id:
                    return cons_meta_by_id[gid]
                nm_low = _strip_rank(aura.get("name"))
                if nm_low and nm_low in cons_meta_by_name:
                    return cons_meta_by_name[nm_low]
                return None

            # 1. Raid-buff overwrite check (best pull or >=25% overall uptime)
            ow_seen_names: set[str] = set()
            for src_auras, denom_ms, min_up in ((best_auras, best_ms, 1.0), (all_auras, total_boss_ms, 25.0)):
                for a in src_auras:
                    up_pct = min(100.0, (a.get("totalUptime") or 0) / max(1, denom_ms) * 100.0)
                    if up_pct < min_up:
                        continue
                    cm = _lookup_cons_meta(a)
                    if not cm or cm["name"] in ow_seen_names:
                        continue
                    if cm["stacks_with_elixirs"]:
                        continue
                    counts_w = (
                        cm["category"] in ("elixir", "scroll")
                        or cm["counts_with_elixirs"]
                    )
                    if not counts_w:
                        continue
                    cstats = cm.get("stats") or {}
                    if not cstats:
                        continue
                    ow_hit: list[tuple[str, str]] = []
                    for sk, sv in sorted(cstats.items()):
                        ow_info = active_ow_stats.get(sk)
                        if ow_info and isinstance(sv, (int, float)) and sv <= float(ow_info.get("value") or 0):
                            ow_hit.append((sk, str(ow_info.get("label") or sk)))
                    if ow_hit:
                        ow_seen_names.add(cm["name"])
                        has_crit_bonus = cm.get("group_key") == "290/0"
                        if len(ow_hit) == len(cstats) and not has_crit_bonus:
                            labels = "/".join(sorted({lbl for _, lbl in ow_hit}))
                            stacking_notes.append(f"{cm['name']} overwritten by {labels}")
                        else:
                            parts = ", ".join(f"{sk.upper()} overwritten by {lbl}" for sk, lbl in ow_hit)
                            suffix = "; keeps crit" if has_crit_bonus else ""
                            stacking_notes.append(f"{cm['name']} ({parts}{suffix})")

            # 2. Same-group conflict check (only simultaneous in best pull OR both >=50% overall)
            def _group_conflicts(aura_list: list[dict[str, Any]], denom_ms: float, min_up: float) -> list[tuple[str, list[str]]]:
                by_gk: dict[str, tuple[str, list[str]]] = {}
                for a in aura_list:
                    up_pct = min(100.0, (a.get("totalUptime") or 0) / max(1, denom_ms) * 100.0)
                    if up_pct < min_up:
                        continue
                    cm = _lookup_cons_meta(a)
                    if not cm or not cm["group_key"] or cm["stacks_with_elixirs"]:
                        continue
                    gk = cm["group_key"]
                    gname = cm["group_name"] or gk
                    _, names = by_gk.setdefault(gk, (gname, []))
                    if cm["name"] not in names:
                        names.append(cm["name"])
                return [
                    (gname, sorted(names))
                    for gname, names in sorted(by_gk.values())
                    if len(names) >= 2
                ]

            seen_conflicts: set[tuple[str, tuple[str, ...]]] = set()
            for gname, names in _group_conflicts(best_auras, best_ms, 1.0) + _group_conflicts(all_auras, total_boss_ms, 50.0):
                ckey = (gname, tuple(names))
                if ckey not in seen_conflicts:
                    seen_conflicts.add(ckey)
                    stacking_notes.append(f"Non-stacking {gname}: {' + '.join(names)}")

        rows.append(
            {
                "id": pid,
                "name": p["name"],
                "role": p["role"],
                "subrole": subrole,
                "spec": p["spec"],
                "flasks": flask_names,
                "elixirs": elixir_names,
                "elixir_uptime_pct": round(overall_elix_uptime, 1),
                "food_uptime_pct": round(overall_food_uptime, 1),
                "drinks": sorted({x["name"] for x in drink_all}),
                "weapon_enchants": weap_names,
                "weapon_enchant_pct": weap_pct,
                "best_has_flask_or_elix": best_has_flask_or_elix,
                "best_has_food": best_has_food,
                "combat_consumables": dict(cc),
                "total_combat_uses": total_combat_uses,
                "zone_flasks_active": zone_flasks_active,
                "wrong_zone_flasks": wrong_zone_flasks,
                "slaying_potions_active": slaying_active,
                "wrong_mob_slaying_potions": wrong_mob_slaying,
                "missing": missing,
                "stacking_notes": stacking_notes,
                "score": max(0, score),
            }
        )

    rows.sort(key=lambda r: (r["score"], r["elixir_uptime_pct"], r["name"]))
    raid_combat_totals = collections.Counter()
    for r in rows:
        raid_combat_totals.update(r["combat_consumables"])

    return {
        "players": rows,
        "raid_combat_totals": dict(raid_combat_totals),
        "best_fight_id": (bundle["manifest"].get("best_pull") or {}).get("fight"),
        "sim_context": {
            "zone_id": active_zone_id,
            "zone_name": active_zone_name,
            "mob_type": active_mob_type,
            "mob_type_name": active_mob_type_name,
        },
    }


def render_markdown(res: dict[str, Any]) -> str:
    bf = res["best_fight_id"]
    lines = ["## 4. Consumables Audit\n"]
    sctx = res.get("sim_context") or {}
    ctx_bits = []
    if sctx.get("zone_name"):
        z_bit = f"Zone: {sctx['zone_name']}" + (f" (#{sctx['zone_id']})" if sctx.get("zone_id") else "")
        ctx_bits.append(z_bit)
    if sctx.get("mob_type_name"):
        ctx_bits.append(f"Boss Type: {sctx['mob_type_name']}")
    if ctx_bits:
        lines.append("**WoWSims context:** " + " · ".join(ctx_bits) + "\n")
    totals = res["raid_combat_totals"]
    if totals:
        lines.append(
            "**Raid-wide in-combat uses across all boss pulls:** "
            + ", ".join(f"{k}={v}" for k, v in sorted(totals.items(), key=lambda x: -x[1]))
            + "\n"
        )
    lines.append(
        f"| Player | Spec | Flask / Elixirs (uptime) | Food% | Weapon Oil/Stone | Combat Pots/Runes/HS | Best Pull #{bf} | Missing |"
    )
    lines.append("|---|---|---|---:|---|---|---|---|\n".rstrip())
    for r in res["players"]:
        fe_list = r["flasks"] + r["elixirs"]
        fe_str = (", ".join(fe_list[:3]) + (f" +{len(fe_list)-3}" if len(fe_list) > 3 else "")) if fe_list else "NONE"
        if fe_list:
            fe_str += f" ({r['elixir_uptime_pct']:.0f}%)"
        we_str = (", ".join(r["weapon_enchants"]) + f" ({r['weapon_enchant_pct']}%)") if r["weapon_enchants"] else "NONE"
        cc_str = ", ".join(f"{k}:{v}" for k, v in sorted(r["combat_consumables"].items())) or "0"
        bp = ("OK" if r["best_has_flask_or_elix"] else "NO ELIX") + "/" + ("food" if r["best_has_food"] else "NO FOOD")
        miss = "; ".join(r["missing"]) or "OK"
        lines.append(
            f"| {r['name']} | {r['spec']} | {fe_str} | {r['food_uptime_pct']:.0f}% | {we_str} | {cc_str} | {bp} | {miss} |"
        )

    worst = [r for r in res["players"] if r["score"] < 70 or not r["best_has_flask_or_elix"]]
    if worst:
        lines.append("\n**Players missing major consumables:**")
        for r in worst:
            lines.append(f"- **{r['name']}** ({r['spec']}): {', '.join(r['missing'])}")
    noted = [r for r in res["players"] if r.get("stacking_notes")]
    if noted:
        lines.append("\n**Non-stacking consume notes (informational):**")
        for r in noted:
            lines.append(f"- **{r['name']}**: {'; '.join(r['stacking_notes'])}")
    return "\n".join(lines)
