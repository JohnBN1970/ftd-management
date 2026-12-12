"""Read-only, explicitly scoped written-hours feed for CompanyControl.

This is not clock evidence, approval, invoicing, or a new time-entry system.
A scope is provisioned out of band by an authorized operator, never by a client.
"""
import hashlib
import hmac
import json
import math
import os
import re
import sqlite3
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from flask import abort, jsonify, request
from planning_year import valid_week
from companycontrol_hour_identity import verify_schema

SCHEMA = "ftd-written-hours/v1"
MAX_IDENTITIES = 400
MAX_ROWS = 100000


def _digest(value):
    return hashlib.sha256(json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()


def _positive(value):
    return type(value) is int and 0 < value <= 9223372036854775807


def _week(value):
    if (not isinstance(value, list) or len(value) != 2 or
            not valid_week(value[0], value[1])):
        raise ValueError("Invalid ISO week")
    return value


def _identities(value):
    if not isinstance(value, list) or not 1 <= len(value) <= MAX_IDENTITIES:
        raise ValueError("Explicit nonempty identity scope required")
    result = {}
    seen_generations = set()
    for item in value:
        if (not isinstance(item, list) or len(item) != 2 or
                not all(_positive(v) for v in item) or item[0] in result or
                item[1] in seen_generations):
            raise ValueError("Ambiguous identity scope")
        result[item[0]] = item[1]
        seen_generations.add(item[1])
    return [[ident, result[ident]] for ident in sorted(result)]


def validate_scope(raw):
    if not isinstance(raw, dict) or set(raw) != {
        "source_instance", "works", "people", "first_week", "last_week"
    }:
        raise ValueError("Explicit configured feed scope required")
    source = raw["source_instance"]
    if not isinstance(source, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", source):
        raise ValueError("Invalid source instance")
    first, last = _week(raw["first_week"]), _week(raw["last_week"])
    if first > last:
        raise ValueError("Invalid week range")
    works, people = _identities(raw["works"]), _identities(raw["people"])
    if {r[1] for r in works} & {r[1] for r in people}:
        raise ValueError("Identity generations must be distinct")
    return {"source_instance": source, "works": works, "people": people,
            "first_week": first, "last_week": last}


def _verify_identities(c, table, pairs):
    # Table names come only from the fixed caller, never the request.
    ids = ",".join("?" for _ in pairs)
    rows = c.execute(
        f"SELECT p.id,s.generation,s.archived FROM {table} p "
        "LEFT JOIN record_state s ON s.module=? AND s.record_id=p.id AND s.deleted=0 "
        f"WHERE p.id IN ({ids})", (table, *(r[0] for r in pairs))
    ).fetchall()
    expected = dict(pairs)
    if len(rows) != len(expected):
        raise ValueError("Configured identity no longer exists")
    found = {}
    for row in rows:
        ident = row["id"]
        if (ident in found or row["generation"] != expected.get(ident) or
                row["archived"] not in (0, 1)):
            raise ValueError("Configured identity generation changed")
        found[ident] = bool(row["archived"])
    return found


def export_week(database, raw_scope, year, week):
    scope = validate_scope(raw_scope)
    selected = _week([year, week])
    if not scope["first_week"] <= selected <= scope["last_week"]:
        raise PermissionError("Week outside configured scope")
    start = date.fromisocalendar(year, week, 1).isoformat()
    end = date.fromisocalendar(year, week, 7).isoformat()
    path = Path(database).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Invalid source file")
    c = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        started = datetime.now(timezone.utc).isoformat()
        required = {"works", "people", "record_state", "hours", "invoice_hours", "week_locks"}
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not required.issubset(tables):
            raise ValueError("Incomplete source schema")
        verify_schema(c)
        works, people = dict(scope["works"]), dict(scope["people"])
        work_archive = _verify_identities(c, "works", scope["works"])
        person_archive = _verify_identities(c, "people", scope["people"])
        locks = c.execute("SELECT status FROM week_locks WHERE year=? AND week=?", selected).fetchall()
        if len(locks) > 1 or (locks and locks[0]["status"] not in ("open", "closed")):
            raise ValueError("Ambiguous week state")
        lock_state = locks[0]["status"] if locks else "open"
        wi, pi = ",".join("?" for _ in works), ",".join("?" for _ in people)
        # Validate all dates in the configured identity scope *before* a lexical
        # ISO-week range filter. Noncanonical dates must never look like withdrawals.
        scoped = f" WHERE h.work IN ({wi}) AND h.person IN ({pi})"
        scoped_args = (*works, *people)
        for (day,) in c.execute("SELECT DISTINCT h.day FROM hours h" + scoped, scoped_args):
            if (not isinstance(day, str) or date.fromisoformat(day).isoformat() != day
                    or not 2020 <= date.fromisoformat(day).isocalendar().year <= 2100):
                raise ValueError("Noncanonical scoped hour date")
        where = scoped + " AND h.day BETWEEN ? AND ?"
        args = (*scoped_args, start, end)
        count = c.execute("SELECT COUNT(*) FROM hours h" + where, args).fetchone()[0]
        if count > MAX_ROWS:
            raise ValueError("Scope too large for complete snapshot")
        rows = c.execute(
            "SELECT h.id,h.person,h.work,h.day,h.hours,h.status,g.generation,"
            "EXISTS(SELECT 1 FROM invoice_hours i WHERE i.hour_id=h.id) AS invoiced "
            "FROM hours h LEFT JOIN companycontrol_hour_identity g ON g.hour_id=h.id "
            "AND g.person IS h.person AND g.work IS h.work AND g.day IS h.day"
            + where + " ORDER BY h.day,h.work,h.person,h.id", args
        )
        records, ids, natural, generations = [], set(), set(), set()
        totals = {}
        for row in rows:
            ident, person, work, day = row["id"], row["person"], row["work"], row["day"]
            value, status, generation = row["hours"], row["status"], row["generation"]
            key = (person, work, day)
            if (not _positive(ident) or ident in ids or key in natural or
                    not _positive(generation) or generation in generations or
                    person not in people or work not in works or
                    not isinstance(day, str) or date.fromisoformat(day).isoformat() != day or
                    not start <= day <= end or type(value) not in (int, float) or
                    not math.isfinite(value) or not 0 <= value <= 24 or
                    status not in ("open", "submitted", "approved") or
                    row["invoiced"] not in (0, 1)):
                raise ValueError("Invalid written-hour source row")
            quantity = Decimal(str(value))
            totals[person, day] = totals.get((person, day), Decimal(0)) + quantity
            if totals[person, day] > 24:
                raise ValueError("Invalid daily written-hour total")
            if lock_state == "closed" and status != "approved":
                raise ValueError("Closed week contains unapproved hours")
            if row["invoiced"] and status != "approved":
                raise ValueError("Invoiced hour not approved")
            ids.add(ident)
            natural.add(key)
            generations.add(generation)
            record = {
                "source_id": ident, "source_generation": generation,
                "person_id": person, "person_generation": people[person],
                "project_id": work, "project_generation": works[work],
                "person_archived": person_archive[person], "project_archived": work_archive[work],
                "work_date": day, "written_hours_decimal": format(quantity, "f"),
                "ftd_status": status, "ftd_invoiced": bool(row["invoiced"]),
            }
            record["content_sha256"] = _digest(record)
            records.append(record)
        if len(records) != count:
            raise ValueError("Incomplete written-hour snapshot")
        # A digest is content evidence, not a monotonic revision number.
        # Missing rows in a later complete *same-scope, same-week* snapshot
        # are withdrawal candidates; never delete already booked records.
        body = {"schema": SCHEMA, "source_instance": scope["source_instance"],
                "scope_sha256": _digest(scope), "scope": scope, "year": year, "week": week,
                "start_date": start, "end_date": end, "ftd_week_status": lock_state,
                "complete": True, "row_count": len(records), "records": records}
        return {**body, "snapshot_sha256": _digest(body), "snapshot_started_at": started}
    finally:
        c.close()


def install_hours_export(app, database_path):
    """Separate, disabled-by-default machine principal. No user-session fallback."""
    @app.get("/integrations/companycontrol/v1/hours/<int:year>/<int:week>")
    def companycontrol_written_hours(year, week):
        if os.environ.get("FTD_COMPANYCONTROL_EXPORT_ENABLED") != "enabled":
            abort(404)
        # TLS is established by the trusted reverse proxy, not by accepting
        # arbitrary client-supplied forwarding headers in this handler.
        if not request.is_secure:
            abort(403)
        token = os.environ.get("FTD_COMPANYCONTROL_EXPORT_TOKEN", "")
        if not re.fullmatch(r"[a-f0-9]{64}", token):
            abort(503)
        expected = "Bearer " + token
        supplied = request.headers.get("Authorization", "")
        if (not re.fullmatch(r"Bearer [a-f0-9]{64}", supplied) or
                not hmac.compare_digest(supplied, expected)):
            abort(401)
        if request.args or not valid_week(year, week):
            abort(400)
        try:
            raw = os.environ.get("FTD_COMPANYCONTROL_EXPORT_SCOPE", "")
            if len(raw) > 65536:
                raise ValueError("Invalid configured scope")
            scope = json.loads(raw)
            result = export_week(database_path(), scope, year, week)
        except PermissionError:
            abort(403)
        except (OSError, sqlite3.Error, ValueError, TypeError):
            # Do not echo data, internal paths, configuration or credentials.
            abort(503)
        response = jsonify(result)
        response.headers["Cache-Control"] = "no-store, private"
        response.headers["Vary"] = "Authorization"
        return response
