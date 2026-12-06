import argparse
import sqlite3
import math
import json
from openpyxl import load_workbook

def rows(path,sheet):
    w=load_workbook(path,read_only=True,data_only=True)
    try:
        s=w[sheet]; s.reset_dimensions()
        return list(s.values)
    finally:
        w.close()

def clean(v):
    return str(v).strip() if v is not None else ''

def number(v):
    return type(v) in (int,float) and math.isfinite(v) and v>=0

def run(db,personnel,planning,apply=False,actor='import'):
    p=rows(personnel,'Personeel') if personnel is not None else []
    q=rows(planning,'2027 Planning') if planning is not None else []
    if (personnel is not None and (not p or tuple(p[0][:3])!=('Medewerker','Inkoop per uur','Verkoop per uur'))) or (planning is not None and (len(q)<2 or tuple(q[1][:3])!=('Opdrachtgever','Werk','Locatie') or tuple(q[1][4:56])!=tuple(range(1,53)))):
        raise ValueError('Unexpected workbook layout')
    c=sqlite3.connect(db)
    c.execute('PRAGMA foreign_keys=ON')
    counts=dict(people=0,works=0,weeks=0,incomplete_rates=0,existing=0)
    try:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS work_source_details(work INTEGER PRIMARY KEY REFERENCES works(id),customer TEXT,project TEXT,location TEXT,category TEXT)')
        c.execute("CREATE TABLE IF NOT EXISTS import_batches(id INTEGER PRIMARY KEY AUTOINCREMENT, actor TEXT NOT NULL, stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, kind TEXT NOT NULL, changes TEXT NOT NULL, reverted_at TEXT)")
        changes=[]
        for r in p[1:]:
            name=clean(r[0])
            if not name: continue
            if not all(number(v) for v in r[1:3]):
                counts['incomplete_rates']+=1
                continue
            cur=c.execute('INSERT OR IGNORE INTO people(name,inkoop,verkoop) VALUES(?,?,?)',(name,r[1],r[2]))
            if cur.rowcount: changes.append(['people',cur.lastrowid,name,r[1],r[2]])
            counts['people']+=cur.rowcount
            counts['existing']+=1-cur.rowcount
        for r in q[2:]:
            customer=clean(r[0])
            if not customer or customer.casefold()=='monteurs nodig': continue
            project,location,category=map(clean,r[1:4])
            name=' | '.join(v for v in (customer,project,location) if v)
            cur=c.execute('INSERT OR IGNORE INTO works(name) VALUES(?)',(name,))
            if cur.rowcount: changes.append(['works',cur.lastrowid,name])
            counts['works']+=cur.rowcount
            work=c.execute('SELECT id FROM works WHERE name=?',(name,)).fetchone()[0]
            cur=c.execute('INSERT OR IGNORE INTO work_source_details VALUES(?,?,?,?,?)',(work,customer,project,location,category))
            if cur.rowcount: changes.append(['work_source_details',work,customer,project,location,category])
            for week,v in enumerate(r[4:56],1):
                if not clean(v): continue
                if not number(v) or int(v)!=v: raise ValueError('Invalid staffing value in week '+str(week))
                cur=c.execute('INSERT OR IGNORE INTO planning(work,year,week,count) VALUES(?,?,?,?)',(work,2027,week,int(v)))
                if cur.rowcount: changes.append(['planning',work,2027,week,int(v)])
                counts['weeks']+=cur.rowcount
        if apply:
            kind='combined' if personnel is not None and planning is not None else 'people' if personnel is not None else 'works'
            batch=c.execute('INSERT INTO import_batches(actor,kind,changes) VALUES(?,?,?)',(actor,kind,json.dumps(changes))).lastrowid
            counts['import_id']=batch
            c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'workbook import '+str(batch)))
            c.commit()
        else: c.rollback()
        return counts
    finally:
        c.close()

def rollback_import(db, batch, actor):
    c=sqlite3.connect(db)
    c.execute('PRAGMA foreign_keys=ON')
    try:
        c.execute('BEGIN IMMEDIATE')
        row=c.execute('SELECT changes,reverted_at FROM import_batches WHERE id=?',(batch,)).fetchone()
        if not row or row[1]: raise ValueError('Import ontbreekt of is al teruggerold')
        specs={
            'people': ('id,name,inkoop,verkoop','id=?',1),
            'works': ('id,name','id=?',1),
            'work_source_details': ('work,customer,project,location,category','work=?',1),
            'planning': ('work,year,week,count','work=? AND year=? AND week=?',3),
        }
        for item in reversed(json.loads(row[0])):
            table,*values=item
            cols,where,n=specs[table]
            key=values[:n]
            current=c.execute(f'SELECT {cols} FROM {table} WHERE {where}',key).fetchone()
            if current!=tuple(values): raise ValueError('Importrecord is inmiddels gewijzigd')
            c.execute(f'DELETE FROM {table} WHERE {where}',key)
        c.execute('UPDATE import_batches SET reverted_at=CURRENT_TIMESTAMP WHERE id=?',(batch,))
        c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'rollback import '+str(batch)))
        c.commit()
    finally:
        c.close()

if __name__=='__main__':
    a=argparse.ArgumentParser()
    a.add_argument('--db',required=True)
    a.add_argument('--personnel',required=True)
    a.add_argument('--planning',required=True)
    a.add_argument('--apply',action='store_true')
    x=a.parse_args()
    print(run(x.db,x.personnel,x.planning,x.apply))
    print('APPLIED' if x.apply else 'DRY_RUN_ROLLED_BACK')
