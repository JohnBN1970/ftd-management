from datetime import date
import math

def init_assignments(c):
    c.execute('CREATE TABLE IF NOT EXISTS assignments(person INTEGER REFERENCES people(id), work INTEGER REFERENCES works(id), day TEXT NOT NULL, planned REAL NOT NULL CHECK(planned BETWEEN 0 AND 24), revision INTEGER NOT NULL, PRIMARY KEY(person,work,day))')

def assign(c, person, work, day, planned, expected, actor):
    if type(person) is not int or type(work) is not int or type(expected) is not int or type(planned) not in (int,float) or not math.isfinite(planned) or not 0<=planned<=24: raise ValueError('Ongeldige invoer')
    d=date.fromisoformat(day)
    if not 2020<=d.isocalendar().year<=2100 or d.isoformat()!=day: raise ValueError('Buiten planjaar')
    if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
    from lifecycle_archive import guard_active
    guard_active(c,'assignments',{'person':person,'work':work,'day':day})
    from week_lock import assert_open
    assert_open(c,day)
    old=c.execute('SELECT revision FROM assignments WHERE person=? AND work=? AND day=?',(person,work,day)).fetchone()
    if (old[0] if old else 0)!=expected: raise RuntimeError('Verouderde planning')
    total=c.execute('SELECT COALESCE(SUM(planned),0) FROM assignments WHERE person=? AND day=? AND work<>?',(person,day,work)).fetchone()[0]
    if total+planned>24: raise ValueError('Meer dan 24 uur per dag')
    c.execute('INSERT INTO assignments VALUES(?,?,?,?,?) ON CONFLICT(person,work,day) DO UPDATE SET planned=excluded.planned,revision=excluded.revision',(person,work,day,planned,expected+1))
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'inzet {person}/{work}/{day}: {planned} uur, revisie {expected+1}'))

def overview(c):
    return [dict(r) for r in c.execute('''SELECT a.*, COALESCE(h.hours,0) actual, CASE WHEN h.status='approved' THEN h.hours ELSE 0 END approved FROM assignments a LEFT JOIN hours h ON h.person=a.person AND h.work=a.work AND h.day=a.day ORDER BY a.day,a.work,a.person''')]
