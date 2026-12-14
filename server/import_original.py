import argparse
import sqlite3
import math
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

def run(db,personnel,planning,apply=False):
    p=rows(personnel,'Personeel')
    q=rows(planning,'2027 Planning')
    if tuple(p[0][:3])!=('Medewerker','Inkoop per uur','Verkoop per uur') or tuple(q[1][:3])!=('Opdrachtgever','Werk','Locatie') or tuple(q[1][4:56])!=tuple(range(1,53)):
        raise ValueError('Unexpected workbook layout')
    c=sqlite3.connect(db)
    c.execute('PRAGMA foreign_keys=ON')
    counts=dict(people=0,works=0,weeks=0,incomplete_rates=0,existing=0)
    try:
        c.execute('BEGIN IMMEDIATE')
        c.execute('CREATE TABLE IF NOT EXISTS work_source_details(work INTEGER PRIMARY KEY REFERENCES works(id),customer TEXT,project TEXT,location TEXT,category TEXT)')
        for r in p[1:]:
            name=clean(r[0])
            if not name: continue
            if not all(number(v) for v in r[1:3]):
                counts['incomplete_rates']+=1
                continue
            cur=c.execute('INSERT OR IGNORE INTO people(name,inkoop,verkoop) VALUES(?,?,?)',(name,r[1],r[2]))
            counts['people']+=cur.rowcount
            counts['existing']+=1-cur.rowcount
        for r in q[2:]:
            customer=clean(r[0])
            if not customer or customer.casefold()=='monteurs nodig': continue
            project,location,category=map(clean,r[1:4])
            name=' | '.join(v for v in (customer,project,location) if v)
            cur=c.execute('INSERT OR IGNORE INTO works(name) VALUES(?)',(name,))
            counts['works']+=cur.rowcount
            work=c.execute('SELECT id FROM works WHERE name=?',(name,)).fetchone()[0]
            c.execute('INSERT OR IGNORE INTO work_source_details VALUES(?,?,?,?,?)',(work,customer,project,location,category))
            for week,v in enumerate(r[4:56],1):
                if not clean(v): continue
                if not number(v) or int(v)!=v: raise ValueError('Invalid staffing value in week '+str(week))
                cur=c.execute('INSERT OR IGNORE INTO planning(work,week,count) VALUES(?,?,?)',(work,week,int(v)))
                counts['weeks']+=cur.rowcount
        if apply:
            c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',('import','original workbook import'))
            c.commit()
        else: c.rollback()
        return counts
    finally:
        c.close()


CUSTOMER_HEADERS={
    "Bedrijfsnaam":"name",
    "Adres":"address",
    "Postcode":"postcode",
    "Plaats":"city",
    "Land":"country",
    "Contactpersoon":"contact",
    "Telefoon":"phone",
    "E-mail":"email",
    "Factuur-e-mail":"invoice_email",
    "KvK":"kvk",
    "BTW-nummer":"vat_number"
}

def import_customers(db,source,apply,actor,csv_source,mapping):
    import csv,json
    from customer_register import install,save
    if csv_source:
        import io
        raw=source.read().decode("utf-8-sig")
        dialect=csv.Sniffer().sniff(raw[:8192],delimiters=",;\\t")
        data=list(csv.reader(io.StringIO(raw),dialect))
    else:
        data=rows(source,"Klanten")
    if not data:
        raise ValueError("Leeg bestand")
    headers=[clean(v) for v in data[0]]
    if len(set(headers))!=len(headers):
        raise ValueError("Dubbele kolommen")
    mapping=mapping or {}
    if set(mapping)-set(CUSTOMER_HEADERS):
        raise ValueError("Ongeldige mapping")
    columns={
        field:headers.index(mapping.get(label,label))
        for label,field in CUSTOMER_HEADERS.items()
        if mapping.get(label,label) in headers
    }
    if "name" not in columns:
        raise ValueError("Bedrijfsnaam ontbreekt")
    if len(set(columns.values()))!=len(columns):
        raise ValueError("Dubbele mapping")
    c=sqlite3.connect(db)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    counts=dict(customers=0,existing=0)
    try:
        c.execute("BEGIN IMMEDIATE")
        install(c)
        c.execute("""CREATE TABLE IF NOT EXISTS import_batches(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL,year INTEGER NOT NULL,
            actor TEXT NOT NULL,
            stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            records TEXT NOT NULL,
            rolled_back INTEGER NOT NULL DEFAULT 0)""")
        c.execute("""CREATE TABLE IF NOT EXISTS customer_import_guard(
            id INTEGER PRIMARY KEY CHECK(id=1),
            revision INTEGER NOT NULL)""")
        c.execute("INSERT OR IGNORE INTO customer_import_guard VALUES(1,0)")
        for table in ("customers","customer_contacts","customer_works"):
            for action in ("INSERT","UPDATE","DELETE"):
                c.execute(f"""CREATE TRIGGER IF NOT EXISTS
                    customer_guard_{table}_{action}
                    AFTER {action} ON {table}
                    BEGIN UPDATE customer_import_guard
                    SET revision=revision+1 WHERE id=1; END""")
        existing=c.execute("SELECT name,kvk,vat_number FROM customers").fetchall()
        names={r["name"].strip().casefold() for r in existing}
        kvks={r["kvk"].strip() for r in existing if r["kvk"].strip()}
        vats={r["vat_number"].strip().upper() for r in existing if r["vat_number"].strip()}
        added=[]
        for row in data[1:]:
            d={key:clean(row[i]) if i<len(row) else "" for key,i in columns.items()}
            if not any(d.values()):
                continue
            if not d.get("name"):
                raise ValueError("Bedrijfsnaam ontbreekt")
            name=d["name"].casefold()
            kvk=d.get("kvk","")
            vat=d.get("vat_number","").upper()
            if name in names or (kvk and kvk in kvks) or (vat and vat in vats):
                counts["existing"]+=1
                continue
            ident=save(c,d,actor)
            added.append([ident,1])
            names.add(name)
            if kvk: kvks.add(kvk)
            if vat: vats.add(vat)
            counts["customers"]+=1
        if apply:
            revision=c.execute("SELECT revision FROM customer_import_guard WHERE id=1").fetchone()[0]
            counts["batch_id"]=c.execute(
                "INSERT INTO import_batches(kind,year,actor,records) VALUES(?,?,?,?)",
                ("customers",0,actor,json.dumps({"records":added,"revision":revision}))
            ).lastrowid
            c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",(actor,"customer import"))
            c.commit()
        else:
            c.rollback()
        return counts
    finally:
        c.close()


def run_separate(db, source, kind, year=2027, apply=False, actor='import', csv_source=False, mapping=None):
    import json
    if kind=="customers":
        return import_customers(db,source,apply,actor,csv_source,mapping)
    from planning_year import valid_week
    if kind not in ('people','works','planning') or not valid_week(year,1):
        raise ValueError('Invalid import type or year')
    if csv_source:
        import csv
        raw=source.read().decode('utf-8-sig')
        dialect=csv.Sniffer().sniff(raw[:8192],delimiters=',;\t')
        data=list(csv.reader(raw.splitlines(),dialect))
        if not data: raise ValueError('Empty CSV')
        if mapping:
            expected=['Medewerker','Inkoop per uur','Opslagtarief per uur'] if kind=='people' else ['Opdrachtgever','Werk','Locatie','Categorie']
            if kind=='people' and isinstance(mapping,dict):
                for legacy in ('Opslag per uur','Verkoop per uur'):
                    if set(mapping)=={'Medewerker','Inkoop per uur',legacy}:
                        # Old source columns remain the intermediary purchase cost.
                        mapping={'Medewerker':mapping['Medewerker'],'Inkoop per uur':mapping['Inkoop per uur'],'Opslagtarief per uur':mapping[legacy]}
                        break
            if not isinstance(mapping,dict) or set(mapping)!=set(expected):
                raise ValueError('Invalid column mapping')
            indices=[data[0].index(mapping[key]) for key in expected]
            if len(set(indices))!=len(indices): raise ValueError('Duplicate column mapping')
            extra=[i for i in range(len(data[0])) if i not in indices] if kind=='planning' else []
            data=[expected+[data[0][i] for i in extra]]+[[row[i] if i<len(row) else '' for i in indices+extra] for row in data[1:]]
        if kind=='people':
            for row in data[1:]:
                for i in range(1,min(3,len(row))):
                    row[i]=float(row[i].replace(',','.'))
        else:
            for i,v in enumerate(data[0][4:],4):
                if v.strip().isdigit(): data[0][i]=int(v)
            for row in data[1:]:
                for i in range(4,len(row)):
                    if row[i].strip(): row[i]=float(row[i].replace(',','.'))
            data.insert(0,[])
    else:
        data=rows(source,'Personeel' if kind=='people' else str(year)+' Planning')
    if kind=='people':
        if tuple(data[0][:3]) not in (('Medewerker','Inkoop per uur','Opslagtarief per uur'),('Medewerker','Inkoop per uur','Opslag per uur'),('Medewerker','Inkoop per uur','Verkoop per uur')):
            raise ValueError('Unexpected personnel layout')
    elif tuple(data[1][:3])!=('Opdrachtgever','Werk','Locatie'):
        raise ValueError('Unexpected work layout')
    counts=dict(people=0,works=0,weeks=0,existing=0)
    c=sqlite3.connect(db)
    c.execute('PRAGMA foreign_keys=ON')
    try:
        c.execute('BEGIN IMMEDIATE')
        c.execute("CREATE TABLE IF NOT EXISTS import_batches(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, year INTEGER NOT NULL, actor TEXT NOT NULL, stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, records TEXT NOT NULL, rolled_back INTEGER NOT NULL DEFAULT 0)")
        from record_controls import install
        install(c)
        c.execute("CREATE TABLE IF NOT EXISTS import_revision_guard(id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL)")
        c.execute("INSERT OR IGNORE INTO import_revision_guard VALUES(1,0)")
        for table in ('people','works','planning','work_source_details','record_state','record_events'):
            for action in ('INSERT','UPDATE','DELETE'):
                c.execute(f"CREATE TRIGGER IF NOT EXISTS import_guard_{table}_{action} AFTER {action} ON {table} BEGIN UPDATE import_revision_guard SET revision=revision+1 WHERE id=1; END")
        added=[]
        if kind=='people':
            for r in data[1:]:
                name=clean(r[0])
                if not name: continue
                if not all(number(v) for v in r[1:3]) or len(r)<3:
                    raise ValueError('Invalid personnel rates')
                cur=c.execute('INSERT OR IGNORE INTO people(name,inkoop,verkoop) VALUES(?,?,?)',(name,r[1],r[2]))
                if cur.rowcount: added.append([cur.lastrowid,name,r[1],r[2]])
                counts['people']+=cur.rowcount
                counts['existing']+=1-cur.rowcount
        else:
            weeks=[]
            if kind=='planning':
                for i,v in enumerate(data[1][4:],4):
                    if type(v)==int and valid_week(year,v):
                        weeks.append((i,v))
                if [v for i,v in weeks]!=list(range(1,54 if valid_week(year,53) else 53)):
                    raise ValueError('Invalid week headers')
            for r in data[2:]:
                customer=clean(r[0])
                if not customer or customer.casefold()=='monteurs nodig': continue
                project,location,category=map(clean,r[1:4])
                name=' | '.join(v for v in (customer,project,location) if v)
                if kind=='works':
                    cur=c.execute('INSERT OR IGNORE INTO works(name) VALUES(?)',(name,))
                    if cur.rowcount: added.append([cur.lastrowid,name,customer,project,location,category])
                    counts['works']+=cur.rowcount
                    counts['existing']+=1-cur.rowcount
                work=c.execute('SELECT id FROM works WHERE name=?',(name,)).fetchone()
                if not work: raise ValueError('Unknown work: '+name)
                if kind=='works':
                    if cur.rowcount: c.execute('INSERT INTO work_source_details VALUES(?,?,?,?,?)',(work[0],customer,project,location,category))
                else:
                    for i,week in weeks:
                        v=r[i] if i<len(r) else None
                        if not clean(v): continue
                        if not number(v) or int(v)!=v: raise ValueError('Invalid staffing')
                        cur=c.execute('INSERT OR IGNORE INTO planning(work,year,week,count) VALUES(?,?,?,?)',(work[0],year,week,int(v)))
                        if cur.rowcount: added.append([work[0],year,week,int(v)])
                        counts['weeks']+=cur.rowcount
                        counts['existing']+=1-cur.rowcount
        if apply:
            batch=c.execute('INSERT INTO import_batches(kind,year,actor,records) VALUES(?,?,?,?)',(kind,year,actor,json.dumps({'records':added,'revision':c.execute('SELECT revision FROM import_revision_guard WHERE id=1').fetchone()[0]}))).lastrowid
            counts['batch_id']=batch
            c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'separate import '+kind))
            c.commit()
        else: c.rollback()
        return counts
    finally:
        c.close()


def import_history(db):
    with sqlite3.connect(db) as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE name='import_batches' AND type='table'").fetchone():
            return []
        return [dict(zip(('id','kind','year','actor','stamp','rolled_back'),r)) for r in c.execute('SELECT id,kind,year,actor,stamp,rolled_back FROM import_batches ORDER BY id DESC')]

def rollback_batch(db, batch_id, actor):
    import json
    c=sqlite3.connect(db)
    c.execute('PRAGMA foreign_keys=ON')
    try:
        c.execute('BEGIN IMMEDIATE')
        batch=c.execute('SELECT kind,records,rolled_back FROM import_batches WHERE id=?',(batch_id,)).fetchone()
        if not batch or batch[2]: raise ValueError('Batch unavailable')
        kind,raw,_=batch
        journal=json.loads(raw)
        if not isinstance(journal,dict): raise ValueError('Legacy batch cannot be rolled back safely')
        if kind=="customers":
            revision=c.execute("SELECT revision FROM customer_import_guard WHERE id=1").fetchone()
            if not revision or revision[0]!=journal["revision"]:
                raise ValueError("Klantenbestand gewijzigd")
            for ident,rev in journal["records"]:
                if c.execute("SELECT 1 FROM customer_works WHERE customer=?",(ident,)).fetchone():
                    raise ValueError("Klant gekoppeld aan werk")
                if c.execute("SELECT 1 FROM customer_contacts WHERE customer=?",(ident,)).fetchone():
                    raise ValueError("Klant heeft contactpersonen")
                cur=c.execute("DELETE FROM customers WHERE id=? AND revision=?",(ident,rev))
                if cur.rowcount!=1:
                    raise ValueError("Klant gewijzigd")
            c.execute("UPDATE import_batches SET rolled_back=1 WHERE id=?",(batch_id,))
            c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",(actor,"customer import rollback "+str(batch_id)))
            c.commit()
            return
        revision=c.execute('SELECT revision FROM import_revision_guard WHERE id=1').fetchone()
        if not revision or revision[0]!=journal['revision']:
            raise ValueError('Records changed since import; rollback blocked')
        for record in journal['records']:
            if kind=='planning':
                work,year,week,count=record
                cur=c.execute('DELETE FROM planning WHERE work=? AND year=? AND week=? AND count=?',(work,year,week,count))
            elif kind=='works':
                ident,name,*details=record
                if c.execute("SELECT 1 FROM invoice_drafts WHERE json_extract(payload,'$.work')=?",(ident,)).fetchone():
                    raise ValueError('Work used in invoice draft')
                c.execute('DELETE FROM work_source_details WHERE work=?',(ident,))
                cur=c.execute('DELETE FROM works WHERE id=? AND name=?',(ident,name))
            elif kind=='people':
                ident,name,buy,sell=record
                cur=c.execute('DELETE FROM people WHERE id=? AND name=? AND inkoop=? AND verkoop=?',(ident,name,buy,sell))
            else: raise ValueError('Unknown batch type')
            if cur.rowcount!=1: raise ValueError('Imported record changed')
        c.execute('UPDATE import_batches SET rolled_back=1 WHERE id=?',(batch_id,))
        c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,'import rollback '+str(batch_id)))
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
