"""Gear, enchants, weapon oils/stones, and Pre-BiS / Forever Top-Gear audit."""
from __future__ import annotations

from typing import Any

from .common import load_prebis


def analyze(bundle: dict[str, Any]) -> dict[str, Any]:
    ref_ench = bundle.get("ref_enchants") or {}
    slot_meta = ref_ench.get("slots") or {}
    min_ilvl = int(ref_ench.get("min_expected_ilvl") or 55)
    qual_names = ref_ench.get("quality_names") or {}
    known_strong_low = {n.strip().lower() for n in (ref_ench.get("known_strong_low_ilvl_items") or [])}
    ref_dir = bundle["ref_dir"]

    # Track temporary weapon enchants across CombatantInfo pulls too
    temp_by_player: dict[int, set[str]] = {}
    for ev in bundle["events"]["combatant_info"]:
        sid = ev.get("sourceID")
        for g in ev.get("gear") or []:
            te = g.get("temporaryEnchantName") or (
                f"TempEnchant#{g['temporaryEnchant']}" if g.get("temporaryEnchant") else None
            )
            if te:
                temp_by_player.setdefault(sid, set()).add(str(te))

    rows = []
    for p in bundle["players"]:
        pid = p["id"]
        gear = p.get("gear") or []
        spec = p["spec"]
        prebis, prebis_source = load_prebis(spec, ref_dir=ref_dir)
        prebis_slots = (prebis or {}).get("slots") or {}

        missing_standard: list[str] = []
        missing_rep: list[str] = []
        weak_items: list[dict[str, Any]] = []
        prebis_matches = 0
        prebis_checked = 0
        upgrade_suggestions: list[dict[str, Any]] = []
        slot_details: list[dict[str, Any]] = []
        temp_enchants: set[str] = set(temp_by_player.get(pid, set()))

        by_slot = {str(g.get("slot")): g for g in gear if g.get("slot") is not None}

        for snum in range(18):
            skey = str(snum)
            sm = slot_meta.get(skey, {"name": f"Slot {snum}", "enchant_tier": "none", "enchantable": False})
            sname = sm["name"]
            if snum in (3, 18):  # Shirt / Tabard
                continue
            g = by_slot.get(skey)
            if not g or (g.get("id") or 0) <= 0:
                # Off-hand (16) can be empty with a 2H weapon; Ranged (17) can be empty for some classes
                if snum not in (16, 17):
                    weak_items.append({"slot": sname, "name": "(EMPTY)", "ilvl": 0, "reason": "empty slot"})
                continue

            iid = g.get("id", 0)
            iname = g.get("name") or f"Item #{iid}"
            ilvl = g.get("itemLevel") or 0
            qual = g.get("quality") or 0
            pench = g.get("permanentEnchant")
            pench_name = g.get("permanentEnchantName") or (f"Enchant#{pench}" if pench else None)
            tench = g.get("temporaryEnchantName") or (
                f"TempEnchant#{g['temporaryEnchant']}" if g.get("temporaryEnchant") else None
            )
            if tench:
                temp_enchants.add(str(tench))

            tier = sm.get("enchant_tier", "none")
            if tier == "standard" and not pench:
                missing_standard.append(sname)
            elif tier == "rep" and not pench:
                missing_rep.append(sname)

            # Compare against curated Pre-BiS or observed Forever top-raider gear FIRST
            # so known BiS/Pre-BiS low-ilvl items are never falsely flagged as "weak".
            ref_slot = prebis_slots.get(skey)
            match_status = None
            top_ref_name = None
            is_known_meta = iname.strip().lower() in known_strong_low
            if ref_slot:
                prebis_checked += 1
                if prebis_source == "curated":
                    bis_ids = {x.get("id") for x in ref_slot.get("bis", [])}
                    pre_ids = {x.get("id") for x in ref_slot.get("prebis", [])}
                    if iid in bis_ids:
                        match_status = "BiS"
                        prebis_matches += 1
                        is_known_meta = True
                    elif iid in pre_ids:
                        match_status = "Pre-BiS"
                        prebis_matches += 1
                        is_known_meta = True
                    else:
                        match_status = "upgrade"
                        cands = ref_slot.get("prebis") or ref_slot.get("bis") or []
                        if cands:
                            top_ref_name = cands[0].get("name")
                elif prebis_source == "observed":
                    obs_items = ref_slot.get("items") or []
                    obs_ids = {x.get("id") for x in obs_items}
                    if iid in obs_ids:
                        match_status = "Top-Forever"
                        prebis_matches += 1
                        is_known_meta = True
                    else:
                        match_status = "non-meta"
                        if obs_items:
                            top_ref_name = f"{obs_items[0]['name']} ({obs_items[0]['pct']}%)"

            # Flag low-ilvl or green items (skip trinkets/ranged relics & known BiS/Top-Forever items)
            is_weak = False
            if snum not in (12, 13, 17) and not is_known_meta:
                if qual <= 2:
                    weak_items.append(
                        {"slot": sname, "name": iname, "ilvl": ilvl, "reason": qual_names.get(str(qual), "green")}
                    )
                    is_weak = True
                elif 0 < ilvl < min_ilvl:
                    weak_items.append({"slot": sname, "name": iname, "ilvl": ilvl, "reason": f"ilvl {ilvl} < {min_ilvl}"})
                    is_weak = True

            if ref_slot and match_status in ("upgrade", "non-meta") and top_ref_name and (is_weak or (tier == "standard" and not pench)):
                upgrade_suggestions.append(
                    {
                        "slot": sname,
                        "equipped": f"{iname} (i{ilvl})",
                        "target": top_ref_name,
                    }
                )

            slot_details.append(
                {
                    "slot": sname,
                    "enchantable": bool(sm.get("enchantable", False)),
                    "enchant_tier": tier,
                    "item_id": iid,
                    "name": iname,
                    "ilvl": ilvl,
                    "quality": qual,
                    "enchant": pench_name,
                    "temp_enchant": tench,
                    "ref_status": match_status,
                    "ref_top": top_ref_name,
                }
            )

        prebis_pct = round(prebis_matches / prebis_checked * 100.0) if prebis_checked else None
        ref_median_ilvl = (prebis or {}).get("median_ilvl")

        severity = len(missing_standard) * 2 + len(weak_items) * 2 + len(missing_rep)
        rows.append(
            {
                "id": pid,
                "name": p["name"],
                "role": p["role"],
                "subrole": p["subrole"],
                "spec": spec,
                "ilvl": p.get("item_level") or 0,
                "ref_median_ilvl": ref_median_ilvl,
                "missing_standard": missing_standard,
                "missing_rep": missing_rep,
                "weak_items": weak_items,
                "temp_enchants": sorted(temp_enchants),
                "prebis_source": prebis_source,
                "prebis_matches": prebis_matches,
                "prebis_checked": prebis_checked,
                "prebis_pct": prebis_pct,
                "upgrade_suggestions": upgrade_suggestions,
                "slots": slot_details,
                "severity": severity,
            }
        )

    rows.sort(key=lambda r: (-r["severity"], r["ilvl"], r["name"]))
    return {"min_expected_ilvl": min_ilvl, "players": rows}


def render_markdown(res: dict[str, Any]) -> str:
    exceptions = [r for r in res["players"] if r["missing_standard"] or r["weak_items"]]
    ok_count = len(res["players"]) - len(exceptions)
    lines = ["## Gear & Enchant Exceptions\n"]
    lines.append(
        f"Showing **{len(exceptions)}/{len(res['players'])}** players with missing standard enchants (Chest/Wrist/Hands/Feet/Back/MH) "
        f"or weak/green non-BiS slots (**{ok_count}** clean). Known low-ilvl BiS/Top-Forever items are excluded.\n"
    )
    if not exceptions:
        lines.append("All players have 6/6 standard enchants and no weak slots.")
        return "\n".join(lines)
    lines.append("| Player | Spec | iLvl | Std Ench | Rep Missing | Weak/Green Slots | Pre-BiS / Top Match |")
    lines.append("|---|---|---:|---:|---|---|---:|")
    for r in exceptions:
        std_done = max(0, 6 - len(r["missing_standard"]))
        ench_s = f"{std_done}/6 ({', '.join(r['missing_standard'])})" if r["missing_standard"] else "6/6"
        mr = ", ".join(r["missing_rep"]) if r["missing_rep"] else "-"
        wk = ", ".join(f"{w['slot']}: {w['name']} ({w['reason']})" for w in r["weak_items"][:3]) or "-"
        if len(r["weak_items"]) > 3:
            wk += f" +{len(r['weak_items']) - 3}"
        pb = (
            f"{r['prebis_matches']}/{r['prebis_checked']} ({r['prebis_pct']}%)"
            if r["prebis_checked"]
            else "-"
        )
        ilvl_s = f"{r['ilvl']}" + (f"/{r['ref_median_ilvl']:.0f}" if r["ref_median_ilvl"] else "")
        lines.append(f"| {r['name']} | {r['spec']} | {ilvl_s} | {ench_s} | {mr} | {wk} | {pb} |")
    return "\n".join(lines)
