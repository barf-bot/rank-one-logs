#!/usr/bin/env python3
"""Schema-validated editorial layer for Rank One structured audits & annotations.

Pure Python 3.10+ stdlib. Stores human/LLM-authored audits and raid/boss/player
coaching annotations as canonical, diff-friendly JSON files under `editorial/`
and compiles/upserts them into `data/raids.sqlite`.

Validation enforces strict enums, safe slugs, field length caps, and optional
foreign-key resolution against `data/raids.sqlite` so an LLM can never break
site formatting or reference nonexistent reports/players.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sqlite3
from typing import Any

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(SCRIPT_DIR)
DEFAULT_EDITORIAL_DIR = os.path.join(ROOT, "editorial")

SCHEMA_VERSION = 1

AUDIT_KINDS = (
    "player_audit",
    "boss_audit",
    "raid_review",
    "healer_audit",
    "tank_audit",
    "gear_audit",
)
METRIC_TONES = ("neutral", "good", "warn", "bad")
FINDING_IMPACTS = ("KILL", "HIGH", "MED", "LOW", "PREP", "INFO")
FINDING_CATEGORIES = (
    "mechanics",
    "positioning",
    "deaths",
    "cooldowns",
    "performance",
    "healing",
    "tank_swap",
    "gear",
    "consumes",
    "utility",
    "other",
)
ANNOTATION_TAGS = ("summary", "tactics", "coaching", "callout", "note")

SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{2,96}$")
ANN_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,64}$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAFE_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)

MAX_TEXT_LEN = 2000
MAX_SHORT_LEN = 240
MAX_METRICS = 24
MAX_FINDINGS = 20
MAX_EVIDENCE_ITEMS = 8
MAX_PRIORITIES = 12


class ValidationError(ValueError):
    """Raised when an editorial audit or annotation fails schema/FK validation."""


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _slugify(text: str, max_len: int = 48) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:max_len].strip("-")) or "item"


def _req_str(obj: dict[str, Any], key: str, max_len: int = MAX_SHORT_LEN) -> str:
    val = obj.get(key)
    if not isinstance(val, str) or not val.strip():
        raise ValidationError(f"Field '{key}' must be a non-empty string.")
    s = val.strip()
    if len(s) > max_len:
        raise ValidationError(f"Field '{key}' exceeds max length {max_len} (got {len(s)}).")
    return s


def _opt_str(obj: dict[str, Any], key: str, max_len: int = MAX_SHORT_LEN) -> str:
    val = obj.get(key)
    if val is None or val == "":
        return ""
    if not isinstance(val, str):
        raise ValidationError(f"Field '{key}' must be a string.")
    s = val.strip()
    if len(s) > max_len:
        raise ValidationError(f"Field '{key}' exceeds max length {max_len} (got {len(s)}).")
    return s


def _opt_int(obj: dict[str, Any], key: str) -> int | None:
    val = obj.get(key)
    if val is None or val == "":
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        try:
            return int(val)
        except (TypeError, ValueError) as exc:
            raise ValidationError(f"Field '{key}' must be an integer.") from exc
    return val


def _opt_float(obj: dict[str, Any], key: str) -> float | None:
    val = obj.get(key)
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        raise ValidationError(f"Field '{key}' must be a number.")
    try:
        return float(val)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Field '{key}' must be a number.") from exc


def _resolve_report_fk(conn: sqlite3.Connection, code: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT code, raid_date, zone, source_url FROM reports WHERE code = ?",
        (code,),
    ).fetchone()
    if not row:
        known = [r[0] for r in conn.execute("SELECT code FROM reports ORDER BY raid_date DESC LIMIT 10").fetchall()]
        raise ValidationError(
            f"Unknown report_code {code!r}. Archived reports: {', '.join(known) or '(none)'}."
        )
    return {"code": row[0], "raid_date": row[1], "zone": row[2], "source_url": row[3]}


def _resolve_encounter_fk(
    conn: sqlite3.Connection,
    report_code: str,
    encounter_id: int | None,
    boss_name: str,
) -> tuple[int | None, str]:
    if encounter_id is None and not boss_name:
        return None, ""
    if report_code:
        if encounter_id is not None:
            row = conn.execute(
                "SELECT encounter_id, encounter_name FROM encounters WHERE report_code = ? AND encounter_id = ?",
                (report_code, encounter_id),
            ).fetchone()
            if row:
                return int(row[0]), str(row[1])
        if boss_name:
            row = conn.execute(
                "SELECT encounter_id, encounter_name FROM encounters WHERE report_code = ? AND LOWER(encounter_name) = LOWER(?)",
                (report_code, boss_name),
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT encounter_id, encounter_name FROM encounters WHERE report_code = ? AND LOWER(encounter_name) LIKE LOWER(?) LIMIT 1",
                    (report_code, f"%{boss_name}%"),
                ).fetchone()
            if row:
                return int(row[0]), str(row[1])
            known = [
                f"{r[0]}:{r[1]}"
                for r in conn.execute(
                    "SELECT encounter_id, encounter_name FROM encounters WHERE report_code = ? ORDER BY encounter_id",
                    (report_code,),
                ).fetchall()
            ]
            raise ValidationError(
                f"Encounter {encounter_id or boss_name!r} not found in report {report_code}. "
                f"Available: {', '.join(known) or '(none)'}."
            )
    # Fallback to global encounters / encounter_rules when no report_code is set
    if encounter_id is not None:
        row = conn.execute(
            "SELECT encounter_id, encounter_name FROM encounters WHERE encounter_id = ? LIMIT 1",
            (encounter_id,),
        ).fetchone()
        if row:
            return int(row[0]), str(row[1])
    if boss_name:
        row = conn.execute(
            "SELECT encounter_id, encounter_name FROM encounters WHERE LOWER(encounter_name) LIKE LOWER(?) LIMIT 1",
            (f"%{boss_name}%",),
        ).fetchone()
        if row:
            return int(row[0]), str(row[1])
    return encounter_id, boss_name


def _resolve_player_fk(
    conn: sqlite3.Connection,
    report_code: str,
    player_name: str,
) -> tuple[str, str, str]:
    """Return (canonical_name, class, role) validated against report_players."""
    if not player_name:
        return "", "", ""
    has_rp = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='report_players'"
    ).fetchone()
    if has_rp and report_code:
        row = conn.execute(
            "SELECT player_name, class, role FROM report_players WHERE report_code = ? AND LOWER(player_name) = LOWER(?)",
            (report_code, player_name),
        ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT player_name, class, role FROM report_players WHERE report_code = ? AND LOWER(player_name) LIKE LOWER(?) LIMIT 1",
                (report_code, f"%{player_name}%"),
            ).fetchone()
        if row:
            return str(row[0]), str(row[1] or ""), str(row[2] or "")
        roster = [
            r[0]
            for r in conn.execute(
                "SELECT player_name FROM report_players WHERE report_code = ? ORDER BY player_name",
                (report_code,),
            ).fetchall()
        ]
        if roster:
            raise ValidationError(
                f"Unknown player {player_name!r} in report {report_code}. "
                f"Roster: {', '.join(roster)}."
            )
    if has_rp:
        row = conn.execute(
            "SELECT player_name, class, role FROM report_players WHERE LOWER(player_name) = LOWER(?) LIMIT 1",
            (player_name,),
        ).fetchone()
        if row:
            return str(row[0]), str(row[1] or ""), str(row[2] or "")
    return player_name, "", ""


def validate_audit(
    payload: dict[str, Any],
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Validate and normalize a structured audit dict against schema + optional DB FKs."""
    if not isinstance(payload, dict):
        raise ValidationError("Audit payload must be a JSON object.")

    slug = _req_str(payload, "slug", max_len=96)
    if not SLUG_RE.match(slug) or ".." in slug or "/" in slug or "\\" in slug:
        raise ValidationError(
            f"Invalid slug {slug!r}: must match {SLUG_RE.pattern} (alphanumeric + hyphens only)."
        )

    kind = _req_str(payload, "kind", max_len=32).lower()
    if kind not in AUDIT_KINDS:
        raise ValidationError(f"Invalid kind {kind!r}. Allowed: {', '.join(AUDIT_KINDS)}.")

    title = _req_str(payload, "title", max_len=160)
    audit_date = _opt_str(payload, "audit_date", max_len=16)
    report_code = _opt_str(payload, "report_code", max_len=32)
    encounter_id = _opt_int(payload, "encounter_id")
    boss_name = _opt_str(payload, "boss_name", max_len=120)
    player_name = _opt_str(payload, "player_name", max_len=80)
    author = _opt_str(payload, "author", max_len=64) or "barf-bot"
    source_url = _opt_str(payload, "source_url", max_len=300)
    scope_summary = _opt_str(payload, "scope_summary", max_len=400)
    summary = _req_str(payload, "summary", max_len=MAX_TEXT_LEN)

    if source_url and not SAFE_URL_RE.match(source_url):
        raise ValidationError(f"Invalid source_url {source_url!r}: must start with http:// or https://.")

    player_class = _opt_str(payload, "player_class", max_len=32)
    player_role = _opt_str(payload, "player_role", max_len=16)

    if conn is not None:
        if report_code:
            rep = _resolve_report_fk(conn, report_code)
            if not audit_date and rep["raid_date"]:
                audit_date = rep["raid_date"]
            if not source_url and rep["source_url"]:
                source_url = rep["source_url"]
        encounter_id, boss_name = _resolve_encounter_fk(conn, report_code, encounter_id, boss_name)
        if player_name:
            player_name, db_cls, db_role = _resolve_player_fk(conn, report_code, player_name)
            if db_cls:
                player_class = db_cls
            if db_role:
                player_role = db_role

    if not audit_date:
        audit_date = dt.date.today().isoformat()
    if not DATE_RE.match(audit_date):
        raise ValidationError(f"Invalid audit_date {audit_date!r}: expected YYYY-MM-DD.")

    # Metrics
    raw_metrics = payload.get("metrics") or []
    if not isinstance(raw_metrics, list):
        raise ValidationError("Field 'metrics' must be a list.")
    if len(raw_metrics) > MAX_METRICS:
        raise ValidationError(f"Too many metrics ({len(raw_metrics)} > {MAX_METRICS}).")
    metrics: list[dict[str, Any]] = []
    for idx, m in enumerate(raw_metrics):
        if not isinstance(m, dict):
            raise ValidationError(f"metrics[{idx}] must be an object.")
        tone = (_opt_str(m, "tone", max_len=16) or "neutral").lower()
        if tone not in METRIC_TONES:
            raise ValidationError(f"metrics[{idx}].tone {tone!r} invalid. Allowed: {', '.join(METRIC_TONES)}.")
        metrics.append({
            "group": _opt_str(m, "group", max_len=64) or "Overview",
            "label": _req_str(m, "label", max_len=96),
            "value": _req_str(m, "value", max_len=96),
            "detail": _opt_str(m, "detail", max_len=240),
            "benchmark": _opt_str(m, "benchmark", max_len=160),
            "tone": tone,
        })

    # Findings
    raw_findings = payload.get("findings") or []
    if not isinstance(raw_findings, list) or not raw_findings:
        raise ValidationError("Field 'findings' must be a non-empty list.")
    if len(raw_findings) > MAX_FINDINGS:
        raise ValidationError(f"Too many findings ({len(raw_findings)} > {MAX_FINDINGS}).")
    findings: list[dict[str, Any]] = []
    for idx, f in enumerate(raw_findings):
        if not isinstance(f, dict):
            raise ValidationError(f"findings[{idx}] must be an object.")
        impact = _req_str(f, "impact", max_len=16).upper()
        if impact not in FINDING_IMPACTS:
            raise ValidationError(
                f"findings[{idx}].impact {impact!r} invalid. Allowed: {', '.join(FINDING_IMPACTS)}."
            )
        cat = (_opt_str(f, "category", max_len=32) or "other").lower()
        if cat not in FINDING_CATEGORIES:
            raise ValidationError(
                f"findings[{idx}].category {cat!r} invalid. Allowed: {', '.join(FINDING_CATEGORIES)}."
            )
        ev_raw = f.get("evidence") or []
        if isinstance(ev_raw, str):
            ev_raw = [ev_raw]
        if not isinstance(ev_raw, list):
            raise ValidationError(f"findings[{idx}].evidence must be a list of strings.")
        if len(ev_raw) > MAX_EVIDENCE_ITEMS:
            raise ValidationError(f"findings[{idx}].evidence has too many items (>{MAX_EVIDENCE_ITEMS}).")
        evidence: list[str] = []
        for e_i, e_val in enumerate(ev_raw):
            if not isinstance(e_val, str) or not e_val.strip():
                raise ValidationError(f"findings[{idx}].evidence[{e_i}] must be a non-empty string.")
            es = e_val.strip()
            if len(es) > 500:
                raise ValidationError(f"findings[{idx}].evidence[{e_i}] exceeds 500 chars.")
            evidence.append(es)
        findings.append({
            "impact": impact,
            "category": cat,
            "title": _req_str(f, "title", max_len=160),
            "boss_name": _opt_str(f, "boss_name", max_len=120) or boss_name,
            "ability_name": _opt_str(f, "ability_name", max_len=120),
            "fight_id": _opt_int(f, "fight_id"),
            "timestamp_s": _opt_float(f, "timestamp_s"),
            "evidence": evidence,
            "recommendation": _opt_str(f, "recommendation", max_len=600),
        })

    # Priorities
    raw_prios = payload.get("priorities") or []
    if not isinstance(raw_prios, list):
        raise ValidationError("Field 'priorities' must be a list.")
    if len(raw_prios) > MAX_PRIORITIES:
        raise ValidationError(f"Too many priorities ({len(raw_prios)} > {MAX_PRIORITIES}).")
    priorities: list[dict[str, Any]] = []
    for idx, pr in enumerate(raw_prios):
        if not isinstance(pr, dict):
            raise ValidationError(f"priorities[{idx}] must be an object.")
        priorities.append({
            "title": _req_str(pr, "title", max_len=160),
            "detail": _opt_str(pr, "detail", max_len=600),
        })

    now = _now_iso()
    created_at = _opt_str(payload, "created_at", max_len=40) or now
    updated_at = _opt_str(payload, "updated_at", max_len=40) or now

    return {
        "schema_version": SCHEMA_VERSION,
        "slug": slug,
        "kind": kind,
        "title": title,
        "audit_date": audit_date,
        "report_code": report_code,
        "encounter_id": encounter_id,
        "boss_name": boss_name,
        "player_name": player_name,
        "player_class": player_class,
        "player_role": player_role,
        "author": author,
        "source_url": source_url,
        "scope_summary": scope_summary,
        "summary": summary,
        "metrics": metrics,
        "findings": findings,
        "priorities": priorities,
        "created_at": created_at,
        "updated_at": updated_at,
    }


def validate_annotation(
    payload: dict[str, Any],
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Validate and normalize one raid/boss/player annotation."""
    if not isinstance(payload, dict):
        raise ValidationError("Annotation payload must be a JSON object.")

    report_code = _req_str(payload, "report_code", max_len=32)
    tag = (_opt_str(payload, "tag", max_len=24) or "note").lower()
    if tag not in ANNOTATION_TAGS:
        raise ValidationError(f"Invalid annotation tag {tag!r}. Allowed: {', '.join(ANNOTATION_TAGS)}.")

    title = _req_str(payload, "title", max_len=160)
    body = _req_str(payload, "body", max_len=MAX_TEXT_LEN)
    author = _opt_str(payload, "author", max_len=64) or "barf-bot"
    encounter_id = _opt_int(payload, "encounter_id")
    boss_name = _opt_str(payload, "boss_name", max_len=120)
    player_name = _opt_str(payload, "player_name", max_len=80)

    ann_id = _opt_str(payload, "id", max_len=64)
    if not ann_id:
        ann_id = _slugify(f"{tag}-{title}", max_len=56)
    if not ANN_ID_RE.match(ann_id):
        raise ValidationError(f"Invalid annotation id {ann_id!r}: must match {ANN_ID_RE.pattern}.")

    if conn is not None:
        _resolve_report_fk(conn, report_code)
        encounter_id, boss_name = _resolve_encounter_fk(conn, report_code, encounter_id, boss_name)
        if player_name:
            player_name, _cls, _role = _resolve_player_fk(conn, report_code, player_name)

    created_at = _opt_str(payload, "created_at", max_len=40) or _now_iso()
    return {
        "id": ann_id,
        "report_code": report_code,
        "encounter_id": encounter_id,
        "boss_name": boss_name,
        "player_name": player_name or None,
        "author": author,
        "tag": tag,
        "title": title,
        "body": body,
        "created_at": created_at,
    }


# --- File persistence ------------------------------------------------------------------------

def _atomic_write_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def audits_dir(editorial_dir: str = DEFAULT_EDITORIAL_DIR) -> str:
    return os.path.join(editorial_dir, "audits")


def annotations_dir(editorial_dir: str = DEFAULT_EDITORIAL_DIR) -> str:
    return os.path.join(editorial_dir, "annotations")


def save_audit(
    payload: dict[str, Any],
    editorial_dir: str = DEFAULT_EDITORIAL_DIR,
    conn: sqlite3.Connection | None = None,
) -> tuple[dict[str, Any], str]:
    clean = validate_audit(payload, conn=conn)
    clean["updated_at"] = _now_iso()
    path = os.path.join(audits_dir(editorial_dir), f"{clean['slug']}.json")
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8") as fh:
                prev = json.load(fh)
            if isinstance(prev, dict) and prev.get("created_at"):
                clean["created_at"] = prev["created_at"]
        except (OSError, json.JSONDecodeError):
            pass
    _atomic_write_json(path, clean)
    return clean, path


def delete_audit_file(slug: str, editorial_dir: str = DEFAULT_EDITORIAL_DIR) -> bool:
    if not SLUG_RE.match(slug or "") or ".." in slug or "/" in slug:
        raise ValidationError(f"Invalid audit slug {slug!r}.")
    path = os.path.join(audits_dir(editorial_dir), f"{slug}.json")
    if os.path.isfile(path):
        os.unlink(path)
        return True
    return False


def _load_annotation_file(path: str, report_code: str) -> list[dict[str, Any]]:
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    if isinstance(raw, dict):
        anns = raw.get("annotations") or []
    elif isinstance(raw, list):
        anns = raw
    else:
        return []
    out = []
    for a in anns:
        if isinstance(a, dict):
            item = dict(a)
            item.setdefault("report_code", report_code)
            out.append(item)
    return out


def save_annotation(
    payload: dict[str, Any],
    editorial_dir: str = DEFAULT_EDITORIAL_DIR,
    conn: sqlite3.Connection | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    clean = validate_annotation(payload, conn=conn)
    rc = clean["report_code"]
    path = os.path.join(annotations_dir(editorial_dir), f"{rc}.json")
    existing = _load_annotation_file(path, rc)
    updated: list[dict[str, Any]] = []
    replaced = False
    for item in existing:
        if item.get("id") == clean["id"]:
            updated.append(clean)
            replaced = True
        else:
            updated.append(item)
    if not replaced:
        updated.append(clean)
    doc = {
        "schema_version": SCHEMA_VERSION,
        "report_code": rc,
        "annotations": [
            {k: v for k, v in a.items() if k != "report_code"}
            for a in updated
        ],
    }
    _atomic_write_json(path, doc)
    return clean, updated, path


def delete_annotation_entry(
    report_code: str,
    ann_id: str,
    editorial_dir: str = DEFAULT_EDITORIAL_DIR,
) -> tuple[bool, list[dict[str, Any]], str]:
    rc = (report_code or "").strip()
    if not rc or "/" in rc or ".." in rc:
        raise ValidationError(f"Invalid report_code {report_code!r}.")
    path = os.path.join(annotations_dir(editorial_dir), f"{rc}.json")
    existing = _load_annotation_file(path, rc)
    kept = [a for a in existing if a.get("id") != ann_id]
    if len(kept) == len(existing):
        return False, existing, path
    if kept:
        doc = {
            "schema_version": SCHEMA_VERSION,
            "report_code": rc,
            "annotations": [{k: v for k, v in a.items() if k != "report_code"} for a in kept],
        }
        _atomic_write_json(path, doc)
    elif os.path.isfile(path):
        os.unlink(path)
    return True, kept, path


def load_all_audits(editorial_dir: str = DEFAULT_EDITORIAL_DIR) -> list[tuple[str, dict[str, Any]]]:
    adir = audits_dir(editorial_dir)
    if not os.path.isdir(adir):
        return []
    out: list[tuple[str, dict[str, Any]]] = []
    for fname in sorted(os.listdir(adir)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(adir, fname)
        with open(fpath, encoding="utf-8") as fh:
            out.append((fpath, json.load(fh)))
    return out


def load_all_annotations(editorial_dir: str = DEFAULT_EDITORIAL_DIR) -> list[tuple[str, str, list[dict[str, Any]]]]:
    ndir = annotations_dir(editorial_dir)
    if not os.path.isdir(ndir):
        return []
    out: list[tuple[str, str, list[dict[str, Any]]]] = []
    for fname in sorted(os.listdir(ndir)):
        if not fname.endswith(".json"):
            continue
        fpath = os.path.join(ndir, fname)
        rc = os.path.splitext(fname)[0]
        with open(fpath, encoding="utf-8") as fh:
            raw = json.load(fh)
        if isinstance(raw, dict):
            rc = str(raw.get("report_code") or rc)
            anns = raw.get("annotations") or []
        elif isinstance(raw, list):
            anns = raw
        else:
            anns = []
        items = []
        for a in anns:
            if isinstance(a, dict):
                item = dict(a)
                item.setdefault("report_code", rc)
                items.append(item)
        out.append((fpath, rc, items))
    return out


# --- SQLite ingestion helpers ----------------------------------------------------------------

def upsert_audit_conn(conn: sqlite3.Connection, audit: dict[str, Any]) -> None:
    slug = audit["slug"]
    cur = conn.cursor()
    cur.execute("DELETE FROM audit_metrics WHERE audit_slug = ?", (slug,))
    cur.execute("DELETE FROM audit_findings WHERE audit_slug = ?", (slug,))
    cur.execute("DELETE FROM audit_priorities WHERE audit_slug = ?", (slug,))
    cur.execute("DELETE FROM audits WHERE slug = ?", (slug,))

    cur.execute(
        """INSERT INTO audits (
            slug, title, kind, audit_date, report_code, encounter_id, boss_name,
            player_name, player_class, player_role, author, source_url,
            scope_summary, summary, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            slug,
            audit["title"],
            audit["kind"],
            audit["audit_date"],
            audit.get("report_code") or "",
            audit.get("encounter_id"),
            audit.get("boss_name") or "",
            audit.get("player_name") or "",
            audit.get("player_class") or "",
            audit.get("player_role") or "",
            audit.get("author") or "barf-bot",
            audit.get("source_url") or "",
            audit.get("scope_summary") or "",
            audit["summary"],
            audit.get("created_at") or "",
            audit.get("updated_at") or "",
        ),
    )

    cur.executemany(
        """INSERT INTO audit_metrics (
            audit_slug, sort_order, group_name, label, value, detail, benchmark, tone
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                slug,
                idx,
                m.get("group") or "Overview",
                m["label"],
                m["value"],
                m.get("detail") or "",
                m.get("benchmark") or "",
                m.get("tone") or "neutral",
            )
            for idx, m in enumerate(audit.get("metrics") or [], start=1)
        ],
    )

    cur.executemany(
        """INSERT INTO audit_findings (
            audit_slug, sort_order, impact, category, title, boss_name, ability_name,
            fight_id, timestamp_s, evidence_json, recommendation
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                slug,
                idx,
                f["impact"],
                f.get("category") or "other",
                f["title"],
                f.get("boss_name") or "",
                f.get("ability_name") or "",
                f.get("fight_id"),
                f.get("timestamp_s"),
                json.dumps(f.get("evidence") or [], ensure_ascii=False),
                f.get("recommendation") or "",
            )
            for idx, f in enumerate(audit.get("findings") or [], start=1)
        ],
    )

    cur.executemany(
        """INSERT INTO audit_priorities (
            audit_slug, sort_order, title, detail
        ) VALUES (?, ?, ?, ?)""",
        [
            (slug, idx, pr["title"], pr.get("detail") or "")
            for idx, pr in enumerate(audit.get("priorities") or [], start=1)
        ],
    )


def delete_audit_conn(conn: sqlite3.Connection, slug: str) -> None:
    cur = conn.cursor()
    cur.execute("DELETE FROM audit_metrics WHERE audit_slug = ?", (slug,))
    cur.execute("DELETE FROM audit_findings WHERE audit_slug = ?", (slug,))
    cur.execute("DELETE FROM audit_priorities WHERE audit_slug = ?", (slug,))
    cur.execute("DELETE FROM audits WHERE slug = ?", (slug,))


def sync_report_annotations_conn(
    conn: sqlite3.Connection,
    report_code: str,
    annotations: list[dict[str, Any]],
) -> None:
    cur = conn.cursor()
    cur.execute("DELETE FROM report_annotations WHERE report_code = ?", (report_code,))
    cur.executemany(
        """INSERT INTO report_annotations (
            id, report_code, encounter_id, boss_name, player_name, author, tag, title, body, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        [
            (
                a["id"],
                report_code,
                a.get("encounter_id"),
                a.get("boss_name") or "",
                a.get("player_name") or "",
                a.get("author") or "barf-bot",
                a.get("tag") or "note",
                a["title"],
                a["body"],
                a.get("created_at") or "",
            )
            for a in annotations
        ],
    )


def ingest_all_editorial_conn(
    conn: sqlite3.Connection,
    editorial_dir: str = DEFAULT_EDITORIAL_DIR,
) -> tuple[int, int]:
    """Validate and ingest all editorial audits and annotations into SQLite."""
    cur = conn.cursor()
    cur.execute("DELETE FROM audit_metrics")
    cur.execute("DELETE FROM audit_findings")
    cur.execute("DELETE FROM audit_priorities")
    cur.execute("DELETE FROM audits")
    cur.execute("DELETE FROM report_annotations")

    audit_count = 0
    for fpath, raw in load_all_audits(editorial_dir):
        try:
            clean = validate_audit(raw, conn=conn)
        except ValidationError as exc:
            raise ValidationError(f"{fpath}: {exc}") from exc
        upsert_audit_conn(conn, clean)
        audit_count += 1

    ann_count = 0
    for fpath, rc, raw_list in load_all_annotations(editorial_dir):
        cleaned = []
        for idx, raw in enumerate(raw_list):
            try:
                cleaned.append(validate_annotation(raw, conn=conn))
            except ValidationError as exc:
                raise ValidationError(f"{fpath} annotations[{idx}]: {exc}") from exc
        sync_report_annotations_conn(conn, rc, cleaned)
        ann_count += len(cleaned)

    return audit_count, ann_count


def validate_all_editorial(
    editorial_dir: str = DEFAULT_EDITORIAL_DIR,
    conn: sqlite3.Connection | None = None,
) -> list[str]:
    """Return a list of validation error strings across all editorial JSON files."""
    errors: list[str] = []
    for fpath, raw in load_all_audits(editorial_dir):
        try:
            clean = validate_audit(raw, conn=conn)
            expected_name = f"{clean['slug']}.json"
            if os.path.basename(fpath) != expected_name:
                errors.append(f"{fpath}: filename does not match slug ({expected_name}).")
        except (ValidationError, json.JSONDecodeError, OSError) as exc:
            errors.append(f"{fpath}: {exc}")
    for fpath, rc, raw_list in load_all_annotations(editorial_dir):
        seen_ids: set[str] = set()
        for idx, raw in enumerate(raw_list):
            try:
                clean = validate_annotation(raw, conn=conn)
                if clean["id"] in seen_ids:
                    errors.append(f"{fpath}: duplicate annotation id {clean['id']!r}.")
                seen_ids.add(clean["id"])
            except (ValidationError, json.JSONDecodeError, OSError) as exc:
                errors.append(f"{fpath} annotations[{idx}]: {exc}")
    return errors
