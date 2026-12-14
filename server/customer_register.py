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

    c.execute("""CREATE TABLE IF NOT EXISTS contacts (
      id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
      phone TEXT NOT NULL DEFAULT '', mobile TEXT NOT NULL DEFAULT '',
      email TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0,
      revision INTEGER NOT NULL DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS contact_customer_links (
      contact INTEGER NOT NULL REFERENCES contacts(id),
      customer INTEGER NOT NULL REFERENCES customers(id),
      legacy_id INTEGER UNIQUE REFERENCES customer_contacts(id),
      function TEXT NOT NULL DEFAULT '', role TEXT NOT NULL DEFAULT 'general',
      PRIMARY KEY(contact,customer))""")
    for row in c.execute("""SELECT * FROM customer_contacts WHERE id NOT IN
      (SELECT legacy_id FROM contact_customer_links WHERE legacy_id IS NOT NULL)""").fetchall():
        ident=c.execute("INSERT INTO contacts(name,phone,mobile,email,archived) VALUES(?,?,?,?,?)",
            tuple(row[k] for k in ('name','phone','mobile','email','archived'))).lastrowid
        c.execute("INSERT INTO contact_customer_links(contact,customer,legacy_id,function,role) VALUES(?,?,?,?,?)",
            (ident,row['customer'],row['id'],row['function'],row['role']))

def save_independent_contact(c,d,actor):
    install(c)
    fields=('name','phone','mobile','email')
    values=[d.get(k,'') for k in fields]
    if any(not isinstance(v,str) or len(v)>500 for v in values) or not values[0].strip():
        raise ValueError('Ongeldige contactgegevens')
    ident=d.get('id')
    if ident is None:
        ident=c.execute("INSERT INTO contacts(name,phone,mobile,email) VALUES(?,?,?,?)",values).lastrowid
    else:
        if type(ident) is not int or type(d.get('revision')) is not int or type(d.get('archived',False)) is not bool:
            raise ValueError('Ongeldige revisie')
        if c.execute("UPDATE contacts SET name=?,phone=?,mobile=?,email=?,archived=?,revision=revision+1 WHERE id=? AND revision=?",
            values+[int(d.get('archived',False)),ident,d['revision']]).rowcount!=1:
            raise ValueError('Contactpersoon gewijzigd')
        for link in c.execute("SELECT customer,legacy_id FROM contact_customer_links WHERE contact=?",(ident,)).fetchall():
            c.execute("UPDATE customer_contacts SET name=?,phone=?,mobile=?,email=?,archived=?,revision=revision+1 WHERE id=?",
                values+[int(d.get('archived',False)),link['legacy_id']])
            sync_customer(c,link['customer'])
    c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",(actor,f'contact save {ident}'))
    return ident

_UNCHANGED = object()

def link_independent_contact(c,contact,customer,function,role,actor,expected=_UNCHANGED):
    install(c)
    row=c.execute("SELECT * FROM contacts WHERE id=? AND archived=0",(contact,)).fetchone()
    if not row or not c.execute("SELECT id FROM customers WHERE id=? AND archived=0",(customer,)).fetchone():
        raise ValueError('Contact of klant niet actief')
    if not isinstance(function,str) or len(function)>500 or role not in ('general','project','billing'):
        raise ValueError('Ongeldige rol')
    old=c.execute("SELECT legacy_id,function,role FROM contact_customer_links WHERE contact=? AND customer=?",(contact,customer)).fetchone()
    if expected is not _UNCHANGED:
        actual={'function':old['function'],'role':old['role']} if old else None
        if expected != actual:
            raise ValueError('Koppeling gewijzigd of bestaat al; vernieuw het overzicht')
    if old:
        c.execute("UPDATE customer_contacts SET function=?,role=?,revision=revision+1 WHERE id=?",(function,role,old[0]))
        c.execute("UPDATE contact_customer_links SET function=?,role=? WHERE contact=? AND customer=?",(function,role,contact,customer))
    else:
        legacy=c.execute("INSERT INTO customer_contacts(customer,name,phone,mobile,email,function,role) VALUES(?,?,?,?,?,?,?)",
            (customer,row['name'],row['phone'],row['mobile'],row['email'],function,role)).lastrowid
        c.execute("INSERT INTO contact_customer_links(contact,customer,legacy_id,function,role) VALUES(?,?,?,?,?)",
            (contact,customer,legacy,function,role))
    c.execute("INSERT INTO audit(actor,action) VALUES(?,?)",(actor,f'contact link {contact} {customer}'))

def save_contact_with_company(c,d,actor):
    """Save contact and optional company association atomically; caller owns transaction.

    Never convert a contact link into a single company field. Existing company
    links and the legacy IDs used for invoice contacts remain intact.
    """
    if not c.in_transaction:
        raise RuntimeError('Transactie vereist')
    install(c)
    association=d.get('association')
    if association is None:
        return dict(id=save_independent_contact(c,d,actor),customer_id=None)
    if not isinstance(association,dict) or d.get('archived',False):
        raise ValueError('Ongeldige bedrijfskoppeling')
    function=association.get('function','')
    role=association.get('role','general')
    if not isinstance(function,str) or len(function)>500 or role not in ('general','project','billing'):
        raise ValueError('Ongeldige rol of functie')
    customer=association.get('customer')
    new=association.get('new_customer')
    if (customer is None)==(new is None):
        raise ValueError('Kies een bestaand bedrijf of maak een nieuw bedrijf aan')
    if new is not None:
        if not isinstance(new,dict) or any(k not in FIELDS for k in new):
            raise ValueError('Ongeldige bedrijfsgegevens')
        name=new.get('name')
        kvk=new.get('kvk','')
        if not isinstance(name,str) or not name.strip() or not isinstance(kvk,str):
            raise ValueError('Bedrijfsnaam ontbreekt of KvK is ongeldig')
        normalize=lambda v:' '.join(v.split()).casefold()
        for row in c.execute('SELECT name,kvk,archived FROM customers'):
            if normalize(row['name'])==normalize(name) or (kvk.strip() and normalize(row['kvk'])==normalize(kvk)):
                raise ValueError('Bedrijf bestaat al; kies het bestaande bedrijf of herstel het uit het archief')
        customer=save(c,new,actor)
    elif type(customer) is not int or customer<=0:
        raise ValueError('Ongeldig bedrijf')
    ident=save_independent_contact(c,d,actor)
    link_independent_contact(c,ident,customer,function,role,actor,
        expected=None if new is not None else association.get('expected',_UNCHANGED))
    return dict(id=ident,customer_id=customer)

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
    install(c)
    link=c.execute("SELECT contact FROM contact_customer_links WHERE legacy_id=?",(ident,)).fetchone()
    if link:
        c.execute("UPDATE contact_customer_links SET function=?,role=? WHERE legacy_id=?",(values[1],values[5],ident))
        master=c.execute("SELECT * FROM contacts WHERE id=?",(link[0],)).fetchone()
        save_independent_contact(c,dict(id=master['id'],revision=master['revision'],name=values[0],phone=values[2],mobile=values[3],email=values[4],archived=bool(d.get('archived',False))),actor)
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
