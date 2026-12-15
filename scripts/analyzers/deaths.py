"""Forensic death autopsy analyzer: why players died, healing received, burst vs starved."""
from __future__ import annotations

import collections
from typing import Any

from .common import fmt_dur, fmt_num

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


def _avoidable_matcher(cfg: dict[str, Any] | None) -> list[tuple[set[int], str, str]]:
    """Return [(ability_ids, lower_name, applies_to), ...] from encounter config."""
    out = []
    if not cfg:
        return out
    for ab in cfg.get("avoidable_abilities", []):
        ids = {int(x) for x in ab.get("ids", [])}
        out.append((ids, (ab.get("name") or "").lower(), ab.get("applies_to", "all")))
    return out


def _is_avoidable(ab_id: Any, ab_name: str, is_tank: bool, matchers: list[tuple[set[int], str, str]]) -> bool:
    low = (ab_name or "").lower()
    for ids, mname, applies in matchers:
        if applies == "non_tanks" and is_tank:
            continue
        if (isinstance(ab_id, int) and ab_id in ids) or (mname and low == mname):
            return True
    return False


def analyze(bundle: dict[str, Any], early_death_n: int = 3) -> dict[str, Any]:
    players_by_id = bundle["players_by_id"]
    fights_by_id = bundle["boss_fights_by_id"]
    abilities = bundle["abilities_by_id"]
    matchers = _avoidable_matcher(bundle.get("encounter_cfg"))

    # Index survival consumable casts (Healthstone, Healing Pot, Prot Pot) per (fight, sourceID)
    surv_casts: dict[tuple[int, int], list[tuple[int, str]]] = collections.defaultdict(list)
    for ev in bundle["events"].get("consumable_casts") or []:
        fid = ev.get("fight")
        sid = ev.get("sourceID")
        aid = ev.get("abilityGameID")
        aname = abilities.get(aid, "")
        if fid in fights_by_id and sid in players_by_id:
            low = aname.lower()
            if any(k in low for k in SURVIVAL_CONSUME_KEYWORDS):
                surv_casts[(fid, sid)].append((int(ev.get("timestamp") or 0), aname))

    # Prefer rich tables/deaths.json entries (carry deathWindow, damage, healing, events, overkill)
    raw_entries = bundle["tables"].get("deaths") or []
    by_fight: dict[int, list[dict[str, Any]]] = collections.defaultdict(list)

    if raw_entries:
        for d in raw_entries:
            fid = d.get("fight")
            pid = d.get("id")
            if fid not in fights_by_id or pid not in players_by_id:
                continue
            by_fight[fid].append(d)
    else:
        # Fallback for minimal/mocked reports without tables/deaths.json
        for ev in bundle["events"].get("deaths") or []:
            fid = ev.get("fight")
            pid = ev.get("targetID")
            if fid not in fights_by_id or pid not in players_by_id:
                continue
            kaid = ev.get("killingAbilityGameID")
            kname = abilities.get(kaid, f"Spell #{kaid}") if kaid else "Unknown"
            by_fight[fid].append(
                {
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
                }
            )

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
        for idx, d in enumerate(entries):
            pid = d["id"]
            p = players_by_id[pid]
            ts = int(d.get("timestamp") or 0)
            offset_s = round((ts - fstart) / 1000.0, 1)
            win_ms = int(d.get("deathWindow") or 0)
            win_s = round(win_ms / 1000.0, 1)
            overkill = int(d.get("overkill") or 0)

            dmg_block = d.get("damage") or {}
            heal_block = d.get("healing") or {}
            dmg_total = int(dmg_block.get("total") or 0)
            heal_total = int(heal_block.get("total") or 0)
            heal_ratio = (heal_total / dmg_total) if dmg_total > 0 else 0.0

            kb = (d.get("killingBlow") or {}).get("name") or "Unknown"
            dmg_abs = [
                {"id": a.get("guid"), "name": a.get("name") or "?", "total": int(a.get("total") or 0)}
                for a in (dmg_block.get("abilities") or [])
            ]
            dmg_abs.sort(key=lambda x: x["total"], reverse=True)
            heal_sources = [
                {"name": s.get("name") or "?", "total": int(s.get("total") or 0)}
                for s in (heal_block.get("sources") or [])
            ]
            heal_sources.sort(key=lambda x: x["total"], reverse=True)

            # Inspect damage events in the death window for crits, crushing blows, self-damage
            crits = 0
            crushes = 0
            self_dmg_abs: list[str] = []
            for ev in d.get("events") or []:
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

            # Avoidable damage present inside the death window
            avoid_dmg = 0
            avoid_names: list[str] = []
            for a in dmg_abs:
                if _is_avoidable(a["id"], a["name"], p["is_tank"], matchers):
                    avoid_dmg += a["total"]
                    avoid_names.append(a["name"])
                if any(pat in a["name"].lower() for pat in SELF_DAMAGE_PATTERNS) and a["name"] not in self_dmg_abs:
                    self_dmg_abs.append(a["name"])

            # Survival consumable used in the 20s before death?
            used_surv = [
                nm for cts, nm in surv_casts.get((fid, pid), []) if ts - 20_000 <= cts <= ts
            ]

            # Classify death root cause
            if self_dmg_abs:
                category = "self_damage"
            elif avoid_dmg >= 1500 or (dmg_total > 0 and avoid_dmg / dmg_total >= 0.25):
                category = "avoidable"
            elif win_ms < 1500 and dmg_total >= 2500:
                category = "burst"
            elif win_ms >= 3000 and (heal_total == 0 or heal_ratio < 0.25):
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
            elif category == "burst":
                tags.append("BURST / ONE-SHOT")
            elif category == "starved":
                tags.append("ZERO HEALS" if heal_total == 0 else f"LOW HEALS ({heal_ratio*100:.0f}%)")
            elif category == "overwhelmed":
                tags.append("HEALED BUT OVERWHELMED")
            else:
                tags.append("FAST SPIKE")

            if 0 < overkill < 1000:
                tags.append(f"ONE HEAL AWAY ({overkill} OK)")
            if crits:
                tags.append(f"CRIT x{crits}")
            if crushes:
                tags.append(f"CRUSH x{crushes}")
            if win_ms >= 3000 and not used_surv:
                tags.append("NO HS/POT")
            elif used_surv:
                tags.append(f"used {used_surv[0]}")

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
                "damage_total": dmg_total,
                "healing_total": heal_total,
                "heal_ratio_pct": round(heal_ratio * 100.0, 1),
                "overkill": overkill,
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
                if 0 < overkill < 1000:
                    close_call_count += 1
                if win_ms >= 3000 and heal_total == 0:
                    zero_heal_slow_count += 1
                if win_ms >= 3000 and not used_surv:
                    no_consume_slow_count += 1
                if category == "starved":
                    starved_deaths.append(rec)

    # Best pull autopsy timeline (first 8 deaths of the best pull)
    best_fid = (bundle["manifest"].get("best_pull") or {}).get("fight")
    best_pull_autopsies = [r for r in all_records if r["fight"] == best_fid][:8] if best_fid else []

    # Sort starved deaths: tanks/healers first, then longest window with least healing
    starved_deaths.sort(key=lambda r: (0 if r["role"] == "tank" else (1 if r["role"] == "healer" else 2), r["healing_total"], -r["window_s"]))

    # Per-player summary of early death causes
    player_profiles = []
    for pname, recs in by_player_early.items():
        cats = by_player_cats[pname]
        player_profiles.append(
            {
                "name": pname,
                "role": recs[0]["role"],
                "early_deaths": len(recs),
                "avoidable": cats["avoidable"],
                "starved": cats["starved"],
                "burst": cats["burst"],
                "overwhelmed": cats["overwhelmed"],
                "avg_window_s": round(sum(r["window_s"] for r in recs) / len(recs), 1),
                "avg_heal_received": round(sum(r["healing_total"] for r in recs) / len(recs)),
                "records": recs,
            }
        )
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


def render_markdown(res: dict[str, Any]) -> str:
    n = res["early_death_n"]
    tot = max(1, res["early_deaths_count"])
    cc = res["category_counts"]
    lines = ["## 6. Forensic Death Autopsies (Why Players Died & Healing Received)\n"]
    lines.append(
        f"Analyzed **{res['early_deaths_count']} wipe-trigger deaths** (first {n}/pull across {res['total_deaths']} total deaths):\n"
        f"- **Avoidable-triggered:** {cc.get('avoidable', 0)} ({cc.get('avoidable', 0)/tot*100:.0f}%) — took avoidable mechanic damage inside their death window (even if finished by another spell)\n"
        f"- **Starved / Healing Gap (>=3s, <25% healed):** {cc.get('starved', 0)} ({cc.get('starved', 0)/tot*100:.0f}%) — **{res['zero_heal_slow_count']}** died slowly (>=3s) with **ZERO healing received**\n"
        f"- **Burst / One-Shot (<1.5s):** {cc.get('burst', 0)} ({cc.get('burst', 0)/tot*100:.0f}%)\n"
        f"- **Healed but Overwhelmed (>=3s, >=25% healed):** {cc.get('overwhelmed', 0)} ({cc.get('overwhelmed', 0)/tot*100:.0f}%)\n"
        f"- **Close Calls (\"One Heal Away\", <1,000 overkill):** **{res['close_call_count']}** / {res['early_deaths_count']} early deaths\n"
        f"- **Slow Deaths (>=3s) Without Healthstone / Healing Pot:** **{res['no_consume_slow_count']}**\n"
    )

    if res["best_pull_autopsies"]:
        bf = res["best_fight_id"]
        lines.append(f"### Best Pull (Fight #{bf}) Death Play-by-Play\n")
        lines.append("| # | Time | Player (Role) | Window | Damage Taken | Healing Received | Diagnosis |")
        lines.append("|---:|---:|---|---:|---|---|---|")
        for r in res["best_pull_autopsies"]:
            lines.append(
                f"| {r['death_order']} | @{fmt_dur(r['offset_s'])} | {r['player']} ({r['role']}) | "
                f"{r['window_s']:.1f}s | {_fmt_dmg_chain(r['damage_abilities'])} | "
                f"{_fmt_heal_chain(r['healing_sources'], r['healing_total'])} | {', '.join(r['tags'][:3])} |"
            )
        lines.append("")

    if res["starved_deaths"]:
        lines.append("### Healing-Gap / Starved Early Deaths (Died >=3s With <25% Healed, Non-Avoidable)\n")
        lines.append("| Pull | Time | Player (Role) | Window | Damage Taken | Healing Received | Overkill | Tags |")
        lines.append("|---:|---:|---|---:|---|---|---:|---|")
        for r in res["starved_deaths"][:12]:
            lines.append(
                f"| #{r['fight']} | @{fmt_dur(r['offset_s'])} | {r['player']} ({r['role']}) | "
                f"{r['window_s']:.1f}s | {_fmt_dmg_chain(r['damage_abilities'])} | "
                f"{_fmt_heal_chain(r['healing_sources'], r['healing_total'])} | {fmt_num(r['overkill'])} | {', '.join(r['tags'][:2])} |"
            )
        lines.append("")

    if res["self_kills"]:
        lines.append("### Notable Self-Damage Deaths\n")
        for r in res["self_kills"][:5]:
            lines.append(
                f"- Pull #{r['fight']} @{fmt_dur(r['offset_s'])}: **{r['player']}** — "
                f"{_fmt_dmg_chain(r['damage_abilities'])} ({', '.join(r['tags'])})"
            )
        lines.append("")

    return "\n".join(lines)
