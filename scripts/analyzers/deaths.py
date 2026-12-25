"""Forensic death autopsy analyzer with true danger window, proportional overkill & context."""
from __future__ import annotations

import collections
from typing import Any

from .common import fmt_dur, fmt_num
from . import positioning

SELF_DAMAGE_PATTERNS = (
    "goblin sapper",
    "super sapper",
    "hellfire",
    "dark rune",
    "demonic rune",
    "sacrificial",
)

SURVIVAL_CONSUME_KEYWORDS = (
    "healthstone",
    "healing potion",
    "protection potion",
    "whipper root",
    "night dragon",
    "crystal spire",
    "bandage",
)

DANGER_GAP_MS = 6000


def _avoidable_matcher(
    cfg: dict[str, Any] | None,
    baseline: dict[str, Any] | None = None,
) -> list[tuple[set[int], str, str]]:
    """Return [(ability_ids, lower_name, applies_to), ...] from curated + empirical rules."""
    out: list[tuple[set[int], str, str]] = []
    seen: set[str] = set()
    for m in (cfg or {}).get("mechanics") or []:
        cls = m.get("classification") or ""
        if cls in ("strictly_avoidable", "spread_positioning", "tank_only"):
            nm = (m.get("name") or "").lower()
            applies = "non_tanks" if cls == "tank_only" else m.get("applies_to", "all")
            out.append(({int(x) for x in m.get("ids", [])}, nm, applies))
            seen.add(nm)
    for ab in (cfg or {}).get("avoidable_abilities") or []:
        nm = (ab.get("name") or "").lower()
        if nm in seen:
            continue
        out.append(({int(x) for x in ab.get("ids", [])}, nm, ab.get("applies_to", "all")))
        seen.add(nm)
    for nm, info in ((baseline or {}).get("abilities") or {}).items():
        low = nm.lower()
        if low in seen:
            continue
        cls = info.get("classification") or ""
        if cls in ("strictly_avoidable", "tank_only"):
            applies = "non_tanks" if cls == "tank_only" else "all"
            out.append(({int(x) for x in info.get("ids", [])}, low, applies))
            seen.add(low)
    return out


def _is_avoidable(ab_id: Any, ab_name: str, is_tank: bool, matchers: list[tuple[set[int], str, str]]) -> bool:
    low = (ab_name or "").lower()
    for ids, mname, applies in matchers:
        if applies == "non_tanks" and is_tank:
            continue
        if (isinstance(ab_id, int) and ab_id in ids) or (mname and low == mname):
            return True
    return False


def _compute_danger_window(events: list[dict[str, Any]], death_ts: int, fallback_ms: int) -> tuple[int, int | None]:
    """Walk backwards from death across WCL's recent event slice for spike timing & max HP.

    Note: WCL tables/deaths.json events[] only holds the last ~3 damage events
    (no heals), so healing totals MUST always come from d["healing"]["total"].
    """
    if not events:
        return fallback_ms, None
    ordered = sorted(
        [e for e in events if isinstance(e, dict) and isinstance(e.get("timestamp"), (int, float))],
        key=lambda e: int(e["timestamp"]),
    )
    if not ordered:
        return fallback_ms, None

    max_hp = None
    for e in reversed(ordered):
        mhp = e.get("maxHitPoints")
        if isinstance(mhp, (int, float)) and mhp > 0:
            max_hp = int(mhp)
            break

    start_ts = death_ts
    last_dmg_ts = death_ts
    seen_dmg = False
    for e in reversed(ordered):
        ts = int(e["timestamp"])
        et = e.get("type")
        if et == "damage" and int(e.get("amount") or 0) > 0:
            if seen_dmg and (last_dmg_ts - ts) > DANGER_GAP_MS:
                break
            seen_dmg = True
            last_dmg_ts = ts
            start_ts = ts
        elif et == "heal" and seen_dmg:
            hp = e.get("hitPoints")
            mhp = e.get("maxHitPoints") or max_hp
            if isinstance(hp, (int, float)) and mhp and hp >= mhp * 0.90:
                break
    if not seen_dmg:
        return fallback_ms, max_hp
    # If the 3-event slice is tiny (<1.5s) but fallback deathWindow is long (>=3s),
    # prefer fallback deathWindow ONLY if the first event isn't right at death
    span = max(0, death_ts - start_ts)
    if len(ordered) <= 3 and fallback_ms >= 3000 and span >= 2000:
        return fallback_ms, max_hp
    return span, max_hp


def analyze(
    bundle: dict[str, Any],
    early_death_n: int = 3,
    pos_res: dict[str, Any] | None = None,
) -> dict[str, Any]:
    players_by_id = bundle["players_by_id"]
    fights_by_id = bundle["boss_fights_by_id"]
    abilities = bundle["abilities_by_id"]
    matchers = _avoidable_matcher(bundle.get("encounter_cfg"), bundle.get("encounter_baseline"))
    shred_baselines = {
        t["id"]: float(t["threshold_armor"])
        for t in ((pos_res or {}).get("tank_armor_shred") or [])
    }

    # Index survival consumable casts
    surv_casts: dict[tuple[int, int], list[tuple[int, str]]] = collections.defaultdict(list)
    for ev in bundle["events"].get("consumable_casts") or []:
        fid = ev.get("fight")
        sid = ev.get("sourceID")
        aid = ev.get("abilityGameID")
        aname = abilities.get(aid, "")
        if fid in fights_by_id and sid in players_by_id:
            if any(k in aname.lower() for k in SURVIVAL_CONSUME_KEYWORDS):
                surv_casts[(fid, sid)].append((int(ev.get("timestamp") or 0), aname))

    raw_entries = bundle["tables"].get("deaths") or []
    by_fight: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)
    if raw_entries:
        for d in raw_entries:
            fid = d.get("fight")
            pid = d.get("id")
            if fid in fights_by_id and pid in players_by_id:
                by_fight[fid].append(d)
    else:
        for ev in bundle["events"].get("deaths") or []:
            fid = ev.get("fight")
            pid = ev.get("targetID")
            if fid in fights_by_id and pid in players_by_id:
                kaid = ev.get("killingAbilityGameID")
                kname = abilities.get(kaid, f"Spell #{kaid}") if kaid else "Unknown"
                by_fight[fid].append({
                    "fight": fid,
                    "id": pid,
                    "name": players_by_id[pid]["name"],
                    "timestamp": ev.get("timestamp", 0),
                    "deathWindow": 0,
                    "overkill": 0,
                    "killingBlow": {"guid": kaid, "name": kname},
                    "damage": {"total": 0, "abilities": [{"guid": kaid, "name": kname, "total": 0}]},
                    "healing": {"total": 0, "sources": [], "abilities": []},
                    "events": [],
                })

    all_records: list[dict[str, Any]] = []
    early_records: list[dict[str, Any]] = []
    category_counts: collections.Counter = collections.Counter()
    starved_deaths: list[dict[str, Any]] = []
    self_kills: list[dict[str, Any]] = []
    by_player_early: dict[str, list[dict[str, Any]]] = collections.defaultdict(list)
    by_player_cats: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)

    close_call_count = 0
    zero_heal_slow_count = 0
    no_consume_slow_count = 0

    for fid, entries in sorted(by_fight.items()):
        entries.sort(key=lambda x: x.get("timestamp", 0))
        fstart = fights_by_id[fid].get("startTime") or 0
        tanks_dead_so_far: set[int] = set()
        for idx, d in enumerate(entries):
            pid = d["id"]
            p = players_by_id[pid]
            ts = int(d.get("timestamp") or 0)
            offset_s = round((ts - fstart) / 1000.0, 1)
            win_ms = int(d.get("deathWindow") or 0)
            win_s = round(win_ms / 1000.0, 1)
            overkill = int(d.get("overkill") or 0)

            d_evs = d.get("events") or []
            danger_ms, max_hp = _compute_danger_window(d_evs, ts, win_ms)
            danger_s = round(danger_ms / 1000.0, 1)

            # Always trust WCL's full death-window damage & healing totals!
            dmg_block = d.get("damage") or {}
            heal_block = d.get("healing") or {}
            dmg_total = int(dmg_block.get("total") or 0)
            heal_total = int(heal_block.get("total") or 0)
            eff_dmg = dmg_total
            eff_heal = heal_total
            heal_ratio = (eff_heal / eff_dmg) if eff_dmg > 0 else 0.0

            # Enrich missing max_hp & armor-shred check from positioning telemetry
            pos_idx = (pos_res or {}).get("index")
            pos_state = pos_idx.state_at(fid, pid, ts, max_gap_ms=8000) if pos_idx else None
            if max_hp is None and pos_state and pos_state.get("max_hp"):
                max_hp = int(pos_state["max_hp"])

            kb = (d.get("killingBlow") or {}).get("name") or "Unknown"
            dmg_abs = sorted(
                [{"id": a.get("guid"), "name": a.get("name") or "?", "total": int(a.get("total") or 0)}
                 for a in (dmg_block.get("abilities") or [])],
                key=lambda x: x["total"], reverse=True,
            )
            heal_sources = sorted(
                [{"name": s.get("name") or "?", "total": int(s.get("total") or 0)}
                 for s in (heal_block.get("sources") or [])],
                key=lambda x: x["total"], reverse=True,
            )

            crits = 0
            crushes = 0
            armor_shred_hit = False
            if p["is_tank"] and pid in shred_baselines and pos_state and isinstance(pos_state.get("armor"), (int, float)):
                if pos_state["armor"] <= shred_baselines[pid]:
                    armor_shred_hit = True
            self_dmg_abs: list[str] = []
            for ev in d_evs:
                if ev.get("type") != "damage":
                    continue
                ht = ev.get("hitType")
                ab_nm = (ev.get("ability") or {}).get("name") or ""
                if ht == 2:
                    crits += 1
                elif ht == 15:
                    crushes += 1
                if any(pat in ab_nm.lower() for pat in SELF_DAMAGE_PATTERNS):
                    self_dmg_abs.append(ab_nm)

            avoid_dmg = 0
            avoid_names: list[str] = []
            for a in dmg_abs:
                if _is_avoidable(a["id"], a["name"], p["is_tank"], matchers):
                    avoid_dmg += a["total"]
                    avoid_names.append(a["name"])
                if any(pat in a["name"].lower() for pat in SELF_DAMAGE_PATTERNS) and a["name"] not in self_dmg_abs:
                    self_dmg_abs.append(a["name"])

            used_surv = [nm for cts, nm in surv_casts.get((fid, pid), []) if ts - 20_000 <= cts <= ts]

            # Proportional close-call threshold (<=10% of max HP, floor 350; fallback 500)
            cc_limit = max(350, int(max_hp * 0.10)) if max_hp else 500
            is_close_call = 0 < overkill <= cc_limit

            # Check aggro pull: non-tank killed by Melee while tanks are still alive
            tank_count = sum(1 for pl in players_by_id.values() if pl["is_tank"])
            tanks_alive = len(tanks_dead_so_far) < tank_count
            is_aggro = (not p["is_tank"]) and kb == "Melee" and tanks_alive and idx < early_death_n

            # Root-cause classification: avoidable only if material share (>=25% or >=3000 & >=15%)
            is_material_avoid = (
                (dmg_total > 0 and avoid_dmg / dmg_total >= 0.25)
                or (avoid_dmg >= 3000 and dmg_total > 0 and avoid_dmg / dmg_total >= 0.15)
            )
            if self_dmg_abs:
                category = "self_damage"
            elif is_material_avoid:
                category = "avoidable"
            elif is_aggro:
                category = "aggro_pull"
            elif win_ms < 1500 and eff_dmg >= 2500:
                category = "burst"
            elif win_ms >= 3000 and (eff_heal == 0 or heal_ratio < 0.25):
                category = "starved"
            elif win_ms >= 3000:
                category = "overwhelmed"
            else:
                category = "quick"

            tags: list[str] = []
            if category == "self_damage":
                tags.append(f"SELF-DMG ({', '.join(sorted(set(self_dmg_abs)))})")
            elif category == "avoidable":
                tags.append(f"AVOIDABLE ({', '.join(avoid_names[:2])})")
            elif category == "aggro_pull":
                tags.append("AGGRO / THREAT")
            elif category == "burst":
                tags.append("BURST")
            elif category == "starved":
                tags.append("ZERO HEALS" if eff_heal == 0 else f"LOW HEALS ({heal_ratio*100:.0f}%)")
            elif category == "overwhelmed":
                tags.append("OVERWHELMED")
            else:
                tags.append("FAST SPIKE")

            if armor_shred_hit:
                tags.append("SHREDDED ARMOR")
            if is_close_call:
                tags.append(f"CLOSE ({overkill} OK)")
            if crits:
                tags.append(f"CRIT x{crits}")
            if crushes:
                tags.append(f"CRUSH x{crushes}")
            if danger_ms >= 3000 and not used_surv:
                tags.append("NO HS/POT")
            elif used_surv:
                tags.append(f"used {used_surv[0]}")

            h_mana = positioning.healer_mana_snapshot(pos_res, players_by_id, fid, ts) if pos_res else []

            rec = {
                "fight": fid,
                "death_order": idx + 1,
                "is_early": idx < early_death_n,
                "player_id": pid,
                "player": p["name"],
                "role": p["role"],
                "spec": p["spec"],
                "timestamp": ts,
                "offset_s": offset_s,
                "window_s": win_s,
                "danger_s": danger_s,
                "damage_total": dmg_total,
                "healing_total": heal_total,
                "danger_dmg": eff_dmg,
                "danger_heal": eff_heal,
                "heal_ratio_pct": round(heal_ratio * 100.0, 1),
                "max_hp": max_hp,
                "overkill": overkill,
                "is_close_call": is_close_call,
                "armor_shred_hit": armor_shred_hit,
                "healer_mana": h_mana,
                "killing_blow": kb,
                "damage_abilities": dmg_abs[:4],
                "healing_sources": heal_sources[:4],
                "avoidable_dmg": avoid_dmg,
                "crits": crits,
                "crushes": crushes,
                "used_survival_consume": used_surv,
                "category": category,
                "tags": tags,
            }
            all_records.append(rec)
            if self_dmg_abs:
                self_kills.append(rec)
            if rec["is_early"]:
                early_records.append(rec)
                category_counts[category] += 1
                by_player_early[p["name"]].append(rec)
                by_player_cats[p["name"]][category] += 1
                if is_close_call:
                    close_call_count += 1
                if win_ms >= 3000 and eff_heal == 0:
                    zero_heal_slow_count += 1
                if win_ms >= 3000 and not used_surv:
                    no_consume_slow_count += 1
                if category == "starved":
                    starved_deaths.append(rec)
            if p["is_tank"]:
                tanks_dead_so_far.add(pid)

    best_fid = (bundle["manifest"].get("best_pull") or {}).get("fight")
    best_pull_autopsies = [r for r in all_records if r["fight"] == best_fid][:8] if best_fid else []
    starved_deaths.sort(key=lambda r: (0 if r["role"] == "tank" else (1 if r["role"] == "healer" else 2), r["danger_heal"], -r["danger_s"]))

    player_profiles = []
    for pname, recs in by_player_early.items():
        cats = by_player_cats[pname]
        player_profiles.append({
            "name": pname,
            "role": recs[0]["role"],
            "early_deaths": len(recs),
            "avoidable": cats["avoidable"],
            "starved": cats["starved"],
            "burst": cats["burst"],
            "overwhelmed": cats["overwhelmed"],
            "aggro_pull": cats["aggro_pull"],
            "avg_window_s": round(sum(r["danger_s"] for r in recs) / len(recs), 1),
            "avg_heal_received": round(sum(r["danger_heal"] for r in recs) / len(recs)),
            "records": recs,
        })
    player_profiles.sort(key=lambda x: (-x["early_deaths"], -x["avoidable"]))

    return {
        "early_death_n": early_death_n,
        "total_deaths": len(all_records),
        "early_deaths_count": len(early_records),
        "category_counts": dict(category_counts),
        "close_call_count": close_call_count,
        "zero_heal_slow_count": zero_heal_slow_count,
        "no_consume_slow_count": no_consume_slow_count,
        "best_fight_id": best_fid,
        "best_pull_autopsies": best_pull_autopsies,
        "all_records": all_records,
        "starved_deaths": starved_deaths,
        "self_kills": self_kills,
        "player_profiles": player_profiles,
        "by_player_early": dict(by_player_early),
    }


def _fmt_dmg_chain(abs_list: list[dict[str, Any]]) -> str:
    return " + ".join(f"{a['name']} {fmt_num(a['total'])}" for a in abs_list[:3] if a["total"] > 0) or "-"


def _fmt_heal_chain(src_list: list[dict[str, Any]], total: int) -> str:
    if total <= 0:
        return "**0**"
    top = ", ".join(f"{s['name']} {fmt_num(s['total'])}" for s in src_list[:2])
    return f"{fmt_num(total)} ({top})" if top else fmt_num(total)


def _fmt_context(r: dict[str, Any]) -> str:
    bits = []
    if r.get("armor_shred_hit"):
        bits.append("ARMOR SHRED")
    if r.get("healer_mana"):
        hm = "/".join(f"{h['name'].split()[0]} {h['mana_pct']:.0f}%" for h in r["healer_mana"][:3])
        bits.append(f"mana: {hm}")
    if r["danger_s"] >= 3.0 and not r.get("used_survival_consume"):
        bits.append("no HS/pot")
    elif r.get("used_survival_consume"):
        bits.append(r["used_survival_consume"][0])
    return " · ".join(bits) or "-"


def render_markdown(res: dict[str, Any]) -> str:
    n = res["early_death_n"]
    cc = res["category_counts"]
    lines = ["### Forensic Death Autopsies\n"]
    lines.append(
        f"Early wipe-trigger deaths (first {n}/pull): **{res['early_deaths_count']}**/{res['total_deaths']} — "
        f"Avoidable: **{cc.get('avoidable', 0)}** · Healing gap: **{cc.get('starved', 0)}** "
        f"({res['zero_heal_slow_count']} @0 heal) · Aggro: **{cc.get('aggro_pull', 0)}** · "
        f"Burst: **{cc.get('burst', 0)}** · Overwhelmed: **{cc.get('overwhelmed', 0)}** · "
        f"Close (<=10% HP OK): **{res['close_call_count']}** · Slow w/o HS/pot: **{res['no_consume_slow_count']}**\n"
    )

    rows = res["best_pull_autopsies"] or res["starved_deaths"][:10]
    if rows:
        title = f"Best Pull (#{res['best_fight_id']})" if res["best_pull_autopsies"] else "Top Healing-Gap Early Deaths"
        lines.append(f"#### {title}\n")
        lines.append("| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Root Cause |")
        lines.append("|---:|---:|---|---:|---|---|---|---|")
        for r in rows[:10]:
            lines.append(
                f"| #{r['fight']} | @{fmt_dur(r['offset_s'])} | {r['player']} ({r['role']}) | "
                f"{r['danger_s']:.1f}s | {_fmt_dmg_chain(r['damage_abilities'])} | "
                f"{_fmt_heal_chain(r['healing_sources'], r['healing_total'])} | {_fmt_context(r)} | "
                f"{', '.join(r['tags'][:2])} |"
            )
        lines.append("")

    if res["best_pull_autopsies"] and res["starved_deaths"]:
        other_starved = [r for r in res["starved_deaths"] if r["fight"] != res["best_fight_id"]][:6]
        if other_starved:
            lines.append("#### Other Pulls — Healing-Gap Early Deaths\n")
            lines.append("| Pull | Time | Player | Danger | Fatal Chain | Healed | Context | Tags |")
            lines.append("|---:|---:|---|---:|---|---|---|---|")
            for r in other_starved:
                lines.append(
                    f"| #{r['fight']} | @{fmt_dur(r['offset_s'])} | {r['player']} ({r['role']}) | "
                    f"{r['danger_s']:.1f}s | {_fmt_dmg_chain(r['damage_abilities'])} | "
                    f"{_fmt_heal_chain(r['healing_sources'], r['healing_total'])} | {_fmt_context(r)} | "
                    f"{', '.join(r['tags'][:2])} |"
                )
            lines.append("")

    return "\n".join(lines)
