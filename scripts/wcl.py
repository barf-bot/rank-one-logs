"""Shared Warcraft Logs v2 GraphQL client for rank-one-logs.

Pure Python stdlib (no third-party packages). Reads OAuth2 client credentials
from environment variables (WCL_CLIENT_ID / WCL_CLIENT_SECRET) or from the
Hermes profile .env (RANK_ONE_LOGS_ENV, default /opt/data/.env). Credentials
are kept in memory only and never logged or written into the repo.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
from typing import Any

ENV_PATH = os.environ.get("RANK_ONE_LOGS_ENV", "/opt/data/.env")
_CODE_RE = re.compile(r"(?:/reports/)?([A-Za-z0-9]{16})\b")
_HOST_RE = re.compile(r"https?://([a-z0-9-]+)\.warcraftlogs\.com/", re.I)

# Standalone defaults; inside barf-bot we load SITES directly from the deployed
# Hermes warcraftlogs plugin ($HERMES_HOME/plugins/warcraftlogs/wcl_tool.py) so
# host-mapping updates in frzi-strix propagate automatically with zero drift.
_DEFAULT_SITES: dict[str, str] = {
    "forever": "forever.warcraftlogs.com",
    "vanilla": "vanilla.warcraftlogs.com",
    "classic": "classic.warcraftlogs.com",
    "fresh": "fresh.warcraftlogs.com",
    "retail": "www.warcraftlogs.com",
}


def _load_sites(hermes_home: str | None = None) -> dict[str, str]:
    base = hermes_home or os.environ.get("HERMES_HOME") or os.path.dirname(ENV_PATH)
    plugin_wcl = os.path.join(base, "plugins", "warcraftlogs", "wcl_tool.py") if base else ""
    if plugin_wcl and os.path.isfile(plugin_wcl):
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("_hermes_wcl_tool_sites", plugin_wcl)
            if spec and spec.loader:
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                plugin_sites = getattr(mod, "SITES", None)
                if isinstance(plugin_sites, dict) and plugin_sites:
                    return {str(k): str(v) for k, v in plugin_sites.items()}
        except Exception:
            pass
    return dict(_DEFAULT_SITES)


SITES = _load_sites()


class WclError(RuntimeError):
    """Raised on OAuth, HTTP, or GraphQL errors from Warcraft Logs."""


def credentials(env_path: str | None = None) -> tuple[str, str]:
    cid = os.environ.get("WCL_CLIENT_ID", "").strip()
    csec = os.environ.get("WCL_CLIENT_SECRET", "").strip()
    if cid and csec:
        return cid, csec

    path = env_path or ENV_PATH
    vals: dict[str, str] = {}
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k = k.strip()
                if k in ("WCL_CLIENT_ID", "WCL_CLIENT_SECRET"):
                    vals[k] = v.strip().strip('"').strip("'")
    cid = cid or vals.get("WCL_CLIENT_ID", "")
    csec = csec or vals.get("WCL_CLIENT_SECRET", "")
    if not (cid and csec):
        raise WclError(
            f"WCL_CLIENT_ID / WCL_CLIENT_SECRET not set in environment or {path}"
        )
    return cid, csec


def detect_site(ref: str, default: str = "forever") -> str:
    m = _HOST_RE.search(ref or "")
    if m:
        sub = m.group(1).lower()
        if sub == "www":
            return "retail"
        if sub in SITES:
            return sub
    return default


def report_code(ref: str) -> str:
    """Extract the 16-character report code from a bare code or full URL."""
    m = _CODE_RE.search((ref or "").strip())
    if not m:
        raise ValueError(f"no 16-char Warcraft Logs report code found in {ref!r}")
    return m.group(1)


class WclClient:
    """Minimal stdlib Warcraft Logs v2 GraphQL client with token caching."""

    def __init__(self, client_id: str, client_secret: str, site: str = "forever"):
        site = site.strip().lower()
        if site not in SITES:
            raise ValueError(f"unknown site {site!r}; choose from {', '.join(SITES)}")
        self.site = site
        self.host = SITES[site]
        self._id = client_id
        self._secret = client_secret
        self._token = ""
        self._expires = 0.0
        self.last_rate_limit: dict[str, Any] | None = None

    def _http(self, url: str, headers: dict[str, str], body: bytes, timeout: float = 45.0) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def _mint(self) -> str:
        basic = base64.b64encode(f"{self._id}:{self._secret}".encode()).decode("ascii")
        status, raw = self._http(
            f"https://{self.host}/oauth/token",
            {
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
                "User-Agent": "rank-one-logs/1.0",
            },
            b"grant_type=client_credentials",
        )
        try:
            data = json.loads(raw) if raw else {}
        except ValueError:
            data = {}
        if status in (400, 401):
            raise WclError("Warcraft Logs rejected OAuth credentials")
        if status >= 400 or not data.get("access_token"):
            raise WclError(f"WCL token request failed: HTTP {status}")
        self._token = data["access_token"]
        self._expires = time.time() + float(data.get("expires_in") or 3600) - 60
        return self._token

    def _bearer(self) -> str:
        if not self._token or time.time() >= self._expires:
            return self._mint()
        return self._token

    def query(self, doc: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = json.dumps({"query": doc, "variables": variables or {}}).encode("utf-8")
        status, raw = 0, b""
        for attempt in (1, 2):
            status, raw = self._http(
                f"https://{self.host}/api/v2/client",
                {
                    "Authorization": f"Bearer {self._bearer()}",
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "rank-one-logs/1.0",
                },
                payload,
            )
            if status in (401, 404) and attempt == 1:
                self._token = ""
                continue
            break
        if status == 429:
            raise WclError("Warcraft Logs hourly API rate limit reached (HTTP 429)")
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            body = None
        if status >= 400 or not isinstance(body, dict):
            raise WclError(f"Warcraft Logs API returned HTTP {status}")
        if body.get("errors"):
            msgs = [e.get("message", str(e)) if isinstance(e, dict) else str(e) for e in body["errors"]]
            raise WclError("; ".join(msgs))
        data = body.get("data") or {}
        if "rateLimitData" in data:
            self.last_rate_limit = data["rateLimitData"]
        return data


def client(site: str = "forever", env_path: str | None = None) -> WclClient:
    cid, csec = credentials(env_path)
    return WclClient(cid, csec, site)


# --- Standard GraphQL queries (all use reportData { report(code:) { ... } }) ---

REPORT_Q = """query($c: String!) {
  reportData {
    report(code: $c) {
      code title startTime endTime
      owner { name }
      guild { name server { name } }
      zone { id name }
      phases { encounterID phases { id name isIntermission } }
      fights {
        id name encounterID kill difficulty size
        fightPercentage bossPercentage startTime endTime
        boundingBox { minX maxX minY maxY }
      }
      masterData {
        actors(type: "Player") { id name subType server }
        abilities { gameID name type }
      }
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""

RANKINGS_Q = """query($c: String!, $f: [Int]) {
  reportData {
    report(code: $c) {
      rankings(fightIDs: $f)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""

FIGHT_RANKINGS_Q = """query($eid: Int!, $m: FightRankingMetricType, $p: Int) {
  worldData {
    encounter(id: $eid) {
      id name
      fightRankings(metric: $m, page: $p)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""

PLAYER_DETAILS_Q = """query($c: String!, $f: [Int]) {
  reportData {
    report(code: $c) {
      playerDetails(fightIDs: $f, includeCombatantInfo: true)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""

TABLE_Q = """query($c: String!, $t: TableDataType!, $f: [Int], $h: HostilityType, $v: ViewType) {
  reportData {
    report(code: $c) {
      table(dataType: $t, fightIDs: $f, hostilityType: $h, viewBy: $v)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""

EVENT_Q = """query($c: String!, $f: [Int], $t: EventDataType!, $l: Int, $s: Float, $e: Float, $a: Float) {
  reportData {
    report(code: $c) {
      events(fightIDs: $f, dataType: $t, limit: $l, startTime: $s, endTime: $e, abilityID: $a) {
        data
        nextPageTimestamp
      }
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""

EVENT_RES_Q = """query($c: String!, $f: [Int], $t: EventDataType!, $h: HostilityType, $l: Int, $s: Float, $e: Float, $fe: String, $ir: Boolean) {
  reportData {
    report(code: $c) {
      events(fightIDs: $f, dataType: $t, hostilityType: $h, limit: $l, startTime: $s, endTime: $e, filterExpression: $fe, includeResources: $ir) {
        data
        nextPageTimestamp
      }
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""


GUILD_REPORTS_Q = """query($guild: String!, $server: String!, $region: String!, $limit: Int) {
  reportData {
    reports(guildName: $guild, guildServerSlug: $server, guildServerRegion: $region, limit: $limit) {
      data {
        code title startTime endTime
        zone { id name }
        owner { name }
      }
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""


def fetch_guild_reports(
    cli: WclClient,
    guild: str,
    server: str,
    region: str = "EU",
    limit: int = 10,
) -> list[dict[str, Any]]:
    slug = re.sub(r"\s+", "-", (server or "").strip().lower().replace("'", ""))
    if not slug:
        raise ValueError("server is required (realm name)")
    lim = max(1, min(int(limit or 10), 25))
    data = cli.query(
        GUILD_REPORTS_Q,
        {"guild": guild.strip(), "server": slug, "region": (region or "EU").strip().upper(), "limit": lim},
    )
    return (((data.get("reportData") or {}).get("reports")) or {}).get("data") or []


def fetch_report_meta(cli: WclClient, code: str) -> dict[str, Any]:
    data = cli.query(REPORT_Q, {"c": code})
    rep = (data.get("reportData") or {}).get("report")
    if not rep:
        raise WclError(f"report {code!r} not found or private")
    return rep


def fetch_player_details(cli: WclClient, code: str, fights: list[int]) -> dict[str, Any]:
    data = cli.query(PLAYER_DETAILS_Q, {"c": code, "f": fights})
    return ((data.get("reportData") or {}).get("report") or {}).get("playerDetails") or {}


def fetch_table(
    cli: WclClient,
    code: str,
    dtype: str,
    fights: list[int],
    hostility: str = "Friendlies",
    view_by: str | None = None,
) -> dict[str, Any]:
    vars_d: dict[str, Any] = {"c": code, "t": dtype, "f": fights, "h": hostility}
    if view_by:
        vars_d["v"] = view_by
    data = cli.query(TABLE_Q, vars_d)
    return ((data.get("reportData") or {}).get("report") or {}).get("table") or {"data": {}}


def fetch_player_casts_batch(
    cli: WclClient,
    code: str,
    fights: list[int],
    player_ids: list[int],
    chunk_size: int = 8,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch complete per-player Casts tables (all spells, cooldowns, utility, CPM)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for i in range(0, len(player_ids), chunk_size):
        chunk = player_ids[i : i + chunk_size]
        aliases = "\n".join(
            f"      p_{pid}: table(dataType: Casts, fightIDs: $f, sourceID: {pid})"
            for pid in chunk
        )
        doc = (
            "query($c: String!, $f: [Int]) {\n"
            "  reportData { report(code: $c) {\n"
            f"{aliases}\n"
            "  } }\n"
            "  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }\n"
            "}"
        )
        data = cli.query(doc, {"c": code, "f": fights})
        rep = (data.get("reportData") or {}).get("report") or {}
        for pid in chunk:
            tbl = rep.get(f"p_{pid}") or {}
            entries = ((tbl.get("data") or {}).get("entries")) or []
            out[str(pid)] = [
                {
                    "guid": e.get("guid"),
                    "name": e.get("name"),
                    "total": e.get("total", 0),
                    "type": e.get("type"),
                }
                for e in entries
                if isinstance(e, dict)
            ]
    return out


def fetch_player_healing_batch(
    cli: WclClient,
    code: str,
    fights: list[int],
    player_ids: list[int],
    chunk_size: int = 8,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch complete per-player Healing spell breakdowns (including per-spell overheal & crits)."""
    out: dict[str, list[dict[str, Any]]] = {}
    for i in range(0, len(player_ids), chunk_size):
        chunk = player_ids[i : i + chunk_size]
        aliases = "\n".join(
            f"      p_{pid}: table(dataType: Healing, fightIDs: $f, sourceID: {pid})"
            for pid in chunk
        )
        doc = (
            "query($c: String!, $f: [Int]) {\n"
            "  reportData { report(code: $c) {\n"
            f"{aliases}\n"
            "  } }\n"
            "  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }\n"
            "}"
        )
        data = cli.query(doc, {"c": code, "f": fights})
        rep = (data.get("reportData") or {}).get("report") or {}
        for pid in chunk:
            tbl = rep.get(f"p_{pid}") or {}
            entries = ((tbl.get("data") or {}).get("entries")) or []
            out[str(pid)] = [
                {
                    "guid": e.get("guid"),
                    "name": e.get("name"),
                    "total": e.get("total", 0),
                    "overheal": e.get("overheal") or 0,
                    "hitCount": e.get("hitCount") or 0,
                    "critCount": e.get("critCount") or 0,
                    "uses": e.get("uses") or 0,
                }
                for e in entries
                if isinstance(e, dict)
            ]
    return out


def fetch_player_buffs_batch(
    cli: WclClient,
    code: str,
    fights: list[int],
    player_ids: list[int],
    chunk_size: int = 8,
) -> dict[str, list[dict[str, Any]]]:
    """Fetch per-player Buffs tables in batched aliased GraphQL queries.

    Why: CombatantInfo.auras omits several WoW: Forever elixirs and raid buffs
    (e.g. Arcane Elixir, Greater Cleric's Elixir, Greater Mageblood Elixir,
    Blessing of Kings), whereas table(dataType: Buffs, sourceID: <id>) returns
    all of them with totalUptime and totalUses.
    """
    out: dict[str, list[dict[str, Any]]] = {}
    for i in range(0, len(player_ids), chunk_size):
        chunk = player_ids[i : i + chunk_size]
        aliases = "\n".join(
            f"      p_{pid}: table(dataType: Buffs, fightIDs: $f, sourceID: {pid})"
            for pid in chunk
        )
        doc = (
            "query($c: String!, $f: [Int]) {\n"
            "  reportData { report(code: $c) {\n"
            f"{aliases}\n"
            "  } }\n"
            "  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }\n"
            "}"
        )
        data = cli.query(doc, {"c": code, "f": fights})
        rep = (data.get("reportData") or {}).get("report") or {}
        for pid in chunk:
            tbl = rep.get(f"p_{pid}") or {}
            auras = ((tbl.get("data") or {}).get("auras")) or []
            out[str(pid)] = [
                {
                    "guid": a.get("guid"),
                    "name": a.get("name"),
                    "totalUptime": a.get("totalUptime", 0),
                    "totalUses": a.get("totalUses", 0),
                }
                for a in auras
                if isinstance(a, dict)
            ]
    return out


def fetch_events(
    cli: WclClient,
    code: str,
    dtype: str,
    fights: list[int],
    end_ms: float,
    ability_id: float | None = None,
    limit: int = 1000,
) -> list[dict[str, Any]]:
    """Paginate raw WCL combat events across fights.

    WCL requires both startTime and endTime to paginate cleanly.
    """
    out: list[dict[str, Any]] = []
    stamp = 0.0
    while True:
        data = cli.query(
            EVENT_Q,
            {
                "c": code,
                "f": fights,
                "t": dtype,
                "l": limit,
                "s": stamp,
                "e": float(end_ms),
                "a": ability_id,
            },
        )
        block = (((data.get("reportData") or {}).get("report") or {}).get("events")) or {}
        page = block.get("data") or []
        out.extend(page)
        nxt = block.get("nextPageTimestamp")
        if not nxt or nxt <= stamp or not page:
            break
        stamp = float(nxt)
    return out


def fetch_consumable_casts_batch(
    cli: WclClient,
    code: str,
    fights: list[int],
    ability_ids: list[int],
    end_ms: float,
    chunk_size: int = 10,
) -> list[dict[str, Any]]:
    """Fetch in-combat consumable cast events for specific ability IDs in batches."""
    if not ability_ids:
        return []
    out: list[dict[str, Any]] = []
    for i in range(0, len(ability_ids), chunk_size):
        chunk = ability_ids[i : i + chunk_size]
        aliases = "\n".join(
            f"      a_{aid}: events(fightIDs: $f, dataType: Casts, abilityID: {aid}, limit: 500, startTime: 0, endTime: $e) {{ data nextPageTimestamp }}"
            for aid in chunk
        )
        doc = (
            "query($c: String!, $f: [Int], $e: Float) {\n"
            "  reportData { report(code: $c) {\n"
            f"{aliases}\n"
            "  } }\n"
            "  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }\n"
            "}"
        )
        data = cli.query(doc, {"c": code, "f": fights, "e": float(end_ms)})
        rep = (data.get("reportData") or {}).get("report") or {}
        for aid in chunk:
            block = rep.get(f"a_{aid}") or {}
            evs = block.get("data") or []
            out.extend(evs)
            if block.get("nextPageTimestamp"):
                # Rare >500 casts of one consumable: paginate the remainder cleanly.
                rest = fetch_events(cli, code, "Casts", fights, end_ms, ability_id=aid)
                # Replace with complete paginated list for this ability
                out = [e for e in out if e.get("abilityGameID") != aid]
                out.extend(rest)
    out.sort(key=lambda e: (e.get("fight", 0), e.get("timestamp", 0)))
    return out


def fetch_rankings(cli: WclClient, code: str, fights: list[int]) -> dict[str, Any]:
    if not fights:
        return {}
    data = cli.query(RANKINGS_Q, {"c": code, "f": fights})
    return ((data.get("reportData") or {}).get("report") or {}).get("rankings") or {}


def fetch_encounter_fight_rankings(
    cli: WclClient,
    encounter_id: int,
    metric: str = "execution",
    page: int = 1,
) -> dict[str, Any]:
    data = cli.query(FIGHT_RANKINGS_Q, {"eid": int(encounter_id), "m": metric, "p": int(page)})
    return ((data.get("worldData") or {}).get("encounter")) or {}


def fetch_encounter_tables_batch(
    cli: WclClient,
    code: str,
    fights: list[int],
    include_player_details: bool = True,
) -> dict[str, Any]:
    """Fetch all uncompacted encounter tables in 1-2 batched GraphQL calls."""
    pd_part = "\n      playerDetails: playerDetails(fightIDs: $f, includeCombatantInfo: true)" if include_player_details else ""
    doc1 = f"""query($c: String!, $f: [Int]) {{
  reportData {{
    report(code: $c) {{
      damagedone: table(dataType: DamageDone, fightIDs: $f, hostilityType: Friendlies)
      damagedone_targets: table(dataType: DamageDone, fightIDs: $f, hostilityType: Friendlies, viewBy: Target)
      healing: table(dataType: Healing, fightIDs: $f, hostilityType: Friendlies)
      healing_received: table(dataType: Healing, fightIDs: $f, hostilityType: Friendlies, viewBy: Target)
      damagetaken: table(dataType: DamageTaken, fightIDs: $f, hostilityType: Friendlies)
      damagetaken_abilities: table(dataType: DamageTaken, fightIDs: $f, hostilityType: Friendlies, viewBy: Ability){pd_part}
    }}
  }}
  rateLimitData {{ limitPerHour pointsSpentThisHour pointsResetIn }}
}}"""
    doc2 = """query($c: String!, $f: [Int]) {
  reportData {
    report(code: $c) {
      deaths: table(dataType: Deaths, fightIDs: $f, hostilityType: Friendlies)
      enemy_debuffs: table(dataType: Debuffs, fightIDs: $f, hostilityType: Enemies)
      dispels: table(dataType: Dispels, fightIDs: $f, hostilityType: Friendlies)
      interrupts: table(dataType: Interrupts, fightIDs: $f, hostilityType: Friendlies)
      casts: table(dataType: Casts, fightIDs: $f, hostilityType: Friendlies)
    }
  }
  rateLimitData { limitPerHour pointsSpentThisHour pointsResetIn }
}"""
    r1 = ((cli.query(doc1, {"c": code, "f": fights}).get("reportData") or {}).get("report")) or {}
    r2 = ((cli.query(doc2, {"c": code, "f": fights}).get("reportData") or {}).get("report")) or {}
    out: dict[str, Any] = {}
    for k in (
        "damagedone", "damagedone_targets", "healing", "healing_received",
        "damagetaken", "damagetaken_abilities", "playerDetails",
    ):
        if k in r1:
            out[k] = r1[k] or {"data": {}}
    for k in ("deaths", "enemy_debuffs", "dispels", "interrupts", "casts"):
        if k in r2:
            out[k] = r2[k] or {"data": {}}
    return out


def fetch_events_with_resources(
    cli: WclClient,
    code: str,
    dtype: str,
    fights: list[int],
    end_ms: float,
    hostility: str | None = None,
    filter_expr: str | None = None,
    limit: int = 1000,
    max_pages: int = 8,
    start_ms: float = 0.0,
) -> list[dict[str, Any]]:
    """Paginate WCL combat events with includeResources=true (x, y, armor, buffs, mana)."""
    out: list[dict[str, Any]] = []
    stamp = float(start_ms)
    for _ in range(max(1, max_pages)):
        vars_d: dict[str, Any] = {
            "c": code,
            "f": fights,
            "t": dtype,
            "h": hostility,
            "l": limit,
            "s": stamp,
            "e": float(end_ms),
            "fe": filter_expr,
            "ir": True,
        }
        data = cli.query(EVENT_RES_Q, vars_d)
        block = (((data.get("reportData") or {}).get("report") or {}).get("events")) or {}
        page = block.get("data") or []
        out.extend(page)
        nxt = block.get("nextPageTimestamp")
        if not nxt or nxt <= stamp or not page:
            break
        stamp = float(nxt)
    return out


def dump_json(path: str, obj: Any, compact: bool = False) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=1, sort_keys=True)
        fh.write("\n")
