"""Phase 2: Clickable Guild Roster & Player Career Pages (pure stdlib).

Renders:
  - players/index.html (filterable, sortable Guild Roster directory)
  - players/<slug>.html (per-player career page: KPIs, boss progression,
    readiness/enchants/consumes history, deaths & avoidable damage, linked audits)
"""
from __future__ import annotations

import json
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
            spec_lines.append((bs.render_spec_cell(info["specs"][0], info["class"], icons, eager=eager), ""))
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
            ench_cls = "cell-warn" if latest_ench < 6 else ""
            ench_html = f"{latest_ench}/6"
            ench_sort = latest_ench

            elix_avg = _avg([float(r["elixir_uptime_pct"] or 0) for r in r_rows]) or 0.0
            food_avg = _avg([float(r["food_uptime_pct"] or 0) for r in r_rows]) or 0.0
            pots_sum = sum(int(r["combat_consumes_total"] or 0) for r in r_rows)
            elix_tone = "is-good" if elix_avg >= 85 else ("is-bad" if elix_avg < 50 else "is-warn")
            food_tone = "is-good" if food_avg >= 85 else ("is-bad" if food_avg < 50 else "is-warn")
            cons_html = bs.stack_html([
                (
                    f'<span class="consume-row">'
                    f'<span class="consume-pill {elix_tone}">Elix {elix_avg:.0f}%</span>'
                    f'<span class="consume-pill {food_tone}">Food {food_avg:.0f}%</span>'
                    f"</span>",
                    "",
                ),
                (f"{pots_sum} pots/HS total", "cell-sub"),
            ])
            cons_sort = elix_avg + food_avg
            early_d = sum(int(r["early_deaths"] or 0) for r in r_rows)
        else:
            ench_html, ench_cls, ench_sort = '<span class="muted">-</span>', "", -1
            cons_html, cons_sort = '<span class="muted">-</span>', -1.0
            early_d = sum(int(p["early_deaths"] or 0) for p in p_rows)

        acnt = audit_counts.get(pname, 0)
        audit_html = bs.render_badge(f"{acnt} audit" if acnt == 1 else f"{acnt} audits", "pill-gold") if acnt else '<span class="muted">-</span>'

        raids_cell = bs.stack_html([
            (f"<strong>{raids_cnt}</strong>", ""),
            (bs.esc(info["latest_date"]), "cell-sub"),
        ])

        p_chip = bs.render_player_chip(
            pname, roster, icons, size=15,
            role_override=role, cls_override=info["class"],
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
            bs.td(str(early_d), "right", "cell-warn" if early_d >= 5 else "", sort_val=early_d),
            bs.td(audit_html, "left", sort_val=acnt),
        ]
        tr_list.append(
            f'<tr data-roles="|{bs.esc(roles_attr)}|" data-search="{bs.esc(search_txt)}">{"".join(row_cells)}</tr>'
        )

    tbl = bs.render_data_table(
        [
            ("Player", "left"), ("Spec(s)", "left"), ("Raids", "right"), ("iLvl", "right"),
            ("Avg Parse", "right"), ("Active%", "right"), ("Ench", "right"),
            ("Consumes Avg", "left"), ("Early D", "right"), ("Audits", "left"),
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
        """SELECT encounter_id, encounter_name, ability_name, classification,
                  COUNT(DISTINCT report_code) AS raids,
                  SUM(total_dmg) AS total_dmg,
                  ROUND(AVG(per_pull_dmg)) AS avg_per_pull,
                  MAX(best_pull_dmg) AS worst_pull
           FROM mechanic_offenders
           WHERE player_name = ? AND total_dmg > 0
           GROUP BY encounter_id, ability_name
           ORDER BY total_dmg DESC
           LIMIT 25""",
        (player_name,),
    ).fetchall()

    action_rows = conn.execute(
        """SELECT pa.*, r.zone, r.slug AS report_slug
           FROM player_actions pa
           JOIN reports r ON r.code = pa.report_code
           WHERE pa.player_name = ?
           ORDER BY pa.raid_date DESC""",
        (player_name,),
    ).fetchall()

    mvp_rows = conn.execute(
        """SELECT m.*, r.zone, r.slug AS report_slug
           FROM mvp_awards m
           JOIN reports r ON r.code = m.report_code
           WHERE m.player_name = ?
           ORDER BY m.raid_date DESC, m.sort_order ASC""",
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

    # Compact uniform 6-tile player summary strip (3x2 grid, no duplicate header-pill stats)
    summary_tiles: list[str] = []

    summary_tiles.append(
        f'<div class="summary-tile tone-neutral">'
        f'<span class="summary-label">Raids Logged</span>'
        f'<span class="summary-val">{raids_attended}</span>'
        f"</div>"
    )

    ilvl_tone = "good" if (readiness_rows and (readiness_rows[0]["missing_std_enchants_count"] or 0) == 0) else "neutral"
    summary_tiles.append(
        f'<div class="summary-tile tone-{ilvl_tone}">'
        f'<span class="summary-label">Latest Item Level</span>'
        f'<span class="summary-val">{latest_ilvl or "-"}</span>'
        f"</div>"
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
            sp_ic = icons.spec_icon_html(sp, 16, eager=True)
            sp_title = bs.esc(f"{bs.format_spec_name(sp)} ({len(vals)} ranked)")
            chips.append(
                f'<span class="summary-chip" title="{sp_title}">'
                f'{sp_ic}<span class="{bs.wcl_parse_class(sp_avg)}">{sp_avg}%</span></span>'
            )
        p_tone = "good" if overall_avg_rank >= 75 else ("warn" if overall_avg_rank < 40 else "neutral")
        summary_tiles.append(
            f'<div class="summary-tile tone-{p_tone}">'
            f'<span class="summary-label">Avg WCL Parse</span>'
            f'<span class="summary-val summary-inline-list">{"".join(chips)}</span>'
            f"</div>"
        )
    elif bench_by_spec:
        spec_items = sorted(bench_by_spec.items(), key=lambda kv: (-len(kv[1]), kv[0]))
        chips = []
        overall_avg_b = round(sum(bench_vals) / len(bench_vals)) if bench_vals else 50
        for sp, vals in spec_items:
            sp_avg = round(sum(vals) / len(vals))
            sp_ic = icons.spec_icon_html(sp, 16, eager=True)
            sp_title = bs.esc(f"{bs.format_spec_name(sp)} ({len(vals)} encounters vs T50)")
            chips.append(
                f'<span class="summary-chip" title="{sp_title}">'
                f'{sp_ic}<span class="{bs.wcl_parse_class(sp_avg)}">{sp_avg}%</span></span>'
            )
        p_tone = "good" if overall_avg_b >= 80 else ("warn" if overall_avg_b < 55 else "neutral")
        summary_tiles.append(
            f'<div class="summary-tile tone-{p_tone}">'
            f'<span class="summary-label">Avg vs Top-50</span>'
            f'<span class="summary-val summary-inline-list">{"".join(chips)}</span>'
            f"</div>"
        )
    else:
        summary_tiles.append(
            '<div class="summary-tile tone-neutral">'
            '<span class="summary-label">Avg WCL Parse</span>'
            '<span class="summary-val">-</span>'
            "</div>"
        )

    avg_act = _avg(act_vals)
    act_tone = "good" if (avg_act or 0) >= 92 else ("warn" if (avg_act or 0) < 80 else "neutral")
    summary_tiles.append(
        f'<div class="summary-tile tone-{act_tone}">'
        f'<span class="summary-label">Avg Active</span>'
        f'<span class="summary-val">{f"{avg_act:.1f}%" if avg_act is not None else "-"}</span>'
        f"</div>"
    )

    # Average avoidable damage per raid, broken down by raid zone/type
    avoid_by_zone_raid: dict[str, dict[str, int]] = {}
    for p in perf_rows:
        zname = p["zone"] or "Raid"
        rc = p["report_code"] or ""
        avoid_by_zone_raid.setdefault(zname, {})
        avoid_by_zone_raid[zname][rc] = avoid_by_zone_raid[zname].get(rc, 0) + int(p["avoidable_dmg"] or 0)
    if avoid_by_zone_raid:
        zone_entries = sorted(
            avoid_by_zone_raid.items(),
            key=lambda kv: (-len(kv[1]), kv[0]),
        )
        z_chips = []
        avg_all_raid = (sum(sum(rm.values()) for rm in avoid_by_zone_raid.values()) / max(1, sum(len(rm) for rm in avoid_by_zone_raid.values())))
        for zname, rmap in zone_entries:
            z_avg = sum(rmap.values()) / max(1, len(rmap))
            z_ic = icons.zone_icon_html(zname, 14, eager=True)
            z_short = zname.replace(" Summit", "").replace("The ", "")
            z_chips.append(
                f'<span class="summary-chip" title="{bs.esc(zname)} ({len(rmap)} raid(s))">'
                f'{z_ic}<span class="summary-chip-tag">{bs.esc(z_short)}</span>{bs.fmt_num(z_avg)}</span>'
            )
        av_tone = "good" if avg_all_raid == 0 else ("warn" if avg_all_raid >= 15000 else "neutral")
        summary_tiles.append(
            f'<div class="summary-tile tone-{av_tone}">'
            f'<span class="summary-label">Avg Avoidable / Raid</span>'
            f'<span class="summary-val summary-inline-list">{"".join(z_chips)}</span>'
            f"</div>"
        )
    else:
        summary_tiles.append(
            '<div class="summary-tile tone-neutral">'
            '<span class="summary-label">Avg Avoidable / Raid</span>'
            '<span class="summary-val">-</span>'
            "</div>"
        )

    if readiness_rows:
        elix_avg = _avg([float(r["elixir_uptime_pct"] or 0) for r in readiness_rows]) or 0.0
        food_avg = _avg([float(r["food_uptime_pct"] or 0) for r in readiness_rows]) or 0.0
        oil_avg = _avg([float(r["weapon_enchant_pct"] or 0) for r in readiness_rows]) or 0.0
        c_tone = "good" if (elix_avg >= 90 and food_avg >= 85) else ("warn" if (elix_avg < 70 or food_avg < 60) else "neutral")
        fl_ic = icons.consumable_icon_html("flask", 15, eager=True)
        fd_ic = icons.consumable_icon_html("food", 15, eager=True)
        ol_ic = icons.consumable_icon_html("oil", 15, eager=True)
        summary_tiles.append(
            f'<div class="summary-tile tone-{c_tone}">'
            f'<span class="summary-label">Consumables</span>'
            f'<span class="summary-val summary-inline-list">'
            f'<span class="summary-chip" title="Flask / Elixir uptime">{fl_ic}{elix_avg:.0f}%</span>'
            f'<span class="summary-chip" title="Food uptime">{fd_ic}{food_avg:.0f}%</span>'
            f'<span class="summary-chip" title="Weapon Oil / Stone uptime">{ol_ic}{oil_avg:.0f}%</span>'
            f"</span>"
            f"</div>"
        )
    else:
        summary_tiles.append(
            '<div class="summary-tile tone-neutral">'
            '<span class="summary-label">Consumables</span>'
            '<span class="summary-val">-</span>'
            "</div>"
        )

    sections: list[str] = [f'<section class="summary-strip player-summary-strip" aria-label="Player summary">{"".join(summary_tiles)}</section>']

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
                    f'<span class="audit-title">{bs.esc(a["title"])}</span>'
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
            f'<details class="report-section kind-priorities" id="player-audits" data-default-open="true" open>'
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
            f'<details class="report-section kind-scorecard" id="boss-performance" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Boss Performance Progression</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(pb_map)} bosses · {len(perf_rows)} logs", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{perf_body}</div>'
            f"</details>"
        )

    # 3. Readiness, Enchants & Consumables History
    consume_recs: list[dict[str, Any]] = []
    if _has_table(conn, "consume_recommendations"):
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

    def _slot_missing_last_raid(slot_key: str, miss_text: str) -> bool:
        ml = (miss_text or "").lower()
        if not ml:
            return False
        if slot_key in ("flask", "elixir_primary", "elixir_secondary"):
            return "flask" in ml or "elixir" in ml
        if slot_key == "food":
            return "food" in ml
        if slot_key == "weapon_imbue":
            return "weapon" in ml or "oil" in ml or "stone" in ml
        if slot_key == "combat_potion":
            return "combat" in ml or "pot" in ml or "rune" in ml or "hs" in ml
        return False

    def _fmt_rec_item(name: str, detail: str) -> str:
        ic = icons.ability_icon_html(name, 16, title=name)
        dt = f' <span class="consume-rec-detail">({bs.esc(detail)})</span>' if detail else ""
        if ic:
            return f'<span class="icon-inline">{ic}<span><strong>{bs.esc(name)}</strong>{dt}</span></span>'
        return f'<span><strong>{bs.esc(name)}</strong>{dt}</span>'

    if readiness_rows:
        r_trs: list[str] = []
        has_miss_best = False
        for r in readiness_rows:
            z_ic = icons.zone_icon_html(r["zone"] or "", 15, zone_id=r["zone_id"])
            raid_cell = bs.stack_html([
                (f'<span class="icon-inline">{z_ic}<a href="../reports/{bs.esc(r["report_slug"])}.html">{bs.esc(r["raid_date"])}</a></span>', ""),
                (bs.esc(r["zone"] or ""), "cell-sub"),
            ])
            miss_n = int(r["missing_std_enchants_count"] or 0)
            done = max(0, 6 - miss_n)
            if miss_n > 0:
                ench_html = bs.stack_html([(f'<span class="cell-warn">{done}/6</span>', ""), (bs.esc(r["missing_std_enchants"] or ""), "cell-sub")])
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
            if weak_list:
                w_lines = [(bs.esc(f"{w.get('slot')}: {w.get('name')}"), "") for w in weak_list[:2]]
                if len(weak_list) > 2:
                    w_lines.append((f"+{len(weak_list) - 2} more", "cell-sub"))
                weak_html = bs.stack_html(w_lines)
            else:
                weak_html = '<span class="muted">Clean</span>'

            ilvl_s = f"{r['ilvl']}/{r['ref_median_ilvl']:.0f}" if r["ref_median_ilvl"] else str(r["ilvl"] or "-")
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
                ("Raid", "left"), ("Spec", "left"), ("iLvl", "right"), ("Std Ench", "right"),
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
        rec_html = ""
        if consume_recs:
            latest_miss = str(readiness_rows[0]["missing_consumes"] or "")
            rec_trs = []
            for cr in consume_recs:
                is_miss = _slot_missing_last_raid(cr["slot_key"], latest_miss)
                slot_cell = (
                    f'<span><strong>{bs.esc(cr["slot_label"])}</strong> '
                    f'{bs.render_badge("Missing last raid", "pill-med")}</span>'
                    if is_miss
                    else f'<strong>{bs.esc(cr["slot_label"])}</strong>'
                )
                rec_trs.append(bs.tr_row([
                    bs.td(slot_cell, "left", sort_val=int(cr.get("sort_order") or 0)),
                    bs.td(_fmt_rec_item(cr["bis_name"], cr.get("bis_detail") or ""), "left"),
                    bs.td(_fmt_rec_item(cr["cheap_name"], cr.get("cheap_detail") or ""), "left"),
                ]))
            rec_html = (
                '<h4 class="sub-banner">Recommended Consumables (BiS &amp; Budget)</h4>'
                + bs.render_data_table(
                    [("Slot", "left"), ("BiS / Progression", "left"), ("Cheap / Budget Version", "left")],
                    rec_trs,
                )
            )
        sections.append(
            f'<details class="report-section kind-readiness" id="readiness-history" data-default-open="true" open>'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Readiness, Enchants &amp; Consumables History</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(readiness_rows)} raids", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{r_tbl}{footnote}{rec_html}</div>'
            f"</details>"
        )

    # 3b. Gear vs. WoWSims BiS / Pre-BiS Diff + Shopping List
    if _has_table(conn, "player_gear_diff"):
        diff_rows = conn.execute(
            "SELECT * FROM player_gear_diff WHERE player_name = ? ORDER BY COALESCE(wcl_slot, 99), slot",
            (player_name,),
        ).fetchall()
        if diff_rows:
            bis_cnt = sum(1 for d in diff_rows if d["status"] == "BiS")
            pre_cnt = sum(1 for d in diff_rows if d["status"] == "Pre-BiS")
            upg_cnt = sum(1 for d in diff_rows if d["status"] == "Upgrade Available")
            no_preset = all(d["status"] == "No Preset" for d in diff_rows)

            d_trs: list[str] = []
            missing_ench_lines: list[str] = []
            for d in diff_rows:
                st = d["status"] or "-"
                st_cls = {
                    "BiS": "pill-kill",
                    "Pre-BiS": "pill-ok",
                    "Upgrade Available": "pill-med",
                    "2H Equipped": "pill-neutral",
                    "2H / Optional": "pill-neutral",
                }.get(st, "pill-neutral")
                st_sort = {"Upgrade Available": 0, "Pre-BiS": 1, "BiS": 2}.get(st, 3)

                eq_txt = f"{d['equipped_item_name']} ({d['equipped_ilvl']})" if d["equipped_item_name"] else "-"
                if d["target_item_name"]:
                    tgt_lines = [(f"<strong>{bs.esc(d['target_item_name'])}</strong> ({d['target_ilvl']})", "")]
                    if d["target_source"]:
                        tgt_lines.append((bs.esc(d["target_source"]), "cell-sub"))
                    tgt_html = bs.stack_html(tgt_lines)
                else:
                    tgt_html = '<span class="muted">-</span>'

                eq_e = d["equipped_enchant"] or ""
                rec_e = d["recommended_enchant"] or ""
                if not d["enchant_ok"]:
                    ench_lines = [(f'<span class="cell-warn">{bs.esc(eq_e or "MISSING")}</span>', "")]
                    if rec_e:
                        ench_lines.append((f"Rec: {bs.esc(rec_e)}", "cell-sub"))
                        missing_ench_lines.append(f"- [ ] {d['slot']}: {rec_e}")
                    else:
                        missing_ench_lines.append(f"- [ ] {d['slot']}: Enchant missing")
                    ench_html = bs.stack_html(ench_lines)
                elif eq_e:
                    ench_html = f'<span class="text-kill">{bs.esc(eq_e)}</span>'
                else:
                    ench_html = '<span class="muted">-</span>'

                d_trs.append(bs.tr_row([
                    bs.td(f"<strong>{bs.esc(d['slot'])}</strong>", "left", sort_val=d["wcl_slot"] if d["wcl_slot"] is not None else 99),
                    bs.td(bs.esc(eq_txt), "left"),
                    bs.td(bs.render_badge(st, st_cls), "left", sort_val=st_sort),
                    bs.td(tgt_html, "left"),
                    bs.td(ench_html, "left", sort_val=0 if not d["enchant_ok"] else 1),
                ]))

            diff_tbl = bs.render_data_table(
                [("Slot", "left"), ("Equipped (iLvl)", "left"), ("Status", "left"), ("Upgrade & Drop Source", "left"), ("Enchant", "left")],
                d_trs,
            )

            # Copyable shopping list (enchants + latest raid missing consumes)
            shop_lines: list[str] = [f"Shopping List — {player_name} ({diff_rows[0]['spec']})"]
            if missing_ench_lines:
                shop_lines.append("Enchants:")
                shop_lines.extend(missing_ench_lines)
            if readiness_rows and readiness_rows[0]["missing_consumes"]:
                shop_lines.append("Consumables (from latest raid):")
                rec_by_slot = {cr["slot_key"]: cr for cr in consume_recs}
                for mc in str(readiness_rows[0]["missing_consumes"]).split("; "):
                    mc_clean = mc.strip()
                    if not mc_clean:
                        continue
                    ml = mc_clean.lower()
                    slot_match = None
                    if "flask" in ml or "elixir" in ml:
                        slot_match = rec_by_slot.get("elixir_primary")
                    elif "food" in ml:
                        slot_match = rec_by_slot.get("food")
                    elif "weapon" in ml or "oil" in ml or "stone" in ml:
                        slot_match = rec_by_slot.get("weapon_imbue")
                    elif "combat" in ml or "pot" in ml or "rune" in ml or "hs" in ml:
                        slot_match = rec_by_slot.get("combat_potion")
                    if slot_match:
                        bis_s = f"{slot_match['bis_name']} ({slot_match['bis_detail']})" if slot_match.get("bis_detail") else slot_match["bis_name"]
                        chp_s = f"{slot_match['cheap_name']} ({slot_match['cheap_detail']})" if slot_match.get("cheap_detail") else slot_match["cheap_name"]
                        shop_lines.append(f"- [ ] {slot_match['slot_label']}: {bis_s} [budget: {chp_s}]")
                    else:
                        shop_lines.append(f"- [ ] {mc_clean}")
            checklist_html = ""
            if len(shop_lines) > 1:
                checklist_txt = "\n".join(shop_lines)
                checklist_html = (
                    '<div class="checklist-card">'
                    '<div class="checklist-head">'
                    '<span class="checklist-title">Enchant &amp; Consumable Shopping List</span>'
                    '<button type="button" class="btn btn-sm btn-copy-checklist">Copy Checklist</button>'
                    '</div>'
                    f'<pre class="checklist-pre">{bs.esc(checklist_txt)}</pre>'
                    '</div>'
                )

            if no_preset:
                diff_badges = bs.render_badge("No WoWSims Preset", "pill-neutral")
            else:
                diff_badges = (
                    bs.render_badge(f"{bis_cnt} BiS", "pill-kill")
                    + bs.render_badge(f"{pre_cnt} Pre-BiS", "pill-ok")
                    + bs.render_badge(f"{upg_cnt} Upgrades", "pill-med" if upg_cnt else "pill-neutral")
                )
            sections.append(
                f'<details class="report-section kind-gear" id="gear-bis-diff" data-default-open="false">'
                f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
                f'<span class="section-title-wrap"><span class="section-title">Gear vs. WoWSims BiS / Pre-BiS</span></span>'
                f'<span class="badge-group">{diff_badges}</span></summary>'
                f'<div class="section-body">{diff_tbl}{checklist_html}</div>'
                f"</details>"
            )

    # 4. Deaths & Avoidable Damage History
    if offender_rows or death_rows:
        da_parts: list[str] = []
        if offender_rows:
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
                ab_ic = icons.ability_icon_html(o["ability_name"] or "", 15)
                ab_cell = f'<span class="icon-inline">{ab_ic}<span>{bs.esc(o["ability_name"])}</span></span>' if ab_ic else bs.esc(o["ability_name"])
                o_trs.append(bs.tr_row([
                    bs.td(b_cell, "left", "cell-boss", sort_val=bname.lower()),
                    bs.td(ab_cell, "left"),
                    bs.td(bs.mechanic_label_pill((o["classification"] or "").replace("_", " ").upper()), "left"),
                    bs.td(str(o["raids"]), "right", sort_val=o["raids"]),
                    bs.td(bs.fmt_num(o["total_dmg"]), "right", sort_val=o["total_dmg"] or 0),
                    bs.td(bs.fmt_num(o["avg_per_pull"]), "right", sort_val=o["avg_per_pull"] or 0),
                    bs.td(bs.fmt_num(o["worst_pull"]), "right", sort_val=o["worst_pull"] or 0),
                ]))
            da_parts.append(
                '<h4 class="sub-banner">Top Mechanic Damage Taken</h4>'
                + bs.render_data_table(
                    [("Boss", "left"), ("Mechanic", "left"), ("Class", "left"), ("Raids", "right"), ("Total Dmg", "right"), ("Avg/Pull", "right"), ("Worst Pull", "right")],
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
                    ab_ic = icons.ability_icon_html(a.get("name") or "", 14)
                    fc_lines.append((
                        f'<span class="icon-inline nowrap">{ab_ic}<span>{bs.esc(a.get("name"))} <strong>{bs.fmt_num(a.get("total"))}</strong></span></span>',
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

    # 5. Action Items, MVPs & Tank Survivability
    if action_rows or mvp_rows or tank_rows:
        misc_parts: list[str] = []
        if mvp_rows:
            items = [
                f'<li><a href="../reports/{bs.esc(m["report_slug"])}.html">{bs.esc(m["raid_date"])} ({bs.esc(m["zone"])})</a> — '
                f'<strong>{bs.esc(m["award"])}:</strong> {bs.esc(m["detail"])}</li>'
                for m in mvp_rows
            ]
            misc_parts.append('<h4 class="sub-banner">Raid MVP Shoutouts</h4><ul class="md-list">' + "".join(items) + "</ul>")
        if action_rows:
            a_trs = []
            for a in action_rows:
                gaps = _loads(a["gaps_json"], [])
                g_lines = []
                for g in gaps:
                    ab = g.get("ability_name") or ""
                    ic = icons.ability_icon_html(ab, 14) if ab else ""
                    g_lines.append((f"{ic}<span>{bs.esc(g.get('text') or '')}</span>" if ic else bs.esc(g.get("text") or ""), ""))
                a_trs.append(bs.tr_row([
                    bs.td(f'<a href="../reports/{bs.esc(a["report_slug"])}.html">{bs.esc(a["raid_date"])}</a>', "left", sort_val=a["raid_date"] or ""),
                    bs.td(bs.esc(a["zone"] or ""), "left"),
                    bs.td(bs.stack_html(g_lines) if g_lines else '<span class="muted">-</span>', "left"),
                    bs.td(bs.esc(a["fix_text"] or "-"), "left"),
                ]))
            misc_parts.append(
                '<h4 class="sub-banner">Historical Action Items</h4>'
                + bs.render_data_table([("Raid", "left"), ("Zone", "left"), ("Verified Gap", "left"), ("#1 Fix Next Raid", "left")], a_trs)
            )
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
            misc_parts.append(
                '<h4 class="sub-banner">Tank Survivability History</h4>'
                + bs.render_data_table(
                    [("Raid", "left"), ("Boss", "left"), ("Dmg Taken", "right"), ("Cov%", "right"), ("Mit%", "right"), ("Crits/Crush", "right"), ("Shredded", "right"), ("Flags", "left")],
                    t_trs,
                )
            )
        sections.append(
            f'<details class="report-section kind-actions" id="actions-awards" data-default-open="false">'
            f'<summary class="section-summary"><span class="chev" aria-hidden="true"></span>'
            f'<span class="section-title-wrap"><span class="section-title">Action Items, MVPs &amp; Role Logs</span></span>'
            f'<span class="badge-group">{bs.render_badge(f"{len(action_rows) + len(mvp_rows) + len(tank_rows)} entries", "pill-neutral")}</span></summary>'
            f'<div class="section-body">{"".join(misc_parts)}</div>'
            f"</details>"
        )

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
