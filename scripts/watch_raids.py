#!/usr/bin/env python3
"""Raid-finished watcher & Post-Raid Discord briefing generator for Rank One.

Pure Python 3.10+ stdlib. Safely handles live logs pasted mid-raid so reports are
never archived or posted prematurely:
  - live:     new report, fight_count / endTime changed, or last fight < 45 min ago
  - ready:    full clear (+10 min) OR quiescence (>=45 min idle + 2 unchanged polls >=12 min apart) OR manual override
  - archived: finalized; watches for late pulls for 12 hours -> triggers `resync`
  - ignored:  0 boss pulls after 6 hours

Usage:
  python3 scripts/watch_raids.py poll [--code CODE ...] [--guild "Rank One" --server "..." --region EU]
                                      [--state PATH] [--dry-run] [--auto-archive] [--git-push] [--force]
                                      [--discord-channel ID]
  python3 scripts/watch_raids.py briefing <code> [--db PATH] [--update] [--added-pulls N]
  python3 scripts/watch_raids.py status [--state PATH]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import wcl  # noqa: E402

DEFAULT_STATE_PATH = REPO_ROOT / "data" / ".watcher_state.json"
DEFAULT_DB_PATH = REPO_ROOT / "data" / "raids.sqlite"
DEFAULT_PAGES_BASE = "https://barf-bot.github.io/rank-one-logs/reports"

FULL_CLEAR_WAIT_S = 10 * 60       # 10 min after last pull on full clear
QUIESCENCE_WAIT_S = 45 * 60       # 45 min idle since last fight ended
MIN_POLL_SPACING_S = 12 * 60      # polls must be >=12 min apart to count as unchanged
REQUIRED_UNCHANGED_POLLS = 2      # 2 consecutive unchanged polls
RESYNC_WINDOW_S = 12 * 60 * 60    # watch 12h after archiving for late pulls
RESYNC_WAIT_S = 15 * 60           # 15 min quiet before re-syncing late pulls
TRASH_IGNORE_S = 6 * 60 * 60      # ignore 0-boss trash logs after 6h
DISCORD_MAX_CHARS = 1950


def load_expected_boss_ids(ref_dir: Path | None = None) -> dict[str, set[int]]:
    """Map lowercased zone name -> set of curated encounter IDs from reference/encounters/*.json."""
    enc_dir = (ref_dir or (REPO_ROOT / "reference")) / "encounters"
    by_zone: dict[str, set[int]] = {}
    if not enc_dir.is_dir():
        return by_zone
    for path in sorted(glob.glob(str(enc_dir / "*.json"))):
        try:
            cfg = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(cfg, dict):
            continue
        eid = cfg.get("encounter_id")
        zone = str(cfg.get("zone") or "").strip().lower()
        if eid and zone:
            by_zone.setdefault(zone, set()).add(int(eid))
    return by_zone


def summarize_report_meta(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw WCL report meta into the minimal dict used by evaluate_report()."""
    fights = raw.get("fights") or []
    boss_fights = [f for f in fights if (f.get("encounterID") or 0) > 0]
    killed_eids = sorted({int(f["encounterID"]) for f in boss_fights if f.get("kill")})
    start_ms = float(raw.get("startTime") or 0.0)
    last_end_ms = 0.0
    for f in boss_fights or fights:
        fe = float(f.get("endTime") or 0.0)
        if fe > last_end_ms:
            last_end_ms = fe
    # WCL fight endTime is relative to report startTime; report endTime is epoch ms.
    rep_end_ms = float(raw.get("endTime") or 0.0)
    if start_ms > 0 and last_end_ms > 0 and last_end_ms < start_ms:
        last_wall_s = (start_ms + last_end_ms) / 1000.0
    elif rep_end_ms > 0:
        last_wall_s = rep_end_ms / 1000.0
    else:
        last_wall_s = 0.0
    zone_obj = raw.get("zone") or {}
    zone_name = zone_obj.get("name") if isinstance(zone_obj, dict) else str(zone_obj or "")
    return {
        "code": str(raw.get("code") or ""),
        "title": str(raw.get("title") or ""),
        "zone": str(zone_name or ""),
        "fight_count": len(boss_fights),
        "total_fight_count": len(fights),
        "killed_eids": killed_eids,
        "report_end_ms": int(rep_end_ms),
        "last_fight_wall_s": last_wall_s,
    }


def evaluate_report(
    meta: dict[str, Any],
    prev: dict[str, Any] | None,
    now_ts: float,
    expected_boss_ids: dict[str, set[int]] | None = None,
    force: bool = False,
) -> tuple[str, str, dict[str, Any]]:
    """Deterministic raid-finished state machine.

    Returns (action, reason, new_state_entry) where action is one of:
      'live' | 'ready' | 'resync' | 'archived' | 'ignored'
    """
    state = dict(prev or {})
    prev_status = str(state.get("status") or "live")
    fight_count = int(meta.get("fight_count") or 0)
    end_ms = int(meta.get("report_end_ms") or 0)
    last_wall_s = float(meta.get("last_fight_wall_s") or 0.0)
    zone_low = str(meta.get("zone") or "").strip().lower()
    killed_eids = set(int(x) for x in (meta.get("killed_eids") or []))
    exp_eids = (expected_boss_ids or {}).get(zone_low, set())
    idle_s = max(0.0, now_ts - last_wall_s) if last_wall_s > 0 else 0.0

    last_poll_ts = float(state.get("last_poll_ts") or 0.0)
    prev_fc = state.get("last_fight_count")
    prev_end = state.get("last_end_ms")
    unchanged = int(state.get("unchanged_polls") or 0)

    if prev_fc is None or fight_count != prev_fc or end_ms != prev_end:
        unchanged = 1 if prev_fc is not None and fight_count == prev_fc and end_ms == prev_end else 0
    elif now_ts - last_poll_ts >= MIN_POLL_SPACING_S or last_poll_ts == 0.0:
        unchanged += 1

    entry: dict[str, Any] = {
        **state,
        "code": meta.get("code") or state.get("code") or "",
        "zone": meta.get("zone") or state.get("zone") or "",
        "last_fight_count": fight_count,
        "last_end_ms": end_ms,
        "last_fight_wall_s": last_wall_s,
        "unchanged_polls": unchanged,
        "last_poll_ts": now_ts,
        "first_seen_ts": float(state.get("first_seen_ts") or now_ts),
    }

    if force:
        entry["status"] = "ready"
        return "ready", "manual_override", entry

    # Already archived: watch for late pulls within the 12h safety window.
    if prev_status == "archived":
        arch_ts = float(state.get("archived_ts") or 0.0)
        arch_fc = int(state.get("archived_fight_count") or 0)
        if fight_count > arch_fc and (now_ts - arch_ts) <= RESYNC_WINDOW_S:
            if idle_s >= RESYNC_WAIT_S:
                entry["status"] = "resync"
                entry["pending_added_pulls"] = fight_count - arch_fc
                return "resync", f"late_pulls (+{fight_count - arch_fc})", entry
            entry["status"] = "archived"
            return "archived", f"late_pulls_still_live (+{fight_count - arch_fc})", entry
        entry["status"] = "archived"
        return "archived", "already_archived", entry

    # Zero boss pulls: wait, then ignore after 6 hours.
    if fight_count <= 0:
        age_s = now_ts - entry["first_seen_ts"]
        if age_s >= TRASH_IGNORE_S:
            entry["status"] = "ignored"
            return "ignored", "no_boss_pulls_6h", entry
        entry["status"] = "live"
        return "live", "no_boss_pulls_yet", entry

    # Full clear check: every expected boss killed + >=10 min elapsed.
    if exp_eids and exp_eids.issubset(killed_eids) and idle_s >= FULL_CLEAR_WAIT_S:
        entry["status"] = "ready"
        return "ready", "full_clear", entry

    # Normal raid end check: >=45 min idle AND >=2 unchanged polls spaced >=12 min apart.
    if idle_s >= QUIESCENCE_WAIT_S and unchanged >= REQUIRED_UNCHANGED_POLLS:
        entry["status"] = "ready"
        return "ready", "quiescence", entry

    entry["status"] = "live"
    if idle_s < QUIESCENCE_WAIT_S:
        mins = int(idle_s // 60)
        return "live", f"active_or_cooling ({mins}m idle < 45m)", entry
    return "live", f"awaiting_unchanged_polls ({unchanged}/{REQUIRED_UNCHANGED_POLLS})", entry


def load_state(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"reports": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("reports"), dict):
            return data
    except (OSError, ValueError):
        pass
    return {"reports": {}}


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    tmp.replace(path)


def format_discord_briefing(
    conn: sqlite3.Connection,
    code: str,
    is_update: bool = False,
    added_pulls: int = 0,
    pages_base: str = DEFAULT_PAGES_BASE,
) -> str:
    """Format a compact (<2000 char) Post-Raid Discord briefing straight from SQLite."""
    rep = conn.execute("SELECT * FROM reports WHERE code = ?", (code,)).fetchone()
    if not rep:
        raise ValueError(f"Report {code!r} not found in SQLite DB")

    zone = rep["zone"] or "Raid"
    rdate = rep["raid_date"] or ""
    kills, wipes = int(rep["kills"] or 0), int(rep["wipes"] or 0)
    url = f"{pages_base.rstrip('/')}/{rep['slug']}.html"

    # Week-over-week delta vs previous same-zone archived run
    prev = conn.execute(
        """SELECT * FROM reports
           WHERE zone = ? AND code != ?
             AND (raid_date < ? OR (raid_date = ? AND COALESCE(start_ms, 0) < ?))
           ORDER BY raid_date DESC, COALESCE(start_ms, 0) DESC LIMIT 1""",
        (zone, code, rdate, rdate, int(rep["start_ms"] or 0)),
    ).fetchone()
    delta_s = ""
    if prev is not None:
        dw = wipes - int(prev["wipes"] or 0)
        dk = kills - int(prev["kills"] or 0)
        bits = []
        if dk:
            bits.append(f"{dk:+d}K")
        if dw:
            bits.append(f"{dw:+d}W")
        delta_s = f" (vs {prev['raid_date']}: {' '.join(bits) if bits else 'same'})"

    header = (
        f"**Updated with +{added_pulls} late pull(s): {zone} — {rdate}**"
        if is_update
        else f"**Post-Raid Briefing: {zone} — {rdate}**"
    )
    lines = [
        header,
        f"Result: **{kills}K / {wipes}W**{delta_s}",
    ]

    # Top 3 Priorities
    prios = conn.execute(
        "SELECT priority_rank, impact, boss_name, headline, owner_text FROM report_priorities WHERE report_code = ? ORDER BY priority_rank ASC LIMIT 3",
        (code,),
    ).fetchall()
    if prios:
        lines.append("\n**Top Priorities:**")
        for p in prios:
            owner = f" ({p['owner_text']})" if p["owner_text"] else ""
            lines.append(f"{p['priority_rank']}. [{p['impact']}] {p['boss_name']}: {p['headline']}{owner}")

    # Compact Boss Scorecard
    encs = conn.execute(
        "SELECT encounter_name, pulls, kills, wipes, best_kill, best_hp_left_pct, best_duration_s FROM encounters WHERE report_code = ? ORDER BY sort_order ASC",
        (code,),
    ).fetchall()
    if encs:
        lines.append("\n**Boss Scorecard:**")
        for e in encs[:12]:
            res = f"KILL ({e['best_duration_s']}s)" if e["best_kill"] else f"{e['best_hp_left_pct']:.1f}% left"
            lines.append(f"- {e['encounter_name']}: {e['kills']}K/{e['wipes']}W — {res}")

    # MVPs
    mvps = conn.execute(
        "SELECT award, player_name FROM mvp_awards WHERE report_code = ? ORDER BY sort_order ASC LIMIT 3",
        (code,),
    ).fetchall()
    if mvps and not is_update:
        lines.append("\n**MVPs:** " + " · ".join(f"{m['award']}: {m['player_name']}" for m in mvps))

    lines.append(f"\nFull report: {url}")
    msg = "\n".join(lines)
    if len(msg) > DISCORD_MAX_CHARS:
        footer = f"\n…\nFull report: {url}"
        msg = msg[: DISCORD_MAX_CHARS - len(footer)].rstrip() + footer
    return msg


def _post_discord(channel_id: str, content: str, reply_to: str | None = None) -> str | None:
    tok = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not tok:
        env_path = os.environ.get("RANK_ONE_LOGS_ENV", "/opt/data/.env")
        if os.path.isfile(env_path):
            for line in Path(env_path).read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("DISCORD_BOT_TOKEN="):
                    tok = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break
    if not tok:
        print("WARN: DISCORD_BOT_TOKEN not set; skipping Discord post", file=sys.stderr)
        return None
    payload: dict[str, Any] = {"content": content}
    if reply_to:
        payload["message_reference"] = {"message_id": str(reply_to)}
    req = urllib.request.Request(
        f"https://discord.com/api/v10/channels/{channel_id}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bot {tok}",
            "Content-Type": "application/json",
            "User-Agent": "rank-one-logs-watcher/1.0",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        body = json.loads(resp.read().decode("utf-8"))
        return str(body.get("id") or "") or None


def _run_archive_pipeline(code: str, git_push: bool = False) -> None:
    subprocess.run([sys.executable, str(SCRIPT_DIR / "fetch_report.py"), code], check=True)
    # Check for any unseen encounter IDs without curated rules
    enc_dir = REPO_ROOT / "data" / code / "encounters"
    ref_enc_dir = REPO_ROOT / "reference" / "encounters"
    if enc_dir.is_dir():
        known_eids = set()
        for p in glob.glob(str(ref_enc_dir / "*.json")):
            stem = Path(p).name.split("-", 1)[0]
            if stem.isdigit():
                known_eids.add(stem)
        unseen = [d.name for d in enc_dir.iterdir() if d.is_dir() and d.name.isdigit() and d.name not in known_eids]
        if unseen:
            subprocess.run(
                [sys.executable, str(SCRIPT_DIR / "discover_encounter.py"), "--report", code, "--write-stub"],
                check=False,
            )
    subprocess.run([sys.executable, str(SCRIPT_DIR / "raid_db.py"), "build"], check=True)
    sim_script = SCRIPT_DIR / "sim_gear_upgrades.py"
    sim_cache = REPO_ROOT / "reference" / "wowsims" / "player_gear_sims.json"
    if sim_script.is_file():
        prev_mtime = sim_cache.stat().st_mtime if sim_cache.is_file() else None
        sim_res = subprocess.run(
            [sys.executable, str(sim_script), "--skip-if-missing"],
            check=False,
        )
        new_mtime = sim_cache.stat().st_mtime if sim_cache.is_file() else None
        if sim_res.returncode == 0 and new_mtime is not None and new_mtime != prev_mtime:
            subprocess.run([sys.executable, str(SCRIPT_DIR / "raid_db.py"), "build"], check=True)
    subprocess.run([sys.executable, str(SCRIPT_DIR / "raid_db.py"), "validate-editorial"], check=True)
    if git_push:
        add_paths = [f"data/{code}", "reference/encounters", "editorial"]
        if sim_cache.is_file():
            add_paths.append("reference/wowsims/player_gear_sims.json")
        subprocess.run(["git", "-C", str(REPO_ROOT), "add", *add_paths], check=True)
        subprocess.run(["git", "-C", str(REPO_ROOT), "commit", "-m", f"Archive raid report {code}"], check=False)
        subprocess.run(["git", "-C", str(REPO_ROOT), "push", "origin", "main"], check=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Safe raid-finished watcher & Post-Raid Discord briefing generator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    pp = sub.add_parser("poll", help="Poll candidate/guild WCL reports and detect finished raids")
    pp.add_argument("--code", action="append", default=[], help="Report code or URL to check (repeatable)")
    pp.add_argument("--guild", help="Optional WCL guild name to poll")
    pp.add_argument("--server", help="Optional WCL realm name")
    pp.add_argument("--region", default="EU", help="WCL region (default EU)")
    pp.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)
    pp.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    pp.add_argument("--dry-run", action="store_true")
    pp.add_argument("--auto-archive", action="store_true")
    pp.add_argument("--git-push", action="store_true")
    pp.add_argument("--force", action="store_true", help="Force ready state for specified report(s)")
    pp.add_argument("--discord-channel", help="Optional Discord channel ID to post briefings")

    pb = sub.add_parser("briefing", help="Render a Post-Raid Discord briefing from SQLite")
    pb.add_argument("code")
    pb.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    pb.add_argument("--update", action="store_true")
    pb.add_argument("--added-pulls", type=int, default=0)

    ps = sub.add_parser("status", help="Show watcher state summary")
    ps.add_argument("--state", type=Path, default=DEFAULT_STATE_PATH)

    ns = ap.parse_args(argv)

    if ns.cmd == "status":
        st = load_state(ns.state)
        print(json.dumps(st, indent=2))
        return 0

    if ns.cmd == "briefing":
        conn = sqlite3.connect(f"file:{ns.db}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        try:
            print(format_discord_briefing(conn, ns.code, is_update=ns.update, added_pulls=ns.added_pulls))
        finally:
            conn.close()
        return 0

    # poll
    cli = wcl.client("forever")
    codes: list[str] = []
    for ref in ns.code:
        codes.append(wcl.report_code(ref))
    if ns.guild and ns.server:
        for r in wcl.fetch_guild_reports(cli, ns.guild, ns.server, ns.region, limit=10):
            if r.get("code") and r["code"] not in codes:
                codes.append(str(r["code"]))
    if not codes:
        print(json.dumps({"checked": 0, "actions": []}))
        return 0

    st = load_state(ns.state)
    reports_state = st.setdefault("reports", {})
    exp_bosses = load_expected_boss_ids()
    now_ts = time.time()
    results = []

    for code in codes:
        raw = wcl.fetch_report_meta(cli, code)
        meta = summarize_report_meta(raw)
        action, reason, new_entry = evaluate_report(
            meta, reports_state.get(code), now_ts, expected_boss_ids=exp_bosses, force=ns.force,
        )
        results.append({"code": code, "action": action, "reason": reason, "fights": meta["fight_count"]})
        if action in ("ready", "resync") and ns.auto_archive and not ns.dry_run:
            is_upd = action == "resync"
            added = int(new_entry.pop("pending_added_pulls", 0))
            _run_archive_pipeline(code, git_push=ns.git_push)
            new_entry["status"] = "archived"
            new_entry["archived_ts"] = now_ts
            new_entry["archived_fight_count"] = meta["fight_count"]
            if ns.discord_channel and ns.db.is_file():
                conn = sqlite3.connect(f"file:{ns.db}?mode=ro", uri=True)
                conn.row_factory = sqlite3.Row
                try:
                    msg = format_discord_briefing(conn, code, is_update=is_upd, added_pulls=added)
                finally:
                    conn.close()
                mid = _post_discord(ns.discord_channel, msg, reply_to=new_entry.get("discord_message_id") if is_upd else None)
                if mid and not is_upd:
                    new_entry["discord_message_id"] = mid
        reports_state[code] = new_entry

    if not ns.dry_run:
        save_state(ns.state, st)
    print(json.dumps({"checked": len(codes), "actions": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
