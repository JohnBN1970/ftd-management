def install(c):
 c.execute("CREATE TABLE IF NOT EXISTS employee_scope(name TEXT PRIMARY KEY REFERENCES users(name), mode TEXT NOT NULL CHECK(mode IN ('all','selected','none')))")
 c.execute("CREATE TABLE IF NOT EXISTS employee_scope_members(name TEXT REFERENCES employee_scope(name) ON DELETE CASCADE, person INTEGER REFERENCES people(id), PRIMARY KEY(name,person))")
 c.execute("INSERT OR IGNORE INTO employee_scope_members(name,person) SELECT r.name,r.person FROM user_restrictions r JOIN employee_scope s ON s.name=r.name WHERE 0")
 for r in c.execute("SELECT u.name,r.person FROM users u LEFT JOIN user_restrictions r ON r.name=u.name WHERE u.role='uitvoerder' AND NOT EXISTS(SELECT 1 FROM employee_scope s WHERE s.name=u.name)").fetchall():
  c.execute("INSERT INTO employee_scope VALUES(?,?)",(r[0],'selected' if r[1] is not None else 'none'))
  if r[1] is not None: c.execute("INSERT INTO employee_scope_members VALUES(?,?)",(r[0],r[1]))

def read(c,name):
 r=c.execute("SELECT mode FROM employee_scope WHERE name=?",(name,)).fetchone()
 return dict(mode=r[0] if r else 'none',people=[x[0] for x in c.execute("SELECT person FROM employee_scope_members WHERE name=? ORDER BY person",(name,))])

def permits(c,name,person):
 s=read(c,name)
 return s['mode']=='all' or (s['mode']=='selected' and person in s['people'])

def save(c,name,mode,people):
 if mode not in ('all','selected','none') or not isinstance(people,list) or any(type(p) is not int for p in people): raise ValueError('Ongeldig medewerkersbereik')
 if mode!='selected' and people: raise ValueError('Onverwachte medewerkersselectie')
 if any(not c.execute('SELECT id FROM people WHERE id=?',(p,)).fetchone() for p in people): raise ValueError('Onbekende medewerker')
 c.execute("INSERT INTO employee_scope VALUES(?,?) ON CONFLICT(name) DO UPDATE SET mode=excluded.mode",(name,mode))
 c.execute("DELETE FROM employee_scope_members WHERE name=?",(name,))
 c.executemany("INSERT INTO employee_scope_members VALUES(?,?)",[(name,p) for p in sorted(set(people))])
