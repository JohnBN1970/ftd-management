import sqlite3, math

def change_plan(c, work, week, count, expected, actor):
    if type(work) is not int or type(week) is not int or not 1<=week<=52 or type(count) not in (int,float) or not math.isfinite(count) or count<0: raise ValueError('Ongeldige planning')
    if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
    from lifecycle_archive import guard_active
    guard_active(c,'planning',{'work':work,'week':week})
    old=c.execute('SELECT count FROM planning WHERE work=? AND week=?',(work,week)).fetchone()
    if (old[0] if old else None)!=expected: raise RuntimeError('Planning inmiddels gewijzigd')
    c.execute('INSERT INTO planning VALUES(?,?,?) ON CONFLICT(work,week) DO UPDATE SET count=excluded.count',(work,week,count))
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'planning {work}/{week}: {expected} -> {count}'))
