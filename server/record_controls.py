"""Lifecycle for master records. Events use a generation key because SQLite can reuse IDs."""
import sqlite3

TABLES = {'works': 'work', 'people': 'person'}
LABELS = {'add': 'Toevoegen', 'archive': 'Archiveren', 'activate': 'Activeren',
          'delete': 'Verwijderen', 'history': 'Historie bekijken'}


def install(c):
    c.execute("""CREATE TABLE IF NOT EXISTS record_state(
        generation INTEGER PRIMARY KEY AUTOINCREMENT, module TEXT NOT NULL,
        record_id INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
        deleted INTEGER NOT NULL DEFAULT 0)""")
    c.execute("""CREATE UNIQUE INDEX IF NOT EXISTS current_record_state
        ON record_state(module,record_id) WHERE deleted=0""")
    c.execute("""CREATE TABLE IF NOT EXISTS record_events(
        id INTEGER PRIMARY KEY, generation INTEGER NOT NULL REFERENCES record_state,
        actor TEXT NOT NULL, action TEXT NOT NULL, stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    for table in TABLES:
        c.execute(f"""INSERT OR IGNORE INTO record_state(module,record_id)
            SELECT ?,id FROM {table}""", (table,))
        c.execute(f"""CREATE TRIGGER IF NOT EXISTS state_insert_{table} AFTER INSERT ON {table}
            BEGIN INSERT INTO record_state(module,record_id) VALUES('{table}',NEW.id); END""")
        c.execute(f"""CREATE TRIGGER IF NOT EXISTS state_delete_{table} AFTER DELETE ON {table}
            BEGIN UPDATE record_state SET deleted=1 WHERE module='{table}'
            AND record_id=OLD.id AND deleted=0; END""")


def state(c, module, ident):
    return c.execute("""SELECT generation,archived FROM record_state
        WHERE module=? AND record_id=? AND deleted=0""", (module, ident)).fetchone()


def event(c, generation, actor, action):
    c.execute('INSERT INTO record_events(generation,actor,action) VALUES(?,?,?)',
              (generation, actor, action))


def lifecycle(c, module, ident, action, actor, generation):
    current = state(c, module, ident)
    if current is None or current['generation'] != generation:
        return 409
    if action == 'delete':
        # Drafts refer to works through JSON, outside SQLite foreign keys.
        if module == 'works' and c.execute(
            "SELECT 1 FROM invoice_drafts WHERE json_extract(payload,'$.work')=?", (ident,)
        ).fetchone():
            return 409
        try:
            c.execute(f'DELETE FROM {module} WHERE id=?', (ident,))
        except sqlite3.IntegrityError:
            return 409
    else:
        archived = int(action == 'archive')
        if archived == current['archived']:
            return 409
        c.execute('UPDATE record_state SET archived=? WHERE generation=?', (archived, generation))
    event(c, generation, actor, action)
    return 200
