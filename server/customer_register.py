"""Persistent customer master data; issued invoice snapshots are untouched."""
FIELDS=('name','address','postcode','city','country','contact','phone','email','invoice_email','kvk','vat_number')
def install(c):
    c.execute("""CREATE TABLE IF NOT EXISTS customers (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
      address TEXT NOT NULL DEFAULT '', postcode TEXT NOT NULL DEFAULT '',
      city TEXT NOT NULL DEFAULT '', country TEXT NOT NULL DEFAULT 'Nederland',
      contact TEXT NOT NULL DEFAULT '', phone TEXT NOT NULL DEFAULT '',
      email TEXT NOT NULL DEFAULT '', invoice_email TEXT NOT NULL DEFAULT '',
      kvk TEXT NOT NULL DEFAULT '', vat_number TEXT NOT NULL DEFAULT '',
      term INTEGER NOT NULL DEFAULT 8 CHECK(term BETWEEN 1 AND 365),
      vat TEXT NOT NULL DEFAULT '21' CHECK(vat IN ('21','9','0','verlegd')),
      g_percent INTEGER NOT NULL DEFAULT 0 CHECK(g_percent BETWEEN 0 AND 100),
      archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
      revision INTEGER NOT NULL DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS customer_works (
      work INTEGER PRIMARY KEY REFERENCES works(id) ON DELETE CASCADE,
      customer INTEGER NOT NULL REFERENCES customers(id))""")
    c.execute("""CREATE TABLE IF NOT EXISTS customer_contacts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      customer INTEGER NOT NULL REFERENCES customers(id),
      name TEXT NOT NULL, function TEXT NOT NULL DEFAULT '',
      phone TEXT NOT NULL DEFAULT '', mobile TEXT NOT NULL DEFAULT '',
      email TEXT NOT NULL DEFAULT '',
      role TEXT NOT NULL DEFAULT 'general' CHECK(role IN ('general','project','billing')),
      archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
      revision INTEGER NOT NULL DEFAULT 1)""")
    columns={r[1] for r in c.execute("PRAGMA table_info(customer_works)")}
    if 'contact_id' not in columns:
        c.execute("ALTER TABLE customer_works ADD COLUMN contact_id INTEGER REFERENCES customer_contacts(id)")

def link_work(c,work,customer,contact_id,expected,actor):
    install(c)
    if not c.execute("SELECT id FROM works WHERE id=?",(work,)).fetchone():
        raise ValueError("Werk ontbreekt")
    row=c.execute("SELECT * FROM customers WHERE id=? AND archived=0",(customer,)).fetchone()
    if not row:
        raise ValueError("Klant ontbreekt of is gearchiveerd")
    old=c.execute("SELECT customer FROM customer_works WHERE work=?",(work,)).fetchone()
    if (old[0] if old else None)!=expected:
        raise ValueError("Koppeling gewijzigd")
    contact=None
    if contact_id is not None:
        contact=c.execute("SELECT * FROM customer_contacts WHERE id=? AND customer=? AND archived=0",(contact_id,customer)).fetchone()
        if not contact:
            raise ValueError("Ongeldige contactpersoon")
    c.execute("""INSERT INTO customer_works(work,customer,contact_id)
        VALUES(?,?,?) ON CONFLICT(work) DO UPDATE SET
        customer=excluded.customer,contact_id=excluded.contact_id""",
        (work,customer,contact_id))
    c.execute("""INSERT INTO billing_settings(work,customer,g_percent,vat,term)
        VALUES(?,?,?,?,?) ON CONFLICT(work) DO UPDATE SET
        customer=excluded.customer""",
        (work,row['name'],row['g_percent'],row['vat'],row['term']))
    email=(contact['email'] if contact else '') or row['invoice_email'] or row['email']
    c.execute("""UPDATE billing_settings SET
        invoice_address=?,invoice_postcode=?,invoice_city=?,
        invoice_contact=?,invoice_email=? WHERE work=?""",
        (row['address'],row['postcode'],row['city'],
         contact['name'] if contact else row['contact'],email,work))
    c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",
        (actor,f"customer link {customer} work {work} contact {contact_id}"))

def sync_customer(c,customer):
    row=c.execute(
        "SELECT * FROM customers WHERE id=? AND archived=0",
        (customer,)
    ).fetchone()
    if not row:
        return
    links=c.execute(
        "SELECT work,contact_id FROM customer_works WHERE customer=?",
        (customer,)
    ).fetchall()
    for link in links:
        contact=None
        if link['contact_id'] is not None:
            contact=c.execute(
                "SELECT * FROM customer_contacts WHERE id=? AND customer=? AND archived=0",
                (link['contact_id'],customer)
            ).fetchone()
        email=(contact['email'] if contact else '') or row['invoice_email'] or row['email']
        c.execute("""UPDATE billing_settings SET
            customer=?,invoice_address=?,invoice_postcode=?,
            invoice_city=?,invoice_contact=?,invoice_email=?
            WHERE work=?""",
            (row['name'],row['address'],row['postcode'],
             row['city'],contact['name'] if contact else row['contact'],
             email,link['work']))

def save_contact(c,customer,d,actor):
    if not c.execute('SELECT id FROM customers WHERE id=? AND archived=0',(customer,)).fetchone():
        raise ValueError('Klant niet actief')
    fields=('name','function','phone','mobile','email','role')
    values=[d.get(k,'general' if k=='role' else '') for k in fields]
    if any(not isinstance(v,str) or len(v)>500 for v in values) or not values[0].strip() or values[-1] not in ('general','project','billing'):
        raise ValueError('Ongeldige contactgegevens')
    ident=d.get('id')
    if ident is None:
        ident=c.execute('INSERT INTO customer_contacts(customer,'+','.join(fields)+') VALUES(?,?,?,?,?,?,?)',[customer]+values).lastrowid
    else:
        if type(ident) is not int or type(d.get('revision')) is not int or type(d.get('archived',False)) is not bool:
            raise ValueError('Ongeldige revisie')
        cur=c.execute('UPDATE customer_contacts SET '+','.join(k+'=?' for k in fields)+',archived=?,revision=revision+1 WHERE id=? AND customer=? AND revision=?',values+[int(d.get('archived',False)),ident,customer,d['revision']])
        if cur.rowcount!=1: raise ValueError('Contactpersoon gewijzigd')
    sync_customer(c,customer)
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'customer contact save {customer} {ident}'))
    return ident
def save(c,d,actor):
    values=[d.get(k,'Nederland' if k=='country' else '') for k in FIELDS]
    if any(not isinstance(v,str) or len(v)>500 for v in values) or not values[0].strip():
        raise ValueError('Ongeldige klantgegevens')
    term,vat,g=d.get('term',8),d.get('vat','21'),d.get('g_percent',0)
    if type(term) is not int or not 1<=term<=365 or vat not in ('21','9','0','verlegd') or type(g) is not int or not 0<=g<=100:
        raise ValueError('Ongeldige factuurinstellingen')
    columns=FIELDS+('term','vat','g_percent')
    values=[v.strip() for v in values]+[term,vat,g]
    ident=d.get('id')
    if ident is None:
        ident=c.execute('INSERT INTO customers('+','.join(columns)+') VALUES('+','.join('?' for _ in columns)+')',values).lastrowid
    else:
        if type(ident) is not int or type(d.get('revision')) is not int:
            raise ValueError('Ongeldige revisie')
        cur=c.execute('UPDATE customers SET '+','.join(k+'=?' for k in columns)+',revision=revision+1 WHERE id=? AND revision=? AND archived=0',values+[ident,d['revision']])
        if cur.rowcount!=1: raise ValueError('Klant gewijzigd of gearchiveerd')
    sync_customer(c,ident)
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'customer save {ident}'))
    return ident
def archive(c,ident,revision,archived,actor):
    if type(archived) is not bool or type(revision) is not int: raise ValueError('Ongeldige status')
    if c.execute('UPDATE customers SET archived=?,revision=revision+1 WHERE id=? AND revision=?',(int(archived),ident,revision)).rowcount!=1:
        raise ValueError('Klant gewijzigd')
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'customer archive {ident} {archived}'))
