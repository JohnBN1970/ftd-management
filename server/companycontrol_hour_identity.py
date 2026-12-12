"""Stable identities for exported active hour records, independent of FTD's reusable IDs.

The SQLite sequence is retained even after deleting a mapping. All insert/delete
paths (including archive restoration) are covered by database triggers.
"""
TABLE = "companycontrol_hour_identity"
TRIGGERS = {
    "companycontrol_hour_identity_insert": """CREATE TRIGGER companycontrol_hour_identity_insert
        AFTER INSERT ON hours BEGIN
        DELETE FROM companycontrol_hour_identity WHERE hour_id=NEW.id
            OR (person IS NEW.person AND work IS NEW.work AND day IS NEW.day);
        INSERT INTO companycontrol_hour_identity(hour_id,person,work,day)
            VALUES(NEW.id,NEW.person,NEW.work,NEW.day);
        END""",
    "companycontrol_hour_identity_delete": """CREATE TRIGGER companycontrol_hour_identity_delete
        AFTER DELETE ON hours BEGIN
        DELETE FROM companycontrol_hour_identity WHERE hour_id=OLD.id;
        END""",
    "companycontrol_hour_identity_rekey": """CREATE TRIGGER companycontrol_hour_identity_rekey
        AFTER UPDATE OF id,person,work,day ON hours
        WHEN OLD.id IS NOT NEW.id OR OLD.person IS NOT NEW.person OR
             OLD.work IS NOT NEW.work OR OLD.day IS NOT NEW.day BEGIN
        DELETE FROM companycontrol_hour_identity WHERE hour_id IN (OLD.id,NEW.id)
            OR (person IS NEW.person AND work IS NEW.work AND day IS NEW.day);
        INSERT INTO companycontrol_hour_identity(hour_id,person,work,day)
            VALUES(NEW.id,NEW.person,NEW.work,NEW.day);
        END""",
}


def _normalized(sql):
    return " ".join(sql.split()).rstrip(";")


def verify_schema(c):
    """Missing or altered identity tracking is not an eligible export source."""
    table = c.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
    ).fetchone()
    if not table or "AUTOINCREMENT" not in table[0].upper():
        raise ValueError("Hour generation schema unavailable")
    for name, sql in TRIGGERS.items():
        found = c.execute(
            "SELECT sql FROM sqlite_master WHERE type='trigger' AND name=? AND tbl_name='hours'",
            (name,),
        ).fetchone()
        if not found or _normalized(found[0]) != _normalized(sql):
            raise ValueError("Hour generation trigger unavailable")


def install(c):
    """Additive startup migration in the caller's existing transaction.

    Never silently recreate missing generations or triggers on a previously
    initialized source. A restored database requires explicit reconciliation.
    """
    if not c.in_transaction:
        c.execute("BEGIN IMMEDIATE")
    existing = c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
    ).fetchone()
    if not existing:
        c.execute("""CREATE TABLE companycontrol_hour_identity(
            generation INTEGER PRIMARY KEY AUTOINCREMENT,
            hour_id INTEGER NOT NULL UNIQUE,
            person INTEGER, work INTEGER, day TEXT
        )""")
        c.execute("""INSERT INTO companycontrol_hour_identity(hour_id,person,work,day)
            SELECT id,person,work,day FROM hours ORDER BY id""")
        for sql in TRIGGERS.values():
            c.execute(sql)
    verify_schema(c)
    if c.execute("""SELECT 1 FROM hours h LEFT JOIN companycontrol_hour_identity g
        ON g.hour_id=h.id WHERE g.generation IS NULL OR g.person IS NOT h.person
        OR g.work IS NOT h.work OR g.day IS NOT h.day LIMIT 1""").fetchone():
        raise ValueError("Incomplete hour identity registry")
    if c.execute("""SELECT 1 FROM companycontrol_hour_identity g LEFT JOIN hours h
        ON h.id=g.hour_id WHERE h.id IS NULL LIMIT 1""").fetchone():
        raise ValueError("Orphan hour identity")
