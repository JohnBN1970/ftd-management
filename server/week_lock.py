from planning_year import valid_week
from datetime import date
from flask import abort

def init_week_locks(c):
    c.execute("""CREATE TABLE IF NOT EXISTS week_locks(
        year INTEGER NOT NULL, week INTEGER NOT NULL, status TEXT NOT NULL
        CHECK(status IN ('closed','open')), checked_by TEXT NOT NULL,
        checked_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        released_by TEXT, released_at TEXT, release_reason TEXT,
        PRIMARY KEY(year,week))""")
    c.execute("""CREATE TABLE IF NOT EXISTS week_lock_permissions(
        name TEXT PRIMARY KEY REFERENCES users(name),
        can_release INTEGER NOT NULL DEFAULT 0 CHECK(can_release IN (0,1)))""")

def week_of(day):
    d=date.fromisoformat(day)
    return d.isocalendar().year,d.isocalendar().week

def is_closed(c,day):
    year,week=week_of(day)
    if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='week_locks'").fetchone(): return False
    r=c.execute("SELECT status FROM week_locks WHERE year=? AND week=?",(year,week)).fetchone()
    return bool(r and r[0]=='closed')

def assert_open(c,day):
    if is_closed(c,day): raise RuntimeError('Week is afgesloten; vrijgave vereist')

def can_release(c,name):
    r=c.execute("SELECT can_release FROM week_lock_permissions WHERE name=?",(name,)).fetchone()
    return bool(r and r[0]==1)

def close_week(c,year,week,actor):
    if not valid_week(year,week): raise ValueError('Ongeldige week')
    if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
    r=c.execute("SELECT status FROM week_locks WHERE year=? AND week=?",(year,week)).fetchone()
    if r and r[0]=='closed': raise RuntimeError('Week al afgesloten')
    # A week must not be closed with unapproved recorded hours.
    start=date.fromisocalendar(year,week,1).isoformat()
    end=date.fromisocalendar(year,week,7).isoformat()
    if c.execute("SELECT 1 FROM hours WHERE day BETWEEN ? AND ? AND status<>'approved' LIMIT 1",(start,end)).fetchone():
        raise RuntimeError('Niet alle uren zijn goedgekeurd')
    c.execute("""INSERT INTO week_locks(year,week,status,checked_by,released_by,released_at,release_reason)
                 VALUES(?,?,'closed',?,NULL,NULL,NULL)
                 ON CONFLICT(year,week) DO UPDATE SET status='closed',checked_by=excluded.checked_by,
                 checked_at=CURRENT_TIMESTAMP,released_by=NULL,released_at=NULL,release_reason=NULL""",(year,week,actor))
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'week closed {year}-{week}'))

def release_week(c,year,week,actor,reason):
    if not valid_week(year,week) or not isinstance(reason,str) or not reason.strip(): raise ValueError('Reden verplicht')
    if not can_release(c,actor): abort(403)
    if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
    start=date.fromisocalendar(year,week,1).isoformat()
    end=date.fromisocalendar(year,week,7).isoformat()
    if c.execute("""SELECT 1 FROM invoice_hours i JOIN hours h ON h.id=i.hour_id
                    WHERE h.day BETWEEN ? AND ? LIMIT 1""",(start,end)).fetchone():
        raise RuntimeError('Gefactureerde uren mogen niet worden vrijgegeven')
    cur=c.execute("""UPDATE week_locks SET status='open',released_by=?,released_at=CURRENT_TIMESTAMP,
                    release_reason=? WHERE year=? AND week=? AND status='closed'""",(actor,reason.strip(),year,week))
    if cur.rowcount!=1: raise RuntimeError('Week is niet afgesloten')
    for table in ('approved_hour_costs','approved_hour_original_costs','approved_hour_sales'):
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
            c.execute(f"DELETE FROM {table} WHERE hour_id IN (SELECT id FROM hours WHERE day BETWEEN ? AND ? AND status='approved')",(start,end))
    c.execute("UPDATE hours SET status='open' WHERE day BETWEEN ? AND ? AND status='approved'",(start,end))
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'week released {year}-{week}: {reason.strip()}'))
