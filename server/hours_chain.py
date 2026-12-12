from datetime import date
import math

def record(c, person, work, day, hours, actor, expected=None):
    d=date.fromisoformat(day)
    if d.isoformat()!=day: raise ValueError('Gebruik datum JJJJ-MM-DD')
    if not 2020<=d.isocalendar().year<=2100 or type(person) is not int or type(work) is not int or type(hours) not in (int,float) or not math.isfinite(hours) or not 0<=hours<=24: raise ValueError('Ongeldige uren')
    if not c.in_transaction: c.execute('BEGIN IMMEDIATE')
    from lifecycle_archive import guard_active
    guard_active(c,'hours',{'person':person,'work':work,'day':day})
    from week_lock import assert_open
    assert_open(c,day)
    old=c.execute('SELECT hours,owner,status FROM hours WHERE person=? AND work=? AND day=?',(person,work,day)).fetchone()
    if old and (old[1]!=actor or old[2]!='open' or old[0]!=expected): raise RuntimeError('Uren gewijzigd of afgesloten')
    if old and c.execute('SELECT 1 FROM invoice_hours i JOIN hours h ON h.id=i.hour_id WHERE h.person=? AND h.work=? AND h.day=?',(person,work,day)).fetchone(): raise RuntimeError('Uren zijn gefactureerd')
    if not old and expected is not None: raise RuntimeError('Uren ontbreken')
    total=c.execute('SELECT COALESCE(SUM(hours),0) FROM hours WHERE person=? AND day=? AND work<>?',(person,day,work)).fetchone()[0]
    if total+hours>24: raise ValueError('Daglimiet')
    if old:
        c.execute(
            'UPDATE hours SET hours=? '
            'WHERE person=? AND work=? AND day=?',
            (hours,person,work,day)
        )
    else:
        ident=c.execute('''
            SELECT MAX(
                COALESCE((SELECT MAX(id) FROM hours),0),
                COALESCE((
                    SELECT MAX(
                        CAST(json_extract(snapshot,'$.id') AS INTEGER)
                    )
                    FROM lifecycle_archive
                    WHERE module='hours'
                ),0)
            )+1
        ''').fetchone()[0]

        c.execute(
            'INSERT INTO hours(id,person,work,day,hours,owner) '
            'VALUES(?,?,?,?,?,?)',
            (ident,person,work,day,hours,actor)
        )
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'uren {person}/{work}/{day}: {hours}'))

def week_rows(c,week,actor=None,year=2027):
    start=date.fromisocalendar(year,week,1); end=date.fromisocalendar(year,week,7)
    q='''WITH keys AS (SELECT person,work,day FROM assignments UNION SELECT person,work,day FROM hours) SELECT k.person,k.work,k.day,COALESCE(a.planned,0) planned,h.hours actual,h.status,h.owner FROM keys k LEFT JOIN assignments a USING(person,work,day) LEFT JOIN hours h USING(person,work,day) WHERE k.day BETWEEN ? AND ?'''
    args=[str(start),str(end)]
    if actor is not None: q+=' AND (h.owner=? OR h.owner IS NULL)'; args.append(actor)
    return [dict(r) for r in c.execute(q+' ORDER BY k.work,k.person,k.day',args)]
