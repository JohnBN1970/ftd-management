"""Read-only, operator-run project inventory for CompanyControl migration.

No database initialisation, writes, contact details, rates or hour records.
The source instance is an explicitly provisioned stable identifier.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

SCHEMA = "ftd-project-export/v1"


def export_projects(database, source_instance):
    if not isinstance(source_instance, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", source_instance
    ):
        raise ValueError("Ongeldige FTD-bronidentiteit")
    path = Path(database).resolve(strict=True)
    if not path.is_file():
        raise ValueError("FTD-database is geen bestand")
    # Read a consistent SQLite snapshot, including WAL; do not open as immutable.
    c = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        tables = {r[0] for r in c.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        if not {"works", "record_state"}.issubset(tables):
            raise ValueError("FTD-projectschema niet beschikbaar")
        customer_tables = {"customers", "customer_works"}
        if tables & customer_tables and not customer_tables.issubset(tables):
            raise ValueError("FTD-klantschema onvolledig")
        has_customers = customer_tables.issubset(tables)
        customer_fields = (
            ", cw.customer AS linked_customer_id, cu.id AS customer_id,"
            " cu.name AS customer_name, cu.archived AS customer_archived"
            if has_customers else ""
        )
        customer_joins = (
            " LEFT JOIN customer_works cw ON cw.work=w.id"
            " LEFT JOIN customers cu ON cu.id=cw.customer"
            if has_customers else ""
        )
        rows = c.execute(
            "SELECT w.id, w.name, s.generation, s.archived" + customer_fields +
            " FROM works w LEFT JOIN record_state s ON s.module='works'"
            " AND s.record_id=w.id AND s.deleted=0" + customer_joins +
            " ORDER BY w.id"
        )
        projects, seen_ids, seen_generations = [], set(), set()
        for row in rows:
            ident, generation, archived = row["id"], row["generation"], row["archived"]
            if (type(ident) is not int or ident < 1 or
                type(generation) is not int or generation < 1 or
                archived not in (0, 1) or ident in seen_ids or
                generation in seen_generations or
                not isinstance(row["name"], str) or not row["name"].strip()):
                raise ValueError("Ongeldige of dubbelzinnige FTD-projectidentiteit")
            seen_ids.add(ident)
            seen_generations.add(generation)
            customer = None
            if has_customers and row["linked_customer_id"] is not None:
                if (type(row["customer_id"]) is not int or row["customer_id"] < 1 or
                    row["customer_archived"] not in (0, 1) or
                    not isinstance(row["customer_name"], str) or
                    not row["customer_name"].strip()):
                    raise ValueError("Ongeldige FTD-klantkoppeling")
                customer = {"id": row["customer_id"], "name": row["customer_name"],
                            "archived": bool(row["customer_archived"])}
            projects.append({"id": ident, "generation": generation, "name": row["name"],
                             "archived": bool(archived), "customer": customer})
        if len(projects) != c.execute("SELECT COUNT(*) FROM works").fetchone()[0]:
            raise ValueError("Onvolledige FTD-projectexport")
        if c.execute(
            "SELECT 1 FROM record_state s LEFT JOIN works w ON w.id=s.record_id"
            " WHERE s.module='works' AND s.deleted=0 AND w.id IS NULL LIMIT 1"
        ).fetchone():
            raise ValueError("FTD-projectstatus zonder project")
        return {
            "schema": SCHEMA, "source_instance": source_instance,
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "customer_source_available": has_customers,
            "project_count": len(projects), "projects": projects,
        }
    finally:
        c.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="FTD-projectinventaris (alleen lezen)")
    parser.add_argument("--database", required=True, help="Bestaande lokale FTD SQLite-database")
    parser.add_argument("--source-instance", required=True, help="Vaste unieke FTD-bronidentiteit")
    args = parser.parse_args(argv)
    try:
        result = export_projects(args.database, args.source_instance)
    except (OSError, sqlite3.Error, ValueError):
        parser.exit(1, "FTD-projectexport mislukt; geen volledige export beschikbaar.\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
