"""Deep healing, tank coverage, triage rescue, and tank survivability analyzer."""
from __future__ import annotations

import collections
from typing import Any

from .common import fmt_num

MANA_RECOVERY_KEYWORDS = (
    "innervate",
    "restore mana",
    "mana potion",
    "dark rune",
    "demonic rune",
    "mana tide",
    "shadowfiend",
    "evocation",
    "divine plea",
)

SELF_SUSTAIN_EXCLUDE_HEALERS = True


DISPEL_SCHOOLS = {
    "Priest": "Mag/Dis",
    "Paladin": "Mag/Poi/Dis",
    "Druid": "Cur/Poi",
    "Shaman": "Poi/Dis",
    "Mage": "Cur",
}


def analyze(
    bundle: dict[str, Any],
    early_death_n: int = 3,
    pos_res: dict[str, Any] | None = None,
) -> dict[str, Any]:
    players_by_id = bundle["players_by_id"]
    players_by_name = bundle["players_by_name"]
    total_boss_ms = max(1, bundle["total_boss_ms"])
    total_boss_min = total_boss_ms / 60_000.0
    best_meta = bundle["manifest"].get("best_pull") or {}
    best_fid = best_meta.get("fight")
    best_fight = bundle["boss_fights_by_id"].get(best_fid) if best_fid else None
    best_dur_ms = max(
        1,
        (best_fight.get("endTime", 0) - best_fight.get("startTime", 0)) if best_fight else 1,
    )

    hd_all = {e["id"]: e for e in bundle["tables"].get("healing") or [] if "id" in e}
    hd_best = {e["id"]: e for e in bundle["best_pull"].get("healing") or [] if "id" in e}
    dt_all = {e["id"]: e for e in bundle["tables"].get("damagetaken") or [] if "id" in e}
    dt_best = {e["id"]: e for e in bundle["best_pull"].get("damagetaken") or [] if "id" in e}
    hr_all = {e["id"]: e for e in bundle["tables"].get("healing_received") or [] if "id" in e}
    hr_best = {e["id"]: e for e in bundle["best_pull"].get("healing_received") or [] if "id" in e}
    pcasts = bundle["tables"].get("player_casts") or {}
    enc_casts_map = {e["id"]: int(e.get("total") or 0) for e in (bundle["tables"].get("casts") or []) if "id" in e}
    is_enc_scoped = bool(bundle.get("is_encounter_scoped"))
    pheal = bundle["tables"].get("player_healing") or {}

    tank_names = {p["name"] for p in bundle["players"] if p["is_tank"]}

    # Dispels per player
    dispels_by_pid: collections.Counter = collections.Counter()
    for ev in bundle["events"].get("dispels") or []:
        sid = ev.get("sourceID")
        if sid in players_by_id:
            dispels_by_pid[sid] += 1

    # Healer -> Tank healing share (prefer complete healing_received sources, fallback to healing.json targets)
    healer_to_tank: collections.Counter = collections.Counter()
    healer_to_all_tracked: collections.Counter = collections.Counter()
    if hr_all:
        for tid, entry in hr_all.items():
            tname = entry.get("name") or (players_by_id.get(tid) or {}).get("name")
            is_tank_tgt = tname in tank_names
            for src in entry.get("sources") or []:
                sname = src.get("name")
                amt = int(src.get("total") or 0)
                if not sname or amt <= 0:
                    continue
                healer_to_all_tracked[sname] += amt
                if is_tank_tgt:
                    healer_to_tank[sname] += amt
    else:
        for pid, entry in hd_all.items():
            sname = entry.get("name") or (players_by_id.get(pid) or {}).get("name")
            if not sname:
                continue
            for tgt in entry.get("targets") or []:
                amt = int(tgt.get("total") or 0)
                if tgt.get("name") in tank_names:
                    healer_to_tank[sname] += amt

    # Triage / rescue score: healing landed inside early deaths where victim survived >= 2.0s
    triage_heals: collections.Counter = collections.Counter()
    triage_attempts: collections.Counter = collections.Counter()
    deaths_by_fight: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    for d in bundle["tables"].get("deaths") or []:
        if d.get("fight") in bundle["boss_fights_by_id"]:
            deaths_by_fight[d["fight"]].append(d)

    # Also compute Tank physical mitigation & crits/crushes/parry-haste spikes from death windows
    sim_enc = bundle.get("sim_encounter") or {}
    parry_haste = bool(sim_enc.get("parry_haste"))
    can_crush = bool(sim_enc.get("can_crush"))
    min_base_damage = float(sim_enc.get("min_base_damage") or 0.0)
    swing_speed = float(sim_enc.get("swing_speed") or 0.0)
    healing_model = sim_enc.get("healing_model") if isinstance(sim_enc.get("healing_model"), dict) else None
    sim_ref_hps = float(healing_model["hps"]) if (healing_model and healing_model.get("hps")) else None
    parry_threshold_ms = int(swing_speed * 0.75 * 1000) if (parry_haste and swing_speed > 0) else 0

    tank_mit_stats: dict[str, dict[str, int]] = collections.defaultdict(
        lambda: {
            "hits": 0, "mitigated": 0, "unmitigated": 0,
            "crits": 0, "crushes": 0, "early_deaths": 0, "parry_haste_spikes": 0,
        }
    )

    for fid, ds in deaths_by_fight.items():
        ds.sort(key=lambda x: x.get("timestamp", 0))
        for idx, d in enumerate(ds):
            dname = d.get("name")
            is_early = idx < early_death_n
            if dname in tank_names:
                st = tank_mit_stats[dname]
                if is_early:
                    st["early_deaths"] += 1
                prev_melee_ts: int | None = None
                for ev in d.get("events") or []:
                    if ev.get("type") == "damage" and (ev.get("ability") or {}).get("name") == "Melee":
                        u = int(ev.get("unmitigatedAmount") or 0)
                        m = int(ev.get("mitigated") or 0)
                        if u > 0:
                            st["hits"] += 1
                            st["unmitigated"] += u
                            st["mitigated"] += m
                        ht = ev.get("hitType")
                        if ht == 2:
                            st["crits"] += 1
                        elif ht == 15:
                            st["crushes"] += 1
                        ts = ev.get("timestamp")
                        if parry_threshold_ms > 0 and isinstance(ts, (int, float)):
                            ts_i = int(ts)
                            if prev_melee_ts is not None and 0 < (ts_i - prev_melee_ts) < parry_threshold_ms:
                                st["parry_haste_spikes"] += 1
                            prev_melee_ts = ts_i
            if is_early and int(d.get("deathWindow") or 0) >= 2000:
                for src in (d.get("healing") or {}).get("sources") or []:
                    sname = src.get("name")
                    amt = int(src.get("total") or 0)
                    if sname and sname != dname and amt > 0:
                        triage_heals[sname] += amt
                        triage_attempts[sname] += 1

    healer_mana_map = {h["id"]: h for h in ((pos_res or {}).get("healer_mana") or [])}
    shred_map = {t["id"]: t for t in ((pos_res or {}).get("tank_armor_shred") or [])}

    # Build detailed healer rows (true healers + significant hybrid healers >= 150k)
    healer_rows = []
    self_sustain_rows = []
    for p in bundle["players"]:
        pid = p["id"]
        pname = p["name"]
        ha = hd_all.get(pid) or {}
        hb = hd_best.get(pid) or {}
        tot = int(ha.get("total") or 0)
        oh = int(ha.get("overheal") or 0)
        raw_tot = tot + oh
        oh_pct = (oh / raw_tot * 100.0) if raw_tot > 0 else 0.0
        best_tot = int(hb.get("total") or 0)
        best_oh = int(hb.get("overheal") or 0)
        best_oh_pct = (best_oh / (best_tot + best_oh) * 100.0) if (best_tot + best_oh) > 0 else 0.0

        # CPM and mana recovery casts (use encounter casts.json when encounter-scoped!)
        pc = pcasts.get(str(pid)) or []
        if is_enc_scoped:
            total_casts = enc_casts_map.get(pid, 0)
            cpm = round(total_casts / total_boss_min, 1) if (total_casts and total_boss_min > 0) else None
        else:
            total_casts = sum(int(x.get("total") or 0) for x in pc)
            cpm = round(total_casts / total_boss_min, 1) if (pc and total_boss_min > 0) else None
        mana_cd_counts: collections.Counter = collections.Counter()
        for x in pc:
            nm = x.get("name") or ""
            cnt = int(x.get("total") or 0)
            if any(k in nm.lower() for k in MANA_RECOVERY_KEYWORDS) and cnt > 0:
                mana_cd_counts[nm] += cnt
        mana_cd_list = [f"{nm} x{cnt}" for nm, cnt in mana_cd_counts.most_common()]

        # Spell breakdown (prefer complete player_healing, fallback to healing.json top-5)
        ph = pheal.get(str(pid)) or []
        spells_raw = ph if ph else (ha.get("abilities") or [])
        spells_sorted = sorted(spells_raw, key=lambda x: -(x.get("total") or 0))
        top_spells = []
        for sp in spells_sorted[:4]:
            st = int(sp.get("total") or 0)
            if st <= 0:
                continue
            soh = int(sp.get("overheal") or 0)
            share = (st / tot * 100.0) if tot > 0 else 0.0
            sp_oh_pct = (soh / (st + soh) * 100.0) if (ph and (st + soh) > 0) else None
            top_spells.append(
                {
                    "name": sp.get("name") or "?",
                    "total": st,
                    "share_pct": round(share, 1),
                    "overheal_pct": round(sp_oh_pct, 1) if sp_oh_pct is not None else None,
                }
            )

        if p["is_healer"] or tot >= 150_000:
            denom = tot if tot > 0 else max(1, healer_to_all_tracked[pname])
            tank_share = min(100.0, healer_to_tank[pname] / denom * 100.0) if denom > 0 else 0.0
            healer_rows.append(
                {
                    "id": pid,
                    "name": pname,
                    "spec": p["spec"],
                    "role": p["role"],
                    "overall_hps": round(tot / total_boss_ms * 1000.0, 1),
                    "raw_hps": round(raw_tot / total_boss_ms * 1000.0, 1),
                    "best_hps": round(best_tot / best_dur_ms * 1000.0, 1) if best_fight else 0.0,
                    "total_heal": tot,
                    "overheal_pct": round(oh_pct, 1),
                    "best_overheal_pct": round(best_oh_pct, 1),
                    "active_pct": round(min(100.0, (ha.get("activeTime") or 0) / total_boss_ms * 100.0), 1),
                    "cpm": cpm,
                    "dispels": dispels_by_pid[pid],
                    "dispel_schools": DISPEL_SCHOOLS.get(p.get("class") or "", "-"),
                    "mana_min_pct": (healer_mana_map.get(pid) or {}).get("min_mana_pct"),
                    "mana_med_pct": (healer_mana_map.get(pid) or {}).get("median_mana_pct"),
                    "tank_share_pct": round(tank_share, 1),
                    "triage_attempts": triage_attempts[pname],
                    "triage_healing": triage_heals[pname],
                    "mana_recovery": mana_cd_list,
                    "top_spells": top_spells,
                }
            )
        elif tot >= 5_000:
            self_sustain_rows.append(
                {
                    "id": pid,
                    "name": pname,
                    "spec": p["spec"],
                    "role": p["role"],
                    "total_heal": tot,
                    "top_spells": top_spells[:3],
                }
            )

    healer_rows.sort(key=lambda r: (0 if r["role"] == "healer" else 1, -r["total_heal"]))
    self_sustain_rows.sort(key=lambda r: -r["total_heal"])

    # Tank & High-Damage Target Healing Coverage
    tank_coverage = []
    raid_coverage_gaps = []
    for p in bundle["players"]:
        pid = p["id"]
        pname = p["name"]
        dt = int((dt_all.get(pid) or {}).get("total") or 0)
        dt_b = int((dt_best.get(pid) or {}).get("total") or 0)
        hr_e = hr_all.get(pid) or {}
        hr = int(hr_e.get("total") or 0)
        hr_oh = int(hr_e.get("overheal") or 0)
        hr_b = int((hr_best.get(pid) or {}).get("total") or 0)
        if dt <= 0:
            continue
        cov_pct = (hr / dt * 100.0) if hr_all else None
        best_cov_pct = (hr_b / dt_b * 100.0) if (hr_best and dt_b > 0) else None
        deficit = (dt - hr) if hr_all else None
        top_healers = [
            {"name": s.get("name") or "?", "total": int(s.get("total") or 0)}
            for s in sorted(hr_e.get("sources") or [], key=lambda x: -(x.get("total") or 0))[:4]
        ]

        row = {
            "id": pid,
            "name": pname,
            "spec": p["spec"],
            "role": p["role"],
            "dmg_taken": dt,
            "heal_received": hr if hr_all else None,
            "overheal_received": hr_oh if hr_all else None,
            "coverage_pct": round(cov_pct, 1) if cov_pct is not None else None,
            "deficit": deficit,
            "best_dmg_taken": dt_b,
            "best_heal_received": hr_b if hr_best else None,
            "best_coverage_pct": round(best_cov_pct, 1) if best_cov_pct is not None else None,
            "top_healers": top_healers,
            "flags": [],
        }

        if p["is_tank"]:
            st = tank_mit_stats[pname]
            mit_pct = (st["mitigated"] / st["unmitigated"] * 100.0) if st["unmitigated"] > 0 else None
            dtps = round(dt / total_boss_ms * 1000.0, 1)
            best_dtps = round(dt_b / best_dur_ms * 1000.0, 1)
            row["dtps"] = dtps
            row["best_dtps"] = best_dtps
            row["melee_mit_pct"] = round(mit_pct, 1) if mit_pct is not None else None
            row["melee_crits"] = st["crits"]
            row["melee_crushes"] = st["crushes"]
            row["early_deaths"] = st["early_deaths"]
            row["parry_haste_spikes"] = st["parry_haste_spikes"]
            row["sim_ref_hps"] = sim_ref_hps
            row["sim_parry_haste"] = parry_haste
            row["sim_can_crush"] = can_crush
            row["sim_min_base_damage"] = min_base_damage or None
            if cov_pct is not None and cov_pct < 75.0:
                row["flags"].append(f"UNDER-HEALED ({cov_pct:.1f}% cov, {fmt_num(deficit or 0)} deficit)")
            if st["crits"] > 0:
                row["flags"].append(f"MELEE CRITS ({st['crits']}x in deaths — check crit cap)")
            if st["crushes"] > 0:
                if can_crush:
                    row["flags"].append(f"CRUSHING BLOWS ({st['crushes']}x in deaths — boss can crush; check crush cap)")
                else:
                    row["flags"].append(f"CRUSHING BLOWS ({st['crushes']}x in deaths)")
            if parry_haste:
                if st["parry_haste_spikes"] > 0:
                    row["flags"].append(
                        f"PARRY HASTE EXPOSURE ({st['parry_haste_spikes']}x sub-{swing_speed:.1f}s melee double-hit — keep melee behind boss)"
                    )
                elif st["early_deaths"] > 0:
                    row["flags"].append("PARRY HASTE BOSS (tank died early — verify melee positioning behind boss)")
            if sim_ref_hps and sim_ref_hps > 0 and dt >= 25_000 and dtps > sim_ref_hps * 1.25:
                row["flags"].append(
                    f"HIGH TANK DTPS ({dtps:.0f}/s vs {sim_ref_hps:.0f} WoWSims ref HPS, {dtps / sim_ref_hps:.2f}x)"
                )
            if min_base_damage >= 3500 and st["early_deaths"] > 0 and mit_pct is not None and mit_pct < 55.0:
                row["flags"].append(
                    f"LOW MITIGATION VS HEAVY HITTER ({mit_pct:.1f}% mit vs {fmt_num(min_base_damage)} base melee)"
                )
            sh = shred_map.get(pid)
            if sh and sh.get("shredded_hits", 0) > 0:
                row["shredded_hits"] = sh["shredded_hits"]
                row["flags"].append(f"ARMOR SHRED ({sh['shredded_hits']} melee hits <= {fmt_num(sh['threshold_armor'])} armor)")
            tank_coverage.append(row)
        elif cov_pct is not None and dt >= 120_000 and cov_pct < 70.0:
            row["flags"].append(f"low heal coverage ({cov_pct:.1f}%)")
            raid_coverage_gaps.append(row)

    tank_coverage.sort(key=lambda r: -r["dmg_taken"])
    raid_coverage_gaps.sort(key=lambda r: r["coverage_pct"] if r["coverage_pct"] is not None else 999.0)

    total_raid_heal = sum(int(e.get("total") or 0) for e in hd_all.values())
    total_raid_oh = sum(int(e.get("overheal") or 0) for e in hd_all.values())
    raid_oh_pct = (total_raid_oh / (total_raid_heal + total_raid_oh) * 100.0) if (total_raid_heal + total_raid_oh) else 0.0

    sim_tank_profile = None
    if sim_enc:
        sim_tank_profile = {
            "name": sim_enc.get("name"),
            "parry_haste": parry_haste,
            "can_crush": can_crush,
            "min_base_damage": min_base_damage or None,
            "swing_speed": swing_speed or None,
            "ref_hps": sim_ref_hps,
        }

    return {
        "has_healing_received": bool(hr_all),
        "has_player_healing": bool(pheal),
        "raid_total_heal": total_raid_heal,
        "raid_hps": round(total_raid_heal / total_boss_ms * 1000.0, 1),
        "raid_overheal_pct": round(raid_oh_pct, 1),
        "sim_tank_profile": sim_tank_profile,
        "healers": healer_rows,
        "tank_coverage": tank_coverage,
        "raid_coverage_gaps": raid_coverage_gaps,
        "self_sustain": self_sustain_rows,
    }


def render_markdown(res: dict[str, Any]) -> str:
    lines = ["## 7. Healing, Triage & Tank Survivability\n"]
    lines.append(
        f"- **Raid Healing Output:** {fmt_num(res['raid_total_heal'])} effective ({res['raid_hps']:.0f} raid HPS) · "
        f"**Raid Overheal:** {res['raid_overheal_pct']:.1f}%\n"
    )
    stp = res.get("sim_tank_profile")
    if stp:
        bits = []
        if stp.get("parry_haste"):
            bits.append("Parry Haste")
        if stp.get("can_crush"):
            bits.append("Can Crush")
        if stp.get("min_base_damage"):
            bits.append(f"Base Melee {fmt_num(stp['min_base_damage'])}")
        if stp.get("swing_speed"):
            bits.append(f"{stp['swing_speed']:.1f}s swing")
        if stp.get("ref_hps"):
            bits.append(f"Ref HPS {stp['ref_hps']:.0f}")
        if bits:
            lines.append(f"- **WoWSims Tank Profile ({stp.get('name') or 'Boss'}):** " + " · ".join(bits) + "\n")

    if res["healers"]:
        lines.append("### Healer Breakdown, Triage & Spell Profile\n")
        lines.append("| Healer | Spec | Best HPS | Avg HPS | Overheal% | Tank% | CPM | Dispels | Triage (Dying) | Top Spells |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|---|---|")
        for r in res["healers"]:
            cpm_s = f"{r['cpm']:.1f}" if r["cpm"] is not None else "-"
            tri_s = f"{r['triage_attempts']}x ({fmt_num(r['triage_healing'])})" if r["triage_attempts"] else "0"
            sp_bits = []
            for sp in r["top_spells"][:3]:
                oh_bit = f"/{sp['overheal_pct']:.0f}%OH" if sp["overheal_pct"] is not None else ""
                sp_bits.append(f"{sp['name']} {sp['share_pct']:.0f}%{oh_bit}")
            lines.append(
                f"| {r['name']} | {r['spec']} | {r['best_hps']:.0f} | {r['overall_hps']:.0f} | "
                f"{r['overheal_pct']:.1f}% | {r['tank_share_pct']:.0f}% | {cpm_s} | {r['dispels']} | "
                f"{tri_s} | {', '.join(sp_bits) or '-'} |"
            )
        mana_lines = [
            f"**{r['name']}**: {', '.join(r['mana_recovery'])}"
            for r in res["healers"]
            if r["mana_recovery"]
        ]
        if mana_lines:
            lines.append("\n- **Healer Mana Recovery Used:** " + " · ".join(mana_lines))
        no_mana = [r["name"] for r in res["healers"] if r["role"] == "healer" and not r["mana_recovery"]]
        if no_mana and any(r["cpm"] is not None for r in res["healers"]):
            lines.append(f"- **Healers with 0 logged Mana CDs/Potions/Runes:** {', '.join(no_mana)}")
        lines.append("")

    if res["tank_coverage"]:
        lines.append("### Tank Healing Coverage & Physical Survivability\n")
        if res["has_healing_received"]:
            lines.append("| Tank | Spec | Dmg Taken | Heal Recv | Coverage% | Melee Mit% | Crits / Crush | Top Healers | Flags |")
            lines.append("|---|---|---:|---:|---:|---:|---:|---|---|")
            for r in res["tank_coverage"]:
                cov = f"{r['coverage_pct']:.1f}%" if r["coverage_pct"] is not None else "-"
                mit = f"{r['melee_mit_pct']:.1f}%" if r["melee_mit_pct"] is not None else "-"
                cc_s = f"{r['melee_crits']} / {r['melee_crushes']}"
                healers_s = ", ".join(f"{h['name']} ({fmt_num(h['total'])})" for h in r["top_healers"][:3]) or "-"
                flags_s = "; ".join(r["flags"]) or "OK"
                lines.append(
                    f"| {r['name']} | {r['spec']} | {fmt_num(r['dmg_taken'])} | "
                    f"{fmt_num(r['heal_received'] or 0)} | {cov} | {mit} | {cc_s} | {healers_s} | {flags_s} |"
                )
        else:
            lines.append("*(Re-fetch report to populate Healing Received per tank.)*")
            lines.append("| Tank | Spec | Dmg Taken | Melee Mit% | Crits / Crush | Early Deaths |")
            lines.append("|---|---|---:|---:|---:|---:|")
            for r in res["tank_coverage"]:
                mit = f"{r['melee_mit_pct']:.1f}%" if r["melee_mit_pct"] is not None else "-"
                lines.append(
                    f"| {r['name']} | {r['spec']} | {fmt_num(r['dmg_taken'])} | {mit} | "
                    f"{r['melee_crits']} / {r['melee_crushes']} | {r['early_deaths']} |"
                )
        lines.append("")

    if res["raid_coverage_gaps"]:
        lines.append("### Non-Tanks With Low Healing Coverage (<70% of Damage Taken)\n")
        for r in res["raid_coverage_gaps"][:8]:
            lines.append(
                f"- **{r['name']}** ({r['spec']}): took {fmt_num(r['dmg_taken'])}, "
                f"received {fmt_num(r['heal_received'] or 0)} (**{r['coverage_pct']:.1f}%** coverage)"
            )
        lines.append("")

    if res["self_sustain"]:
        lines.append("### Self-Sustain & Off-Healing (Non-Healers)\n")
        bits = [
            f"**{r['name']}** ({fmt_num(r['total_heal'])}: "
            + ", ".join(s["name"] for s in r["top_spells"][:2])
            + ")"
            for r in res["self_sustain"][:8]
        ]
        lines.append("- " + " · ".join(bits))
        lines.append("")

    return "\n".join(lines)
