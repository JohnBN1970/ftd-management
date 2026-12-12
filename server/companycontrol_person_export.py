"""Read-only, operator-run minimal FTD personnel identity inventory."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3

SCHEMA = "ftd-person-export/v1"


def export_people(database, source_instance):
    if not isinstance(source_instance, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", source_instance
    ):
        raise ValueError("Invalid source instance")
    path = Path(database).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Invalid source file")
    c = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=15)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA query_only=ON")
        c.execute("BEGIN")
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"people", "record_state"}.issubset(tables):
            raise ValueError("Incomplete personnel source")
        if c.execute("SELECT COUNT(*) FROM people").fetchone()[0] > 10000:
            raise ValueError("Personnel inventory exceeds bound")
        rows = c.execute(
            "SELECT p.id,p.name,s.generation,s.archived FROM people p "
            "LEFT JOIN record_state s ON s.module='people' AND s.record_id=p.id AND s.deleted=0 "
            "ORDER BY p.id"
        )
        people, ids, generations = [], set(), set()
        for row in rows:
            ident, name, generation, archived = row["id"], row["name"], row["generation"], row["archived"]
            if (type(ident) is not int or ident < 1 or type(generation) is not int or generation < 1
                    or ident in ids or generation in generations or type(archived) is not int
                    or archived not in (0, 1) or not isinstance(name, str) or not name.strip()
                    or "\x00" in name or len(name.encode("utf-8")) > 500):
                raise ValueError("Invalid or ambiguous FTD person identity")
            ids.add(ident)
            generations.add(generation)
            people.append({"id": ident, "generation": generation, "name": name, "archived": bool(archived)})
        if len(people) != c.execute("SELECT COUNT(*) FROM people").fetchone()[0]:
            raise ValueError("Incomplete personnel export")
        if c.execute("SELECT 1 FROM record_state s LEFT JOIN people p ON p.id=s.record_id "
                     "WHERE s.module='people' AND s.deleted=0 AND p.id IS NULL LIMIT 1").fetchone():
            raise ValueError("Orphan personnel identity")
        return {"schema": SCHEMA, "source_instance": source_instance,
                "exported_at": datetime.now(timezone.utc).isoformat(),
                "person_count": len(people), "people": people}
    finally:
        c.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description="FTD-medewerkersinventaris (alleen lezen)")
    parser.add_argument("--database", required=True, help="Bestaande lokale FTD SQLite-database")
    parser.add_argument("--source-instance", required=True, help="Vaste FTD-bronidentiteit")
    args = parser.parse_args(argv)
    try:
        result = export_people(args.database, args.source_instance)
    except (OSError, sqlite3.Error, ValueError):
        parser.exit(1, "FTD-medewerkersexport mislukt; geen volledige export beschikbaar.\n")
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
