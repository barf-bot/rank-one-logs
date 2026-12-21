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
from typing import Any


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

    # Build numeric temporaryEnchant ID -> readable name map from players' gear
    temp_id_names: dict[int, str] = {}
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
            if _match_category(aid, aname, cats.get("food", {}), excluded):
                ci_food_pulls[sid].add(fid)
            if _match_category(aid, aname, cats.get("flask", {}), excluded):
                ci_flask_pulls[sid].add(fid)

    # 2. In-combat consumable casts from events/consumable_casts.json
    combat_by_player: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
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
        ckey = id_to_ckey.get(aid)
        if not ckey:
            aname = (abilities.get(aid) or "").lower()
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

        def _extract(aura_list: list[dict[str, Any]], denom_ms: float) -> dict[str, Any]:
            found: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
            for a in aura_list:
                gid = a.get("guid")
                nm = a.get("name") or ""
                for cname, cdef in cats.items():
                    if _match_category(gid, nm, cdef, excluded):
                        found[cname].append(
                            {
                                "name": nm,
                                "uptime_pct": round(min(100.0, (a.get("totalUptime") or 0) / max(1, denom_ms) * 100.0), 1),
                                "uses": a.get("totalUses") or 0,
                            }
                        )
            return found

        best_meta = bundle["manifest"].get("best_pull") or {}
        best_fid = best_meta.get("fight")
        best_f = bundle["boss_fights_by_id"].get(best_fid) if best_fid else None
        best_ms = max(1, (best_f["endTime"] - best_f["startTime"]) if best_f else 1)

        found_all = _extract(all_auras, total_boss_ms)
        found_best = _extract(best_auras, best_ms)

        # Combine flasks & role-appropriate elixirs
        flasks_all = found_all.get("flask", [])
        elixirs_all = []
        for ck in ("elixir_physical", "elixir_caster", "elixir_defensive"):
            elixirs_all.extend(found_all.get(ck, []))
        food_all = found_all.get("food", [])
        drink_all = found_all.get("stamina_drink", [])

        # Best-pull check (crucial: did they have consumes on the 4.87% pull?)
        best_has_flask_or_elix = any(found_best.get(ck) for ck in want_elix_cats)
        best_has_food = bool(found_best.get("food"))
        overall_has_flask_or_elix = any(found_all.get(ck) for ck in want_elix_cats)
        overall_food_uptime = max((x["uptime_pct"] for x in food_all), default=0.0)
        overall_elix_uptime = max(
            (x["uptime_pct"] for ck in want_elix_cats for x in found_all.get(ck, [])),
            default=0.0,
        )

        pulls_seen = max(1, len(ci_pulls_by_player.get(pid, set())) or total_pulls)
        weap_pct = round(len(ci_weap_pulls.get(pid, set())) / pulls_seen * 100.0)
        cc = combat_by_player.get(pid, collections.Counter())
        total_combat_uses = sum(cc.values())

        missing: list[str] = []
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
                "missing": missing,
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
    }


def render_markdown(res: dict[str, Any]) -> str:
    bf = res["best_fight_id"]
    lines = ["## 4. Consumables Audit\n"]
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
    return "\n".join(lines)
