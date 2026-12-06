from datetime import date
import json

LEGACY_YEAR = 2027

def valid_week(year, week):
    if type(year) is not int or not 2020 <= year <= 2100:
        return False
    if type(week) is not int:
        return False
    try:
        date.fromisocalendar(year, week, 1)
        return True
    except ValueError:
        return False

def migrate(c):
    columns = {
        row[1] for row in
        c.execute("PRAGMA table_info(planning)")
    }

    if "year" not in columns:
        if not c.in_transaction:
            c.execute("BEGIN IMMEDIATE")

        before = c.execute(
            "SELECT COUNT(*) FROM planning"
        ).fetchone()[0]

        c.execute("""
            CREATE TABLE planning_multiyear (
                work INTEGER NOT NULL REFERENCES works(id),
                year INTEGER NOT NULL DEFAULT 2027
                    CHECK(year BETWEEN 2020 AND 2100),
                week INTEGER NOT NULL
                    CHECK(week BETWEEN 1 AND 53),
                count REAL CHECK(count>=0),
                PRIMARY KEY(work,year,week)
            )
        """)

        c.execute("""
            INSERT INTO planning_multiyear
                (work,year,week,count)
            SELECT work,2027,week,count FROM planning
        """)

        after = c.execute(
            "SELECT COUNT(*) FROM planning_multiyear"
        ).fetchone()[0]

        if before != after:
            raise RuntimeError("Planning migration mismatch")

        c.execute("DROP TABLE planning")
        c.execute(
            "ALTER TABLE planning_multiyear RENAME TO planning"
        )

    if c.execute("""
        SELECT 1 FROM sqlite_master
        WHERE type='table' AND name='lifecycle_archive'
    """).fetchone():

        for ident, raw in c.execute("""
            SELECT id,snapshot FROM lifecycle_archive
            WHERE module='planning'
        """).fetchall():

            row = json.loads(raw)

            if 'year' not in row:
                row['year'] = LEGACY_YEAR

                key = json.dumps(
                    [row['work'],row['year'],row['week']],
                    separators=(',',':')
                )

                c.execute("""
                    UPDATE lifecycle_archive
                    SET snapshot=?,record_key=?
                    WHERE id=?
                """,(
                    json.dumps(row,sort_keys=True),
                    key,ident
                ))
