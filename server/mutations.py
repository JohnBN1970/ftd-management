import sqlite3, math

def change_plan(c, work, week, count, expected, actor, year=2027):
    from planning_year import valid_week
    if type(work) is not int or not valid_week(year,week) or type(count) not in (int,float) or not math.isfinite(count) or count<0: raise ValueError('Ongeldige planning')
    if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
    from lifecycle_archive import guard_active
    guard_active(c,'planning',{'work':work,'year':year,'week':week})
    from week_lock import assert_open
    from datetime import date
    assert_open(c,date.fromisocalendar(year,week,1).isoformat())
    old=c.execute('SELECT count FROM planning WHERE work=? AND year=? AND week=?',(work,year,week)).fetchone()
    if (old[0] if old else None)!=expected: raise RuntimeError('Planning inmiddels gewijzigd')
    c.execute('INSERT INTO planning(work,year,week,count) VALUES(?,?,?,?) ON CONFLICT(work,year,week) DO UPDATE SET count=excluded.count',(work,year,week,count))
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'planning {work}/{year}/{week}: {expected} -> {count}'))
