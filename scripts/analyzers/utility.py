"""Raid utility, buff coverage, major cooldown usage, and Raid MVP shoutouts."""
from __future__ import annotations

import collections
import re
from typing import Any

from .common import fmt_num
from . import mechanics as mech_mod

MANA_CLASSES = {"Priest", "Mage", "Warlock", "Paladin", "Shaman", "Druid", "Hunter"}
PHYSICAL_SUBROLES = {"melee_dps", "ranged_physical", "tank"}

_RANK_SUFFIX_RE = re.compile(r"\s*\(rank\s+\d+\)\s*$", re.IGNORECASE)

_SLOT_GROUP_MEMBERS: dict[str, dict[str, set[str]]] = {
    "paladin_blessing": {
        "kings": {"blessing of kings", "greater blessing of kings"},
        "wisdom": {"blessing of wisdom", "greater blessing of wisdom"},
        "might": {"blessing of might", "greater blessing of might"},
        "sanctuary": {"blessing of sanctuary", "greater blessing of sanctuary"},
    }
}


def _strip_rank(name: str | None) -> str:
    return _RANK_SUFFIX_RE.sub("", (name or "").strip()).strip().lower()


def _expand_buff_matches(
    rb: dict[str, Any],
    ws_buffs: dict[str, Any],
) -> set[str]:
    """Expand match_names with equivalent buff labels from reference/wowsims/buffs.json."""
    match_low = {_strip_rank(m) for m in rb.get("match_names", []) if m}
    entries = (ws_buffs or {}).get("entries") or []
    cat = rb.get("wowsims_category") or ""
    stat_filter = rb.get("wowsims_stat") or ""
    if cat and entries:
        for e in entries:
            if not isinstance(e, dict) or e.get("deprecated"):
                continue
            if e.get("category") != cat:
                continue
            if stat_filter and stat_filter not in (e.get("stats") or []):
                continue
            lbl = _strip_rank(e.get("label"))
            if lbl:
                match_low.add(lbl)
    res_school = rb.get("wowsims_resistance_school") or ""
    if res_school:
        rg = ((ws_buffs or {}).get("resistance_groups") or {}).get(res_school) or {}
        for lbl in rg.get("dedicated_labels") or []:
            nm = _strip_rank(lbl)
            if nm:
                match_low.add(nm)
    return match_low


def _compute_alive_ms_by_pid(bundle: dict[str, Any]) -> dict[int, int]:
    """Estimate alive time (ms) across boss pulls for each player."""
    players = bundle["players"]
    players_by_id = bundle["players_by_id"]
    boss_fights_by_id = bundle.get("boss_fights_by_id") or {f["id"]: f for f in bundle["boss_fights"] if "id" in f}
    first_death: dict[tuple[int, int], int] = {}
    for ev in (bundle.get("events") or {}).get("deaths") or []:
        fid = ev.get("fight")
        tid = ev.get("targetID")
        ts = int(ev.get("timestamp") or 0)
        if fid in boss_fights_by_id and tid in players_by_id:
            k = (fid, tid)
            if k not in first_death or ts < first_death[k]:
                first_death[k] = ts
    alive_ms: dict[int, int] = {p["id"]: 0 for p in players}
    for f in bundle["boss_fights"]:
        fid = f["id"]
        fs = int(f.get("startTime") or 0)
        fe = int(f.get("endTime") or 0)
        fdur = max(0, fe - fs)
        for pid in alive_ms:
            dts = first_death.get((fid, pid))
            if dts is not None and fs <= dts <= fe:
                alive_ms[pid] += max(0, dts - fs)
            else:
                alive_ms[pid] += fdur
    return alive_ms


def _applies_to_player(applies_to: str, p: dict[str, Any]) -> bool:
    if applies_to == "all":
        return True
    if applies_to == "mana_users":
        return p.get("class") in MANA_CLASSES and p.get("spec") not in ("Druid-Feral", "Druid-Guardian")
    if applies_to == "physical":
        return p.get("subrole") in PHYSICAL_SUBROLES
    if applies_to == "melee":
        return p.get("subrole") in ("melee_dps", "tank")
    return True


def analyze(
    bundle: dict[str, Any],
    wipes_res: dict[str, Any] | None = None,
    perf_res: dict[str, Any] | None = None,
    cons_res: dict[str, Any] | None = None,
    mech_res: dict[str, Any] | None = None,
    heal_res: dict[str, Any] | None = None,
    enc_mech_results: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    players = bundle["players"]
    players_by_id = bundle["players_by_id"]
    total_boss_ms = max(1, bundle["total_boss_ms"])
    total_pulls = max(1, len(bundle["boss_fights"]))
    ref_cd = bundle.get("ref_cooldowns") or {}
    ref_ws_buffs = bundle.get("ref_wowsims_buffs") or {}
    pbuffs = bundle["tables"].get("player_buffs") or {}
    pcasts = bundle["tables"].get("player_casts") or {}
    casts_fallback = {e["id"]: e.get("abilities") or [] for e in bundle["tables"].get("casts") or [] if "id" in e}

    classes_present = {p["class"] for p in players if p.get("class")}
    class_counts = collections.Counter(p.get("class") for p in players if p.get("class"))
    alive_ms_by_pid = _compute_alive_ms_by_pid(bundle)

    # Collect per-player aura presence from combatant_info as a fallback for long buffs
    ci_auras_by_pid: dict[int, set[tuple[str, int | None]]] = collections.defaultdict(set)
    for ev in (bundle.get("events") or {}).get("combatant_info") or []:
        if not isinstance(ev, dict):
            continue
        src = ev.get("sourceID")
        if src is None:
            continue
        try:
            pid_i = int(src)
        except (TypeError, ValueError):
            continue
        for a in ev.get("auras") or []:
            if not isinstance(a, dict):
                continue
            nm = _strip_rank(a.get("name"))
            if not nm:
                continue
            raw_gid = a.get("ability") if a.get("ability") is not None else a.get("guid")
            gid_i: int | None = None
            if raw_gid is not None:
                try:
                    gid_i = int(raw_gid)
                except (TypeError, ValueError):
                    gid_i = None
            ci_auras_by_pid[pid_i].add((nm, gid_i))

    # Track distinct slot-group buffs held per player across player_buffs and combatant_info
    slot_counts: dict[str, dict[int, int]] = {}
    for gname, members in _SLOT_GROUP_MEMBERS.items():
        name_to_key = {nm: key for key, names in members.items() for nm in names}
        by_pid: dict[int, int] = {}
        for p in players:
            pid = p["id"]
            seen_keys: set[str] = set()
            for a in pbuffs.get(str(pid)) or []:
                if int(a.get("totalUses") or 0) > 0 or int(a.get("totalUptime") or 0) > 0:
                    key = name_to_key.get(_strip_rank(a.get("name")))
                    if key:
                        seen_keys.add(key)
            for nm, _gid in ci_auras_by_pid.get(pid, ()):
                key = name_to_key.get(nm)
                if key:
                    seen_keys.add(key)
            by_pid[pid] = len(seen_keys)
        slot_counts[gname] = by_pid

    # 1. Raid Buff Coverage Audit
    # Note: In Classic/Forever WCL logs, long pre-pull raid buffs (Fortitude, MotW, Kings, etc.)
    # often only emit buff events when a player dies or gets rebuffed, so raw totalUptime
    # under-counts survivors. Therefore:
    #   - kind == "long_buff": report roster coverage (how many eligible players had it logged) & flag missing (0 uses)
    #   - kind == "combat_buff": report real uptime % (e.g. Battle Shout) & flag low (<65%)
    raid_buffs_out = []
    for rb in ref_cd.get("raid_buffs", []):
        req = set(rb.get("required_classes", []))
        if req and not (req & classes_present):
            continue
        kind = rb.get("kind", "long_buff")
        match_low = _expand_buff_matches(rb, ref_ws_buffs)
        excl_guids = {int(g) for g in (rb.get("exclude_guids") or [])}
        slot_group = rb.get("slot_group")
        slots_cls = rb.get("slots_per_class")
        alt_classes_present = bool((req - {slots_cls}) & classes_present) if slots_cls else False
        slot_cap = class_counts.get(slots_cls, 0) if (slot_group and slots_cls and not alt_classes_present) else 0
        party_scoped = bool(rb.get("party_scoped"))
        eligible = [p for p in players if _applies_to_player(rb.get("applies_to", "all"), p)]
        if not eligible:
            continue

        # Precompute aura (up_ms, uses, has_ci) per eligible player
        player_stats: dict[int, tuple[int, int, bool]] = {}
        for p in eligible:
            auras = pbuffs.get(str(p["id"])) or []
            up_ms = 0
            uses = 0
            for a in auras:
                raw_gid = a.get("guid")
                gid_i: int | None = None
                if raw_gid is not None:
                    try:
                        gid_i = int(raw_gid)
                    except (TypeError, ValueError):
                        gid_i = None
                if gid_i in excl_guids:
                    continue
                if _strip_rank(a.get("name")) in match_low:
                    up_ms += int(a.get("totalUptime") or 0)
                    uses += int(a.get("totalUses") or 0)
            has_ci = False
            if uses == 0 and up_ms == 0 and kind == "long_buff":
                for nm, gid_i in ci_auras_by_pid.get(p["id"], ()):
                    if nm in match_low and gid_i not in excl_guids:
                        has_ci = True
                        break
            player_stats[p["id"]] = (up_ms, uses, has_ci)

        # For party-scoped combat buffs (e.g. Battle Shout), only evaluate provider-class
        # players and non-provider players inferred to be in a provider's party.
        min_prov_uses = 0
        if party_scoped:
            prov_uses = [player_stats[p["id"]][1] for p in eligible if p.get("class") in req and player_stats[p["id"]][1] > 0]
            min_prov_uses = min(prov_uses) if prov_uses else 0

        uptimes = []
        covered_cnt = 0
        eff_eligible = 0
        missing_players = []
        low_players = []
        for p in eligible:
            up_ms, uses, has_ci = player_stats[p["id"]]
            has_buff = uses > 0 or up_ms > 0 or has_ci
            if party_scoped and p.get("class") not in req:
                min_group_uses = max(2, int(min_prov_uses * 0.25)) if min_prov_uses >= 4 else 1
                if uses < min_group_uses:
                    continue
            if (
                not has_buff
                and slot_group
                and slot_cap > 0
                and slot_counts.get(slot_group, {}).get(p["id"], 0) >= slot_cap
            ):
                continue
            eff_eligible += 1
            denom_ms = (
                max(1, alive_ms_by_pid.get(p["id"], total_boss_ms))
                if kind == "combat_buff"
                else total_boss_ms
            )
            pct = min(100.0, up_ms / denom_ms * 100.0)
            uptimes.append(pct)
            if has_buff:
                covered_cnt += 1
                if kind == "combat_buff" and pct < 65.0:
                    low_players.append(f"{p['name']} ({pct:.0f}%)")
            else:
                missing_players.append(p["name"])
        if eff_eligible == 0:
            continue
        avg_up = sum(uptimes) / len(uptimes) if uptimes else 0.0
        cov_pct = covered_cnt / eff_eligible * 100.0
        if rb.get("optional") and covered_cnt == 0:
            continue
        # Classic/Forever WCL often omits pre-pull long buffs entirely (0% across the entire raid)
        if kind == "long_buff" and covered_cnt == 0:
            continue
        raid_buffs_out.append(
            {
                "name": rb["name"],
                "kind": kind,
                "eligible": eff_eligible,
                "covered": covered_cnt,
                "coverage_pct": round(cov_pct, 1),
                "avg_uptime_pct": round(avg_up, 1),
                "missing": missing_players,
                "low": low_players,
                "optional": bool(rb.get("optional")),
            }
        )

    # 2. Cooldown, Defensive, Battle-Rez & Utility Tracking
    # Build lookup of player cast counts {pid: {spell_lower: (canonical_name, count)}}
    casts_by_pid: dict[int, dict[str, tuple[str, int]]] = {}
    has_full_casts = bool(pcasts)
    for p in players:
        pid = p["id"]
        src = pcasts.get(str(pid)) if has_full_casts else casts_fallback.get(pid, [])
        cmap: dict[str, tuple[str, int]] = {}
        for item in src or []:
            nm = item.get("name") or ""
            cnt = int(item.get("total") or 0)
            if nm and cnt > 0:
                low = nm.lower()
                prev = cmap.get(low, (nm, 0))
                cmap[low] = (nm, prev[1] + cnt)
        casts_by_pid[pid] = cmap

    cooldown_summary: list[dict[str, Any]] = []
    unused_high_impact: list[dict[str, Any]] = []
    player_cooldowns: dict[str, list[str]] = collections.defaultdict(list)

    for cd in ref_cd.get("cooldowns", []):
        cd_name = cd["name"]
        cd_low = cd_name.lower()
        cd_classes = set(cd.get("classes", []))
        cd_specs = set(cd.get("specs", []))
        cd_roles = set(cd.get("roles", ["all"]))
        eligible = [
            p
            for p in players
            if p.get("class") in cd_classes
            and ("all" in cd_roles or p["role"] in cd_roles)
            and (not cd_specs or p.get("spec") in cd_specs)
        ]
        if not eligible:
            continue
        used_by = []
        unused_by = []
        total_casts = 0
        for p in eligible:
            cmap = casts_by_pid.get(p["id"], {})
            cnt = 0
            for k, (_, c) in cmap.items():
                if k == cd_low or k.startswith(cd_low):
                    cnt += c
            if cnt > 0:
                total_casts += cnt
                used_by.append({"name": p["name"], "role": p["role"], "count": cnt})
                player_cooldowns[p["name"]].append(f"{cd_name} x{cnt}")
            else:
                unused_by.append(p["name"])

        # Pre-pull buff-based raid CDs (e.g. Soulstone Resurrection applied before pull)
        buff_note = None
        if cd.get("check_raid_buff") and total_casts == 0:
            buff_hits = []
            for pid_s, auras in pbuffs.items():
                for a in auras:
                    if _strip_rank(a.get("name")) == cd_low and int(a.get("totalUses") or 0) > 0:
                        tname = (players_by_id.get(int(pid_s)) or {}).get("name", pid_s)
                        u = int(a["totalUses"])
                        total_casts += u
                        buff_hits.append(f"on {tname} ({u})")
            if buff_hits:
                buff_note = "pre-pull buff: " + ", ".join(buff_hits[:4])
                used_by = [{"name": buff_note, "role": "raid", "count": total_casts}]
                unused_by = []

        entry = {
            "name": cd_name,
            "category": cd.get("category", "utility"),
            "total_casts": total_casts,
            "eligible_count": len(eligible),
            "used_by": sorted(used_by, key=lambda x: -x["count"]),
            "unused_by": unused_by,
            "high_impact": bool(cd.get("high_impact")),
            "buff_note": buff_note,
        }
        if total_casts > 0 or cd.get("high_impact"):
            cooldown_summary.append(entry)
        if has_full_casts and cd.get("high_impact") and unused_by:
            unused_high_impact.append(
                {
                    "ability": cd_name,
                    "category": cd.get("category"),
                    "players": unused_by,
                    "total_casts": total_casts,
                }
            )

    # 3. Raid MVPs / Positive Shoutouts (transparent composite score + specific awards!)
    early_deaths_map = dict(wipes_res["early_by_player"]) if wipes_res else {}
    all_deaths_map = dict(wipes_res["all_by_player"]) if wipes_res else {}
    cons_map = {r["name"]: r for r in (cons_res or {}).get("players", [])}
    avoid_by_player: collections.Counter = collections.Counter()
    mech_sources = enc_mech_results if enc_mech_results else ([mech_res] if mech_res else [])
    for mres in mech_sources:
        if not mres:
            continue
        unified = mres.get("unified")
        if unified:
            for u in unified:
                if not mech_mod.is_personal_avoidable_mechanic(u):
                    continue
                for o in u.get("offenders") or []:
                    pn = o.get("name")
                    if pn:
                        avoid_by_player[pn] += int(o.get("total") or 0)
        else:
            for sec in mres.get("avoidable") or []:
                for o in sec.get("offenders") or []:
                    pn = o.get("name")
                    if pn:
                        avoid_by_player[pn] += int(o.get("total") or 0)

    perf_by_name: dict[str, dict[str, Any]] = {}
    if perf_res:
        for grp in ("dps", "tanks", "healers"):
            for r in perf_res.get(grp, []):
                perf_by_name[r["name"]] = r

    mvp_scores = []
    for p in players:
        pname = p["name"]
        ed = early_deaths_map.get(pname, 0)
        avoid = avoid_by_player.get(pname, 0)
        crow = cons_map.get(pname) or {}
        cscore = crow.get("score", 50)
        prow = perf_by_name.get(pname) or {}

        # Score out of 100: survival (35) + clean mechanics (30) + consumes (20) + output/dispels (15)
        surv_pts = max(0.0, 35.0 - ed * 9.0)
        mech_pts = max(0.0, 30.0 - (avoid / max(1, total_pulls)) / 120.0)
        cons_pts = (cscore / 100.0) * 20.0
        out_pts = 10.0
        if prow:
            bp = prow.get("bench_pct")
            if bp is not None:
                out_pts = min(15.0, (bp / 80.0) * 15.0)
            elif not prow.get("flags"):
                out_pts = 13.0
            else:
                out_pts = 6.0
        total_pts = round(surv_pts + mech_pts + cons_pts + out_pts, 1)
        mvp_scores.append(
            {
                "name": pname,
                "spec": p["spec"],
                "role": p["role"],
                "score": total_pts,
                "early_deaths": ed,
                "total_deaths": all_deaths_map.get(pname, 0),
                "avoidable_dmg": avoid,
                "consume_score": cscore,
                "best_dps": prow.get("best_dps"),
                "best_hps": prow.get("best_hps"),
                "dispels": prow.get("dispels", 0),
            }
        )
    mvp_scores.sort(key=lambda x: (-x["score"], x["early_deaths"], x["avoidable_dmg"]))

    # Named Awards
    awards: list[dict[str, str]] = []
    if mvp_scores:
        # Cleanest Execution (lowest avoidable + <= 1 early death, non-tank)
        clean_cands = [x for x in mvp_scores if x["role"] != "tank" and x["early_deaths"] <= 1]
        if clean_cands:
            best_clean = min(clean_cands, key=lambda x: (x["avoidable_dmg"], x["early_deaths"], -x["score"]))
            awards.append(
                {
                    "award": "Cleanest Mechanics",
                    "player": best_clean["name"],
                    "detail": f"{fmt_num(best_clean['avoidable_dmg'])} avoidable dmg across {total_pulls} pulls, {best_clean['early_deaths']} early deaths",
                }
            )
        # Top DPS on Best Pull
        dps_cands = [x for x in mvp_scores if x["role"] == "dps" and (x.get("best_dps") or 0) > 0]
        if dps_cands:
            top_dps = max(dps_cands, key=lambda x: x["best_dps"] or 0)
            awards.append(
                {
                    "award": "Top Boss DPS (Best Pull)",
                    "player": top_dps["name"],
                    "detail": f"{top_dps['best_dps']:.0f} DPS",
                }
            )
        # Triage / Healing MVP
        if heal_res and heal_res.get("healers"):
            top_h = max(heal_res["healers"], key=lambda h: (h["triage_attempts"], h["total_heal"]))
            awards.append(
                {
                    "award": "Triage & Healing MVP",
                    "player": top_h["name"],
                    "detail": f"{top_h['overall_hps']:.0f} avg HPS, {top_h['triage_attempts']}x heals on dying teammates ({fmt_num(top_h['triage_healing'])})",
                }
            )
        # Consume Champion
        if cons_res and cons_res.get("players"):
            top_c = max(
                cons_res["players"],
                key=lambda r: (r["score"], sum(r["combat_consumables"].values())),
            )
            cc_cnt = sum(top_c["combat_consumables"].values())
            awards.append(
                {
                    "award": "Preparedness / Consumes MVP",
                    "player": top_c["name"],
                    "detail": f"score {top_c['score']}/100, {cc_cnt} combat consumes used",
                }
            )
        # Utility / Dispel MVP
        disp_cands = [x for x in mvp_scores if (x.get("dispels") or 0) >= 20]
        if disp_cands:
            top_d = max(disp_cands, key=lambda x: x["dispels"])
            awards.append(
                {
                    "award": "Dispel Workhorse",
                    "player": top_d["name"],
                    "detail": f"{top_d['dispels']} dispels",
                }
            )

    return {
        "has_full_casts": has_full_casts,
        "raid_buffs": raid_buffs_out,
        "cooldowns": cooldown_summary,
        "unused_high_impact": unused_high_impact,
        "player_cooldowns": dict(player_cooldowns),
        "mvp_rankings": mvp_scores,
        "awards": awards,
    }


def render_markdown(res: dict[str, Any]) -> str:
    lines = ["## 8. Raid Buffs, Cooldowns & Raid MVPs\n"]

    if res["raid_buffs"]:
        lines.append("### Raid Buff Coverage (Boss Pulls)\n")
        lines.append("| Raid Buff | Coverage | Eligible | Missing (0 logged) | Low Combat Uptime (<65%) |")
        lines.append("|---|---:|---:|---|---|")
        for rb in res["raid_buffs"]:
            cov_s = (
                f"{rb['covered']}/{rb['eligible']} ({rb['coverage_pct']:.0f}%)"
                if rb["kind"] == "long_buff"
                else f"{rb['avg_uptime_pct']:.0f}% avg uptime"
            )
            miss = ", ".join(rb["missing"][:6]) + (f" (+{len(rb['missing'])-6})" if len(rb["missing"]) > 6 else "")
            low = ", ".join(rb["low"][:5]) + (f" (+{len(rb['low'])-5})" if len(rb["low"]) > 5 else "")
            lines.append(
                f"| {rb['name']} | {cov_s} | {rb['eligible']} | {miss or '-'} | {low or '-'} |"
            )
        lines.append("")

    lines.append("### Major Cooldowns, Battle Rezzes & Defensives\n")
    if not res["has_full_casts"]:
        lines.append("*(Re-fetch report to populate full per-player cast tables for exact CD counts.)*\n")
    if res["cooldowns"]:
        lines.append("| Cooldown | Category | Total Casts | Used By | Unused By (Eligible) |")
        lines.append("|---|---|---:|---|---|")
        for cd in res["cooldowns"]:
            if cd.get("buff_note"):
                used = cd["buff_note"]
            else:
                used = ", ".join(f"{u['name']} ({u['count']})" for u in cd["used_by"][:5]) or "**NONE**"
            unused = ", ".join(cd["unused_by"][:5]) + (f" (+{len(cd['unused_by'])-5})" if len(cd["unused_by"]) > 5 else "")
            lines.append(
                f"| {cd['name']} | {cd['category']} | {cd['total_casts']} | {used} | {unused or '-'} |"
            )
        lines.append("")

    if res["unused_high_impact"]:
        lines.append("**High-Impact Cooldowns Left Unused:**")
        for u in res["unused_high_impact"]:
            lines.append(f"- **{u['ability']}** ({u['category']}): 0 casts by {', '.join(u['players'])}")
        lines.append("")

    if res["awards"] or res["mvp_rankings"]:
        lines.append("### Raid MVPs & Shoutouts\n")
        for a in res["awards"]:
            lines.append(f"- **{a['award']}:** **{a['player']}** — {a['detail']}")
        if res["mvp_rankings"]:
            top5 = ", ".join(f"**{r['name']}** ({r['score']:.0f}/100)" for r in res["mvp_rankings"][:5])
            lines.append(f"\n**Top 5 Overall Reliability (Survival + Clean Mechanics + Consumes + Output):** {top5}\n")

    return "\n".join(lines)
