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
      term INTEGER NOT NULL DEFAULT 30 CHECK(term BETWEEN 1 AND 365),
      vat TEXT NOT NULL DEFAULT '21' CHECK(vat IN ('21','9','0','verlegd')),
      g_percent INTEGER NOT NULL DEFAULT 0 CHECK(g_percent BETWEEN 0 AND 100),
      archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
      revision INTEGER NOT NULL DEFAULT 1)""")
    c.execute("""CREATE TABLE IF NOT EXISTS customer_works (
      work INTEGER PRIMARY KEY REFERENCES works(id) ON DELETE CASCADE,
      customer INTEGER NOT NULL REFERENCES customers(id))""")
def save(c,d,actor):
    values=[d.get(k,'Nederland' if k=='country' else '') for k in FIELDS]
    if any(not isinstance(v,str) or len(v)>500 for v in values) or not values[0].strip():
        raise ValueError('Ongeldige klantgegevens')
    term,vat,g=d.get('term',30),d.get('vat','21'),d.get('g_percent',0)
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
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'customer save {ident}'))
    return ident
def archive(c,ident,revision,archived,actor):
    if type(archived) is not bool or type(revision) is not int: raise ValueError('Ongeldige status')
    if c.execute('UPDATE customers SET archived=?,revision=revision+1 WHERE id=? AND revision=?',(int(archived),ident,revision)).rowcount!=1:
        raise ValueError('Klant gewijzigd')
    c.execute('INSERT INTO audit(actor,action) VALUES(?,?)',(actor,f'customer archive {ident} {archived}'))
