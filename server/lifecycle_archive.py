"""Persistent archive for operational records."""

import json

MODULES = {
    'planning': ('work', 'year', 'week'),
    'assignments': ('person', 'work', 'day'),
    'hours': ('person', 'work', 'day'),
}

def install(c):
    c.execute("""
        CREATE TABLE IF NOT EXISTS lifecycle_archive (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            module TEXT NOT NULL CHECK(
                module IN ('planning','assignments','hours')
            ),
            record_key TEXT NOT NULL,
            snapshot TEXT NOT NULL,
            archived_by TEXT NOT NULL,
            archived_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            restored_by TEXT,
            restored_at TEXT
        )
    """)
    c.execute("""
        CREATE UNIQUE INDEX IF NOT EXISTS lifecycle_archive_active
        ON lifecycle_archive(module,record_key)
        WHERE restored_at IS NULL
    """)


    # Preserve references from operational archive history.
    for table,key in (('works','work'),('people','person')):
        c.execute(f'''
            CREATE TRIGGER IF NOT EXISTS archive_guard_{table}
            BEFORE DELETE ON {table}
            WHEN EXISTS (
                SELECT 1 FROM lifecycle_archive
                WHERE json_extract(snapshot,'$.{key}')=OLD.id
            )
            BEGIN
                SELECT RAISE(ABORT,'Archiefkoppeling bestaat');
            END
        ''')


def normalize_key(module,row):
    row=dict(row)
    if module=='planning':
        from planning_year import valid_week
        row.setdefault('year',2027)
        if not valid_week(row['year'],row['week']):
            raise ValueError('Ongeldig planjaar of week')
    return row

def record_key(module, row):
    row=normalize_key(module,row)
    return json.dumps(
        [row[k] for k in MODULES[module]],
        separators=(',', ':')
    )

def save(c, module, row, actor):
    snapshot = normalize_key(module,row)
    key = record_key(module, snapshot)
    return c.execute("""
        INSERT INTO lifecycle_archive
        (module,record_key,snapshot,archived_by)
        VALUES(?,?,?,?)
    """, (
        module, key,
        json.dumps(snapshot, sort_keys=True),
        actor
    )).lastrowid

def read(c, module, status='archived'):
    if module not in MODULES:
        raise ValueError('Unknown module')
    if status not in ('archived','restored','all'):
        raise ValueError('Unknown status')

    sql = "SELECT * FROM lifecycle_archive WHERE module=?"
    if status == 'archived':
        sql += " AND restored_at IS NULL"
    elif status == 'restored':
        sql += " AND restored_at IS NOT NULL"

    result = []
    for row in c.execute(sql + " ORDER BY id DESC",(module,)):
        item = dict(row)
        item['snapshot'] = json.loads(item['snapshot'])
        result.append(item)
    return result

def mark_restored(c, ident, actor):
    updated = c.execute("""
        UPDATE lifecycle_archive
        SET restored_by=?,restored_at=CURRENT_TIMESTAMP
        WHERE id=? AND restored_at IS NULL
    """,(actor,ident))
    if updated.rowcount != 1:
        raise RuntimeError('Archive already restored')

def active_archive(c,module,row):
    return c.execute("""
        SELECT id FROM lifecycle_archive
        WHERE module=? AND record_key=?
        AND restored_at IS NULL
    """,(module,record_key(module,row))).fetchone()

def guard_active(c,module,row):
    if active_archive(c,module,row):
        raise RuntimeError('Regel is gearchiveerd; herstel eerst')

def where_key(module,row):
    row=normalize_key(module,row)
    keys=MODULES[module]
    return (
        ' AND '.join(k+'=?' for k in keys),
        tuple(row[k] for k in keys)
    )

def check_week(c,module,row):
    from week_lock import assert_open
    if module=='planning':
        if c.execute("""
            SELECT 1 FROM week_locks
            WHERE year=? AND week=? AND status='closed'
        """,(row.get('year',2027),row['week'])).fetchone():
            raise RuntimeError('Week afgesloten')
    else:
        assert_open(c,row['day'])

def archive_record(c,module,key,expected,actor):
    if module not in MODULES:
        raise ValueError('Onbekende module')

    where,args=where_key(module,key)
    old=c.execute(
        'SELECT * FROM '+module+' WHERE '+where,args
    ).fetchone()

    if not old:
        raise LookupError('Regel ontbreekt')

    row=dict(old)
    field={
        'planning':'count',
        'assignments':'revision',
        'hours':'hours'
    }[module]

    if row[field]!=expected:
        raise RuntimeError('Regel gewijzigd')

    check_week(c,module,row)

    if module=='assignments':
        if c.execute("""
            SELECT 1 FROM hours
            WHERE person=? AND work=? AND day=?
        """,args).fetchone():
            raise RuntimeError('Uren gekoppeld')

    if module=='hours':
        if row['status']!='open':
            raise RuntimeError('Uren niet open')
        if c.execute("""
            SELECT 1 FROM invoice_hours WHERE hour_id=?
        """,(row['id'],)).fetchone():
            raise RuntimeError('Uren gefactureerd')

    ident=save(c,module,row,actor)
    c.execute('DELETE FROM '+module+' WHERE '+where,args)
    c.execute(
        'INSERT INTO audit(actor,action) VALUES(?,?)',
        (actor,f'{module} gearchiveerd: {ident}')
    )
    return ident

def restore_record(c,module,ident,actor):
    if module not in MODULES:
        raise ValueError('Onbekende module')

    item=c.execute("""
        SELECT * FROM lifecycle_archive
        WHERE id=? AND module=? AND restored_at IS NULL
    """,(ident,module)).fetchone()

    if not item:
        raise LookupError('Archiefregel ontbreekt')

    row=json.loads(item['snapshot'])
    where,args=where_key(module,row)

    check_week(c,module,row)

    if c.execute(
        'SELECT 1 FROM '+module+' WHERE '+where,args
    ).fetchone():
        raise RuntimeError('Actieve regel bestaat al')

    import record_controls as records
    for table,key in records.TABLES.items():
        if key in row:
            state=records.state(c,table,row[key])
            if state and state['archived']:
                raise RuntimeError('Gekoppelde stamgegevens gearchiveerd')

    if module in ('assignments','hours'):
        field='planned' if module=='assignments' else 'hours'
        total=c.execute(
            'SELECT COALESCE(SUM('+field+'),0) FROM '+module+
            ' WHERE person=? AND day=?',
            (row['person'],row['day'])
        ).fetchone()[0]

        if total+row[field]>24:
            raise RuntimeError('Daglimiet overschreden')

    if module=='assignments':
        row['revision']+=1

    if module=='hours':
        if c.execute(
            'SELECT 1 FROM hours WHERE id=?',(row['id'],)
        ).fetchone():
            raise RuntimeError('Oorspronkelijk uur-ID bezet')

    cols=list(row)
    c.execute(
        'INSERT INTO '+module+' ('+','.join(cols)+') VALUES ('+
        ','.join('?' for _ in cols)+')',
        tuple(row[k] for k in cols)
    )

    mark_restored(c,ident,actor)
    c.execute(
        'INSERT INTO audit(actor,action) VALUES(?,?)',
        (actor,f'{module} hersteld: {ident}')
    )
