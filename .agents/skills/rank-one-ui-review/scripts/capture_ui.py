#!/usr/bin/env python3
"""Capture rendered screenshots and DOM telemetry for rank-one-logs UI reviews.

Keeps module top-level 100% pure Python 3.10+ stdlib so unit tests can import
helper functions without Playwright installed. Run via:

    uv run --with playwright python3 \
        .agents/skills/rank-one-ui-review/scripts/capture_ui.py \
        --site _site --db data/raids.sqlite --out <dir>
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import re
import sqlite3
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any

DESKTOP_VIEWPORT = {"width": 1440, "height": 900}
MOBILE_VIEWPORT = {"width": 390, "height": 844}
DESKTOP_FULL_MAX_H = 3600
MOBILE_FULL_MAX_H = 3000

CORE_QUICK_PAGES = ("home", "raid_report", "player_dps", "boss_detail")
MOBILE_PAGES = ("home", "raid_report", "player_dps", "boss_detail")


def slugify(text: str) -> str:
    s = (text or "").strip().lower().replace("'", "").replace("\u2019", "")
    s = re.sub(r"[^a-z0-9]+", "-", s)
    return s.strip("-") or "section"


def ascii_slugify(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode("ascii")
    return slugify(norm)


def _pick_player_from_db(
    db_path: Path,
    players_dir: Path,
    roles: tuple[str, ...],
) -> tuple[str, str] | None:
    """Return (player_name, rel_path) for the richest matching player existing in _site."""
    if not db_path.exists() or not players_dir.is_dir():
        return None
    placeholders = ",".join("?" for _ in roles)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "player_readiness" not in tables:
            return None
        has_diff = "player_gear_diff" in tables
        if has_diff:
            rows = conn.execute(
                f"""
                SELECT pr.player_name,
                       COUNT(DISTINCT pr.report_code) AS raids,
                       (SELECT COUNT(*) FROM player_gear_diff gd
                        WHERE gd.player_name = pr.player_name) AS diff_cnt,
                       MAX(pr.raid_date) AS latest_date
                FROM player_readiness pr
                WHERE LOWER(pr.role) IN ({placeholders})
                GROUP BY pr.player_name
                ORDER BY raids DESC, diff_cnt DESC, latest_date DESC, pr.player_name ASC
                """,
                [r.lower() for r in roles],
            ).fetchall()
        else:
            rows = conn.execute(
                f"""
                SELECT pr.player_name,
                       COUNT(DISTINCT pr.report_code) AS raids,
                       0 AS diff_cnt,
                       MAX(pr.raid_date) AS latest_date
                FROM player_readiness pr
                WHERE LOWER(pr.role) IN ({placeholders})
                GROUP BY pr.player_name
                ORDER BY raids DESC, latest_date DESC, pr.player_name ASC
                """,
                [r.lower() for r in roles],
            ).fetchall()
    finally:
        conn.close()

    for name, _raids, _diff_cnt, _latest in rows:
        slug = ascii_slugify(str(name))
        candidate = players_dir / f"{slug}.html"
        if candidate.is_file():
            return str(name), f"players/{slug}.html"
    return None


def select_pages(
    site_dir: Path,
    db_path: Path | None = None,
    only: list[str] | None = None,
) -> list[dict[str, str]]:
    """Select representative pages from a built _site/ directory."""
    site_dir = Path(site_dir)
    only_set = {p.strip() for p in only if p.strip()} if only else None
    pages: list[dict[str, str]] = []

    def add(key: str, rel_path: str, kind: str, label: str) -> None:
        if only_set and key not in only_set:
            return
        if (site_dir / rel_path).is_file():
            pages.append({"key": key, "rel_path": rel_path, "kind": kind, "label": label})

    add("home", "index.html", "index", "Home (Raids Index)")
    add("players_index", "players/index.html", "index", "Players Index")
    add("bosses_index", "bosses/index.html", "index", "Bosses Index")

    reports_dir = site_dir / "reports"
    if reports_dir.is_dir():
        reports = sorted(
            p.name for p in reports_dir.glob("*.html") if "-audit-" not in p.name
        )
        if reports:
            newest = reports[-1]
            add("raid_report", f"reports/{newest}", "raid_report", f"Latest Raid Report ({newest})")

    players_dir = site_dir / "players"
    dps_pick = _pick_player_from_db(db_path, players_dir, ("dps",)) if db_path else None
    if dps_pick:
        add("player_dps", dps_pick[1], "player", f"DPS Player ({dps_pick[0]})")
    elif (players_dir / "barf-yznarf.html").is_file():
        add("player_dps", "players/barf-yznarf.html", "player", "DPS Player (Barf Yznarf)")
    elif players_dir.is_dir():
        fallback_players = sorted(
            p.name for p in players_dir.glob("*.html") if p.name != "index.html"
        )
        if fallback_players:
            add("player_dps", f"players/{fallback_players[0]}", "player", f"Player ({fallback_players[0]})")

    support_pick = (
        _pick_player_from_db(db_path, players_dir, ("healer", "tank"))
        if db_path
        else None
    )
    if support_pick and (not dps_pick or support_pick[1] != dps_pick[1]):
        add("player_support", support_pick[1], "player", f"Support Player ({support_pick[0]})")

    bosses_dir = site_dir / "bosses"
    if bosses_dir.is_dir():
        boss_files = [
            p for p in bosses_dir.glob("*.html") if p.name != "index.html"
        ]
        if boss_files:
            richest = max(boss_files, key=lambda p: p.stat().st_size)
            add("boss_detail", f"bosses/{richest.name}", "boss", f"Boss Detail ({richest.name})")

    return pages


def format_dom_summary(dom_report: dict[str, Any]) -> str:
    """Format compact, high-signal DOM anomaly summary text."""
    lines: list[str] = []
    for entry in dom_report.get("checks", []):
        key = entry.get("key", "?")
        vp = entry.get("viewport", "?")
        issues: list[str] = []
        ov = entry.get("horizontal_overflow_px", 0)
        if ov and ov > 1:
            issues.append(f"overflow={ov}px")
        broken = entry.get("broken_images", [])
        if broken:
            issues.append(f"broken_images={len(broken)}")
        open_secs = entry.get("default_open_sections", [])
        if open_secs and entry.get("kind") in ("player", "raid_report"):
            issues.append(f"default_open={open_secs}")
        density = entry.get("card_density_warnings", [])
        if density:
            issues.append(f"stretched_cards={len(density)}")
        title_hits = entry.get("wowhead_title_collisions", 0)
        if title_hits:
            issues.append(f"wowhead_title_collisions={title_hits}")
        console_errs = entry.get("console_errors", [])
        if console_errs:
            issues.append(f"console_errors={len(console_errs)}")
        local_fails = entry.get("failed_local_requests", [])
        if local_fails:
            issues.append(f"failed_local_requests={len(local_fails)}")
        ext_fails = entry.get("failed_external_requests", [])
        if ext_fails:
            issues.append(f"failed_external_requests={len(ext_fails)}")
        if entry.get("hover_tooltip_visible") is False:
            issues.append("hover_tooltip_not_visible")
        status = ", ".join(issues) if issues else "OK"
        lines.append(f"- {key} [{vp}]: {status}")
    return "\n".join(lines) if lines else "- No checks recorded."


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


def _start_static_server(site_dir: Path) -> tuple[http.server.ThreadingHTTPServer, int]:
    handler = functools.partial(_QuietHandler, directory=str(site_dir))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, port


_DOM_AUDIT_JS = """
() => {
  const overflowPx = Math.max(0, Math.round(document.documentElement.scrollWidth - window.innerWidth));
  const brokenImages = Array.from(document.querySelectorAll('img'))
    .filter(img => {
      if (img.closest('details:not([open])')) return false;
      const style = window.getComputedStyle(img);
      if (style.display === 'none' || style.visibility === 'hidden') return false;
      const r = img.getBoundingClientRect();
      if (r.width === 0 && r.height === 0) return false;
      if (img.loading === 'lazy' && !img.complete) return false;
      return !img.complete || img.naturalWidth === 0;
    })
    .map(img => ({ src: img.getAttribute('src') || '', alt: img.getAttribute('alt') || '' }))
    .slice(0, 20);

  const defaultOpenSections = Array.from(document.querySelectorAll('details.report-section[open]'))
    .map(el => el.id || '(no-id)');

  const cardSelectors = '.summary-card, .career-card, .card, .hero-card, .career-overview-card, .kpi-card';
  const cardDensityWarnings = [];
  for (const el of document.querySelectorAll(cardSelectors)) {
    const r = el.getBoundingClientRect();
    if (r.height < 260 || r.width < 120) continue;
    let contentBottom = r.top;
    const kids = el.querySelectorAll(':scope > *');
    if (!kids.length) continue;
    for (const k of kids) {
      const kr = k.getBoundingClientRect();
      if (kr.height > 0 && kr.bottom > contentBottom) contentBottom = kr.bottom;
    }
    const contentSpan = contentBottom - r.top;
    const textLen = (el.innerText || '').trim().length;
    const fillRatio = r.height > 0 ? Number((contentSpan / r.height).toFixed(2)) : 1;
    // Also detect sparse tall cards with huge internal gaps between direct children
    let sumChildH = 0;
    for (const k of kids) {
      sumChildH += k.getBoundingClientRect().height;
    }
    const childFill = r.height > 0 ? Number((sumChildH / r.height).toFixed(2)) : 1;
    if (childFill < 0.55 || (textLen < 80 && r.height >= 280)) {
      cardDensityWarnings.push({
        selector: el.className || el.tagName.toLowerCase(),
        text_preview: (el.innerText || '').trim().replace(/\\s+/g, ' ').slice(0, 70),
        width: Math.round(r.width),
        height: Math.round(r.height),
        child_fill_ratio: childFill,
        span_ratio: fillRatio,
      });
    }
  }

  const whLinks = Array.from(document.querySelectorAll('a[href*="/forever/item="]'));
  let whTitleCollisions = 0;
  for (const a of whLinks) {
    if (a.hasAttribute('title') || a.querySelector('img[title]')) whTitleCollisions += 1;
  }

  const rawTextItemHints = {};
  for (const sel of ['.gear-slot-tile', '.rec-consume-table', '.upgrades-list', '.upgrade-list']) {
    const nodes = document.querySelectorAll(sel);
    if (!nodes.length) continue;
    let total = nodes.length;
    let withImg = 0;
    for (const n of nodes) {
      if (n.querySelector('img')) withImg += 1;
    }
    rawTextItemHints[sel] = { count: total, with_icons: withImg };
  }

  return {
    horizontal_overflow_px: overflowPx,
    broken_images: brokenImages,
    default_open_sections: defaultOpenSections,
    card_density_warnings: cardDensityWarnings.slice(0, 12),
    wowhead_links_count: whLinks.length,
    wowhead_title_collisions: whTitleCollisions,
    raw_text_item_hints: rawTextItemHints,
    scroll_height: document.documentElement.scrollHeight,
  };
}
"""


def _goto_resilient(page: Any, url: str) -> None:
    try:
        page.goto(url, wait_until="networkidle", timeout=12000)
    except Exception:
        page.goto(url, wait_until="load", timeout=15000)
        page.wait_for_timeout(600)
    page.wait_for_timeout(350)


def _clipped_full_shot(page: Any, out_path: Path, max_height: int) -> None:
    dims = page.evaluate(
        "() => ({ w: document.documentElement.clientWidth, h: document.documentElement.scrollHeight })"
    )
    h = min(int(dims.get("h") or 900), max_height)
    w = int(dims.get("w") or 1440)
    page.screenshot(
        path=str(out_path),
        full_page=True,
        clip={"x": 0, "y": 0, "width": w, "height": h},
    )


def _capture_expanded_section(page: Any, selector: str, out_path: Path, max_height: int = 1600) -> bool:
    loc = page.locator(selector).first
    if loc.count() == 0:
        return False
    tag = loc.evaluate("el => el.tagName.toLowerCase()")
    if tag == "details":
        loc.evaluate("el => { el.open = true; }")
    page.evaluate(
        """() => {
            if (!document.getElementById('__capture_unstick')) {
                const st = document.createElement('style');
                st.id = '__capture_unstick';
                st.textContent = '.toolbar-sticky { position: static !important; }';
                document.head.appendChild(st);
            }
        }"""
    )
    try:
        loc.scroll_into_view_if_needed(timeout=5000)
        page.wait_for_timeout(300)
        rect = loc.evaluate(
            """el => {
                const r = el.getBoundingClientRect();
                return {
                    x: r.left + window.scrollX,
                    y: r.top + window.scrollY,
                    width: r.width,
                    height: r.height,
                    docW: document.documentElement.scrollWidth,
                    docH: document.documentElement.scrollHeight,
                };
            }"""
        )
        if not rect or rect["width"] < 20 or rect["height"] < 20:
            return False
        if rect["height"] > max_height:
            clip_x = max(0.0, float(rect["x"]))
            clip_y = max(0.0, float(rect["y"]))
            clip_w = min(float(rect["width"]), max(1.0, float(rect["docW"]) - clip_x))
            clip_h = min(float(max_height), float(rect["height"]), max(1.0, float(rect["docH"]) - clip_y))
            page.screenshot(
                path=str(out_path),
                full_page=True,
                clip={"x": clip_x, "y": clip_y, "width": clip_w, "height": clip_h},
            )
        else:
            loc.screenshot(path=str(out_path))
        return True
    finally:
        page.evaluate("() => { const st = document.getElementById('__capture_unstick'); if (st) st.remove(); }")


def _capture_hover_tooltip(page: Any, out_path: Path) -> bool:
    links = page.locator('a.item-link[href*="/forever/item="]')
    if links.count() == 0:
        links = page.locator('a[href*="/forever/item="]')
    if links.count() == 0:
        return False
    target = None
    for i in range(min(links.count(), 15)):
        cand = links.nth(i)
        if cand.is_visible():
            target = cand
            break
    if target is None:
        return False
    try:
        target.scroll_into_view_if_needed(timeout=4000)
        page.wait_for_timeout(200)
        target.hover(timeout=4000)
        tooltip = page.locator(".wowhead-tooltip").first
        tooltip.wait_for(state="visible", timeout=3500)
        page.wait_for_timeout(250)
        page.screenshot(path=str(out_path))
        return True
    except Exception:
        return False


def capture_site(
    site_dir: Path,
    out_dir: Path,
    db_path: Path | None = None,
    only_pages: list[str] | None = None,
    quick: bool = False,
    no_hover: bool = False,
    include_mobile: bool = False,
) -> dict[str, Any]:
    """Launch headless Chromium, capture screenshots & DOM telemetry, write manifest."""
    from playwright.sync_api import sync_playwright

    site_dir = Path(site_dir).resolve()
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if quick and not only_pages:
        only_pages = list(CORE_QUICK_PAGES)

    pages = select_pages(site_dir, db_path=db_path, only=only_pages)
    if not pages:
        raise RuntimeError(f"No matching HTML pages found under {site_dir}")

    server, port = _start_static_server(site_dir)
    base_url = f"http://127.0.0.1:{port}"
    checks: list[dict[str, Any]] = []
    screenshots: dict[str, dict[str, list[str]]] = {}

    def record_shot(page_key: str, bucket: str, path: Path) -> None:
        screenshots.setdefault(page_key, {}).setdefault(bucket, []).append(str(path))

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            try:
                # Desktop captures
                d_ctx = browser.new_context(viewport=DESKTOP_VIEWPORT, device_scale_factor=1)
                d_page = d_ctx.new_page()
                for spec in pages:
                    key = spec["key"]
                    kind = spec["kind"]
                    url = f"{base_url}/{spec['rel_path']}"
                    console_errors: list[str] = []
                    failed_local: list[str] = []
                    failed_ext: list[str] = []

                    def on_console(msg: Any) -> None:
                        if msg.type == "error":
                            console_errors.append(msg.text[:200])

                    def on_req_fail(req: Any) -> None:
                        req_url = req.url
                        if req_url.startswith(base_url):
                            failed_local.append(req_url)
                        else:
                            failed_ext.append(req_url)

                    d_page.on("console", on_console)
                    d_page.on("requestfailed", on_req_fail)
                    try:
                        _goto_resilient(d_page, url)
                        top_path = out_dir / f"{key}__desktop_top.png"
                        d_page.screenshot(path=str(top_path))
                        record_shot(key, "desktop_top", top_path)

                        full_path = out_dir / f"{key}__desktop_default.png"
                        _clipped_full_shot(d_page, full_path, DESKTOP_FULL_MAX_H)
                        record_shot(key, "desktop_default", full_path)

                        audit = d_page.evaluate(_DOM_AUDIT_JS)
                        audit.update(
                            {
                                "key": key,
                                "kind": kind,
                                "rel_path": spec["rel_path"],
                                "label": spec["label"],
                                "viewport": "desktop",
                                "console_errors": console_errors[:15],
                                "failed_local_requests": failed_local[:15],
                                "failed_external_requests": failed_ext[:15],
                            }
                        )

                        # Targeted expanded section screenshots
                        expanded_targets: list[tuple[str, str]] = []
                        if kind == "raid_report":
                            expanded_targets = [
                                ("details.boss-drawer:has(.boss-pulls-strip)", "boss_drawer_prog"),
                                ("details.boss-drawer:not(:has(.boss-mech-grid))", "boss_drawer_farm"),
                                ("#player-action-table", "player_actions"),
                                ("#dispel-discipline", "dispel_discipline"),
                                ("#consumes-and-enchants", "consumes_enchants"),
                                ("#raid-buffs-cooldowns", "buffs_cooldowns"),
                            ]
                        elif kind == "player":
                            expanded_targets = [
                                ("#gear-bis-diff", "gear_bis_diff"),
                                ("#readiness-history", "readiness_history"),
                            ]
                        elif kind == "boss":
                            expanded_targets = [
                                ("#guild-upgrade-drops", "guild_upgrade_drops"),
                                (".boss-sim-profile", "sim_profile"),
                            ]
                        for sel, slug in expanded_targets:
                            exp_path = out_dir / f"{key}__desktop_exp_{slug}.png"
                            if _capture_expanded_section(d_page, sel, exp_path):
                                record_shot(key, "desktop_expanded", exp_path)

                        if key == "player_dps" and not no_hover:
                            tip_path = out_dir / "player_dps__desktop_tooltip.png"
                            visible = _capture_hover_tooltip(d_page, tip_path)
                            audit["hover_tooltip_visible"] = visible
                            if visible:
                                record_shot(key, "desktop_tooltip", tip_path)

                        checks.append(audit)
                    finally:
                        d_page.remove_listener("console", on_console)
                        d_page.remove_listener("requestfailed", on_req_fail)
                d_ctx.close()

                # Mobile captures (opt-in only; site is desktop-first)
                if include_mobile:
                    m_ctx = browser.new_context(
                        viewport=MOBILE_VIEWPORT,
                        is_mobile=True,
                        has_touch=True,
                        device_scale_factor=1,
                    )
                    m_page = m_ctx.new_page()
                    for spec in pages:
                        if spec["key"] not in MOBILE_PAGES:
                            continue
                        key = spec["key"]
                        kind = spec["kind"]
                        url = f"{base_url}/{spec['rel_path']}"
                        console_errors = []
                        failed_local = []
                        failed_ext = []

                        def on_m_console(msg: Any) -> None:
                            if msg.type == "error":
                                console_errors.append(msg.text[:200])

                        def on_m_req_fail(req: Any) -> None:
                            if req.url.startswith(base_url):
                                failed_local.append(req.url)
                            else:
                                failed_ext.append(req.url)

                        m_page.on("console", on_m_console)
                        m_page.on("requestfailed", on_m_req_fail)
                        try:
                            _goto_resilient(m_page, url)
                            m_top = out_dir / f"{key}__mobile_top.png"
                            m_page.screenshot(path=str(m_top))
                            record_shot(key, "mobile_top", m_top)

                            m_full = out_dir / f"{key}__mobile_default.png"
                            _clipped_full_shot(m_page, m_full, MOBILE_FULL_MAX_H)
                            record_shot(key, "mobile_default", m_full)

                            m_audit = m_page.evaluate(_DOM_AUDIT_JS)
                            m_audit.update(
                                {
                                    "key": key,
                                    "kind": kind,
                                    "rel_path": spec["rel_path"],
                                    "label": spec["label"],
                                    "viewport": "mobile",
                                    "console_errors": console_errors[:15],
                                    "failed_local_requests": failed_local[:15],
                                    "failed_external_requests": failed_ext[:15],
                                }
                            )
                            checks.append(m_audit)
                        finally:
                            m_page.remove_listener("console", on_m_console)
                            m_page.remove_listener("requestfailed", on_m_req_fail)
                    m_ctx.close()
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()

    def collect(keys: tuple[str, ...], buckets: tuple[str, ...]) -> list[str]:
        out: list[str] = []
        for k in keys:
            for b in buckets:
                out.extend(screenshots.get(k, {}).get(b, []))
        return out

    base_vc_buckets: tuple[str, ...] = (
        ("desktop_top", "desktop_default", "desktop_expanded")
        if only_pages
        else ("desktop_top", "desktop_default")
    )
    vc_buckets = (
        base_vc_buckets + ("mobile_top", "mobile_default")
        if include_mobile
        else base_vc_buckets
    )
    player_buckets = ("desktop_top", "desktop_expanded", "desktop_tooltip") + (
        ("mobile_top",) if include_mobile else ()
    )
    rl_buckets = ("desktop_top", "desktop_expanded") + (
        ("mobile_top",) if include_mobile else ()
    )
    persona_screenshots = {
        "player": collect(
            ("home", "players_index", "player_dps", "player_support"),
            player_buckets,
        ),
        "raid_leader": collect(
            ("home", "raid_report", "bosses_index", "boss_detail"),
            rl_buckets,
        ),
        "visual_critic": collect(
            ("home", "raid_report", "player_dps", "player_support", "boss_detail"),
            vc_buckets,
        ),
    }
    captured_keys = tuple(screenshots.keys())
    fallback_buckets = ("desktop_top", "desktop_expanded") + (
        ("mobile_top",) if include_mobile else ()
    )
    fallback_shots = collect(captured_keys, fallback_buckets)
    for p_key, p_shots in persona_screenshots.items():
        if not p_shots:
            persona_screenshots[p_key] = list(fallback_shots)

    dom_report = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "site_dir": str(site_dir),
        "checks": checks,
    }
    dom_report["summary_text"] = format_dom_summary(dom_report)

    manifest = {
        "generated_at": dom_report["generated_at"],
        "site_dir": str(site_dir),
        "out_dir": str(out_dir),
        "quick": quick,
        "include_mobile": include_mobile,
        "pages": pages,
        "screenshots": screenshots,
        "persona_screenshots": persona_screenshots,
    }

    (out_dir / "dom_report.json").write_text(
        json.dumps(dom_report, indent=2) + "\n", encoding="utf-8"
    )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8"
    )
    return {"manifest": manifest, "dom_report": dom_report}


def main() -> int:
    parser = argparse.ArgumentParser(description="Capture rank-one-logs UI screenshots & DOM audit.")
    parser.add_argument("--site", required=True, type=Path, help="Path to built _site/ directory")
    parser.add_argument("--db", type=Path, default=None, help="Optional path to data/raids.sqlite")
    parser.add_argument("--out", required=True, type=Path, help="Output directory for PNGs & JSON")
    parser.add_argument("--pages", type=str, default="", help="Comma-separated page keys to capture")
    parser.add_argument("--quick", action="store_true", help="Capture core 4 pages only (home, raid_report, player_dps, boss_detail)")
    parser.add_argument("--no-hover", action="store_true", help="Skip Wowhead hover tooltip capture")
    parser.add_argument("--mobile", action="store_true", help="Also capture 390x844 mobile screenshots (off by default; site is desktop-first)")
    args = parser.parse_args()

    only = [p.strip() for p in args.pages.split(",") if p.strip()] or None
    result = capture_site(
        site_dir=args.site,
        out_dir=args.out,
        db_path=args.db,
        only_pages=only,
        quick=args.quick,
        no_hover=args.no_hover,
        include_mobile=args.mobile,
    )
    total_shots = sum(
        len(paths)
        for by_bucket in result["manifest"]["screenshots"].values()
        for paths in by_bucket.values()
    )
    print(
        json.dumps(
            {
                "ok": True,
                "pages": [p["key"] for p in result["manifest"]["pages"]],
                "screenshots": total_shots,
                "out_dir": str(args.out),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
